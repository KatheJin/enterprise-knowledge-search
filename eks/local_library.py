"""Trusted workstation profile. Only the operator may provision a new private library."""

import os
import re
import secrets
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from pydantic import SecretStr
from sqlalchemy import text

from eks.authorization import Identity
from eks.benchmark import IMPORTER, LOCAL_TENANT, READERS, Benchmark
from eks.database import EXPECTED_REVISION, build_engine, transaction, verify_target
from eks.library import Assignment
from eks.settings import ROOT, Settings
from tools.dataset_audit import MANIFEST, read_manifest

BINDINGS = ROOT / ".eks-bindings"


def private_reader(folder: Path, corpus: UUID) -> Assignment:
    path = folder / ("kb_" + corpus.hex)
    if folder.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size != 64:
        raise ValueError("Missing local reader")
    binding = path.read_text("ascii")
    if not re.fullmatch("[a-f0-9]{64}", binding):
        raise ValueError("Invalid local reader")
    return Assignment(
        corpus,
        Identity(uuid5(corpus, "workspace"), uuid5(corpus, "reader"), SecretStr(binding)),
        "knowledge_base",
    )


def profile(settings: Settings) -> tuple[Assignment, ...]:
    if settings.environment != "development" or BINDINGS.is_symlink():
        raise ValueError("Development profile required")
    bench = Benchmark(LOCAL_TENANT, BINDINGS)
    # A private-only installation has no benchmark assignments. Partial
    # enrollment must still fail closed instead of guessing new identities.
    enrolled = any(os.path.lexists(BINDINGS / role) for role in (IMPORTER, *READERS.values()))
    sources = bench.sources(read_manifest(MANIFEST)) if enrolled else ()
    return tuple(
        Assignment(s.corpus, bench.actor(READERS[s.archive]), "benchmark") for s in sources
    ) + tuple(
        private_reader(BINDINGS, UUID(hex=path.name[3:])) for path in sorted(BINDINGS.glob("kb_*"))
    )


def manage(settings: Settings, folder: Path, name: str, existing: UUID | None = None) -> UUID:
    """Create a single-corpus workspace or rename it after verifying its local receipt."""
    if (settings.environment == "development") != (folder.resolve() == BINDINGS.resolve()):
        raise ValueError("Wrong workspace")
    name = name.strip()
    if not 1 <= len(name) <= 120 or not name.isprintable() or folder.is_symlink():
        raise ValueError("Invalid workspace")
    corpus = existing or uuid4()
    engine = build_engine(settings, migration=True)
    try:
        with transaction(engine) as db:
            verify_target(db.connection(), settings, migration=True)
            db.execute(text(f"SET LOCAL ROLE {settings.database}_owner"))
            if (
                db.scalar(text("SELECT version_num FROM eks_meta.alembic_version"))
                != EXPECTED_REVISION
            ):
                raise ValueError("Wrong revision")
            if not existing:
                folder.mkdir(mode=0o700, exist_ok=True)
                fd = os.open(
                    folder / ("kb_" + corpus.hex), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                )
                with os.fdopen(fd, "w", encoding="ascii") as f:
                    f.write(secrets.token_hex(32))
            actor = private_reader(folder, corpus).actor
            p = dict(
                t=actor.tenant_id,
                c=corpus,
                r=actor.principal_id,
                name=name,
                digest=sha256(actor.binding.get_secret_value().encode()).digest(),
            )
            db.execute(
                text("SELECT set_config('eks.tenant_id',:scope,true)"),
                dict(scope=str(actor.tenant_id)),
            )
            if existing:
                changed = db.execute(
                    text("""
                  UPDATE eks.corpus SET name=:name WHERE tenant_id=:t AND corpus_id=:c AND EXISTS
                  (SELECT 1 FROM eks.principal WHERE tenant_id=:t AND principal_id=:r AND binding_digest=:digest)
                """),
                    p,
                )
                if changed.rowcount != 1:
                    raise ValueError("Unrecognized workspace")
            else:
                for sql in (
                    "INSERT INTO eks.tenant (tenant_id,name) VALUES (:t,'Local workspace')",
                    "INSERT INTO eks.principal (tenant_id,principal_id,binding_digest) VALUES (:t,:r,:digest)",
                    "INSERT INTO eks.tenant_membership (tenant_id,principal_id,active) VALUES (:t,:r,true)",
                    "INSERT INTO eks.corpus (tenant_id,corpus_id,name) VALUES (:t,:c,:name)",
                    "INSERT INTO eks.corpus_grant (tenant_id,principal_id,corpus_id,can_read) VALUES (:t,:r,:c,true)",
                ):
                    db.execute(text(sql), p)
        return corpus
    finally:
        engine.dispose()
