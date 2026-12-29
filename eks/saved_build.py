"""Signed operator only. No unbounded worker queue or transactions during encoding."""

import json
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import text

from eks.authorization import AccessDenied, bind_identity
from eks.indexing import IndexOperator, InvalidBuild
from eks.passages import Document, LimitReached
from eks.saved import BATCH, DIM, MAX_BODY, MODEL, PROFILE, RECIPE, blocks


def require(condition):
    if not condition:
        raise InvalidBuild("Refresh saved index state")


@dataclass(frozen=True, repr=False)
class Batch:
    fence: int
    position: int
    rows: tuple


class Builder:
    def __init__(self, settings, reader, writer, corpus, guard):
        if reader.tenant_id != writer.tenant_id or reader.principal_id == writer.principal_id:
            raise AccessDenied()
        self.index = IndexOperator(settings, reader.tenant_id, corpus)
        self.reader, self.writer, self.guard = reader, writer, guard
        self.scope = dict(
            **self.index.scope,
            r=reader.principal_id,
            w=writer.principal_id,
            profile=PROFILE,
            model=MODEL,
            recipe=RECIPE,
            dim=DIM,
        )

    @contextmanager
    def locked(self, command, *, finishing=False):
        """Serialize only this slot. Pin source rows, then read a fresh stamp."""
        p = dict(**self.scope, j=command.target, stamp=command.stamp, epoch=command.epoch)
        require(command.corpus == p["c"])
        with self.index.session() as db:
            bind_identity(db, self.reader, p["c"])
            db.execute(
                text(
                    "INSERT INTO shelf.slot(tenant_id,corpus_id) VALUES (:t,:c) ON CONFLICT DO NOTHING"
                ),
                p,
            )
            slot = db.execute(
                text("SELECT * FROM shelf.slot WHERE tenant_id=:t AND corpus_id=:c FOR UPDATE"), p
            ).one()
            require(
                slot.epoch == command.epoch and slot.serial_no == command.serial + int(finishing)
            )
            db.execute(
                text("""
                SELECT 1 FROM eks.principal p JOIN eks.tenant_membership m USING(tenant_id,principal_id)
                JOIN eks.corpus_grant g USING(tenant_id,principal_id)
                WHERE p.tenant_id=:t AND g.corpus_id=:c AND p.principal_id IN (:r,:w)
                ORDER BY p.principal_id FOR SHARE OF p,m,g
            """),
                p,
            )
            for actor, action in ((self.writer, "import"), (self.reader, "read")):
                bind_identity(db, actor, p["c"])
                if not db.scalar(
                    text("SELECT eks.allowed(:c,:action)"), dict(c=p["c"], action=action)
                ):
                    raise AccessDenied()
            # The FK needs a key-share lock to add a new member. Pin existing
            # version and association rows too, including inactive associations.
            db.execute(
                text("SELECT 1 FROM eks.corpus WHERE tenant_id=:t AND corpus_id=:c FOR UPDATE"), p
            )
            db.execute(
                text("""
                SELECT 1 FROM eks.corpus_membership m JOIN eks.document d USING(tenant_id,document_id)
                WHERE m.tenant_id=:t AND m.corpus_id=:c ORDER BY m.document_id FOR SHARE OF d,m
            """),
                p,
            )
            db.execute(text("SELECT 1 FROM eks.tenant WHERE tenant_id=:t FOR SHARE"), p)
            for table in ("lex.slot", "bm25.slot"):
                db.execute(
                    text(f"SELECT 1 FROM {table} WHERE tenant_id=:t AND corpus_id=:c FOR SHARE"), p
                )
            require(db.scalar(text("SELECT stamp FROM library.indexes()")) == command.stamp)
            yield db, slot, p
            require(db.scalar(text("SELECT stamp FROM library.indexes()")) == command.stamp)

    @staticmethod
    def record(db, p, action):
        db.execute(
            text("""
            WITH changed AS (
                UPDATE shelf.slot SET serial_no=serial_no+1,last_op=:op,touched=clock_timestamp()
                WHERE tenant_id=:t AND corpus_id=:c RETURNING serial_no,epoch
            ) INSERT INTO shelf.event(tenant_id,corpus_id,serial_no,action,target,epoch)
              SELECT :t,:c,serial_no,:op,:j,epoch FROM changed
        """),
            dict(**p, op=action),
        )

    @staticmethod
    def seal(db, p):
        require(
            db.execute(
                text("""
            UPDATE shelf.build SET seal=shelf.proof(:j)
            WHERE tenant_id=:t AND corpus_id=:c AND id=:j RETURNING seal
        """),
                p,
            ).scalar_one()
        )

    def create(self, db, slot, p):
        require(not slot.candidate and not p["j"])
        n, chars, largest = db.execute(
            text("""
            SELECT count(*),sum(length(body)),max(length(body)) FROM (SELECT body FROM shelf.live LIMIT 5001) s
        """)
        ).one()
        require(0 < n <= 5000 and chars <= 2000000 and largest <= MAX_BODY)
        p.update(j=uuid4(), n=n)
        db.execute(
            text("""
            INSERT INTO shelf.build(tenant_id,corpus_id,id,reader,writer,stamp,profile,recipe,model,dim,base,total)
            VALUES(:t,:c,:j,:r,:w,:stamp,:profile,:recipe,:model,:dim,:epoch,:n)
        """),
            p,
        )
        db.execute(
            text("""
            INSERT INTO shelf.member(tenant_id,corpus_id,id,seq,doc,ver)
            SELECT :t,:c,:j,row_number() OVER(ORDER BY doc)-1,doc,ver FROM shelf.live
        """),
            p,
        )
        self.seal(db, p)
        db.execute(
            text("UPDATE shelf.slot SET candidate=:j WHERE tenant_id=:t AND corpus_id=:c"), p
        )

    @staticmethod
    def verified(db, slot, p, *, rollback=False):
        require(p["j"] and p["j"] == (slot.previous if rollback else slot.candidate))
        job = db.execute(
            text("""
            SELECT b.*,lease<=clock_timestamp() AS expired FROM shelf.build b
            WHERE tenant_id=:t AND corpus_id=:c AND id=:j AND reader=:r AND writer=:w
              AND profile=:profile AND model=:model AND recipe=:recipe AND dim=:dim
              AND seal=shelf.proof(:j) FOR UPDATE
        """),
            p,
        ).one_or_none()
        require(job and (rollback or (job.stamp == p["stamp"] and job.base == slot.epoch)))
        return job

    def claim(self, command):
        with self.locked(command) as (db, slot, p):
            job = self.verified(db, slot, p)
            require(
                job.state in ("queued", "building", "paused", "failed")
                or (job.state == "working" and job.expired)
            )
            p.update(pos=job.pos, stop=min(job.pos + BATCH, job.total))
            rows = tuple(
                db.execute(
                    text("""
                SELECT m.seq,m.doc,m.ver,b.checksum,jsonb_array_length(b.payload) AS pieces,
                    b.checksum=shelf.fingerprint(jsonb_build_array(b.tenant_id,b.corpus_id,b.profile,b.doc,b.ver,b.payload)) AS intact,
                    CASE WHEN b.checksum IS NULL THEN l.body END AS body,
                    CASE WHEN b.checksum IS NULL AND l.source_metadata->>'format'='pdf'
                         THEN coalesce(l.source_metadata->'positions','[]'::jsonb) END AS pages
                FROM shelf.member m JOIN shelf.live l USING(tenant_id,corpus_id,doc,ver)
                LEFT JOIN shelf.block b ON (b.tenant_id,b.corpus_id,b.doc,b.ver,b.profile)=
                    (m.tenant_id,m.corpus_id,m.doc,m.ver,:profile)
                WHERE m.id=:j AND m.seq>=:pos AND m.seq<:stop
                ORDER BY m.seq
            """),
                    p,
                )
            )
            require(
                len(rows) == p["stop"] - job.pos > 0
                and all(r.checksum is None or r.intact for r in rows)
            )
            fence = db.scalar(
                text("""
                UPDATE shelf.build SET state='working',fence=fence+1,lease=clock_timestamp()+interval '30 seconds'
                WHERE tenant_id=:t AND corpus_id=:c AND id=:j RETURNING fence
            """),
                p,
            )
            self.record(db, p, "claim")
            return Batch(fence, job.pos, rows)

    def compute(self, batch):
        payloads = []
        for r in batch.rows:
            self.guard()
            payloads.append(
                None if r.checksum else blocks(Document(r.doc, r.ver, "", r.body, r.pages))
            )
        self.guard()
        return payloads

    def finish(self, command, batch, payloads):
        with self.locked(command, finishing=True) as (db, slot, p):
            job = self.verified(db, slot, p)
            require(
                job.state == "working"
                and not job.expired
                and job.fence == batch.fence
                and job.pos == batch.position
            )
            if payloads is None:
                db.execute(text("UPDATE shelf.build SET state='failed',lease=NULL WHERE id=:j"), p)
                self.record(db, p, "failed")
                return
            chunks = reused = 0
            for i, (r, data) in enumerate(zip(batch.rows, payloads, strict=True)):
                require(r.seq == job.pos + i)
                row = dict(**p, doc=r.doc, ver=r.ver, seq=r.seq, reused=data is None)
                if data is None:
                    require(r.intact)
                    checksum = r.checksum
                    chunks += r.pieces
                    reused += r.pieces
                else:
                    checksum = db.scalar(
                        text("""
                        INSERT INTO shelf.block(tenant_id,corpus_id,profile,doc,ver,payload,checksum)
                        VALUES (:t,:c,:profile,:doc,:ver,CAST(:data AS jsonb),
                            shelf.fingerprint(jsonb_build_array(CAST(:t AS uuid),CAST(:c AS uuid),
                                CAST(:profile AS text),CAST(:doc AS uuid),CAST(:ver AS uuid),CAST(:data AS jsonb))))
                        RETURNING checksum
                    """),
                        dict(**row, data=json.dumps(data)),
                    )
                    chunks += len(data)
                require(
                    db.execute(
                        text("""
                    UPDATE shelf.member SET checksum=:checksum,reused=:reused
                    WHERE id=:j AND seq=:seq AND doc=:doc AND ver=:ver AND checksum IS NULL
                """),
                        dict(**row, checksum=checksum),
                    ).rowcount
                    == 1
                )
            p.update(pos=job.pos + len(batch.rows), chunks=chunks, reused=reused)
            db.execute(
                text("""
                UPDATE shelf.build SET pos=:pos,chunks=chunks+:chunks,reused=reused+:reused,
                    state=CASE WHEN total=:pos THEN 'ready' ELSE 'building' END
                ,lease=NULL WHERE id=:j
            """),
                p,
            )
            self.seal(db, p)
            self.record(db, p, "checkpoint")
            require(
                db.scalar(text("SELECT clock_timestamp() < :deadline"), dict(deadline=job.lease))
            )

    def change(self, command):
        op = command.operation
        if op in ("publish", "rollback", "cancel"):
            require(command.confirm == command.target and command.target is not None)
        with self.locked(command) as (db, slot, p):
            if op == "create":
                self.create(db, slot, p)
            elif op == "cancel":
                require(slot.candidate and p["j"] == slot.candidate)
                require(
                    db.execute(
                        text("""
                    UPDATE shelf.build SET state='cancelled',lease=NULL,fence=fence+1
                    WHERE id=:j AND state NOT IN ('published','retired','cancelled') AND reader=:r AND writer=:w
                """),
                        p,
                    ).rowcount
                    == 1
                )
                db.execute(text("UPDATE shelf.slot SET candidate=NULL WHERE candidate=:j"), p)
            elif op == "pause":
                job = self.verified(db, slot, p)
                require(job.state in ("queued", "building", "working"))
                db.execute(
                    text(
                        "UPDATE shelf.build SET state='paused',lease=NULL,fence=fence+1 WHERE id=:j"
                    ),
                    p,
                )
            else:
                require(op in ("publish", "rollback"))
                job = self.verified(db, slot, p, rollback=op == "rollback")
                require(job.pos == job.total and job.chunks > 0 and slot.active != job.id)
                if op == "rollback":
                    require(job.state == "retired" and not slot.candidate)
                else:
                    require(
                        job.state == "ready"
                        and db.scalar(
                            text("""
                        SELECT count(*)=:total FROM shelf.member m JOIN shelf.live l
                            USING(tenant_id,corpus_id,doc,ver) WHERE m.id=:j
                    """),
                            dict(**p, total=job.total),
                        )
                    )
                if slot.active:
                    require(
                        db.execute(
                            text("""
                        UPDATE shelf.build SET state='retired' WHERE id=:old AND state='published'
                    """),
                            dict(old=slot.active),
                        ).rowcount
                        == 1
                    )
                db.execute(text("UPDATE shelf.build SET state='published' WHERE id=:j"), p)
                db.execute(
                    text("""
                    UPDATE shelf.slot SET epoch=epoch+1,previous=active,active=:j,candidate=NULL
                    WHERE tenant_id=:t AND corpus_id=:c
                """),
                    p,
                )
            self.record(db, p, op)

    def execute(self, command):
        self.guard()
        if command.operation == "advance":
            batch = self.claim(command)
            try:
                payloads = self.compute(batch)
            except LimitReached:
                self.finish(command, batch, None)
                raise InvalidBuild("Passage limit reached") from None
            self.finish(command, batch, payloads)
        else:
            self.change(command)
        return dict(status="recorded")
