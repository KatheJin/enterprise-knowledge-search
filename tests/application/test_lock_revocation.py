"""Revoke only after PostgreSQL confirms an actual lock wait."""

from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from time import monotonic

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from eks import repository
from eks.authorization import AccessDenied, bind_identity
from eks.database import build_engine, transaction, verify_target
from eks.models import (
    CorpusMembership,
    Document,
    DocumentVersion,
    ImportObservation,
    Tenant,
    TenantMembership,
)

pytestmark = pytest.mark.postgres


def wait_for_lock(locker, pid, future):
    blocked = pid.get(timeout=5)
    deadline = monotonic() + 4
    while not locker.scalar(
        text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))"), {"pid": blocked}
    ):
        assert not future.done() and monotonic() < deadline, "Expected a real PostgreSQL wait"


@pytest.mark.parametrize("case", ["new", "link", "shared", "detach", "detach_link"])
def test_revoke_while_waiting(case, space, writer, manager, as_owner, auth):
    first = writer.ingest(space.writer, space.corpus, space.item())
    target = space.other if case in ("new", "link", "shared") else space.corpus
    if case == "shared":
        writer.ingest(space.writer, target, space.item())
    revoked = space.corpus if case == "shared" else target
    item = space.item(body="Blocked edit", external_id="new" if case == "new" else " 0007 ")
    pid = Queue()

    def attempt():
        with auth.authorized(space.writer, target, "import") as db:
            pid.put(db.scalar(text("SELECT pg_backend_pid()")))
            if case.startswith("detach"):
                repository.detach(db, first.document_id)
            else:
                repository.save(db, item)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with as_owner(space.tenant) as locker:
            if case == "new":
                locker.execute(
                    text("""
                    SELECT pg_advisory_xact_lock(1,hashtext(jsonb_build_array(
                        CAST(:tenant AS uuid), CAST(:event AS text))::text))
                """),
                    {"tenant": space.tenant, "event": item.event_key},
                )
            elif case == "detach_link":
                locker.execute(select(CorpusMembership).with_for_update()).scalar_one()
            else:
                locker.execute(select(Document).with_for_update()).scalar_one()
            future = pool.submit(attempt)
            wait_for_lock(locker, pid, future)
            # The independent policy transaction must commit before the blocker releases.
            manager.set_grant(
                space.manager, revoked, space.writer.principal_id, read=False, write=False
            )
            assert not future.done()
        with pytest.raises(DBAPIError) as denied:
            future.result(timeout=6)
        assert denied.value.orig.sqlstate == "42501"  # a timeout cannot pass this test

    with pytest.raises(AccessDenied):
        writer.ingest(space.writer, revoked, item)
    with as_owner(space.tenant) as db:
        assert db.scalars(select(Document.current_revision)).all() == [1]
        assert db.scalars(select(DocumentVersion.body)).all() == ["Synthetic text"]
        expected = 2 if case == "shared" else 1
        assert db.scalars(select(CorpusMembership.active)).all() == [True] * expected
        assert db.scalar(select(func.count()).select_from(ImportObservation)) == expected


def test_manager_disabled_while_grant_change_waits(space, project_db, as_owner, corpora):
    pid = Queue()

    def attempt():
        engine = build_engine(project_db, migration=True)
        try:
            with transaction(engine) as db:
                verify_target(db.connection(), project_db, migration=True)
                bind_identity(db, space.manager, space.corpus)
                pid.put(db.scalar(text("SELECT pg_backend_pid()")))
                db.execute(
                    text("SELECT eks.set_grant(:actor,true,false)"),
                    {"actor": space.outsider.principal_id},
                )
        finally:
            engine.dispose()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with as_owner(space.tenant) as locker:
            locker.execute(select(Tenant).with_for_update()).scalar_one()
            future = pool.submit(attempt)
            wait_for_lock(locker, pid, future)
            with as_owner(space.tenant) as other:
                other.get(
                    TenantMembership, (space.tenant, space.manager.principal_id)
                ).can_manage = False
            assert not future.done()
        with pytest.raises(DBAPIError) as denied:
            future.result(timeout=6)
        assert denied.value.orig.sqlstate == "42501"
    with pytest.raises(AccessDenied):
        corpora.name(space.outsider, space.corpus)


def test_write_rejects_stale_transaction_snapshot(space, runtime):
    with pytest.raises(DBAPIError) as denied, transaction(runtime) as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        bind_identity(db, space.writer, space.corpus)
        repository.save(db, space.item())
    assert denied.value.orig.sqlstate == "42501"
