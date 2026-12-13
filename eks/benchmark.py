"""Trusted local provisioning and read-only catalog checks for static benchmarks."""

import hashlib
import os
import re
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import SecretStr
from sqlalchemy import func, select, text

from eks.authorization import Identity
from eks.canonical import serialize
from eks.database import EXPECTED_REVISION, build_engine, transaction, verify_target
from eks.models import (
    Corpus,
    CorpusGrant,
    CorpusMembership,
    DatasetRelease,
    Document,
    DocumentVersion,
    ImportObservation,
    Principal,
    SourceInstance,
    Tenant,
    TenantMembership,
)
from eks.settings import Settings
from eks.static_sources import Source
from tools.dataset_audit import SCIFACT, SLICE

LABEL = "Local Benchmark"
NAMES = {SLICE: "Enterprise Confluence Sample", SCIFACT: "BEIR SciFact"}
# Fixed v1 keys survive display-name changes and physical sharding.
NAMESPACES = {SLICE: "Enterprise Confluence Sample", SCIFACT: "BEIR SciFact"}
IMPORTER = "importer"
READERS = {SLICE: "confluence_reader", SCIFACT: "scifact_reader"}
LOCAL_TENANT = uuid5(NAMESPACE_URL, "urn:eks:development:local-benchmark:v1")


class ProvisioningError(RuntimeError):
    pass


def release_digest(manifest, name):
    pin = manifest["files"][name]
    data = dict(archive=name, pin=pin, dataset=manifest["datasets"][pin["dataset"]])
    return hashlib.sha256(serialize(data).encode()).digest()


@dataclass(frozen=True)
class Benchmark:
    tenant: UUID
    bindings: Path

    def sources(self, manifest, counts=(189, 5183)) -> tuple[Source, ...]:
        return tuple(
            Source(
                self.tenant,
                uuid5(self.tenant, "source/" + name),
                uuid5(self.tenant, "release/" + release_digest(manifest, name).hex()),
                uuid5(self.tenant, "corpus/" + name),
                name,
                parser,
                count,
            )
            for (name, parser), count in zip(
                ((SLICE, "confluence-txt/v1"), (SCIFACT, "beir-scifact/v1")), counts, strict=True
            )
        )

    def actor(self, role: str) -> Identity:
        if role not in (IMPORTER, *READERS.values()):
            raise ProvisioningError()
        path = self.bindings / role
        if path.is_symlink() or not path.is_file() or path.stat().st_size != 64:
            raise ProvisioningError()
        token = path.read_text(encoding="ascii")
        if not re.fullmatch("[0-9a-f]{64}", token):
            raise ProvisioningError()
        return Identity(self.tenant, uuid5(self.tenant, role), SecretStr(token))

    def credentials(self, existing: bool):
        if self.bindings.is_symlink():
            raise ProvisioningError()
        # A new, explicitly requested benchmark can follow private web pairing.
        # Never fill holes in an existing or partially provisioned identity set.
        if not existing and not any(
            os.path.lexists(self.bindings / role) for role in (IMPORTER, *READERS.values())
        ):
            self.bindings.mkdir(mode=0o700, exist_ok=True)
            for role in (IMPORTER, *READERS.values()):
                fd = os.open(self.bindings / role, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="ascii") as f:
                    f.write(secrets.token_hex(32))
        actors = {role: self.actor(role) for role in (IMPORTER, *READERS.values())}
        if len({a.binding.get_secret_value() for a in actors.values()}) != len(actors):
            raise ProvisioningError()
        return actors


@contextmanager
def catalog(settings: Settings, bench: Benchmark, *, provision=False):
    """Operator-only metadata access. Never use this connection for document writes."""
    if (settings.database == "eks_dev") != (bench.tenant == LOCAL_TENANT):
        raise ProvisioningError()
    engine = build_engine(settings, migration=True)
    try:
        with transaction(engine) as db:
            if not provision:
                db.execute(text("SET TRANSACTION READ ONLY"))
            verify_target(db.connection(), settings, migration=True)
            db.execute(text(f"SET LOCAL ROLE {settings.database}_owner"))
            if (
                db.scalar(text("SELECT version_num FROM eks_meta.alembic_version"))
                != EXPECTED_REVISION
            ):
                raise ProvisioningError()
            db.execute(text("SELECT set_config('eks.tenant_id',:t,true)"), {"t": str(bench.tenant)})
            yield db
    finally:
        engine.dispose()


def topology(sources, manifest, actors):
    """Expected catalog rows in FK order. Releases pin only their knowledge archive."""
    yield Tenant, dict(name=LABEL)
    for actor in actors.values():
        pid = actor.principal_id
        digest = hashlib.sha256(actor.binding.get_secret_value().encode()).digest()
        yield Principal, dict(principal_id=pid, binding_digest=digest)
        yield TenantMembership, dict(principal_id=pid, active=True, can_manage=False)
    for src in sources:
        pin = manifest["files"][src.archive]
        dataset = manifest["datasets"][pin["dataset"]]
        digest = release_digest(manifest, src.archive)
        yield SourceInstance, dict(source_id=src.source, name=NAMES[src.archive])
        yield Corpus, dict(corpus_id=src.corpus, name=NAMES[src.archive])
        yield (
            DatasetRelease,
            dict(
                release_id=src.release, manifest_digest=digest, upstream_version=dataset["release"]
            ),
        )
        for role in (IMPORTER, READERS[src.archive]):
            yield (
                CorpusGrant,
                dict(
                    principal_id=actors[role].principal_id,
                    corpus_id=src.corpus,
                    can_read=role != IMPORTER,
                    can_import=role == IMPORTER,
                ),
            )


def initialize(settings: Settings, bench: Benchmark, sources, manifest) -> str:
    with catalog(settings, bench, provision=True) as db:
        db.execute(
            text("SELECT pg_advisory_xact_lock(3,hashtext(:key))"), {"key": str(bench.tenant)}
        )
        existing = db.get(Tenant, bench.tenant) is not None
        actors = bench.credentials(existing)
        for model, fields in topology(sources, manifest, actors):
            if existing:
                if not db.scalar(select(func.count()).select_from(model).filter_by(**fields)):
                    raise ProvisioningError()
            else:
                if model is SourceInstance:
                    fields["namespace"] = next(
                        NAMESPACES[s.archive] for s in sources if s.source == fields["source_id"]
                    )
                db.add(model(tenant_id=bench.tenant, **fields))
                db.flush()
        # Refuse drift including extra grants, even for an otherwise recognized tenant.
        for model, count in (
            (Principal, 3),
            (TenantMembership, 3),
            (CorpusGrant, 4),
            (SourceInstance, 2),
            (Corpus, 2),
            (DatasetRelease, 2),
        ):
            if db.scalar(select(func.count()).select_from(model)) != count:
                raise ProvisioningError()
    return "reused" if existing else "created"


def counts(settings: Settings, bench: Benchmark) -> dict[str, int]:
    with catalog(settings, bench) as db:
        return {
            model.__tablename__: db.scalar(select(func.count()).select_from(model))
            for model in (Document, DocumentVersion, CorpusMembership, ImportObservation)
        }
