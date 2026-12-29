"""Generated inputs only. PostgreSQL cases require the disposable application runner."""

import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from math import sqrt
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from eks import saved
from eks.authorization import AccessDenied, bind_identity
from eks.file_input import LocalFile
from eks.grounded import Changed, PrivateSource
from eks.indexing import InvalidBuild
from eks.knowledge import enable
from eks.library import Library
from eks.local_library import manage, private_reader
from eks.passages import Document, LimitReached, passages, terms
from eks.saved_build import Builder
from eks.services import CorpusService
from tools.sample_docs import pdf
from tools.workbench import Saved


def test_hash_projection_uses_original_ranges_without_text():
    doc = Document(uuid4(), uuid4(), "generated", "🧭 Library. " * 88)
    pieces = saved.blocks(doc)
    assert len(pieces) > 1
    for part in pieces:
        assert set(part) == {"s", "e", "p", "v"} and part["p"] is None
        assert part["v"] == saved.vector(doc.body[part["s"] : part["e"]])
        assert all(0 <= int(n) < 256 for n in part["v"])
    with pytest.raises(LimitReached):
        saved.blocks(Document(uuid4(), uuid4(), "generated", "x" * (saved.MAX_BODY + 1)))


def reference(source, query, k, available=None):
    def dense(value):
        row = [0] * 256
        for t in terms(value):
            row[sha256(t.encode()).digest()[0]] += 1
        return row

    q = dense(query)
    best = {}
    for part in passages(source.load(source.stamp())):
        if available is not None and part.version not in available:
            continue
        v = dense(part.text)
        dot = sum(x * y for x, y in zip(q, v, strict=True))
        if not dot:
            continue
        score = dot / sqrt(sum(x * x for x in q) * sum(x * x for x in v))
        if part.document not in best or score > best[part.document][0]:
            best[part.document] = (score, part)
    return [
        p.public(s)
        for s, p in sorted(best.values(), key=lambda pair: (-pair[0], pair[1].document))[:k]
    ]


@pytest.fixture
def lab(auth, tmp_path, as_owner):
    def check():
        assert auth.settings.database == "eks_test" and os.environ.get("GITHUB_ACTIONS") == "true"

    check()
    kb = manage(auth.settings, tmp_path, "Generated")
    files = enable(auth.settings, tmp_path, kb)
    reader = private_reader(tmp_path, kb)
    source = PrivateSource(Library(auth, (reader,)), kb)
    builder = Builder(auth.settings, reader.actor, files.actor, kb, check)

    def put(name="Atlas.txt", data=b"spring plan"):
        files.put(auth, LocalFile(name, data), check)

    @contextmanager
    def owner():
        with as_owner(reader.actor.tenant_id) as db:
            bind_identity(db, reader.actor, kb)
            yield db

    def command(op, *, execute=True):
        state = saved.state(source)
        key = state["previous" if op == "rollback" else "candidate"]
        target = UUID(key) if key else None
        cmd = Saved(
            action="saved",
            operation=op,
            issued=1,
            nonce=uuid4(),
            corpus=kb,
            epoch=state["epoch"],
            serial=state["serial"],
            stamp=state["stamp"],
            target=target,
            confirm=target,
        )
        return builder.execute(cmd) if execute else cmd

    return source, builder, files, put, owner, command


def race(builder, cmd):
    barrier = Barrier(2)

    def run():
        barrier.wait(timeout=5)
        try:
            builder.execute(cmd)
        except InvalidBuild:
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.submit(run), pool.submit(run)
        assert sorted([a.result(), b.result()]) == [False, True]


@pytest.mark.postgres
@pytest.mark.skipif(os.getenv("GITHUB_ACTIONS") != "true", reason="Disposable CI runner only")
class TestSaved:
    def test_pause_fences_completion_and_preserves_prefix(self, lab, monkeypatch):
        source, builder, _, put, _, cmd = lab
        for i in range(10):
            put(f"Resume{i}.txt", b"sample")
        cmd("create")
        sent = []

        def count(doc):
            sent.append(doc.version)
            return saved.blocks(doc)

        monkeypatch.setattr("eks.saved_build.blocks", count)
        cmd("advance")
        prefix = set(sent)
        assert len(prefix) == 8
        old = cmd("advance", execute=False)
        batch = builder.claim(old)
        values = builder.compute(batch)
        cmd("pause")
        with pytest.raises(InvalidBuild):
            builder.finish(old, batch, values)
        assert saved.state(source)["processed"] == 8
        assert not saved.state(source)["active"]
        cmd("advance")
        assert saved.state(source)["state"] == "ready"
        assert len(sent) == 12 and not prefix.intersection(sent[8:])
        with pytest.raises(InvalidBuild):
            cmd("advance")
        assert not saved.state(source)["active"]

    def test_authorized_counts_and_stale_controls(self, lab, auth):
        source, builder, files, put, _, cmd = lab

        def counts(live, coverage, published, total=0):
            snap = saved.state(source)
            assert tuple(snap[k] for k in ("current_count", "coverage", "published", "total")) == (
                live,
                coverage,
                published,
                total,
            )

        counts(0, 0, 0)
        put()
        counts(1, 0, 0)
        for action in ("create", "advance", "publish"):
            cmd(action)
        counts(1, 1, 1)
        stale = cmd("create", execute=False)
        put("Other.txt")
        counts(2, 1, 1)
        with pytest.raises(InvalidBuild):
            builder.execute(stale)
        cmd("create")
        counts(2, 1, 1, 2)
        cmd("advance")
        cmd("publish")
        counts(2, 2, 2)
        put(data=b"version two")
        counts(2, 1, 2)
        for i, doc in enumerate(sorted(source.load(source.stamp()), key=lambda d: d.name)):
            with source.read() as db:
                guard = db.scalar(text("SELECT library.file_guard()"))
            CorpusService(auth).remove_file(
                files.actor,
                source.actor,
                source.corpus,
                files.source,
                doc.document,
                doc.version,
                guard,
            )
            counts(1 - i, 1 - i, 2)
        with pytest.raises(InvalidBuild):
            cmd("create")

    def test_recover_fence_ack_and_competing_publishers(self, lab, monkeypatch, capfd):
        source, builder, _, put, owner, cmd = lab
        for i in range(10):
            put(f"Map{i}.txt", b"spring plan. " * 55)
        put("Guide.pdf", pdf())
        race(builder, cmd("create", execute=False))
        cmd("pause")
        first = cmd("advance", execute=False)
        with pytest.raises(InvalidBuild):
            cmd("publish")
        with pytest.raises(Changed):
            saved.search(source, "spring", 8, lambda: None)
        batch = builder.claim(first)
        data = builder.compute(batch)
        # Simulate loss of power after writes and before the commit.
        with monkeypatch.context() as patch:

            def interrupt(*args):
                raise InterruptedError()

            patch.setattr(builder, "record", interrupt)
            with pytest.raises(InterruptedError):
                builder.finish(first, batch, data)
        assert saved.state(source)["processed"] == 0
        with owner() as db:
            assert db.scalar(text("SELECT count(*) FROM shelf.block")) == 0
            db.execute(text("UPDATE shelf.build SET lease=clock_timestamp()-interval '1 second'"))
        assert saved.state(source)["expired"]
        resume = cmd("advance", execute=False)
        recovered = builder.claim(resume)
        with pytest.raises(InvalidBuild):
            builder.finish(first, batch, data)
        builder.finish(resume, recovered, builder.compute(recovered))
        with pytest.raises(InvalidBuild):
            builder.execute(resume)  # simulate lost acknowledgment
        prefix = saved.state(source)
        assert prefix["processed"] == 8 and prefix["chunks"] == 16
        cmd("pause")
        with monkeypatch.context() as patch:
            patch.setattr("eks.saved_build.blocks", lambda _: (_ for _ in ()).throw(LimitReached()))
            with pytest.raises(InvalidBuild):
                cmd("advance")
        failed = saved.state(source)
        assert failed["state"] == "failed" and failed["chunks"] == 16
        cmd("advance")
        ready = saved.state(source)
        assert ready["state"] == "ready" and ready["processed"] == 11 and ready["chunks"] == 22
        publish = cmd("publish", execute=False)
        with pytest.raises(InvalidBuild):
            builder.execute(publish.model_copy(update={"confirm": None}))
        race(builder, publish)
        for q, k in (("spring", 1), ("plan", 10), ("irrigation", 10), ("the", 10)):
            result = saved.search(source, q, k, lambda: None)
            assert result["hits"] == reference(source, q, k)
        assert saved.search(source, "irrigation", 1, lambda: None)["hits"][0]["page"] == 2
        put("Map0.txt", b"changed map")
        cmd("create")
        cmd("advance")
        assert saved.search(source, "plan", 10, lambda: None)["stale"]
        cmd("advance")
        again = saved.state(source)
        assert again["reused"] == 20 and again["chunks"] == 21
        cmd("publish")
        assert saved.search(source, "plan", 10, lambda: None)["hits"] == reference(
            source, "plan", 10
        )
        cmd("rollback")
        result = saved.search(source, "plan", 10, lambda: None)
        assert result["stale"] and result["coverage"] == 10 and result["epoch"] == 3
        assert result["hits"] == reference(source, "plan", 10)
        with capfd.disabled():
            print(
                "Saved index: 8+3 documents, 16+6 chunks, 0 committed chunks recomputed, 20 reused + 1 changed, epochs 1/2/3, exact ranks verified."
            )

    def test_scope_and_invalidation(self, lab, auth):
        source, builder, files, put, owner, cmd = lab
        put()
        for step in ("create", "advance", "publish", "create"):
            cmd(step)
        advance = cmd("advance", execute=False)
        batch = builder.claim(advance)
        with source.read() as db:
            review = db.scalar(text("SELECT library.file_guard()"))
        doc = source.load(source.stamp())[0]
        CorpusService(auth).remove_file(
            files.actor,
            source.actor,
            source.corpus,
            files.source,
            doc.document,
            doc.version,
            review,
        )
        assert saved.search(source, "spring", 10, lambda: None)["hits"] == []
        put()
        with pytest.raises(InvalidBuild):
            builder.finish(advance, batch, builder.compute(batch))
        assert saved.state(source)["outdated"]
        cmd("cancel")
        assert len(saved.search(source, "spring", 10, lambda: None)["hits"]) == 1
        with pytest.raises(DBAPIError):
            with source.read() as db:
                db.execute(text("SELECT * FROM shelf.block"))
        cmd("create")
        with owner() as db:
            db.execute(text("UPDATE eks.corpus_grant SET can_import=false WHERE can_import"))
        with pytest.raises(AccessDenied):
            cmd("advance")
        with owner() as db:
            db.execute(text("UPDATE eks.corpus_grant SET can_read=false WHERE can_read"))
        with pytest.raises(AccessDenied):
            saved.search(source, "spring", 1, lambda: None)
        with pytest.raises(AccessDenied):
            saved.state(source)

    @pytest.mark.parametrize(
        "damage",
        [
            "DELETE FROM shelf.member WHERE id=:j",
            "UPDATE shelf.build SET model='old' WHERE id=:j",
            "UPDATE shelf.build SET recipe='old' WHERE id=:j",
            "UPDATE shelf.build SET state='failed' WHERE id=:j",
            "UPDATE shelf.member SET checksum='bad' WHERE id=:j",
            "UPDATE shelf.block SET payload='[]' WHERE ver IN (SELECT ver FROM shelf.member WHERE id=:j)",
        ],
    )
    def test_reject_corrupt_target(self, lab, damage):
        source, _, _, put, owner, cmd = lab
        for value in (b"first map", b"second map"):
            put(data=value)
            for op in ("create", "advance", "publish"):
                cmd(op)
        before = saved.state(source)
        with owner() as db:
            assert db.execute(text(damage), dict(j=UUID(before["previous"]))).rowcount == 1
        with pytest.raises(InvalidBuild):
            cmd("rollback")
        assert saved.state(source) == before
        assert saved.search(source, "second", 8, lambda: None)["hits"] == reference(
            source, "second", 8
        )

    def test_corrupt_prefix_and_obsolete_receipt(self, lab):
        source, builder, _, put, owner, cmd = lab
        put()
        cmd("create")
        cmd("advance")
        with owner() as db:
            db.execute(text("UPDATE shelf.member SET checksum=NULL"))
        with pytest.raises(InvalidBuild):
            cmd("publish")
        assert not saved.state(source)["active"]
        cmd("cancel")
        cmd("create")
        first = cmd("advance", execute=False)
        batch = builder.claim(first)
        cmd("pause")
        with pytest.raises(InvalidBuild):
            builder.finish(first, batch, builder.compute(batch))
        cmd("advance")
        cmd("publish")
        assert saved.state(source)["epoch"] == 1

    def test_resource_stop_and_partial_revocation(self, lab, monkeypatch):
        source, builder, _, put, owner, cmd = lab
        for i in range(9):
            put(f"Station{i}.txt")
        cmd("create")
        cmd("advance")
        previous = saved.state(source)
        assert previous["processed"] == 8

        def reserve():
            raise MemoryError

        with monkeypatch.context() as patch:
            patch.setattr(builder, "guard", reserve)
            with pytest.raises(MemoryError):
                cmd("advance")
        assert saved.state(source) == previous
        cmd("advance")
        cmd("publish")
        initial = saved.search(source, "spring", 10, lambda: None)
        assert len(initial["hits"]) == 9
        removed = initial["hits"][0]["document_id"]
        with owner() as db:
            db.execute(
                text(
                    "UPDATE eks.document SET tombstoned_at=clock_timestamp() WHERE document_id=:d"
                ),
                dict(d=removed),
            )
        after = saved.search(source, "spring", 3, lambda: None)
        assert after["hits"] == initial["hits"][1:4] and after["stale"]
        with owner() as db:
            assert (
                db.scalar(
                    text("""
                SELECT count(*) FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid
                WHERE n.nspname='shelf' AND c.relrowsecurity AND c.relforcerowsecurity
            """)
                )
                == 5
            )
            db.execute(
                text("SELECT set_config('eks.corpus_id',:other,true)"), dict(other=str(uuid4()))
            )
            assert db.scalar(text("SELECT count(*) FROM shelf.block")) == 0

    def test_saved_signature_gate(self, lab, auth, tmp_path):
        import hmac
        import secrets
        import time

        from tools.workbench import Operator, operator_key

        source, _, _, put, _, cmd = lab
        put()
        key = operator_key(tmp_path, pair=True)
        session = secrets.token_bytes(32)
        raw = (
            cmd("create", execute=False)
            .model_copy(update={"issued": int(time.time() * 1000)})
            .model_dump_json()
            .encode()
        )
        for enabled in (False, True):
            operator = Operator(auth, tmp_path, lambda: None, saved=enabled)
            signature = hmac.digest(
                key, (operator.instance + session.hex() + ".").encode() + raw, "sha256"
            )
            with pytest.raises(AccessDenied):
                operator.submit(session, bytes(32), raw)
            if not enabled:
                with pytest.raises(AccessDenied):
                    operator.submit(session, signature, raw)
                assert saved.state(source)["serial"] == 0
                continue
            assert operator.submit(session, signature, raw)["status"] == "recorded"
            with pytest.raises(AccessDenied):
                operator.submit(session, signature, raw)
            assert saved.state(source)["serial"] == 1


def test_identical_hash_buckets_and_tiny_capacity(tmp_path):
    from experiments.workbench.saved_capacity import measure, original

    doc = Document(
        uuid4(),
        uuid4(),
        "fixture",
        ("orchard Spring 周期 春の庭園 🌱 " * 13) + " ".join(f"term{i}" for i in range(470)),
    )
    assert original(doc) == saved.blocks(doc)
    result = measure(tmp_path, 100, 1, False)
    assert result["complete"] and result["recomputed"] == 1 and result["resumed"] == 92
