"""Synthetic tenant provisioning on the verified test database only."""

import os
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text

from eks.authorization import AuthorizationService, Identity, LocalGrantManager
from eks.canonical import CanonicalInput
from eks.database import build_engine, transaction, verify_target
from eks.models import (
    Corpus,
    CorpusGrant,
    DatasetRelease,
    Principal,
    SourceInstance,
    Tenant,
    TenantMembership,
)
from eks.services import CanonicalWriteService, CorpusService, DocumentService
from eks.settings import ROOT, Settings


@pytest.fixture(scope="session")
def project_db(request):
    with pytest.MonkeyPatch.context() as env:
        env.setenv("EKS_ENVIRONMENT", "test")
        settings = Settings()
        assert settings.database == "eks_test"
        config = Config(str(ROOT / "alembic.ini"))
        if os.getenv("GITHUB_ACTIONS") == "true":
            # Exercise separate committed upgrades only on the fresh tagged test runner.
            engine = build_engine(settings, migration=True)
            try:

                def revision():
                    with engine.begin() as db:
                        verify_target(db, settings, migration=True)
                        db.exec_driver_sql("SET LOCAL ROLE eks_test_owner")
                        if not db.scalar(text("SELECT to_regclass('eks_meta.alembic_version')")):
                            return None
                        return db.execute(
                            text("SELECT version_num FROM eks_meta.alembic_version")
                        ).scalar_one()

                if revision() is None:
                    for target in ("0011_saved", "0012_coverage", "0013_history"):
                        command.upgrade(config, target)
                        assert revision() == target
                    reporter = request.config.pluginmanager.get_plugin("terminalreporter")
                    if reporter:
                        reporter.write_line(
                            "Fresh test database stepped through 0011, 0012 and 0013."
                        )
            finally:
                engine.dispose()
        command.upgrade(config, "head")
        yield settings


@pytest.fixture
def runtime(project_db):
    engine = build_engine(project_db)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def as_owner(project_db):
    engine = build_engine(project_db, migration=True)

    @contextmanager
    def provision(tenant_id):
        with transaction(engine) as session:
            verify_target(session.connection(), project_db, migration=True)
            assert project_db.database == "eks_test"
            session.execute(text("SET LOCAL ROLE eks_test_owner"))
            session.execute(
                text("SELECT set_config('eks.tenant_id', :scope, true)"), {"scope": str(tenant_id)}
            )
            yield session

    yield provision
    engine.dispose()


@dataclass
class Space:
    tenant: UUID = field(default_factory=uuid4)
    source: UUID = field(default_factory=uuid4)
    other_source: UUID = field(default_factory=uuid4)
    release: UUID = field(default_factory=uuid4)
    corpus: UUID = field(default_factory=uuid4)
    other: UUID = field(default_factory=uuid4)
    reader: Identity = field(init=False)
    writer: Identity = field(init=False)
    manager: Identity = field(init=False)
    outsider: Identity = field(init=False)

    def item(self, **changes):
        fields = dict(
            source_id=self.source,
            external_id=" 0007 ",
            release_id=self.release,
            event_key=str(uuid4()),
            body="Synthetic text",
            parser_revision="parser-1",
        )
        return CanonicalInput(**(fields | changes))


@pytest.fixture
def make_space(as_owner):
    def create():
        space = Space()
        tenant = space.tenant
        with as_owner(tenant) as db:
            db.add(Tenant(tenant_id=tenant, name="Example"))
            db.flush()
            for src in (space.source, space.other_source):
                db.add(
                    SourceInstance(
                        tenant_id=tenant,
                        source_id=src,
                        name="Local",
                        namespace="sample" if src == space.source else "secondary",
                    )
                )
            db.add(
                DatasetRelease(
                    tenant_id=tenant,
                    release_id=space.release,
                    manifest_digest=sha256(b"test manifest").digest(),
                )
            )
            for corpus in (space.corpus, space.other):
                db.add(Corpus(tenant_id=tenant, corpus_id=corpus, name="Example corpus"))
            for role in ("manager", "writer", "reader", "outsider"):
                token = secrets.token_hex(32)
                actor = Identity(tenant, uuid4(), SecretStr(token))
                setattr(space, role, actor)
                db.add(
                    Principal(
                        tenant_id=tenant,
                        principal_id=actor.principal_id,
                        binding_digest=sha256(token.encode()).digest(),
                    )
                )
                db.flush()
                db.add(
                    TenantMembership(
                        tenant_id=tenant,
                        principal_id=actor.principal_id,
                        active=True,
                        can_manage=role == "manager",
                    )
                )
                db.flush()
                if role in ("reader", "writer"):
                    db.add(
                        CorpusGrant(
                            tenant_id=tenant,
                            principal_id=actor.principal_id,
                            corpus_id=space.corpus,
                            can_read=role == "reader",
                            can_import=role == "writer",
                        )
                    )
            db.add(
                CorpusGrant(
                    tenant_id=tenant,
                    principal_id=space.writer.principal_id,
                    corpus_id=space.other,
                    can_import=True,
                )
            )
        return space

    return create


@pytest.fixture
def space(make_space):
    return make_space()


@pytest.fixture
def auth(runtime, project_db):
    return AuthorizationService(runtime, project_db)


@pytest.fixture
def documents(auth):
    return DocumentService(auth)


@pytest.fixture
def corpora(auth):
    return CorpusService(auth)


@pytest.fixture
def writer(auth):
    return CanonicalWriteService(auth)


@pytest.fixture
def manager(project_db):
    return LocalGrantManager(project_db)
