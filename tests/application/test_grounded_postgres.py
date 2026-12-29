"""Generated workspaces on the verified test cluster. Never calls a model service."""

import pytest
from sqlalchemy import text

from eks.authorization import AccessDenied
from eks.file_input import LocalFile
from eks.grounded import Changed, GroundedSearch, PrivateSource
from eks.knowledge import enable, publish
from eks.library import Assignment, Library
from eks.local_library import manage, private_reader
from eks.local_models import Models
from eks.passages import passages
from eks.services import CorpusService
from eks.web import PassageQuery
from tools.sample_docs import pdf

pytestmark = pytest.mark.postgres


def noop():
    pass


def test_visible_current_passages_and_hybrid(auth, tmp_path):
    c = manage(auth.settings, tmp_path, "Passages")
    files = enable(auth.settings, tmp_path, c)
    a = private_reader(tmp_path, c)
    src = PrivateSource(Library(auth, (a,)), c)
    search = GroundedSearch(Models())

    def ask(query, hybrid=False):
        req = PassageQuery(corpus=c, query=query, hybrid=hybrid)
        return search.run(src, req, mode="extract", verify_session=noop)

    assert not ask("irrigation")["hits"]
    files.put(auth, LocalFile("subfolder/guide.pdf", pdf()), noop)
    files.put(auth, LocalFile("notes.txt", b"Stored fruit."), noop, reader=a.actor)
    first = ask("irrigation")
    assert first["status"] == "extracted" and len(first["hits"]) == 1
    found = first["hits"][0]
    assert found["page"] == 2 and found["name"] == "guide.pdf"
    with pytest.raises(AccessDenied):
        ask("irrigation", hybrid=True)
    publish(auth, tmp_path, c, noop)
    publish(auth, tmp_path, c, noop, bm25=True)
    assert ask("irrigation", hybrid=True)["hits"][0]["score"] == round(2 / 61, 8)
    old = src.stamp()
    evidence = passages(src.load(old))
    note = ask("fruit")["hits"][0]
    files.put(
        auth,
        LocalFile("notes.txt", b"Stored vegetables."),
        noop,
        reader=a.actor,
        expected=note["version_id"],
    )
    with pytest.raises(Changed):
        src.load(old)
    with pytest.raises(Changed):
        src.verify(src.stamp(), evidence)
    assert not ask("fruit")["hits"]
    with pytest.raises(AccessDenied):
        ask("irrigation", hybrid=True)
    updated = ask("vegetables")["hits"][0]
    CorpusService(auth).remove_file(
        files.actor,
        a.actor,
        c,
        files.source,
        updated["document_id"],
        updated["version_id"],
        Library(auth, (a,)).review(c, ["notes.txt"])["guard"],
    )
    assert not ask("vegetables")["hits"]
    assert ask("irrigation")["hits"][0]["version_id"] == found["version_id"]


def test_both_sides_of_current_connection_reuse(auth, tmp_path):
    from eks.authorization import AuthorizationService

    ids = [manage(auth.settings, tmp_path, name) for name in ("North", "South")]
    for kb, value in zip(ids, [b"Apple", b"Pear"], strict=True):
        enable(auth.settings, tmp_path, kb).put(auth, LocalFile("guide.txt", value), noop)
    readers = tuple(private_reader(tmp_path, kb) for kb in ids)
    search = GroundedSearch(Models())
    with auth.engine.connect() as conn:
        lib = Library(AuthorizationService(conn, auth.settings), readers)
        for i in (0, 1, 0):
            src = PrivateSource(lib, ids[i])
            result = search.run(
                src, PassageQuery(corpus=ids[i], query="Apple"), mode="search", verify_session=noop
            )
            assert len(result["hits"]) == 1 - i
            with pytest.raises(AccessDenied):
                PrivateSource(
                    Library(
                        lib.auth, (Assignment(ids[i], readers[1 - i].actor, "knowledge_base"),)
                    ),
                    ids[i],
                )
            assert not conn.in_transaction()


def test_disjoint_readers_and_revocation_during_answer(auth, tmp_path, as_owner):
    c = manage(auth.settings, tmp_path, "First")
    other = manage(auth.settings, tmp_path, "Second")
    readers = tuple(private_reader(tmp_path, k) for k in (c, other))
    library = Library(auth, readers)
    actor = readers[0].actor
    with pytest.raises(AccessDenied):
        PrivateSource(Library(auth, (Assignment(c, actor, "benchmark"),)), c)
    for kb, content in ((c, b"Stored fruit."), (other, b"Basket storage.")):
        enable(auth.settings, tmp_path, kb).put(auth, LocalFile("notes.txt", content), noop)
    first, second = (PrivateSource(library, k) for k in (c, other))

    class During:
        chat = "substitute"

        def identity(self, model, deadline):
            return model

        def generate(self, query, excerpts, deadline):
            assert excerpts == ["Stored fruit."]
            with as_owner(actor.tenant_id) as db:
                db.execute(
                    text("UPDATE eks.corpus_grant SET can_read=false WHERE tenant_id=:t"),
                    dict(t=actor.tenant_id),
                )
            return dict(claims=[dict(answer="Fruit", quote="fruit", source=1)])

    search = GroundedSearch(During(), noop)
    req = PassageQuery(corpus=c, query="fruit")
    with pytest.raises(AccessDenied):
        search.run(first, req, mode="ask", verify_session=noop)
    assert search.cached is None
    with pytest.raises(AccessDenied):
        first.stamp()
    other_req = PassageQuery(corpus=other, query="fruit")
    assert not search.run(second, other_req, mode="search", verify_session=noop)["hits"]
