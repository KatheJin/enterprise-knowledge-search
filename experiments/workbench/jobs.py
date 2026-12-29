"""Disposable PostgreSQL prototype. No queues or publications in the product."""

import json
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

from sqlalchemy import text

from eks.authorization import AccessDenied, bind_identity

TOTAL = 97
SIZE = 32
VERSION = 1
RECIPE = "generated-length-v1"


class Refused(Exception):
    """The requested transition has no valid owner or continuous input."""


def source(i):
    return f"Sample {i} " + "seed " * (1 + i % 5)


def digest(value):
    return sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def snapshot():
    return digest([source(i) for i in range(TOTAL)])


def batch(start):
    if start not in range(0, TOTAL, SIZE):
        raise Refused()
    values = [[i, len(source(i))] for i in range(start, min(TOTAL, start + SIZE))]
    return values, digest([RECIPE, VERSION, start, values])


def verify(job, rows):
    if (job.version, job.snapshot, job.recipe, job.total) != (VERSION, snapshot(), RECIPE, TOTAL):
        raise Refused()
    cursor = 0
    for row in rows:
        values, checksum = batch(cursor)
        if row.start_at != cursor or row.items != values or row.checksum != checksum:
            raise Refused()
        cursor += len(values)
    if job.position != cursor or (job.state == "complete") != (cursor == TOTAL):
        raise Refused()


@dataclass(frozen=True)
class Job:
    namespace: UUID
    identity: UUID
    space: object
    owner_session: object

    @contextmanager
    def transaction(self):
        actor = self.space.writer
        with self.owner_session(actor.tenant_id) as db:
            if db.scalar(text("SELECT current_database()")) != "eks_test":
                raise Refused()
            db.execute(text(f"SET LOCAL search_path=pg_catalog,work_{self.namespace.hex}"))
            bind_identity(db, actor, self.space.corpus)
            db.execute(
                text("""
                SELECT 1 FROM eks.principal p JOIN eks.tenant_membership m USING(tenant_id,principal_id)
                JOIN eks.corpus_grant g USING(tenant_id,principal_id)
                WHERE p.tenant_id=:t AND p.principal_id=:actor AND g.corpus_id=:c
                FOR SHARE OF p,m,g
            """),
                dict(t=actor.tenant_id, actor=actor.principal_id, c=self.space.corpus),
            )
            if not db.scalar(text("SELECT eks.allowed(:c,'import')"), dict(c=self.space.corpus)):
                raise AccessDenied()
            yield (
                db,
                dict(t=actor.tenant_id, j=self.identity, c=self.space.corpus, a=actor.principal_id),
            )

    def create(self):
        with self.transaction() as (db, p):
            db.execute(
                text("""
                INSERT INTO jobs(tenant_id,id,corpus,actor,version,snapshot,recipe,total)
                VALUES (:t,:j,:c,:a,:version,:snapshot,:recipe,:total)
            """),
                dict(p, version=VERSION, snapshot=snapshot(), recipe=RECIPE, total=TOTAL),
            )

    def lock(self, db, p):
        job = db.execute(
            text("""
            SELECT * FROM jobs WHERE tenant_id=:t AND id=:j AND corpus=:c AND actor=:a FOR UPDATE
        """),
            p,
        ).one_or_none()
        if job is None:
            raise Refused()
        rows = db.execute(
            text("""
            SELECT * FROM batches WHERE tenant_id=:t AND id=:j ORDER BY start_at
        """),
            p,
        ).all()
        verify(job, rows)
        return job, rows

    def claim(self):
        with self.transaction() as (db, p):
            self.lock(db, p)
            fence = db.scalar(
                text("""
                UPDATE jobs SET state='running',fence=fence+1,lease=clock_timestamp()+interval '15 seconds'
                WHERE tenant_id=:t AND id=:j AND
                    (state IN ('pending','paused','failed')
                    OR (state='running' AND lease<=clock_timestamp()))
                RETURNING fence
            """),
                p,
            )
            if fence is None:
                raise Refused()
            return fence

    def step(self, fence, *, stop=None, interrupt=None):
        if stop not in (None, "paused", "cancelled", "failed"):
            raise Refused()
        with self.transaction() as (db, p):
            job, _ = self.lock(db, p)
            if fence != job.fence or job.state != "running":
                raise Refused()
            position = job.position
            if not stop:
                values, checksum = batch(position)
                db.execute(
                    text("""
                    INSERT INTO batches(tenant_id,id,start_at,items,checksum)
                    VALUES(:t,:j,:pos,CAST(:items AS jsonb),:checksum)
                """),
                    dict(p, pos=position, items=json.dumps(values), checksum=checksum),
                )
                position += len(values)
            if interrupt == "before":
                raise InterruptedError()
            state = stop or ("complete" if position == TOTAL else "running")
            if not db.scalar(
                text("""
                UPDATE jobs SET state=:state,position=:position,
                    lease=CASE WHEN CAST(:state AS text)='running' THEN clock_timestamp()+interval '15 seconds' END
                WHERE tenant_id=:t AND id=:j AND state='running' AND fence=:fence
                    AND lease>clock_timestamp() AND position=:old
                RETURNING true
            """),
                dict(p, fence=fence, position=position, state=state, old=job.position),
            ):
                raise Refused()
        if interrupt == "after":
            raise InterruptedError()
        return state

    def result(self):
        with self.transaction() as (db, p):
            job, rows = self.lock(db, p)
            if job.state != "complete":
                raise Refused()
            return [value for row in rows for value in row.items]

    def run(self):
        fence = self.claim()
        while self.step(fence) == "running":
            pass
        return self.result()
