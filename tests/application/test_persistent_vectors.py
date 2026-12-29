"""No model daemon, retained database, or private corpus."""

import math
import os
from dataclasses import replace
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from eks.authorization import AccessDenied
from eks.passages import Document, Projection, passages, rank
from experiments.workbench.jobs import Job, Refused, digest
from experiments.workbench.persistent import (
    BATCH,
    Index,
    best,
    embedding,
    encode,
    install,
)

MODEL = digest("synthetic-v1")


def generated(i):
    return f"Generated row {i} orchard group{i % 11}"


def reference(documents):
    parts = passages(documents)

    def provider(batch):
        return [embedding(value, MODEL) for value in batch]

    index = Projection.build(parts, provider)
    scores = index.score("group3", provider)
    return [p.document for p, _ in rank(parts, scores, 5)]


@pytest.mark.parametrize("total", [100, 1000, 5000])
def test_bounded_top_k_matches_reference(total):
    # Full reference only for the smallest tier. Larger tiers use exact local
    # top-k merging, never materializing the complete corpus or matrix.
    def documents():
        for i in range(total):
            yield Document(UUID(int=i + 1), uuid4(), "sample", generated(i))

    q = embedding("group3", MODEL)
    actual = best(((d.document, encode(d, MODEL)) for d in documents()), q, 5)
    if total == 100:
        assert [key for _, key in actual] == reference(list(documents()))
    else:
        top = []
        for d in documents():
            v = embedding(d.body, MODEL)
            score = math.sumprod(v, q) / (math.hypot(*q) * math.hypot(*v))
            top = sorted([*top, (-score, d.document)])[:5]
        assert [key for _, key in actual] == [key for _, key in top]
    with pytest.raises(Refused):
        encode(Document(uuid4(), uuid4(), "test", "a" * 2049), MODEL)


@pytest.fixture
def index(space, project_db, as_owner):
    if os.getenv("GITHUB_ACTIONS") != "true":
        pytest.skip("Disposable hosted database only")
    assert project_db.database == "eks_test"
    job = Job(uuid4(), uuid4(), space, as_owner)
    install(job)
    return Index(job, MODEL)


def candidate(index, model=MODEL):
    return Index(replace(index.job, identity=uuid4()), model)


def put(space, writer, i, value=None):
    item = space.item(external_id=str(i), body=value or generated(i))
    return writer.ingest(space.writer, space.corpus, item).document_id


@pytest.mark.postgres
def test_persist_crash_recovery_incremental_switch_and_rollback(
    index, space, writer, corpora, auth, capfd, manager
):
    start = perf_counter()
    reference_docs = []
    for i in range(100):
        doc = put(space, writer, i)
        reference_docs.append(Document(doc, uuid4(), "sample", generated(i)))
    expected = reference(reference_docs)
    index.create()
    first = index.claim()
    with pytest.raises(Refused):
        index.claim()
    with pytest.raises(InterruptedError):
        index.step(first, interrupt="partial")
    assert index.progress() == ("running", 0, 100)
    with index.session() as (db, _):
        assert not db.scalar(text("SELECT count(*) FROM vectors"))
    with pytest.raises(InterruptedError):
        index.step(first, interrupt="after")
    assert index.progress() == ("running", BATCH, 100)
    with index.session() as (db, _):
        db.execute(text("UPDATE builds SET lease=clock_timestamp()-interval '1 second'"))
    with pytest.raises(Refused):
        index.step(first)
    restarted = replace(index)
    second = restarted.claim()
    assert second > first
    with pytest.raises(Refused):
        index.step(first)
    assert restarted.step(second, stop="paused")[0] == "paused"
    assert restarted.step(restarted.claim(), stop="failed")[0] == "failed"
    t = perf_counter()
    assert restarted.run() == 100 - BATCH
    elapsed = perf_counter() - t
    restarted.publish()
    with pytest.raises(Refused):
        restarted.publish()
    t = perf_counter()
    assert [doc for _, doc in index.query("group3")] == expected
    latency = perf_counter() - t
    with capfd.disabled():
        print(
            f"Persistent synthetic PostgreSQL 100, resumed 92 in {elapsed:.3f}s, query {latency * 1000:.2f}ms, fixture {perf_counter() - start:.3f}s"
        )
    with (
        pytest.raises(DBAPIError) as denied,
        auth.authorized(space.reader, space.corpus, "read") as db,
    ):
        db.execute(text(f"SELECT * FROM work_{index.job.namespace.hex}.vectors"))
    assert denied.value.orig.sqlstate == "42501"
    old = expected[0]
    i = next(i for i, d in enumerate(reference_docs) if d.document == old)
    put(space, writer, i, "replacement")
    assert old not in dict((doc, score) for score, doc in index.query("group3"))
    other = candidate(index)
    other.create()
    assert other.run() == 1
    other.publish()
    assert any(d == old for _, d in other.query("replacement", 10))
    corpora.remove(space.writer, space.corpus, expected[1])
    index.publish(rollback_epoch=2)
    assert not set(expected[:2]).intersection(key for _, key in index.query("group3"))
    manager.set_grant(
        space.manager, space.corpus, space.reader.principal_id, read=False, write=False
    )
    with pytest.raises(AccessDenied):
        index.query("group3")


@pytest.mark.postgres
def test_partial_cancel_changed_model_corrupt_candidate_and_live_source(index, space, writer):
    for i in range(10):
        put(space, writer, i)
    index.create()
    assert index.run() == 10
    index.publish()
    original = index.query("group3")
    cancelled = candidate(index)
    cancelled.create()
    cancelled.step(cancelled.claim(), stop="cancelled")
    with pytest.raises(Refused):
        cancelled.run()
    replacement = candidate(index, digest("synthetic-v2"))
    replacement.create()
    assert replacement.run() == 10
    with pytest.raises(Refused):
        replace(replacement, model=MODEL).progress()
    with replacement.session() as (db, p):
        db.execute(text("UPDATE vectors SET checksum='invalid' WHERE profile=:profile"), p)
    with pytest.raises(Refused):
        replacement.publish()
    assert index.query("group3") == original
    moved = candidate(index, digest("synthetic-v3"))
    moved.create()
    token = moved.claim()

    def change(doc, model):
        if not getattr(change, "done", False):
            put(space, writer, 0, "new version")
            change.done = True
        return encode(doc, model)

    with pytest.raises(Refused):
        moved.step(token, provider=change)
    with moved.session() as (db, p):
        assert not db.scalar(text("SELECT count(*) FROM vectors WHERE profile=:profile"), p)
