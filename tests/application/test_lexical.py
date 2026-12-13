"""Real FTS and publication tests. No external corpus or workstation identity."""

import socket
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from eks.authorization import AccessDenied, AuthorizationService, bind_identity
from eks.database import transaction
from eks.indexing import IndexOperator, InvalidBuild
from eks.search import InvalidPage, PostgresFTS, Request, SearchService

pytestmark = pytest.mark.postgres


@pytest.fixture
def search(auth):
    return SearchService(auth)


@pytest.fixture
def index(project_db, space):
    return IndexOperator(project_db, space.tenant, space.corpus)


def fill(space, writer):
    for key in range(5):
        item = space.item(external_id=str(key), body="river foxes", language="en" if key else None)
        writer.ingest(space.writer, space.corpus, item)
    writer.ingest(
        space.writer, space.corpus, space.item(external_id="title", title="Fox", body="river trees")
    )


def ready(index):
    build = index.capture()
    assert index.build(build.generation) > 0
    return build


def activate(index):
    build = ready(index)
    index.switch(build.generation, build.epoch)
    return build


@pytest.fixture
def live(space, writer, index):
    fill(space, writer)
    return activate(index)


def test_snapshot_reproducible_across_identities(
    space, make_space, writer, index, project_db, as_owner
):
    fill(space, writer)
    copy = make_space()
    fill(copy, writer)
    a = index.capture()
    b = IndexOperator(project_db, copy.tenant, copy.corpus).capture()
    assert a.snapshot != b.snapshot and a.digest == b.digest and a.documents == 6
    with as_owner(space.tenant) as db:
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM lex.entry e JOIN eks.document_version v
            USING (tenant_id,document_id,revision) WHERE e.snapshot_id=:id
              AND e.content_hash=v.content_hash AND e.metadata_fingerprint=v.metadata_fingerprint
              AND e.release_id=:release
        """),
                {"id": a.snapshot, "release": space.release},
            )
            == 6
        )
    writer.ingest(
        space.writer, space.corpus, space.item(external_id="0", body="river foxes", language="ja")
    )
    assert index.capture().digest != a.digest


def test_english_rank_filters_and_safe_input(live, space, search):
    req = Request(space.corpus, "fox")

    def ids(q):
        return [h.external_id for h in search.search(space.reader, q).hits]

    first = ids(req)
    assert first[0] == "title" and len(first) == 6
    assert first == ids(req) == ids(replace(req, query="FOXES"))
    assert len(ids(replace(req, language="en"))) == 4
    assert ids(replace(req, source=space.other_source)) == []
    for words in ("", "!!!", "the an of", "nonmatchingterm", "'; -- !!"):
        assert ids(replace(req, query=words)) == []
    assert ids(replace(req, query="(fox) !! | & '")) == first
    assert ids(replace(req, query="absent OR fox")) == first
    for bad in (
        replace(req, top_k=0),
        replace(req, top_k=51),
        replace(req, query="\0"),
        replace(req, query="x" * 2049),
    ):
        with pytest.raises(InvalidPage):
            ids(bad)


def test_signed_seek_and_switch(live, space, index, search):
    req = Request(space.corpus, "fox", top_k=2)
    first = search.search(space.reader, req)
    assert first.cursor
    second = search.search(space.reader, req, first.cursor)
    third = search.search(space.reader, req, second.cursor)
    assert third.cursor is None
    combined = first.hits + second.hits + third.hits
    assert len(set(combined)) == 6
    assert combined == search.search(space.reader, replace(req, top_k=10)).hits
    for changed, token in (
        (req, "!" + first.cursor),
        (replace(req, language="en"), first.cursor),
        (replace(req, query="river"), first.cursor),
    ):
        with pytest.raises(InvalidPage):
            search.search(space.reader, changed, token)
    other = activate(index)
    assert other.digest == live.digest
    with pytest.raises(InvalidPage):
        search.search(space.reader, req, first.cursor)


def test_visibility_and_rollback(live, space, index, writer, search, as_owner, corpora):
    req = Request(space.corpus, "fox")
    old = search.search(space.reader, req)
    docs = {h.external_id: h.document_id for h in old.hits}
    writer.ingest(space.writer, space.corpus, space.item(external_id="1", body="replacement"))
    corpora.remove(space.writer, space.corpus, docs["2"])
    with as_owner(space.tenant) as db:
        db.execute(
            text("UPDATE eks.document SET tombstoned_at=clock_timestamp() WHERE document_id=:doc"),
            {"doc": docs["3"]},
        )
    expected = {"0", "4", "title"}
    assert {h.external_id for h in search.search(space.reader, req).hits} == expected
    newer = activate(index)
    assert newer.documents == 4
    assert len(search.search(space.reader, Request(space.corpus, "replacement")).hits) == 1
    index.switch(live.generation, newer.epoch + 1, rollback=True)
    assert {h.external_id for h in search.search(space.reader, req).hits} == expected
    assert not search.search(space.reader, Request(space.corpus, "replacement")).hits


def test_live_grant_and_rollback(live, space, index, search, manager):
    req = Request(space.corpus, "fox", 2)
    page = search.search(space.reader, req)
    manager.set_grant(
        space.manager, space.corpus, space.reader.principal_id, read=False, write=False
    )
    for cursor in (None, page.cursor):
        with pytest.raises(AccessDenied):
            search.search(space.reader, req, cursor)
    new = activate(index)
    index.switch(live.generation, new.epoch + 1, rollback=True)
    with pytest.raises(AccessDenied):
        search.search(space.reader, req)
    manager.set_grant(
        space.manager, space.corpus, space.reader.principal_id, read=True, write=False
    )
    with pytest.raises(InvalidPage):
        search.search(space.reader, req, page.cursor)


def test_tenant_and_corpus_isolation(
    live, space, make_space, project_db, writer, manager, search, index
):
    req = Request(space.corpus, "fox")
    other = make_space()
    for actor in (
        None,
        space.outsider,
        space.writer,
        other.reader,
        replace(space.reader, binding=other.reader.binding),
    ):
        with pytest.raises(AccessDenied):
            search.search(actor, req)
    with pytest.raises(AccessDenied):
        search.search(space.reader, Request(space.other, "fox"))
    manager.set_grant(space.manager, space.other, space.reader.principal_id, read=True, write=False)
    writer.ingest(space.writer, space.other, space.item(body="independent fox"))
    activate(IndexOperator(project_db, space.tenant, space.other))
    assert len(search.search(space.reader, Request(space.other, "fox")).hits) == 1
    page = search.search(space.reader, req)
    assert len(page.hits) == 6 and page.generation == live.generation
    assert index.capture().digest == live.digest
    assert not search.search(space.reader, Request(space.corpus, "independent")).hits


def test_private_schema_and_direct_denial(live, space, runtime, as_owner):
    with transaction(runtime) as db:
        assert (
            db.scalar(
                text("""SELECT count(*) FROM pg_class WHERE relnamespace='lex'::regnamespace
             AND relkind='r' AND relrowsecurity AND relforcerowsecurity""")
            )
            == 5
        )
        assert (
            db.scalar(
                text("""SELECT count(*) FROM pg_policies WHERE schemaname='lex'
             AND qual IS NOT NULL AND with_check IS NOT NULL""")
            )
            == 5
        )
        assert (
            db.scalar(
                text("""SELECT count(*) FROM pg_proc WHERE pronamespace='lex'::regnamespace
             AND has_function_privilege(current_user,oid,'EXECUTE')""")
            )
            == 1
        )
    for name in ("snapshot", "entry", "posting", "generation", "slot", "live_input"):
        with pytest.raises(DBAPIError) as denied, transaction(runtime) as db:
            bind_identity(db, space.reader, space.corpus)
            db.execute(text(f"SELECT * FROM lex.{name}"))
        assert denied.value.orig.sqlstate == "42501"
    with pytest.raises(DBAPIError) as denied, transaction(runtime) as db:
        bind_identity(db, space.outsider, space.corpus)
        db.execute(text("SELECT lex.search('fox',5,NULL,NULL,NULL,NULL,NULL)"))
    assert denied.value.orig.sqlstate == "42501"
    with pytest.raises(IntegrityError), as_owner(space.tenant) as db:
        db.execute(
            text("UPDATE lex.entry SET document_id=gen_random_uuid() WHERE snapshot_id=:s"),
            {"s": live.snapshot},
        )


def test_failed_generation_isolated(live, space, index, search, as_owner):
    other = index.capture()
    with as_owner(space.tenant) as db:
        db.execute(
            text("UPDATE lex.entry SET content_hash=sha256('bad'::bytea) WHERE snapshot_id=:s"),
            {"s": other.snapshot},
        )
    with pytest.raises(InvalidBuild):
        index.build(other.generation)
    with as_owner(space.tenant) as db:
        assert (
            db.scalar(
                text("SELECT state FROM lex.generation WHERE generation_id=:g"),
                {"g": other.generation},
            )
            == "failed"
        )
        assert (
            db.scalar(
                text("SELECT count(*) FROM lex.posting WHERE generation_id=:g"),
                {"g": other.generation},
            )
            == 0
        )
    with pytest.raises(InvalidBuild):
        index.switch(other.generation, other.epoch)
    assert search.search(space.reader, Request(space.corpus, "fox")).generation == live.generation


def test_competing_activation(live, space, index, search):
    builds = [ready(index), ready(index)]
    assert search.search(space.reader, Request(space.corpus, "fox")).generation == live.generation
    barrier = Barrier(2, timeout=5)

    def publish(b):
        barrier.wait()
        try:
            index.switch(b.generation, b.epoch)
            return b.generation
        except InvalidBuild:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [x for x in pool.map(publish, builds) if x]
    assert winners == [search.search(space.reader, Request(space.corpus, "fox")).generation]


def test_no_active_generation_or_authority(live, space, runtime, project_db, search, manager):
    manager.set_grant(space.manager, space.other, space.reader.principal_id, read=True, write=False)
    with pytest.raises(AccessDenied):
        search.search(space.reader, Request(space.other, "fox"))
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        offline = create_engine(
            runtime.url.set(port=reserved.getsockname()[1]),
            hide_parameters=True,
            connect_args={"connect_timeout": 2},
        )
        try:
            svc = SearchService(AuthorizationService(offline, project_db))
            with pytest.raises(AccessDenied):
                svc.search(space.reader, Request(space.corpus, "fox"))
        finally:
            offline.dispose()


def test_revocation_after_admission_before_final_statement(live, space, auth, manager):
    class RevokeBeforeSelect(PostgresFTS):
        def retrieve(self, session, request, after):
            manager.set_grant(
                space.manager, space.corpus, space.reader.principal_id, read=False, write=False
            )
            return super().retrieve(session, request, after)

    with pytest.raises(AccessDenied):
        SearchService(auth, RevokeBeforeSelect()).search(space.reader, Request(space.corpus, "fox"))


def test_pointer_and_tenant_guards(live, space, as_owner, index, manager, search, make_space):
    other = make_space()
    with pytest.raises(DBAPIError) as err, as_owner(other.tenant) as db:
        db.execute(
            text("INSERT INTO lex.slot (tenant_id,corpus_id) VALUES (:t,:c)"),
            {"t": space.tenant, "c": space.other},
        )
    assert err.value.orig.sqlstate == "42501"
    with pytest.raises(IntegrityError), as_owner(space.tenant) as db:
        db.execute(
            text("INSERT INTO lex.slot (tenant_id,corpus_id) VALUES (:t,:c)"),
            {"t": space.tenant, "c": other.corpus},
        )
    with pytest.raises(InvalidBuild):
        index.switch(live.generation, 1, rollback=True)
    req = Request(space.corpus, "fox", 1)
    page = search.search(space.reader, req)
    manager.set_grant(
        space.manager, space.corpus, space.outsider.principal_id, read=True, write=False
    )
    with pytest.raises(InvalidPage):
        search.search(space.outsider, req, page.cursor)
    with pytest.raises(InvalidPage):
        search.search(space.reader, req, page.cursor)
