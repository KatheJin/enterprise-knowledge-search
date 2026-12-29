"""Trusted local index operator. Runtime sessions never receive this login."""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import text

from eks.database import EXPECTED_REVISION, build_engine, transaction, verify_target
from eks.settings import Settings

RECIPE = "en-or-v1"


class InvalidBuild(RuntimeError):
    pass


@dataclass(frozen=True)
class Build:
    generation: UUID
    snapshot: UUID
    digest: str
    documents: int
    epoch: int


def logical_digest(rows):
    # Four fixed-width fields per member. No ingestion clock, local UUID or order.
    digest = sha256(b"lex-input-v1\0")
    members = []
    for tie, content, metadata, release in rows:
        if release is None:
            raise InvalidBuild("Missing provenance")
        members.append(bytes.fromhex(tie) + content + metadata + release)
    for member in sorted(members):
        digest.update(member)
    if not members:
        raise InvalidBuild("Empty snapshot")
    return len(members), digest.digest()


def index_name(generation: UUID):
    return "gin_" + UUID(str(generation)).hex


class IndexOperator:
    def __init__(self, settings: Settings, tenant: UUID, corpus: UUID):
        self.settings = settings
        self.scope = dict(t=tenant, c=corpus)

    @contextmanager
    def session(self, *, consistent=False):
        engine = build_engine(self.settings, migration=True)
        try:
            with transaction(engine) as db:
                if consistent:
                    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
                verify_target(db.connection(), self.settings, migration=True)
                db.execute(text(f"SET LOCAL ROLE {self.settings.database}_owner"))
                if (
                    db.scalar(text("SELECT version_num FROM eks_meta.alembic_version"))
                    != EXPECTED_REVISION
                ):
                    raise InvalidBuild("Unexpected schema")
                db.execute(
                    text("SELECT set_config('eks.tenant_id',:tenant,true)"),
                    {"tenant": str(self.scope["t"])},
                )
                yield db
        finally:
            engine.dispose()

    def capture(self) -> Build:
        p = dict(**self.scope, g=uuid4(), s=uuid4(), recipe=RECIPE)
        with self.session(consistent=True) as db:
            db.execute(
                text("""
                INSERT INTO lex.slot (tenant_id,corpus_id) VALUES (:t,:c) ON CONFLICT DO NOTHING
            """),
                p,
            )
            epoch = db.scalar(
                text("SELECT epoch FROM lex.slot WHERE tenant_id=:t AND corpus_id=:c"), p
            )
            n, digest = logical_digest(
                db.execute(
                    text("""
                SELECT tie,content_hash,metadata_fingerprint,manifest_digest FROM lex.live_input
                WHERE tenant_id=:t AND corpus_id=:c
            """),
                    p,
                )
            )
            p.update(n=n, digest=digest, epoch=epoch)
            db.execute(
                text(
                    "INSERT INTO lex.snapshot (tenant_id,corpus_id,snapshot_id,documents,digest) VALUES (:t,:c,:s,:n,:digest)"
                ),
                p,
            )
            entries = db.execute(
                text("""
                INSERT INTO lex.entry (tenant_id,corpus_id,snapshot_id,document_id,revision,
                                      content_hash,metadata_fingerprint,release_id,tie)
                SELECT tenant_id,corpus_id,:s,document_id,revision,content_hash,
                       metadata_fingerprint,release_id,tie FROM lex.live_input
                WHERE tenant_id=:t AND corpus_id=:c
            """),
                p,
            )
            if entries.rowcount != n:
                raise InvalidBuild("Snapshot mismatch")
            db.execute(
                text("""
                INSERT INTO lex.generation (tenant_id,corpus_id,generation_id,snapshot_id,base_epoch,recipe,state)
                VALUES (:t,:c,:g,:s,:epoch,:recipe,'building')
            """),
                p,
            )
            self.record(db, p["g"], "captured", epoch)
        return Build(p["g"], p["s"], digest.hex(), n, epoch)

    def record(self, db, generation, action, epoch=None):
        db.execute(
            text("""
            INSERT INTO library.index_event (tenant_id,corpus_id,generation_id,action,epoch)
            VALUES (:t,:c,:g,:action,:epoch)
        """),
            dict(**self.scope, g=generation, action=action, epoch=epoch),
        )

    def status(self):
        with self.session() as db:
            rows = db.execute(
                text("""
                SELECT g.generation_id, g.state,g.base_epoch,g.created_at,x.documents,
                    g.generation_id=s.active AS active,g.generation_id=s.previous AS previous,
                    s.epoch, library.current_snapshot(g.tenant_id,g.corpus_id,g.snapshot_id) AS fresh,
                    g.state='building' AND g.created_at<now()-interval '1 hour' AS overdue,
                    (SELECT action FROM library.index_event e
                     WHERE (e.tenant_id,e.corpus_id,e.generation_id)=(g.tenant_id,g.corpus_id,g.generation_id)
                     ORDER BY e.event_id DESC LIMIT 1) AS last_event
                FROM lex.generation g JOIN lex.snapshot x USING(tenant_id,corpus_id,snapshot_id)
                JOIN lex.slot s USING(tenant_id,corpus_id)
                WHERE g.tenant_id=:t AND g.corpus_id=:c ORDER BY g.created_at DESC
            """),
                self.scope,
            )
            return [dict(row) for row in rows.mappings()]

    def interrupt(self, generation: UUID):
        # A running build holds the row until commit or rollback. Age alone
        # never authorizes retiring a live builder.
        with self.session() as db:
            p = dict(**self.scope, g=generation)
            found = db.scalar(
                text("""
              SELECT generation_id FROM lex.generation
              WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g
                AND state='building' AND created_at<now()-interval '1 hour'
              FOR UPDATE SKIP LOCKED
            """),
                p,
            )
            if found is None:
                raise InvalidBuild("Generation recent, busy or unavailable")
            db.execute(
                text("""
                UPDATE lex.generation SET state='failed'
                WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g
            """),
                p,
            )
            self.record(db, generation, "interrupted")

    def validate(self, db, generation):
        p = dict(**self.scope, g=generation, recipe=RECIPE, idx="lex." + index_name(generation))
        stored = db.execute(
            text("""
            SELECT s.documents,s.digest FROM lex.generation g JOIN lex.snapshot s
            USING (tenant_id,corpus_id,snapshot_id)
            WHERE g.tenant_id=:t AND g.corpus_id=:c AND g.generation_id=:g AND g.recipe=:recipe
                AND EXISTS (SELECT FROM pg_index WHERE indexrelid=to_regclass(:idx) AND indisvalid)
        """),
            p,
        ).one_or_none()
        if not stored:
            raise InvalidBuild("Missing index or recipe")
        actual = logical_digest(
            db.execute(
                text("""
            SELECT e.tie,e.content_hash,e.metadata_fingerprint,r.manifest_digest
            FROM lex.posting p JOIN lex.entry e USING (tenant_id,corpus_id,snapshot_id,document_id,revision)
            JOIN eks.document_version v USING (tenant_id,document_id,revision)
            JOIN eks.dataset_release r USING (tenant_id,release_id)
            WHERE p.tenant_id=:t AND p.corpus_id=:c AND p.generation_id=:g
              AND v.content_hash=e.content_hash AND v.metadata_fingerprint=e.metadata_fingerprint
              AND p.terms=lex.vectorize(v.title,v.body)
        """),
                p,
            )
        )
        if actual != tuple(stored):
            raise InvalidBuild("Projection mismatch")

    def build(self, generation: UUID) -> int:
        p = dict(**self.scope, g=generation, recipe=RECIPE)
        name = index_name(generation)
        try:
            with self.session() as db:
                snapshot = db.scalar(
                    text("""
                    SELECT snapshot_id FROM lex.generation WHERE tenant_id=:t AND corpus_id=:c
                    AND generation_id=:g AND state='building' AND recipe=:recipe FOR UPDATE
                """),
                    p,
                )
                if not snapshot:
                    raise InvalidBuild("Generation unavailable")
                p["s"] = snapshot
                db.execute(
                    text("""
                    INSERT INTO lex.posting
                    SELECT e.tenant_id,e.corpus_id,:g,e.snapshot_id,e.document_id,e.revision,
                           lex.vectorize(v.title,v.body)
                    FROM lex.entry e JOIN eks.document_version v USING (tenant_id,document_id,revision)
                    WHERE e.tenant_id=:t AND e.corpus_id=:c AND e.snapshot_id=:s
                """),
                    p,
                )
                # Both interpolated values are constructed from a validated UUID.
                db.execute(
                    text(
                        f"CREATE INDEX {name} ON lex.posting USING gin(terms) "
                        f"WHERE generation_id='{UUID(str(generation))}'::uuid"
                    )
                )
                db.execute(text("ANALYZE lex.posting"))
                self.validate(db, generation)
                db.execute(
                    text("""
                    UPDATE lex.generation SET state='ready'
                    WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g
                """),
                    p,
                )
                self.record(db, generation, "ready")
                return db.scalar(
                    text("SELECT pg_relation_size(to_regclass(:idx))"), {"idx": "lex." + name}
                )
        except Exception:
            with self.session() as db:
                failed = db.execute(
                    text("""
                    UPDATE lex.generation SET state='failed' WHERE tenant_id=:t AND corpus_id=:c
                    AND generation_id=:g AND state='building'
                """),
                    p,
                )
                if failed.rowcount:
                    self.record(db, generation, "failed")
            raise

    def switch(self, generation: UUID, expected_epoch: int, *, rollback=False, authorize=None):
        p = dict(**self.scope, g=generation, expected=expected_epoch, recipe=RECIPE)
        with self.session() as db:
            target = db.execute(
                text("""
                SELECT base_epoch,snapshot_id FROM lex.generation WHERE tenant_id=:t AND corpus_id=:c
                    AND generation_id=:g AND state='ready' AND recipe=:recipe
            """),
                p,
            ).one_or_none()
            if target is None or (not rollback and target.base_epoch != expected_epoch):
                raise InvalidBuild("Invalid predecessor")
            self.validate(db, generation)
            if authorize:
                authorize(db)
            p["rollback"] = rollback
            p["snapshot"] = target.snapshot_id
            result = db.execute(
                text("""
                UPDATE lex.slot SET previous=active,active=:g,epoch=epoch+1,changed_at=clock_timestamp()
                WHERE tenant_id=:t AND corpus_id=:c AND epoch=:expected
                  AND (NOT :rollback OR previous=:g) AND active IS DISTINCT FROM :g
                  AND (:rollback OR library.current_snapshot(:t,:c,:snapshot))
            """),
                p,
            )
            if result.rowcount != 1:
                raise InvalidBuild("Serving pointer changed or stale snapshot")
            self.record(db, generation, "rollback" if rollback else "activated", expected_epoch + 1)
