"""Exercise RLS and transaction boundaries with the actual restricted logins."""

import socket
from dataclasses import replace
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from eks import repository
from eks.authorization import AccessDenied, AuthorizationService, bind_identity
from eks.database import transaction
from eks.models import Base, Corpus, Document, DocumentVersion, Tenant, TenantMembership
from eks.services import DocumentService, WriteRejected

pytestmark = pytest.mark.postgres


def test_schema_matches_mappings_and_policies(runtime):
    with runtime.connect() as c:
        inspector = inspect(c)
        tables = {t.name: t for t in Base.metadata.tables.values()}
        assert set(inspector.get_table_names(schema="eks")) == tables.keys()
        for name, model in tables.items():
            pk = inspector.get_pk_constraint(name, schema="eks")
            assert pk["constrained_columns"] == list(model.primary_key.columns.keys())
            assert pk["constrained_columns"][0] == "tenant_id"
            assert {
                x["name"]: x["nullable"] for x in inspector.get_columns(name, schema="eks")
            } == {col.name: col.nullable for col in model.columns}
            for fk in inspector.get_foreign_keys(name, schema="eks"):
                assert fk["constrained_columns"][0] == fk["referred_columns"][0] == "tenant_id"
        rls = c.execute(
            text("""
            SELECT relname,relrowsecurity AND relforcerowsecurity,pg_get_userbyid(relowner)
            FROM pg_class WHERE relnamespace='eks'::regnamespace AND relkind='r'
        """)
        ).all()
        assert set(rls) == {(name, True, "eks_test_owner") for name in tables}
        policies = c.execute(
            text("""
            SELECT tablename, policyname, cmd, qual IS NOT NULL, with_check IS NOT NULL
            FROM pg_policies WHERE schemaname='eks'
        """)
        ).all()
        assert set(policies) == {(name, "scoped_owner", "ALL", True, True) for name in tables} | {
            ("document", "live_document", "SELECT", True, False),
            ("document_version", "live_version", "SELECT", True, False),
            ("corpus", "readable_corpus", "SELECT", True, False),
        }
        assert not c.scalar(
            text("""
            SELECT bool_or(has_table_privilege(current_user,oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES'))
            FROM pg_class WHERE relnamespace='eks'::regnamespace AND relkind='r'
        """)
        )
        assert (
            c.scalar(
                text("""
            SELECT count(*) FROM pg_proc
            WHERE pronamespace='eks'::regnamespace AND prosecdef
              AND 'search_path=pg_catalog, pg_temp' = ANY(proconfig)
              AND NOT EXISTS (
                  SELECT FROM aclexplode(coalesce(proacl, acldefault('f', proowner)))
                  WHERE grantee=0 AND privilege_type='EXECUTE'
              )
        """)
            )
            == 5
        )


def test_forced_owner_scope_with_check(space, as_owner):
    with pytest.raises(DBAPIError) as denied, as_owner(space.tenant) as s:
        s.add(Tenant(tenant_id=uuid4(), name="Out of scope"))
        s.flush()
    assert denied.value.orig.sqlstate == "42501"


def test_default_deny_and_independent_permissions(space, documents, writer, corpora, manager, auth):
    doc = writer.ingest(space.writer, space.corpus, space.item()).document_id
    assert corpora.name(space.reader, space.corpus) == "Example corpus"
    assert documents.read(space.reader, space.corpus, doc).revision == 1
    for actor in (
        None,
        space.outsider,
        space.writer,
        space.manager,
        replace(space.reader, tenant_id=None),
        replace(space.reader, principal_id=None),
        replace(space.reader, principal_id=uuid4()),
        replace(space.reader, binding=SecretStr("invalid")),
    ):
        with pytest.raises(AccessDenied):
            documents.read(actor, space.corpus, doc)
    for corpus in (None, space.other, uuid4()):
        with pytest.raises(AccessDenied):
            corpora.name(space.reader, corpus)
    with pytest.raises(AccessDenied):
        writer.ingest(space.reader, space.corpus, space.item())
    with pytest.raises(AccessDenied):
        corpora.remove(space.reader, space.corpus, doc)
    with pytest.raises(AccessDenied):
        manager.set_grant(
            space.reader, space.corpus, space.reader.principal_id, read=True, write=True
        )
    with pytest.raises(AccessDenied), auth.authorized(space.manager, space.corpus, "manage"):
        pytest.fail("Unexpected management access")


def test_same_body_distinct_visibility_and_no_adoption(space, documents, writer, manager):
    visible = writer.ingest(space.writer, space.corpus, space.item())
    hidden = writer.ingest(space.writer, space.other, space.item(external_id="hidden"))
    assert visible.document_id != hidden.document_id
    with pytest.raises(AccessDenied):
        documents.read(space.reader, space.corpus, hidden.document_id)
    manager.set_grant(
        space.manager, space.other, space.writer.principal_id, read=False, write=False
    )
    with pytest.raises(AccessDenied):
        writer.ingest(space.writer, space.corpus, space.item(external_id="hidden"))
    with pytest.raises(AccessDenied):
        documents.read(space.reader, space.corpus, hidden.document_id)


def test_tenant_spoof_and_cross_tenant_write(
    space, make_space, documents, writer, runtime, manager
):
    other = make_space()
    foreign = writer.ingest(other.writer, other.corpus, other.item())
    forged = replace(space.reader, tenant_id=other.tenant, principal_id=other.reader.principal_id)
    with pytest.raises(AccessDenied):
        documents.read(forged, other.corpus, foreign.document_id)
    with transaction(runtime) as s:
        bind_identity(s, forged, other.corpus)
        assert not s.scalar(text("SELECT eks.allowed(:c,'read')"), {"c": other.corpus})
        assert not s.scalars(select(DocumentVersion)).all()
    with pytest.raises(AccessDenied):
        writer.ingest(
            replace(other.writer, binding=space.writer.binding), other.corpus, other.item()
        )
    with pytest.raises(AccessDenied):
        writer.ingest(space.writer, other.corpus, space.item())
    for item in (space.item(source_id=other.source), space.item(release_id=other.release)):
        with pytest.raises(WriteRejected):
            writer.ingest(space.writer, space.corpus, item)
    with pytest.raises(AccessDenied):
        manager.set_grant(
            space.manager, space.corpus, other.reader.principal_id, read=True, write=True
        )


def test_live_revoke_then_membership_disable(space, writer, auth, documents, manager, as_owner):
    doc = writer.ingest(space.writer, space.corpus, space.item()).document_id
    with auth.authorized(space.reader, space.corpus, "read") as existing:
        assert existing.scalar(text("SHOW transaction_isolation")) == "read committed"
        assert existing.scalar(select(Document.document_id)) == doc
        # The management connection commits while this first transaction stays open.
        manager.set_grant(
            space.manager, space.corpus, space.reader.principal_id, read=False, write=False
        )
        assert existing.scalar(select(Document.document_id)) is None
        with pytest.raises(AccessDenied):
            documents.read(space.reader, space.corpus, doc)
    manager.set_grant(
        space.manager, space.corpus, space.reader.principal_id, read=True, write=False
    )
    assert documents.read(space.reader, space.corpus, doc).revision == 1
    with as_owner(space.tenant) as s:
        s.get(TenantMembership, (space.tenant, space.reader.principal_id)).active = False
    with pytest.raises(AccessDenied):
        documents.read(space.reader, space.corpus, doc)


def test_runtime_cannot_bypass_functions_or_history(space, runtime, writer):
    writer.ingest(space.writer, space.corpus, space.item())
    writer.ingest(space.writer, space.corpus, space.item(body="second"))
    with transaction(runtime) as s:
        for table in (Corpus, Document, DocumentVersion):
            assert not s.scalars(select(table)).all()
        bind_identity(s, space.reader, space.corpus)
        assert s.scalars(select(DocumentVersion.revision)).all() == [2]
    for statement in (
        "SELECT * FROM eks.principal",
        "SELECT * FROM eks.import_observation",
        "UPDATE eks.corpus_grant SET can_import=true",
        "UPDATE eks.tenant_membership SET can_manage=true",
        "UPDATE eks.document_version SET body='changed' WHERE revision=1",
        "DELETE FROM eks.document_version WHERE revision=1",
        "INSERT INTO eks.document DEFAULT VALUES",
        "UPDATE eks.document SET current_revision=1",
        "ALTER TABLE eks.document DISABLE ROW LEVEL SECURITY",
        "SELECT eks.set_grant(gen_random_uuid(),true,true)",
        "SELECT eks.detach(gen_random_uuid())",
    ):
        with pytest.raises(DBAPIError) as denied, transaction(runtime) as s:
            bind_identity(s, space.reader, space.corpus)
            s.execute(text(statement))
        assert denied.value.orig.sqlstate == "42501"
    for actor in (space.reader, space.outsider, None):
        with pytest.raises(DBAPIError) as denied, transaction(runtime) as s:
            if actor:
                bind_identity(s, actor, space.corpus)
            repository.save(s, space.item())
        assert denied.value.orig.sqlstate == "42501"


def test_tombstone_masks_current_and_preserves_history(space, documents, writer, as_owner):
    first = writer.ingest(space.writer, space.corpus, space.item())
    writer.ingest(space.writer, space.corpus, space.item(body="new"))
    with as_owner(space.tenant) as s:
        s.execute(
            text("UPDATE eks.document SET tombstoned_at=clock_timestamp() WHERE document_id=:doc"),
            {"doc": first.document_id},
        )
    with pytest.raises(AccessDenied):
        documents.read(space.reader, space.corpus, first.document_id)
    with pytest.raises(AccessDenied):
        writer.ingest(space.writer, space.corpus, space.item())
    with as_owner(space.tenant) as s:
        assert s.scalars(select(DocumentVersion.body).order_by(DocumentVersion.revision)).all() == [
            "Synthetic text",
            "new",
        ]


def test_one_connection_commit_and_exception_cleanup(
    space, make_space, writer, runtime, project_db
):
    other = make_space()
    for tenant in (space, other):
        writer.ingest(tenant.writer, tenant.corpus, tenant.item())
    engine = create_engine(runtime.url, pool_size=1, max_overflow=0, hide_parameters=True)
    auth = AuthorizationService(engine, project_db)
    backend = text("SELECT pg_backend_pid()")
    try:
        with engine.connect() as c:
            pid = c.scalar(backend)
        for tenant in (space, other):
            with auth.authorized(tenant.reader, tenant.corpus, "read") as s:
                assert s.scalar(backend) == pid
                assert s.scalars(select(DocumentVersion.tenant_id)).all() == [tenant.tenant]
            with transaction(engine) as s:
                assert s.scalar(backend) == pid
                assert not s.scalars(select(Document)).all()
            with (
                pytest.raises(DBAPIError),
                auth.authorized(tenant.reader, tenant.corpus, "read") as s,
            ):
                s.execute(text("SELECT 1/0"))
            with transaction(engine) as s:
                assert s.scalar(backend) == pid
                for name in ("tenant_id", "principal_id", "corpus_id", "binding"):
                    assert not s.scalar(
                        text("SELECT current_setting(:key,true)"), {"key": "eks." + name}
                    )
                assert not s.scalars(select(DocumentVersion)).all()
    finally:
        engine.dispose()


def test_authority_unavailable(space, runtime, project_db):
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        engine = create_engine(
            runtime.url.set(port=reserved.getsockname()[1]),
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={"connect_timeout": 2},
        )
        try:
            docs = DocumentService(AuthorizationService(engine, project_db))
            with pytest.raises(AccessDenied, match="^Access denied$"):
                docs.read(space.reader, space.corpus, uuid4())
        finally:
            engine.dispose()
