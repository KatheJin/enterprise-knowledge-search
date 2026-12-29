"""Exercise the signed path against new, isolated PostgreSQL workspaces only."""

import base64
import hmac
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from queue import Queue
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from eks.authorization import AccessDenied
from eks.bm25 import PROFILE
from eks.bm25_index import BM25Index
from eks.file_input import LocalFile
from eks.indexing import IndexOperator
from eks.knowledge import importer
from eks.library import Library
from eks.local_library import private_reader
from eks.search import InvalidPage, Request, SearchService
from tools.workbench import Operator, operator_key

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize("action", ["remove", "upload"])
def test_reader_revoked_while_waiting_for_reviewed_file(desk, auth, as_owner, monkeypatch, action):
    lib, a, send, upload = desk
    upload()
    row = lib.files(a.corpus, "", 1, None)["items"][0]
    pid = Queue()
    authorize = auth.authorized

    @contextmanager
    def admitted(actor, corpus, permission):
        with authorize(actor, corpus, permission) as db:
            if permission == "import":
                pid.put(db.scalar(text("SELECT pg_backend_pid()")))
            yield db

    def attempt():
        reviewed = dict(guard=row["guard"], expected=str(row["version_id"]))
        if action == "remove":
            return send("remove", document=str(row["document_id"]), confirm="unlink", **reviewed)
        return upload(data=b"pending", **reviewed)

    monkeypatch.setattr(auth, "authorized", admitted)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with as_owner(a.actor.tenant_id) as locker:
            locker.execute(text("SELECT 1 FROM eks.document FOR UPDATE"))
            pending = pool.submit(attempt)
            worker = pid.get(timeout=5)
            until = time.monotonic() + 3
            while not locker.scalar(
                text("SELECT pg_backend_pid()=ANY(pg_blocking_pids(:p))"), dict(p=worker)
            ):
                assert time.monotonic() < until and not pending.done()
            with as_owner(a.actor.tenant_id) as admin:
                admin.execute(text("UPDATE eks.corpus_grant SET can_read=false WHERE can_read"))
            assert not pending.done()
        with pytest.raises(AccessDenied):
            pending.result(timeout=6)
    with as_owner(a.actor.tenant_id) as db:
        assert db.scalar(text("SELECT active FROM eks.corpus_membership"))
        assert db.scalar(text("SELECT current_revision FROM eks.document")) == 1


def test_competing_edits_require_one_current_version(desk, auth, tmp_path):
    lib, a, send, upload = desk
    upload()
    entry = lib.files(a.corpus, "", 1, None)["items"][0]

    def replace(raw):
        # Separate operator instances also have separate replay windows.
        op = Operator(auth, tmp_path, lambda: None)
        token = secrets.token_bytes(32)
        body = json.dumps(
            dict(
                action="upload",
                corpus=str(a.corpus),
                nonce=str(uuid4()),
                issued=int(time.time() * 1000),
                expected=str(entry["version_id"]),
                guard=entry["guard"],
                name="sample.txt",
                data=base64.b64encode(raw).decode(),
            )
        ).encode()
        signature = hmac.digest(
            operator_key(tmp_path), (op.instance + token.hex() + ".").encode() + body, "sha256"
        )
        return op.submit(token, signature, body)["status"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(replace, [b"spring", b"summer"])) == ["failed", "saved"]
    assert lib.files(a.corpus, "", 1, None)["items"][0]["revision"] == 2


def test_publication_rejects_replaced_fts_snapshot(desk, monkeypatch):
    lib, a, send, upload = desk
    upload()
    send("publish")
    switch = BM25Index.switch

    def change(self, *args, **kwargs):
        assert send("publish")["epoch"] == 2
        return switch(self, *args, **kwargs)

    monkeypatch.setattr(BM25Index, "switch", change)
    assert send("publish_bm25")["status"] == "failed"
    assert lib.describe(a.corpus).bm_epoch == 0
    assert lib.describe(a.corpus).searchable


@pytest.fixture
def desk(auth, tmp_path):
    key = operator_key(tmp_path, pair=True)
    op = Operator(auth, tmp_path, lambda: None)
    session = secrets.token_bytes(32)

    def call(action, **values):
        raw = json.dumps(
            dict(action=action, nonce=str(uuid4()), issued=int(time.time() * 1000), **values)
        ).encode()
        proof = hmac.digest(key, (op.instance + session.hex() + ".").encode() + raw, "sha256")
        return op.submit(session, proof, raw)

    scope = UUID(call("create", name="Private")["corpus"])
    a = private_reader(tmp_path, scope)
    library = Library(auth, (a,))

    def send(action, **values):
        if action == "publish_bm25" and "fts_epoch" not in values:
            status = library.describe(scope)
            values.update(fts_epoch=status.epoch, bm_epoch=status.bm_epoch)
        return call(action, corpus=str(scope), **values)

    def upload(name="sample.txt", data=b"orchard", **values):
        if "guard" not in values:
            values["guard"] = library.review(scope, [name])["guard"]
        return send("upload", name=name, data=base64.b64encode(data).decode(), **values)

    return Library(auth, (a,)), a, send, upload


def test_publish_review_update_and_unlink(desk, auth, documents, as_owner):
    lib, a, send, upload = desk
    c = a.corpus

    def files():
        return lib.files(c, "", 1, None)

    assert not files()["items"]
    assert send("publish_bm25")["status"] == "failed"
    assert upload()["revision"] == 1
    assert upload()["status"] == "unchanged"
    old = files()["items"][0]
    assert not old["fts"] and not old["bm25"]
    assert lib.review(c, ["SAMPLE.txt", "absent.txt"])["items"] == [
        dict(version_id=old["version_id"], revision=1),
        None,
    ]
    with pytest.raises(InvalidPage):
        lib.review(c, ["café.txt", "Cafe\u0301.txt"])
    assert upload("second.txt")["status"] == "saved"
    assert send("publish")["epoch"] == 1
    assert lib.describe(c).can_build_bm25
    assert send("publish_bm25")["epoch"] == 1
    assert lib.describe(c).bm_state == "ready"
    assert all(x["fts"] and x["bm25"] for x in files()["items"])
    first = files()
    assert lib.files(c, "", 1, first["cursor"])["items"] != first["items"]
    with pytest.raises(InvalidPage):
        lib.files(c, "different", 1, first["cursor"])
    search = SearchService(auth)
    req = Request(c, "orchard", top_k=1)
    cursor = search.search(a.actor, req).cursor
    bm = Request(c, "orchard", profile=PROFILE)
    assert len(search.search(a.actor, bm).hits) == 2
    assert upload(data=b"changed")["error"] == "stale_version"
    assert upload(data=b"changed", expected=str(old["version_id"]))["revision"] == 2
    assert upload(data=b"other", expected=str(old["version_id"]))["error"] == "stale_version"
    assert lib.describe(c).covered == 1 and lib.describe(c).bm_state == "stale"
    assert send("publish_bm25")["status"] == "failed"
    assert len(search.search(a.actor, req).hits) == 1
    with pytest.raises(AccessDenied):
        search.search(a.actor, bm)
    with pytest.raises(InvalidPage):
        lib.files(c, "", 1, first["cursor"])
    with pytest.raises(AccessDenied):
        documents.original(a.actor, c, old["document_id"], old["version_id"])

    def remove(row):
        return send(
            "remove",
            document=str(row["document_id"]),
            expected=str(row["version_id"]),
            guard=row["guard"],
            confirm="unlink",
        )

    with pytest.raises(AccessDenied):
        remove(old)
    now = lib.files(c, "sample", 1, None)["items"][0]
    assert upload(expected=str(now["version_id"]))["revision"] == 3
    assert send("publish")["epoch"] == 2 and send("publish_bm25")["epoch"] == 2
    latest = lib.files(c, "sample", 1, None)["items"][0]
    assert remove(latest)["status"] == "removed"
    assert lib.describe(c).searchable and not lib.describe(c).fresh
    assert send("publish_bm25")["status"] == "failed"
    for action in (
        lambda: documents.read(a.actor, c, latest["document_id"]),
        lambda: documents.original(a.actor, c, latest["document_id"], latest["version_id"]),
    ):
        with pytest.raises(AccessDenied):
            action()
    with pytest.raises(InvalidPage):
        search.search(a.actor, req, cursor)
    op = IndexOperator(auth.settings, a.actor.tenant_id, c)
    prev = next(x for x in op.status() if x["previous"])
    op.switch(prev["generation_id"], 2, rollback=True)
    assert all(x.document_id != latest["document_id"] for x in search.search(a.actor, req).hits)
    assert upload()["status"] == "restored"
    assert upload()["revision"] == 3
    with pytest.raises(AccessDenied):
        remove(latest)
    assert (
        upload(data=b"late", expected=str(latest["version_id"]), guard=latest["guard"])["error"]
        == "stale_version"
    )
    while files()["items"]:
        item = files()["items"][0]
        remove(item)
    assert not lib.describe(c).searchable and not files()["items"]
    assert send("publish")["status"] == "failed"
    with as_owner(a.actor.tenant_id) as db:
        assert db.scalar(text("SELECT count(*) FROM library.original")) == 4


def test_subfolder_privacy_and_nonprivate_denial(desk, auth, tmp_path, space):
    lib, a, send, upload = desk
    c = a.corpus
    files = importer(tmp_path, c)
    files.put(auth, LocalFile("hidden/sub/report.txt", b"fruit"), lambda: None)
    row = lib.files(c, "REPORT", 5, None)["items"][0]
    assert not row["at_root"] and row["name"] == "report.txt" and "hidden" not in str(row)
    assert lib.review(c, ["report.txt"])["items"] == [None]
    assert upload("report.txt")["status"] == "saved"
    with pytest.raises(AccessDenied):
        lib.files(space.corpus, "", 10, None)
    with pytest.raises(AccessDenied):
        send(
            "remove",
            document=str(uuid4()),
            expected=str(row["version_id"]),
            guard=row["guard"],
            confirm="unlink",
        )


def test_intervening_publication_before_signed_command(desk):
    lib, a, send, upload = desk
    upload()
    one = send("publish")["epoch"]
    two = send("publish")["epoch"]
    assert send("publish_bm25", fts_epoch=one, bm_epoch=0)["status"] == "failed"
    assert send("publish_bm25", fts_epoch=two, bm_epoch=0)["status"] == "published"
    assert send("publish_bm25", fts_epoch=two, bm_epoch=0)["status"] == "failed"
    state = lib.describe(a.corpus)
    assert state.searchable and state.bm_epoch == 1


def test_revocation_at_switch_keeps_fts(desk, auth, as_owner, monkeypatch):
    lib, a, send, upload = desk
    upload()
    send("publish")
    switch = BM25Index.switch

    def revoke(self, *args, **kwargs):
        with as_owner(a.actor.tenant_id) as db:
            db.execute(text("UPDATE eks.corpus_grant SET can_import=false"))
        return switch(self, *args, **kwargs)

    monkeypatch.setattr(BM25Index, "switch", revoke)
    with pytest.raises(AccessDenied):
        send("publish_bm25")
    assert lib.describe(a.corpus).bm_epoch == 0
    assert SearchService(auth).search(a.actor, Request(a.corpus, "orchard")).hits
    with as_owner(a.actor.tenant_id) as db:
        db.execute(text("UPDATE eks.corpus_grant SET can_read=false"))
    with pytest.raises(AccessDenied):
        lib.files(a.corpus, "", 10, None)
    with pytest.raises(AccessDenied):
        lib.review(a.corpus, ["sample.txt"])
