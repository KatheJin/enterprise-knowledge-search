import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from math import log
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from eks.authorization import AccessDenied, bind_identity
from eks.bm25 import PROFILE, frequencies, tokens, weight
from eks.bm25_index import BM25Index
from eks.indexing import IndexOperator, InvalidBuild
from eks.search import FTS, InvalidPage, Request, SearchService
from tools import bm25_cost

dbtest = pytest.mark.postgres


def test_manual_weights():
    # Three lengths 3, 2, 1. The first term occurs twice in d1 and once in d2.
    assert weight(2, 2, 3, 3, 2) == pytest.approx(log(1.6) * 4.4 / 3.65)
    assert weight(1, 2, 2, 3, 2) == pytest.approx(log(1.6))
    assert weight(1, 1, 1, 3, 2) == pytest.approx(log(8 / 3) * 2.2 / 1.75)
    with pytest.raises(ValueError):
        weight(0, 1, 0, 1, 1)


def test_analyzer_counts_and_limits():
    assert list(tokens("THE apple_apples 2025 e\u0301 中文 日本語")) == [
        "apple",
        "apples",
        "2025",
        "é",
        "中文",
        "日本語",
    ]
    assert frequencies("Pine", "pine " * 17000 + " the") == {"pine": 17001}
    assert list(tokens("x" * 65)) == []


def publish(settings, space, corpus):
    f = IndexOperator(settings, space.tenant, corpus)
    snap = f.capture()
    f.build(snap.generation)
    f.switch(snap.generation, snap.epoch)
    op = BM25Index(settings, space.tenant, corpus)
    b = op.capture()
    assert (b.snapshot, b.digest) == (snap.snapshot, snap.digest)
    op.build(b.generation)
    op.switch(b.generation, b.epoch)
    return op


@pytest.fixture
def live_bm(project_db, space, writer):
    for i, body in enumerate(["pine pine oak", "pine birch", "cedar"]):
        writer.ingest(space.writer, space.corpus, space.item(external_id=str(i), body=body))
    return publish(project_db, space, space.corpus)


@dbtest
def test_scoped_cost_probe(live_bm, space, manager):
    pub = bm25_cost.publication(live_bm)
    report = bm25_cost.measure_one(live_bm, space.reader, pub, "pine")
    summary = {k: bm25_cost.aggregate([p]) for k, p in report.items()}
    assert set(summary) == {"function", "body", "rank"}
    assert {s["relation"] for s in summary["body"]["scans"]} >= {
        "member",
        "document",
        "corpus_membership",
    }
    encoded = json.dumps(summary)
    for private in ("pine", str(space.tenant), str(space.corpus), "Filter", "Index Cond"):
        assert private not in encoded
    with pytest.raises(RuntimeError):
        bm25_cost.measure_one(live_bm, space.outsider, pub, "pine")
    with pytest.raises(RuntimeError):
        bm25_cost.measure_one(live_bm, space.reader, pub | {"epoch": pub["epoch"] + 1}, "pine")
    manager.set_grant(
        space.manager, space.corpus, space.reader.principal_id, read=False, write=False
    )
    with pytest.raises(RuntimeError):
        bm25_cost.measure_one(live_bm, space.reader, pub, "pine")


@dbtest
def test_synthetic_cost_series(live_bm, space, auth, capsys):
    report = bm25_cost.measure(
        SearchService(auth),
        live_bm,
        space.reader,
        ("pine", "cedar", "birch"),
        3,
        lambda: None,
    )
    assert report["samples"] == 21
    for name in ("function", "body", "rank"):
        times = report[name]["execution_ms"]
        assert 0 <= times["p50"] <= times["p95"]
    assert report["service_ms"]["p50"] <= report["service_ms"]["p95"]
    # Only synthetic aggregates, never real plan trees, terms, UUIDs or query rows.
    if os.environ.get("GITHUB_ACTIONS") == "true":
        with capsys.disabled():
            print("Synthetic BM25 costs", json.dumps(report))


@dbtest
def test_stats_and_manual_ranking(live_bm, space, auth):
    with live_bm.session() as db:
        assert db.execute(
            text("SELECT documents,tokens,avgdl,vocabulary FROM bm25.generation")
        ).one() == (3, 6, 2, 4)
        df, tf = db.execute(text("SELECT df,frequencies FROM bm25.term WHERE term='pine'")).one()
        assert df == 2 and sorted(tf) == [1, 2]
        assert db.scalar(
            text(
                "SELECT bool_and(relforcerowsecurity AND relrowsecurity) FROM pg_class WHERE relnamespace='bm25'::regnamespace AND relkind='r'"
            )
        )
        bind_identity(db, space.reader, space.corpus)
        plan = db.scalar(text("SELECT bm25.probe(:c,ARRAY['pine'])"), dict(c=space.corpus))
        assert plan[0]["Plan"]["Actual Rows"] == 1
    req = Request(space.corpus, "pine", profile=PROFILE)
    service = SearchService(auth)
    hits = service.search(space.reader, req).hits
    assert [h.external_id for h in hits] == ["0", "1"]
    assert [h.score for h in hits] == pytest.approx([log(1.6) * 4.4 / 3.65, log(1.6)])
    assert service.search(space.reader, replace(req, query="pine pine")).hits == hits
    assert not service.search(space.reader, replace(req, query="the")).hits
    assert not service.search(space.reader, replace(req, source=uuid4())).hits
    assert not service.search(space.reader, replace(req, language="en")).hits


@dbtest
def test_cursor_profiles_and_revocation(live_bm, space, auth, manager, make_space):
    service = SearchService(auth)
    req = Request(space.corpus, "pine", 1, profile=PROFILE)
    fts = replace(req, profile=FTS)
    first = service.search(space.reader, req)
    original = service.search(space.reader, fts)
    assert first.cursor and original.cursor and first.generation != original.generation
    assert service.search(space.reader, req, first.cursor).hits[0].external_id == "1"
    for query, page in ((req, original), (fts, first), (replace(req, query="pine oak"), first)):
        with pytest.raises(InvalidPage):
            service.search(space.reader, query, page.cursor)
    with pytest.raises(InvalidPage):
        service.search(space.reader, replace(req, profile="unregistered"))
    for actor in (space.outsider, make_space().reader, space.writer):
        with pytest.raises(AccessDenied):
            service.search(actor, req)
    for table in ("member", "generation", "slot", "term", "event"):
        with (
            pytest.raises(DBAPIError),
            auth.authorized(space.reader, space.corpus, "read") as session,
        ):
            session.execute(text(f"SELECT * FROM bm25.{table}"))
    manager.set_grant(
        space.manager, space.corpus, space.reader.principal_id, read=False, write=False
    )
    for token in (None, first.cursor):
        with pytest.raises(AccessDenied):
            service.search(space.reader, req, token)


@dbtest
def test_isolation_ties_and_long_frequencies(live_bm, project_db, space, auth, writer, manager):
    search = SearchService(auth)
    req = Request(space.corpus, "pine", profile=PROFILE)
    before = search.search(space.reader, req)
    manager.set_grant(space.manager, space.other, space.reader.principal_id, read=True, write=False)
    for i in range(5):
        writer.ingest(
            space.writer, space.other, space.item(external_id=f"other{i}", body="pine " * 300)
        )
    other = publish(project_db, space, space.other)
    with other.session() as db:
        assert (
            db.scalar(
                text("SELECT df FROM bm25.term WHERE corpus_id=:c AND term='pine'"),
                dict(c=space.other),
            )
            == 5
        )
        assert (
            db.scalar(
                text("SELECT avgdl FROM bm25.generation WHERE corpus_id=:c"), dict(c=space.other)
            )
            == 300
        )
    assert search.search(space.reader, req) == before
    query = replace(req, corpus=space.other)
    expected = search.search(space.reader, query).hits
    got = []
    cursor = None
    for _ in range(3):
        page = search.search(space.reader, replace(query, top_k=2), cursor)
        got.extend(page.hits)
        cursor = page.cursor
    assert tuple(got) == expected and len(got) == 5 and cursor is None


@dbtest
@pytest.mark.parametrize("mutation", ["revise", "detach", "tombstone"])
def test_stale_statistics_fail_closed(live_bm, space, auth, writer, corpora, as_owner, mutation):
    req = Request(space.corpus, "pine", profile=PROFILE)
    service = SearchService(auth)
    hit = service.search(space.reader, req).hits[0]
    if mutation == "revise":
        writer.ingest(space.writer, space.corpus, space.item(external_id="0", body="changed"))
    elif mutation == "detach":
        corpora.remove(space.writer, space.corpus, hit.document_id)
    else:
        with as_owner(space.tenant) as db:
            db.execute(
                text("UPDATE eks.document SET tombstoned_at=now() WHERE document_id=:d"),
                dict(d=hit.document_id),
            )
    with pytest.raises(AccessDenied):
        service.search(space.reader, req)
    with pytest.raises(InvalidBuild):
        live_bm.capture()


@dbtest
def test_failure_switch_and_rollback(live_bm, space, auth):
    op = live_bm
    service = SearchService(auth)
    q = Request(space.corpus, "pine", 1, profile=PROFILE)
    before = service.search(space.reader, q)
    fts = service.search(space.reader, replace(q, profile=FTS))
    broken = op.capture()

    def stop():
        raise RuntimeError()

    with pytest.raises(RuntimeError):
        op.build(broken.generation, stop)
    assert op.status()[0]["state"] == "failed"
    assert service.search(space.reader, q) == before
    next_build = op.capture()
    op.build(next_build.generation)
    op.switch(next_build.generation, next_build.epoch)
    with pytest.raises(InvalidPage):
        service.search(space.reader, q, before.cursor)
    with pytest.raises(InvalidBuild):
        op.switch(before.generation, next_build.epoch, rollback=True)
    op.switch(before.generation, next_build.epoch + 1, rollback=True)
    assert service.search(space.reader, q).hits == before.hits
    with pytest.raises(InvalidPage):
        service.search(space.reader, q, before.cursor)
    assert service.search(space.reader, replace(q, profile=FTS)) == fts


@dbtest
def test_competing_bm25_publications_have_one_winner(live_bm, space, auth):
    op = live_bm
    previous = op.status()[0]
    candidates = [op.capture(), op.capture()]
    for candidate in candidates:
        op.build(candidate.generation)
    barrier = Barrier(2)

    def activate(candidate):
        barrier.wait(timeout=10)
        try:
            op.switch(candidate.generation, candidate.epoch)
        except InvalidBuild:
            return None
        return candidate.generation

    with ThreadPoolExecutor(max_workers=2) as executor:
        winners = [g for g in executor.map(activate, candidates) if g is not None]
    assert len(winners) == 1
    rows = op.status()
    assert [r["generation_id"] for r in rows if r["previous"]] == [previous["generation_id"]]
    assert [r["generation_id"] for r in rows if r["active"]] == winners
    assert all(r["epoch"] == previous["epoch"] + 1 for r in rows)
    page = SearchService(auth).search(space.reader, Request(space.corpus, "pine", profile=PROFILE))
    assert page.generation == winners[0]
