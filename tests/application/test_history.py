"""No history access by default. Integration is restricted to disposable CI."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_saved import lab as lab

from eks import history, saved
from eks.authorization import AccessDenied
from eks.indexing import InvalidBuild
from eks.services import CorpusService, DocumentService, StaleFile
from eks.web import Timeline
from tools.history_restore import restore
from tools.workbench import Restore


def test_unicode_stats():
    d = history.difference("🌿新é", "🌿茶é")
    assert d == dict(added=1, removed=1, changes=[dict(left=[1, 2], right=[1, 2])])
    assert history.difference("", "🌱")["added"] == 1


def permit(db, source, doc, write):
    return db.scalar(
        text("""
        INSERT INTO library.history_grant(tenant_id,corpus_id,principal_id,document_id,through_revision,policy,allow_restore)
        SELECT tenant_id,:c,:p,document_id,current_revision,library.file_guard(),:writes
        FROM eks.document WHERE document_id=:d
        RETURNING permit
    """),
        dict(c=source.corpus, p=source.actor.principal_id, d=doc, writes=write),
    )


def prepare(lab, write=True):
    source, _, _, put, owner, _ = lab
    put(data="🌱 alpha <script> ".encode() + b"a" * 1300)
    prior = source.load(source.stamp())[0]
    put(data="🌱 beta".encode())
    current = source.load(source.stamp())[0]
    q = Timeline(document=current.document, expected=current.version)
    with pytest.raises(AccessDenied):
        history.view(source, q, lambda: None)
    with owner() as db:
        ticket = permit(db, source, current.document, write)
    response = history.view(source, q, lambda: None)
    assert [r["revision"] for r in response["versions"]] == [2, 1]
    command = Restore(
        action="restore",
        corpus=source.corpus,
        document=q.document,
        issued=1,
        nonce=uuid4(),
        expected=q.expected,
        target=prior.version,
        confirm=prior.version,
        guard=response["versions"][0]["guard"],
        permit=UUID(str(ticket)),
    )
    return command, q.model_copy(
        update=dict(permit=ticket, left=prior.version, right=current.version)
    )


@pytest.mark.postgres
@pytest.mark.skipif(os.getenv("GITHUB_ACTIONS") != "true", reason="Disposable CI only")
class TestHistory:
    def test_history_and_restore(self, lab, auth):
        source, _, files, _, _, cmd = lab
        command, q = prepare(lab)
        info = history.view(source, q, lambda: None)
        assert info["removed"] and "<script>" in info["left"]["text"]
        assert len(info["left"]["text"]) == 1200
        tail = history.view(source, q.model_copy(update={"start": 1200}), lambda: None)
        assert tail["left"]["text"] and not tail["right"]["text"]
        with pytest.raises(AccessDenied):
            DocumentService(auth).original(source.actor, source.corpus, q.document, q.left)
        with pytest.raises(DBAPIError):
            with source.read() as db:
                db.execute(text("SELECT * FROM library.history_grant"))
        for action in ("create", "advance", "publish", "create", "advance"):
            cmd(action)
        pending = cmd("publish", execute=False)
        result = restore(auth, source.actor, files, command, lambda: None)
        assert result == dict(status="saved", revision=3)
        fresh = source.load(source.stamp())[0]
        assert fresh.version not in (q.left, q.right)
        assert fresh.body == info["left"]["text"] + tail["left"]["text"]
        assert saved.state(source)["coverage"] == 0
        with pytest.raises(InvalidBuild):
            lab[1].execute(pending)
        with pytest.raises(AccessDenied):
            history.view(source, q, lambda: None)
        with pytest.raises(AccessDenied):
            restore(auth, source.actor, files, command, lambda: None)

    @pytest.mark.parametrize(
        "fault",
        [
            "read_only",
            "permit",
            "other",
            "cancel",
            "revoked",
            "corrupt",
            "gone",
            "reattach",
            "superseded",
            "late",
        ],
    )
    def test_denied(self, lab, auth, fault):
        source, _, files, put, owner, _ = lab
        op, q = prepare(lab, fault != "read_only")
        if fault in ("corrupt", "gone", "revoked"):
            with owner() as db:
                db.execute(
                    text(
                        {
                            "corrupt": "UPDATE library.original SET payload=convert_to('changed','UTF8') WHERE revision=1",
                            "gone": "DELETE FROM library.original WHERE revision=1",
                            "revoked": "DELETE FROM library.history_grant",
                        }[fault]
                    )
                )
        if fault == "reattach":
            CorpusService(auth).remove_file(
                files.actor,
                source.actor,
                source.corpus,
                files.source,
                q.document,
                q.expected,
                op.guard,
            )
            put(data="🌱 beta".encode())
        if fault == "superseded":
            put(data=b"third version")
        if fault == "cancel":
            op = op.model_copy(update={"confirm": uuid4()})
        if fault == "permit":
            op = op.model_copy(update={"permit": uuid4()})
        if fault == "other":
            put("folder/Atlas.txt")
            op = op.model_copy(
                update={
                    "document": next(
                        d.document for d in source.load(source.stamp()) if d.document != q.document
                    )
                }
            )
        calls = []

        def guard():
            calls.append(True)
            if fault == "late" and len(calls) == 3:
                with owner() as db:
                    db.execute(text("DELETE FROM library.history_grant"))

        with pytest.raises((AccessDenied, StaleFile)):
            restore(auth, source.actor, files, op, guard)
        if fault in ("revoked", "late", "superseded", "reattach"):
            with pytest.raises(AccessDenied):
                history.view(source, q, lambda: None)

    def test_competing_windows(self, lab, auth):
        source, _, files, _, _, _ = lab
        op, _ = prepare(lab)

        def attempt():
            try:
                return restore(auth, source.actor, files, op, lambda: None)["revision"]
            except (AccessDenied, StaleFile):
                return 0

        with ThreadPoolExecutor(2) as pool:
            workers = [pool.submit(attempt) for _ in range(2)]
            assert sorted(f.result() for f in workers) == [0, 3]

    def test_publish_during_reviewed_restore(self, lab, auth):
        from threading import Event

        source, _, files, _, _, cmd = lab
        op, q = prepare(lab)
        cmd("create")
        cmd("advance")
        checked = Event()
        release = Event()
        calls = 0

        def gate():
            nonlocal calls
            calls += 1
            if calls == 3:
                checked.set()
                assert release.wait(timeout=10)

        with ThreadPoolExecutor(1) as pool:
            attempt = pool.submit(restore, auth, source.actor, files, op, gate)
            try:
                assert checked.wait(timeout=10)
                cmd("publish")
                before = saved.state(source)
                assert before["coverage"] == 1
            finally:
                release.set()
            assert attempt.result(timeout=10)["revision"] == 3
        after = saved.state(source)
        assert after["epoch"] == before["epoch"] and after["active"] == before["active"]
        assert after["coverage"] == 0 and after["stale"]
        assert not saved.search(source, "beta", 1, lambda: None)["hits"]
        with pytest.raises(AccessDenied):
            history.view(source, q, lambda: None)
