"""Single-worker, disposable PostgreSQL qualification. No production entry point."""

import heapq
import json
import math
import os
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy import text

from eks.authorization import AccessDenied, bind_identity
from eks.passages import Document, ModelUnavailable, dense_unit, passages, terms
from experiments.workbench.jobs import Job, Refused, digest

BATCH = 8
MAX_BODY = 2048
DIM = 32
RECIPE = "plain-480-64-v1"
LIVE = """
    SELECT d.document_id AS doc,v.version_id AS ver,v.body
    FROM eks.corpus_membership m JOIN eks.document d USING(tenant_id,document_id)
    JOIN eks.document_version v USING(tenant_id,document_id)
    WHERE m.tenant_id=:t AND m.corpus_id=:c AND m.active
    AND d.tombstoned_at IS NULL AND v.revision=d.current_revision
"""


def embedding(value, model):
    """Small deterministic stand-in. Never load weights or use a network."""
    row = [0] * DIM
    for token in terms(value):
        row[sha256((model + token).encode()).digest()[0] % DIM] += 1
    return row


def encode(document, model):
    if len(document.body) > MAX_BODY:
        raise Refused()
    rows = [embedding(part.text, model) for part in passages([document])]
    validate(rows)
    return rows


def validate(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
        raise Refused()
    for row in rows:
        dense_unit(row, DIM)


def best(rows, query, k):
    """One score per document, O(k) retained results, stable ascending id ties."""
    if not 1 <= k <= 10:
        raise Refused()
    q = dense_unit(query, DIM)

    def scores():
        for doc, vectors in rows:
            validate(vectors)
            score = max(math.sumprod(q, dense_unit(v, DIM)) for v in vectors)
            if score > 0:
                yield (-score, doc)

    return heapq.nsmallest(k, scores())


def install(job):
    # Same short-lived tenant, owner fixture and disposable CI restriction as 021G.
    if os.getenv("GITHUB_ACTIONS") != "true":
        raise Refused()
    schema = "work_" + job.namespace.hex
    with job.transaction() as (db, _):
        db.execute(text(f"CREATE SCHEMA {schema}"))
        db.execute(
            text(f"""CREATE TABLE {schema}.builds(
            tenant_id uuid,corpus uuid,id uuid,actor uuid NOT NULL,profile text NOT NULL,
            stamp text NOT NULL,total integer NOT NULL,base bigint NOT NULL,manifest text,
            cursor_at integer DEFAULT 0 NOT NULL,state text NOT NULL DEFAULT 'pending',
            fence bigint NOT NULL DEFAULT 0,lease timestamptz,
            PRIMARY KEY(tenant_id,corpus,id),CHECK(cursor_at BETWEEN 0 AND total),
            CHECK(state IN ('pending','running','paused','failed','cancelled','complete')),
            CHECK((state='running')=(lease IS NOT NULL)))""")
        )
        db.execute(
            text(f"""CREATE TABLE {schema}.members(
            tenant_id uuid,corpus uuid,id uuid,seq integer,doc uuid NOT NULL,ver uuid NOT NULL,
            PRIMARY KEY(tenant_id,corpus,id,seq),UNIQUE(tenant_id,corpus,id,doc),
            FOREIGN KEY(tenant_id,corpus,id) REFERENCES {schema}.builds)""")
        )
        db.execute(
            text(f"""CREATE TABLE {schema}.vectors(
            tenant_id uuid,corpus uuid,profile text,doc uuid,ver uuid,
            payload jsonb NOT NULL,checksum text NOT NULL,
            PRIMARY KEY(tenant_id,corpus,profile,doc,ver))""")
        )
        db.execute(
            text(f"""CREATE TABLE {schema}.serving(
            tenant_id uuid,corpus uuid,active uuid,previous uuid,epoch bigint NOT NULL DEFAULT 0,
            PRIMARY KEY(tenant_id,corpus),
            FOREIGN KEY(tenant_id,corpus,active) REFERENCES {schema}.builds)""")
        )
        for name in ("builds", "members", "vectors", "serving"):
            table = f"{schema}.{name}"
            db.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            db.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
            db.execute(
                text(f"""CREATE POLICY scope ON {table}
                USING(tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid
                  AND corpus=nullif(current_setting('eks.corpus_id',true),'')::uuid)""")
            )


def checksum(p, doc, ver, rows):
    return digest([str(p["t"]), str(p["c"]), p["profile"], str(doc), str(ver), rows])


@dataclass(frozen=True)
class Index:
    job: Job
    model: str

    @contextmanager
    def session(self):
        # Unlike the 021G write-only fixture, also pin a live read capability.
        if os.getenv("GITHUB_ACTIONS") != "true":
            raise Refused()
        with self.job.transaction() as (db, p):
            bind_identity(db, self.job.space.reader, p["c"])
            if not db.scalar(text("SELECT eks.allowed(:c,'read')"), p):
                raise AccessDenied()
            db.execute(text("SELECT library.pin_reader(NULL,NULL)"))
            p.update(profile=digest([RECIPE, self.model, DIM]), size=BATCH, limit=MAX_BODY)
            yield db, p

    def create(self):
        with self.session() as (db, p):
            db.execute(
                text("INSERT INTO serving(tenant_id,corpus) VALUES(:t,:c) ON CONFLICT DO NOTHING"),
                p,
            )
            # Capture identities only. No document text or embedding in the manifest.
            db.execute(
                text(f"""
                WITH live AS ({LIVE}), started AS (
                    INSERT INTO builds(tenant_id,corpus,id,actor,profile,stamp,total,base)
                    SELECT :t,:c,:j,:a,:profile,i.stamp,(SELECT count(*) FROM live),s.epoch
                    FROM library.indexes() i CROSS JOIN serving s
                    WHERE s.tenant_id=:t AND s.corpus=:c RETURNING id)
                INSERT INTO members(tenant_id,corpus,id,seq,doc,ver)
                SELECT :t,:c,id,row_number() OVER(ORDER BY doc)-1,doc,ver FROM live CROSS JOIN started
            """),
                p,
            )
            job = self.lock(db, p)
            manifest = self.manifest(db, p, job, check_vectors=False)
            db.execute(
                text("""
                UPDATE builds SET manifest=:manifest WHERE tenant_id=:t AND corpus=:c AND id=:j
            """),
                dict(p, manifest=manifest),
            )

    def lock(self, db, p, *, current=True):
        job = db.execute(
            text("""
            SELECT * FROM builds WHERE tenant_id=:t AND corpus=:c AND id=:j AND actor=:a
            AND profile=:profile FOR UPDATE
        """),
            p,
        ).one_or_none()
        if (
            job is None
            or current
            and job.stamp != db.scalar(text("SELECT stamp FROM library.indexes()"))
        ):
            raise Refused()
        return job

    def manifest(self, db, p, job, *, check_vectors):
        # This is an integrity scan of derived records, not a disclosure query.
        # A LIVE join would hide corruption in superseded or withdrawn members.
        signature = sha256(
            digest(
                [str(p[k]) for k in ("t", "c", "a", "j", "profile")]
                + [job.stamp, job.total, job.base]
            ).encode()
        )
        if check_vectors:
            columns = "v.payload, v.checksum"
            join = """LEFT JOIN vectors v ON v.tenant_id=m.tenant_id AND v.corpus=m.corpus
                       AND v.doc=m.doc AND v.ver=m.ver AND v.profile=:profile"""
        else:
            columns, join = "NULL, NULL", ""
        count = 0
        with db.execute(
            text(f"""
            SELECT m.seq,m.doc,m.ver,{columns} FROM members m {join}
            WHERE m.tenant_id=:t AND m.corpus=:c AND m.id=:j ORDER BY m.seq
        """).execution_options(yield_per=BATCH),
            p,
        ) as rows:
            for row in rows:
                if row.seq != count or count >= job.total:
                    raise Refused()
                signature.update(row.doc.bytes + row.ver.bytes)
                if check_vectors:
                    self.checked(p, row)
                count += 1
        if count != job.total:
            raise Refused()
        return signature.hexdigest()

    def claim(self):
        with self.session() as (db, p):
            self.lock(db, p)
            token = db.scalar(
                text("""
                UPDATE builds SET fence=fence+1,state='running',lease=clock_timestamp()+interval '15 seconds'
                WHERE id=:j AND tenant_id=:t AND corpus=:c
                AND (state IN ('pending','paused','failed') OR
                    (state='running' AND lease<=clock_timestamp())) RETURNING fence
            """),
                p,
            )
            if token is None:
                raise Refused()
            return token

    def progress(self):
        with self.session() as (db, p):
            j = self.lock(db, p)
            return j.state, j.cursor_at, j.total

    @staticmethod
    def rows(db, p, *, bodies):
        payload = "CASE WHEN length(l.body)<=:limit THEN l.body END" if bodies else "NULL"
        return db.execute(
            text(f"""
            WITH live AS ({LIVE})
            SELECT m.seq,m.doc,m.ver,v.payload,v.checksum,{payload} AS body
            FROM members m JOIN live l USING(doc,ver)
            LEFT JOIN vectors v ON v.tenant_id=m.tenant_id AND v.corpus=m.corpus AND v.doc=m.doc
                AND v.ver=m.ver AND v.profile=:profile
            WHERE m.tenant_id=:t AND m.corpus=:c AND m.id=:j
            AND m.seq>=:start AND m.seq<:start+:size ORDER BY m.seq
        """),
            p,
        ).all()

    @staticmethod
    def checked(p, row):
        if row.checksum != checksum(p, row.doc, row.ver, row.payload):
            raise Refused()
        try:
            validate(row.payload)
        except ModelUnavailable:
            raise Refused() from None
        return row.doc, row.payload

    def step(self, token, *, stop=None, interrupt=None, provider=encode):
        if stop not in (None, "failed", "paused", "cancelled"):
            raise Refused()
        with self.session() as (db, p):
            j = self.lock(db, p)
            if (
                j.fence != token
                or j.state != "running"
                or not db.scalar(text("SELECT clock_timestamp()<:until"), dict(until=j.lease))
            ):
                raise Refused()
            p["start"] = j.cursor_at
            batch = [] if stop else self.rows(db, p, bodies=True)
            if not stop and len(batch) != min(BATCH, j.total - j.cursor_at):
                raise Refused()
        pending = []
        # No open database transaction while encoding. One inline bounded batch.
        for i, row in enumerate(batch, j.cursor_at):
            if row.seq != i or row.body is None:
                raise Refused()
            if row.payload is not None:
                self.checked(p, row)
                continue
            vectors = provider(Document(row.doc, row.ver, "generated", row.body), self.model)
            validate(vectors)
            pending.append(
                dict(
                    doc=row.doc,
                    ver=row.ver,
                    raw=json.dumps(vectors),
                    checksum=checksum(p, row.doc, row.ver, vectors),
                )
            )
        with self.session() as (db, p):
            current = self.lock(db, p)
            if (current.fence, current.cursor_at, current.state) != (token, j.cursor_at, "running"):
                raise Refused()
            for value in pending:
                db.execute(
                    text("""
                    INSERT INTO vectors(tenant_id,corpus,profile,doc,ver,payload,checksum)
                    VALUES(:t,:c,:profile,:doc,:ver,CAST(:raw AS jsonb),:checksum)
                    ON CONFLICT DO NOTHING"""),
                    p | value,
                )
                if interrupt == "partial":
                    raise InterruptedError()
            pos = j.cursor_at + len(batch)
            state = stop or ("complete" if pos == j.total else "running")
            if not db.scalar(
                text("""
                UPDATE builds SET cursor_at=:pos,state=:state,
                lease=CASE WHEN CAST(:state AS text)='running' THEN clock_timestamp()+interval '15 seconds' END
                WHERE tenant_id=:t AND corpus=:c AND id=:j AND fence=:token AND lease>clock_timestamp()
                RETURNING true"""),
                dict(p, pos=pos, state=state, token=token),
            ):
                raise Refused()
        if interrupt == "after":
            raise InterruptedError()
        return state, len(pending)

    def run(self):
        token = self.claim()
        encoded = 0
        while True:
            state, n = self.step(token)
            encoded += n
            if state == "complete":
                return encoded

    def scan(self, db, p, total, *, complete):
        for start in range(0, total, BATCH):
            rows = self.rows(db, dict(p, start=start), bodies=False)
            if complete and [row.seq for row in rows] != list(
                range(start, min(start + BATCH, total))
            ):
                raise Refused()
            for row in rows:
                yield self.checked(p, row)

    def publish(self, *, rollback_epoch=None):
        with self.session() as (db, p):
            slot = db.execute(
                text("SELECT * FROM serving WHERE tenant_id=:t AND corpus=:c FOR UPDATE"), p
            ).one()
            rollback = rollback_epoch is not None
            if rollback and (slot.previous != p["j"] or rollback_epoch != slot.epoch):
                raise Refused()
            j = self.lock(db, p, current=not rollback)
            if j.state != "complete" or j.cursor_at != j.total:
                raise Refused()
            # Disposable per-fixture tables. Block inserts, updates and deletes until
            # the slot switch commits, including inserts outside the manifest range.
            db.execute(text("LOCK TABLE members, vectors IN SHARE MODE"))
            if self.manifest(db, p, j, check_vectors=True) != j.manifest:
                raise Refused()
            if not rollback:
                if j.base != slot.epoch:
                    raise Refused()
                # A full sequence and the exact current key set are both required.
                for _ in self.scan(db, p, j.total, complete=True):
                    pass
                if db.scalar(text(f"SELECT count(*) FROM ({LIVE}) l"), p) != j.total:
                    raise Refused()
                stamp = j.stamp
            else:
                stamp = db.scalar(text("SELECT stamp FROM library.indexes()"))
            if not db.scalar(
                text("""
                UPDATE serving SET previous=active,active=:j,epoch=epoch+1
                WHERE tenant_id=:t AND corpus=:c AND epoch=:epoch
                AND :stamp=(SELECT stamp FROM library.indexes())
                AND EXISTS(SELECT FROM builds WHERE tenant_id=:t AND corpus=:c AND id=:j
                    AND actor=:a AND profile=:profile AND state='complete' AND cursor_at=total)
                RETURNING true"""),
                dict(p, epoch=slot.epoch, stamp=stamp),
            ):
                raise Refused()

    def query(self, question, k=5):
        with self.session() as (db, p):

            def current():
                return db.execute(
                    text("""
                    SELECT b.id,b.total,s.epoch,i.stamp FROM serving s JOIN builds b
                    ON (b.tenant_id,b.corpus,b.id)=(s.tenant_id,s.corpus,s.active)
                    CROSS JOIN library.indexes() i WHERE b.state='complete' AND b.profile=:profile
                    AND s.tenant_id=:t AND s.corpus=:c
                    AND b.cursor_at=b.total AND b.total=(SELECT count(*) FROM members m
                        WHERE m.tenant_id=b.tenant_id AND m.corpus=b.corpus AND m.id=b.id)
                """),
                    p,
                ).one_or_none()

            before = current()
            if before is None:
                raise Refused()
            p["j"] = before.id
            rows = self.scan(db, p, before.total, complete=False)
            result = best(rows, embedding(question, self.model), k)
            if before != current():
                raise Refused()
            return result
