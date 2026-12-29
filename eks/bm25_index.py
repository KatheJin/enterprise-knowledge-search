"""Operator-only bounded BM25 projection over a published, immutable snapshot."""

import json
from array import array
from collections import defaultdict
from uuid import UUID, uuid4

from sqlalchemy import text

from eks.bm25 import ANALYZER, K1, PROFILE, B, frequencies, weight
from eks.indexing import RECIPE, Build, IndexOperator, InvalidBuild

MAX_DOCUMENTS = 10000
MAX_TERMS = 200000
MAX_POSTINGS = 2000000


def chunks(rows):
    batch = []
    size = 0
    for row in rows:
        item = json.dumps(row, separators=(",", ":"), allow_nan=False)
        if batch and (size + len(item) > 1024 * 1024 or len(batch) >= 512):
            yield "[" + ",".join(batch) + "]"
            batch = []
            size = 0
        batch.append(item)
        size += len(item)
    if batch:
        yield "[" + ",".join(batch) + "]"


class BM25Index:
    def __init__(self, settings, tenant: UUID, corpus: UUID):
        operator = IndexOperator(settings, tenant, corpus)
        self.session = operator.session
        self.scope = operator.scope

    def record(self, db, g, action, epoch=None):
        db.execute(
            text("""INSERT INTO bm25.event(tenant_id,corpus_id,generation_id,action,epoch)
                        VALUES(:t,:c,:g,:action,:epoch)"""),
            dict(**self.scope, g=g, action=action, epoch=epoch),
        )

    def capture(self, *, epochs=None):
        p = dict(**self.scope, g=uuid4(), fts=RECIPE, recipe=PROFILE, analyzer=ANALYZER, k1=K1, b=B)
        with self.session(consistent=True) as db:
            db.execute(
                text(
                    "INSERT INTO bm25.slot(tenant_id,corpus_id) VALUES(:t,:c) ON CONFLICT DO NOTHING"
                ),
                p,
            )
            snapshot = db.execute(
                text("""
                SELECT x.snapshot_id,x.documents,x.digest,b.epoch,s.epoch AS fts_epoch FROM lex.slot s
                JOIN lex.generation g ON (g.tenant_id,g.corpus_id,g.generation_id)=(s.tenant_id,s.corpus_id,s.active)
                JOIN lex.snapshot x ON (x.tenant_id,x.corpus_id,x.snapshot_id)=(g.tenant_id,g.corpus_id,g.snapshot_id)
                JOIN bm25.slot b ON (b.tenant_id,b.corpus_id)=(s.tenant_id,s.corpus_id)
                WHERE s.tenant_id=:t AND s.corpus_id=:c AND g.state='ready' AND g.recipe=:fts
                AND library.current_snapshot(:t,:c,x.snapshot_id)
            """),
                p,
            ).one_or_none()
            if not snapshot or snapshot.documents > MAX_DOCUMENTS:
                raise InvalidBuild("A current published snapshot within budget is required")
            if epochs is not None and (snapshot.fts_epoch, snapshot.epoch) != epochs:
                raise InvalidBuild("Reviewed serving epochs changed")
            p.update(s=snapshot.snapshot_id, n=snapshot.documents, epoch=snapshot.epoch)
            db.execute(
                text("""INSERT INTO bm25.generation
                (tenant_id,corpus_id,generation_id,snapshot_id,documents,base_epoch,recipe,analyzer,k1,b)
                VALUES(:t,:c,:g,:s,:n,:epoch,:recipe,:analyzer,:k1,:b)"""),
                p,
            )
            self.record(db, p["g"], "captured", p["epoch"])
        return Build(p["g"], p["s"], snapshot.digest.hex(), p["n"], p["epoch"])

    def status(self):
        with self.session() as db:
            return [
                dict(row)
                for row in db.execute(
                    text("""
                SELECT g.generation_id,g.state,g.base_epoch,g.documents,g.tokens,g.avgdl,g.vocabulary,
                    g.created_at,s.epoch,g.generation_id=s.active AS active,g.generation_id=s.previous AS previous,
                    library.current_snapshot(:t,:c,g.snapshot_id) AS fresh,encode(x.digest,'hex') AS digest
                FROM bm25.generation g JOIN bm25.slot s USING(tenant_id,corpus_id)
                JOIN lex.snapshot x USING(tenant_id,corpus_id,snapshot_id)
                WHERE g.tenant_id=:t AND g.corpus_id=:c ORDER BY g.created_at DESC
            """),
                    self.scope,
                ).mappings()
            ]

    def project(self, p, n, guard):
        # Immutable keyset pages. Never hold a transaction while waiting for headroom.
        lengths = []
        members = []
        lists = defaultdict(lambda: array("I"))
        pairs = 0
        last = None
        while len(members) < n:
            guard()
            with self.session() as db:
                page = db.execute(
                    text("""
                  SELECT e.document_id,e.revision,v.title,v.body FROM lex.entry e
                  JOIN eks.document_version v USING(tenant_id,document_id,revision)
                  WHERE e.tenant_id=:t AND e.corpus_id=:c AND e.snapshot_id=:s
                  AND (CAST(:last AS uuid) IS NULL OR e.document_id>CAST(:last AS uuid))
                  AND e.content_hash=v.content_hash AND e.metadata_fingerprint=v.metadata_fingerprint
                  ORDER BY e.document_id LIMIT 64
                """),
                    dict(p, last=last),
                ).all()
            if not page:
                raise InvalidBuild("Missing snapshot member")
            for last, revision, title, body in page:
                counts = frequencies(title, body)
                pairs += len(counts)
                if pairs > MAX_POSTINGS:
                    raise InvalidBuild("Posting budget")
                ordinal = len(members)
                for term, tf in counts.items():
                    lists[term].extend((ordinal, tf))
                if len(lists) > MAX_TERMS:
                    raise InvalidBuild("Vocabulary budget")
                lengths.append(sum(counts.values()))
                members.append(
                    dict(ordinal=ordinal, doc=str(last), revision=revision, dl=lengths[-1])
                )
        avg = sum(lengths) / n

        def postings():
            for term in sorted(lists):
                pairs = lists[term]
                ids = list(pairs[::2])
                tf = list(pairs[1::2])
                weights = [
                    weight(f, len(ids), lengths[i], n, avg) for i, f in zip(ids, tf, strict=True)
                ]
                yield dict(term=term, ids=ids, tf=tf, weights=weights)

        return members, postings(), sum(lengths), len(lists)

    def store(self, p, rows, query, guard):
        for batch in chunks(rows):
            guard()
            with self.session() as db:
                if not db.scalar(
                    text("""SELECT true FROM bm25.generation
                    WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g AND state='building'
                    FOR UPDATE"""),
                    p,
                ):
                    raise InvalidBuild("Build unavailable")
                db.execute(text(query), dict(p, batch=batch))

    def fail(self, generation, *, interrupted=False):
        with self.session() as db:
            row = db.execute(
                text("""UPDATE bm25.generation SET state='failed'
                WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g AND state='building'
                AND (NOT :interrupt OR created_at<now()-interval '1 hour')"""),
                dict(**self.scope, g=generation, interrupt=interrupted),
            )
            if row.rowcount == 1:
                self.record(db, generation, "interrupted" if interrupted else "failed")
            elif interrupted:
                raise InvalidBuild("Recent or unavailable generation")

    def build(self, generation: UUID, guard=lambda: None):
        p = dict(**self.scope, g=generation)
        with self.session() as db:
            row = db.execute(
                text("""SELECT snapshot_id,documents FROM bm25.generation
                WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g AND state='building'
                AND NOT EXISTS(SELECT FROM bm25.member WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g)"""),
                p,
            ).one_or_none()
            if not row:
                raise InvalidBuild("Missing or incomplete build")
        p.update(s=row.snapshot_id, n=row.documents)
        try:
            members, terms, total, vocab = self.project(p, row.documents, guard)
            self.store(
                p,
                members,
                """INSERT INTO bm25.member
              SELECT :t,:c,:g,:s,ordinal,doc,revision,dl FROM jsonb_to_recordset(CAST(:batch AS jsonb))
              AS x(ordinal integer,doc uuid,revision bigint,dl integer)""",
                guard,
            )
            self.store(
                p,
                terms,
                """INSERT INTO bm25.term(tenant_id,corpus_id,generation_id,term,ordinals,frequencies,weights)
              SELECT :t,:c,:g,term,ids,tf,weights FROM jsonb_to_recordset(CAST(:batch AS jsonb))
              AS x(term text,ids integer[],tf integer[],weights double precision[])""",
                guard,
            )
            guard()
            with self.session() as db:
                result = db.execute(
                    text("""UPDATE bm25.generation SET tokens=:total,vocabulary=:vocab,state='ready'
                    WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g AND state='building'"""),
                    dict(p, total=total, vocab=vocab),
                )
                if not result.rowcount:
                    raise InvalidBuild("Build interrupted")
                db.execute(text("ANALYZE bm25.term"))
                db.execute(text("ANALYZE bm25.member"))
                self.validate(db, p)
                self.record(db, generation, "ready")
        except (Exception, KeyboardInterrupt):
            self.fail(generation)
            raise

    def validate(self, db, p):
        valid = db.scalar(
            text("""
          WITH terms AS MATERIALIZED (
              SELECT * FROM bm25.term WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g
          ), occurrences AS (
              SELECT x.i,sum(x.f) AS dl,bool_and(x.f>0 AND x.w>0 AND x.w<'Infinity'::float8
                     AND (x.k=1 OR x.i>t.ordinals[x.k-1])) AS ok
              FROM terms t CROSS JOIN LATERAL unnest(t.ordinals,t.frequencies,t.weights)
                 WITH ORDINALITY x(i,f,w,k) GROUP BY x.i
          ), members AS (
              SELECT ordinal,dl FROM bm25.member WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g
          )
          SELECT g.vocabulary=(SELECT count(*) FROM terms) AND g.tokens=(SELECT sum(dl) FROM members)
             AND g.documents=(SELECT count(*) FROM members)
             AND NOT EXISTS (SELECT FROM occurrences o FULL JOIN members m ON o.i=m.ordinal
                 WHERE m.ordinal IS NULL OR coalesce(o.dl,0)<>m.dl OR o.ok IS FALSE)
          FROM bm25.generation g WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g AND state='ready'
        """),
            p,
        )
        if not valid:
            raise InvalidBuild("BM25 coverage mismatch")

    def switch(
        self,
        generation: UUID,
        expected_epoch: int,
        *,
        rollback=False,
        authorize=None,
        fts_epoch=None,
    ):
        p = dict(**self.scope, g=generation, epoch=expected_epoch, rollback=rollback)
        with self.session() as db:
            self.validate(db, p)
            if authorize:
                # Do not activate a build captured against a superseded FTS publication.
                if not db.scalar(
                    text("""
                    SELECT true FROM lex.slot s JOIN lex.generation x ON
                    (x.tenant_id,x.corpus_id,x.generation_id)=(s.tenant_id,s.corpus_id,s.active)
                    JOIN bm25.generation g ON (g.tenant_id,g.corpus_id,g.snapshot_id)
                        =(x.tenant_id,x.corpus_id,x.snapshot_id)
                    WHERE s.tenant_id=:t AND s.corpus_id=:c AND g.generation_id=:g
                      AND s.epoch=coalesce(CAST(:fts_epoch AS bigint),s.epoch)
                    FOR SHARE OF s
                """),
                    dict(p, fts_epoch=fts_epoch),
                ):
                    raise InvalidBuild("Published snapshot changed")
                authorize(db)
            updated = db.execute(
                text("""
              UPDATE bm25.slot s SET previous=s.active,active=:g,epoch=s.epoch+1
              FROM bm25.generation g
              WHERE (s.tenant_id,s.corpus_id,s.epoch)=(:t,:c,:epoch) AND s.active IS DISTINCT FROM :g
              AND (g.tenant_id,g.corpus_id,g.generation_id)=(:t,:c,:g)
              AND g.state='ready' AND ((:rollback AND s.previous=:g) OR (NOT :rollback AND g.base_epoch=:epoch))
              AND library.current_snapshot(:t,:c,g.snapshot_id)
            """),
                p,
            )
            if not updated.rowcount:
                raise InvalidBuild("Stale snapshot or serving epoch")
            self.record(db, generation, "rollback" if rollback else "activated", expected_epoch + 1)
