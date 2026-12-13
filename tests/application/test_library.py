from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from eks.authorization import AccessDenied, bind_identity
from eks.database import transaction
from eks.indexing import IndexOperator
from eks.library import Assignment, Library
from eks.local_library import manage, private_reader
from eks.search import Request, SearchService

pytestmark = pytest.mark.postgres


def test_scope_status_and_revocation(space, auth, manager, writer, runtime, project_db, as_owner):
    a = Assignment(space.corpus, space.reader, "benchmark")
    other = Assignment(space.other, space.reader, "knowledge_base")
    library = Library(auth, (a, other))
    assert [s.id for s in library.list()] == [space.corpus]
    assert library.describe(space.corpus).state == "unbuilt"
    with pytest.raises(AccessDenied):
        library.describe(space.other)
    with pytest.raises(AccessDenied):
        library.select(uuid4())
    with pytest.raises(ValueError):
        Library(auth, (a, a))
    with transaction(runtime) as db:
        bind_identity(db, space.reader, space.other)
        assert not db.execute(text("SELECT * FROM library.summary()")).all()
    manager.set_grant(space.manager, space.other, space.reader.principal_id, read=True, write=False)
    assert library.describe(space.other).documents == 0
    writer.ingest(space.writer, space.corpus, space.item())
    op = IndexOperator(project_db, space.tenant, space.corpus)
    snap = op.capture()
    op.build(snap.generation)
    op.switch(snap.generation, snap.epoch)
    status = library.describe(space.corpus)
    assert status.searchable and status.documents == status.covered == status.epoch == 1
    assert status.state == "ready"
    with as_owner(space.tenant) as db:
        db.execute(text("UPDATE eks.source_instance SET name='Changed'"))
    assert op.capture().digest == snap.digest
    writer.ingest(space.writer, space.corpus, space.item(body="new"))
    stale = library.describe(space.corpus)
    assert not stale.searchable and stale.covered == 0 and stale.state == "stale"
    manager.set_grant(
        space.manager, space.corpus, space.reader.principal_id, read=False, write=False
    )
    assert [s.id for s in library.list()] == [space.other]
    with pytest.raises(AccessDenied):
        library.describe(space.corpus)


def test_namespace_guard(space, as_owner):
    for stmt in (
        "UPDATE eks.source_instance SET namespace='other'",
        "INSERT INTO eks.source_instance (tenant_id,source_id,name,namespace) VALUES (:t,gen_random_uuid(),'changed','sample')",
        "INSERT INTO eks.source_instance (tenant_id,source_id,name) VALUES (:t,gen_random_uuid(),'changed')",
    ):
        with pytest.raises(DBAPIError), as_owner(space.tenant) as db:
            db.execute(text(stmt), {"t": space.tenant})


def test_private_operator_workspace(tmp_path, auth, project_db, space, writer, as_owner):
    corpus = manage(project_db, tmp_path, "研究")
    assignment = private_reader(tmp_path, corpus)
    library = Library(auth, (assignment,))
    status = library.describe(corpus)
    assert status.kind == "knowledge_base" and status.documents == 0 and not status.searchable
    assert manage(project_db, tmp_path, "Research", corpus) == corpus
    assert library.describe(corpus).name == "Research"
    with pytest.raises(ValueError):
        manage(project_db, tmp_path, " ")
    with pytest.raises(ValueError):
        manage(project_db, tmp_path, "no", space.corpus)
    with pytest.raises(AccessDenied):
        SearchService(auth).search(assignment.actor, Request(space.corpus, "test"))
    with pytest.raises(AccessDenied):
        writer.ingest(assignment.actor, corpus, space.item())
    with as_owner(assignment.actor.tenant_id) as db:
        assert not db.scalar(text("SELECT can_manage FROM eks.tenant_membership"))
