import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from eks.database import transaction
from eks.indexing import IndexOperator, InvalidBuild
from eks.search import InvalidPage, Request, SearchService

pytestmark = pytest.mark.postgres


@pytest.fixture
def operator(space, writer, project_db):
    for key in ("a", "b", "c"):
        writer.ingest(space.writer, space.corpus, space.item(external_id=key))
    return IndexOperator(project_db, space.tenant, space.corpus)


def ready(operator):
    b = operator.capture()
    operator.build(b.generation)
    return b


def test_lifecycle_overdue_and_locked(operator, as_owner, space, runtime):
    b = operator.capture()
    assert not operator.status()[0]["overdue"]
    with pytest.raises(InvalidBuild):
        operator.interrupt(b.generation)
    with as_owner(space.tenant) as db:
        db.execute(text("UPDATE lex.generation SET created_at=now()-interval '2 hours'"))
    assert operator.status()[0]["overdue"]
    with as_owner(space.tenant) as db:
        db.execute(text("SELECT * FROM lex.generation FOR UPDATE")).all()
        with pytest.raises(InvalidBuild):
            operator.interrupt(b.generation)
    operator.interrupt(b.generation)
    row = operator.status()[0]
    assert row["state"] == "failed" and row["last_event"] == "interrupted"
    with pytest.raises(InvalidBuild):
        operator.build(b.generation)
    with pytest.raises(DBAPIError), transaction(runtime) as db:
        db.execute(text("SELECT * FROM library.index_event"))


@pytest.mark.parametrize("action", ["new", "edit", "detach"])
def test_stale_snapshot_cannot_win(operator, space, writer, corpora, action):
    b = ready(operator)
    if action == "detach":
        doc = writer.ingest(space.writer, space.corpus, space.item(external_id="b"))
        corpora.remove(space.writer, space.corpus, doc.document_id)
    else:
        writer.ingest(
            space.writer,
            space.corpus,
            space.item(external_id="a" if action == "edit" else "d", body="changed"),
        )
    assert not operator.status()[0]["fresh"]
    with pytest.raises(InvalidBuild):
        operator.switch(b.generation, 0)
    assert operator.status()[0]["epoch"] == 0


def test_rollback_invalidates_cursor_and_retains_journal(operator, space, auth, as_owner):
    search = SearchService(auth)
    first = ready(operator)
    operator.switch(first.generation, 0)
    req = Request(space.corpus, "synthetic", 1)
    page = search.search(space.reader, req)
    second = ready(operator)
    operator.switch(second.generation, 1)
    operator.switch(first.generation, 2, rollback=True)
    rows = operator.status()
    assert rows[0]["previous"] and rows[1]["active"] and rows[1]["last_event"] == "rollback"
    with pytest.raises(InvalidPage):
        search.search(space.reader, req, page.cursor)
    with as_owner(space.tenant) as db:
        assert list(
            db.scalars(text("SELECT action FROM library.index_event ORDER BY event_id"))
        ) == ["captured", "ready", "activated", "captured", "ready", "activated", "rollback"]
