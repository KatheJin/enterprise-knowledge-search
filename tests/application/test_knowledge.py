"""Synthetic local roots and isolated PostgreSQL workspaces only."""

import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from eks.api import create_app
from eks.authorization import AccessDenied
from eks.file_input import FileRejected, LocalFile
from eks.knowledge import enable, importer, publish
from eks.local_library import manage, private_reader
from eks.search import Request, SearchService
from eks.services import WriteRejected
from eks.web import WebProfile, digest
from tools.knowledge import batch, read_local, selection
from tools.sample_docs import examples

pytestmark = pytest.mark.postgres


def guard():
    pass


@pytest.fixture
def kb(tmp_path, project_db):
    corpus = manage(project_db, tmp_path, "Orchard")
    return private_reader(tmp_path, corpus), enable(project_db, tmp_path, corpus)


def counts(db):
    return [
        db.scalar(text(f"SELECT count(*) FROM {table}"))
        for table in (
            "eks.document",
            "eks.document_version",
            "eks.import_observation",
            "library.original",
        )
    ]


def test_retries_and_restoration(kb, auth, as_owner, tmp_path, documents):
    a, files = kb
    assert enable(auth.settings, tmp_path, a.corpus) == importer(tmp_path, a.corpus) == files
    for raw, revision, status in (
        (b"apple", 1, "saved"),
        (b"apple", 1, "unchanged"),
        (b"plum", 2, "saved"),
        (b"apple", 3, "saved"),
    ):
        report = files.put(auth, LocalFile("tree.txt", raw), guard)
        assert (report["revision"], report["status"]) == (revision, status)
        with as_owner(a.actor.tenant_id) as db:
            assert counts(db) == [1, revision, revision, revision]
            doc = db.scalar(text("SELECT document_id FROM eks.document"))
        version = documents.read(a.actor, a.corpus, doc)
        assert documents.original(a.actor, a.corpus, doc, version.version_id) == raw
    files.put(auth, LocalFile("other/tree.txt", raw), guard)
    with as_owner(a.actor.tenant_id) as db:
        assert counts(db) == [2, 4, 4, 4]


def test_concurrent_replay(kb, auth, as_owner):
    a, files = kb
    file = LocalFile("sample.md", b"Orchard")
    with ThreadPoolExecutor(max_workers=2) as pool:
        reports = list(pool.map(lambda _: files.put(auth, file, guard), range(2)))
    assert sorted(r["status"] for r in reports) == ["saved", "unchanged"]
    with as_owner(a.actor.tenant_id) as db:
        assert counts(db) == [1, 1, 1, 1]


def test_file_commit_guard(kb, writer, as_owner, auth):
    a, files = kb
    file = LocalFile("tree.txt", b"Orchard")
    item = file.canonical(file.parse(), files.source, files.release, a.corpus)
    with pytest.raises(WriteRejected):
        writer.ingest(files.actor, a.corpus, item)
    with pytest.raises(AccessDenied):
        writer.ingest(
            files.actor, a.corpus, item.model_copy(update={"raw_payload": b"wrong"}), original=True
        )
    with pytest.raises(AccessDenied):
        writer.ingest(a.actor, a.corpus, item, original=True)
    with pytest.raises(DBAPIError), auth.authorized(a.actor, a.corpus, "read") as db:
        db.execute(text("SELECT * FROM library.original"))
    with as_owner(a.actor.tenant_id) as db:
        assert counts(db) == [0] * 4
        assert not db.scalar(text("SELECT bool_or(can_manage) FROM eks.tenant_membership"))
        db.execute(text("UPDATE eks.corpus_grant SET can_import=false"))
    with pytest.raises(AccessDenied):
        files.put(auth, file, guard)


def test_no_restore_grants(kb, auth, tmp_path, as_owner):
    a, files = kb
    with as_owner(a.actor.tenant_id) as db:
        db.execute(text("UPDATE eks.corpus_grant SET can_import=false"))
    with pytest.raises(AccessDenied):
        enable(auth.settings, tmp_path, a.corpus)
    with pytest.raises(AccessDenied):
        publish(auth, tmp_path, a.corpus, guard)
    assert importer(tmp_path, a.corpus) == files


def test_batch_recovery_and_search(kb, auth, tmp_path, documents):
    a, files = kb
    root = tmp_path / "samples"
    root.mkdir()
    data = examples()
    for name, raw in data.items():
        (root / name).write_bytes(raw)
    bad = root / "extra.pdf"
    bad.write_bytes(b"broken")
    report = batch(auth, files, root, None, guard)
    assert report["status"] == "partial" and len(report["files"]) == 8
    assert batch(auth, files, root, ["extra.pdf", "missing.txt"], guard)["status"] == "failed"
    bad.write_bytes(data["Field guide.pdf"])
    assert batch(auth, files, root, ["extra.pdf"], guard)["status"] == "complete"
    assert publish(auth, tmp_path, a.corpus, guard)["documents"] == 8
    hits = SearchService(auth).search(a.actor, Request(a.corpus, "orchard")).hits
    assert len(hits) == 8
    for hit in hits:
        content = documents.original(a.actor, a.corpus, hit.document_id, hit.version_id)
        assert sha256(content).digest() == sha256((root / hit.source_locator).read_bytes()).digest()


def test_download_boundaries(kb, auth, tmp_path, as_owner, documents, space, corpora):
    a, files = kb
    file = LocalFile("sample.html", b"<p>Orchard</p><script>alert(0)</script>")
    files.put(auth, file, guard)
    with as_owner(a.actor.tenant_id) as db:
        doc = db.scalar(text("SELECT document_id FROM eks.document"))
    version = documents.read(a.actor, a.corpus, doc).version_id
    for actor, corpus in (
        (files.actor, a.corpus),
        (space.reader, space.corpus),
        (a.actor, uuid4()),
    ):
        with pytest.raises(AccessDenied):
            documents.original(actor, corpus, doc, version)
    with pytest.raises(AccessDenied):
        documents.original(a.actor, a.corpus, doc, uuid4())
    files.put(auth, LocalFile(file.relative, b"<p>new</p>"), guard)
    with pytest.raises(AccessDenied):
        documents.original(a.actor, a.corpus, doc, version)
    current = documents.read(a.actor, a.corpus, doc).version_id
    corpora.remove(files.actor, a.corpus, doc)
    with pytest.raises(AccessDenied):
        documents.original(a.actor, a.corpus, doc, current)


def test_corrupt_bytes_fail_closed(kb, auth, as_owner, documents):
    a, files = kb
    file = LocalFile("sample.md", b"Orchard")
    files.put(auth, file, guard)
    with as_owner(a.actor.tenant_id) as db:
        doc = db.scalar(text("UPDATE library.original SET payload='corrupt' RETURNING document_id"))
    version = documents.read(a.actor, a.corpus, doc).version_id
    with pytest.raises(AccessDenied):
        documents.original(a.actor, a.corpus, doc, version)
    with pytest.raises(WriteRejected):
        files.put(auth, file, guard)


def test_download_http_revocation(kb, auth, as_owner):
    a, files = kb
    raw = examples()["Field guide.pdf"]
    files.put(auth, LocalFile("sample.pdf", raw), guard)
    with as_owner(a.actor.tenant_id) as db:
        doc, version = db.execute(
            text("SELECT document_id,version_id FROM eks.document_version")
        ).one()
    secret = secrets.token_hex(32)
    app = create_app(auth.settings, web=WebProfile(digest(secret), (a,)))
    path = f"/api/v1/documents/{doc}"
    url = f"{path}/original?corpus={a.corpus}&version={version}"
    with TestClient(
        app, base_url=f"http://127.0.0.1:{auth.settings.api_port}", client=("127.0.0.1", 4040)
    ) as c:
        assert c.get(url).status_code == 401
        c.headers["Authorization"] = (
            "Bearer " + c.post("/api/v1/session", json=dict(password=secret)).json()["token"]
        )
        meta = c.get(f"{path}?corpus={a.corpus}").json()["file"]
        assert meta["positions"][1]["number"] == 2
        result = c.get(url)
        assert result.content == raw and result.headers["cache-control"] == "no-store"
        assert result.headers["content-disposition"].startswith("attachment;")
        assert result.headers["x-content-type-options"] == "nosniff"
        assert result.headers["content-type"] == "application/octet-stream"
        assert c.get(url + "&version=" + str(version)).status_code == 400
        with as_owner(a.actor.tenant_id) as db:
            db.execute(text("UPDATE eks.corpus_grant SET can_read=false"))
        assert c.get(url).status_code == 403


def test_selection_safety(tmp_path):
    root = tmp_path / "folder"
    root.mkdir()
    f = root / "a.txt"
    f.write_bytes(b"abc")
    for names in (
        ["../file.txt"],
        ["/other"],
        ["a.txt", "A.txt"],
        ["a.txt:other"],
        [str(n) + ".txt" for n in range(33)],
    ):
        with pytest.raises(FileRejected):
            selection(root, names)
    name, info = selection(root, None)[0]
    f.write_bytes(b"change")
    with pytest.raises(FileRejected):
        read_local(root, name, info)
    os.link(f, tmp_path / "alias")
    with pytest.raises(FileRejected):
        selection(root, None)


def test_symlink_or_junction(tmp_path):
    root = tmp_path / "folder"
    root.mkdir()
    target = tmp_path / "sibling"
    target.mkdir()
    (target / "sample.txt").write_bytes(b"outside")
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(root / "escape"))
    else:
        (root / "escape").symlink_to(target, target_is_directory=True)
    with pytest.raises(FileRejected):
        selection(root, None)
    with pytest.raises(FileRejected):
        selection(root, ["escape/sample.txt"])
