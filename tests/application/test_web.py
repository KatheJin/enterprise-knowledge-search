import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from eks.api import create_app
from eks.bm25 import PROFILE
from eks.bm25_index import BM25Index
from eks.indexing import IndexOperator
from eks.library import Assignment
from eks.search import FTS
from eks.web import WebProfile, digest

pytestmark = pytest.mark.postgres


@pytest.fixture
def client(project_db, space, writer):
    for i in range(3):
        writer.ingest(
            space.writer,
            space.corpus,
            space.item(external_id=str(i), body="River fox", language="en"),
        )
    op = IndexOperator(project_db, space.tenant, space.corpus)
    snap = op.capture()
    op.build(snap.generation)
    op.switch(snap.generation, 0)
    password = secrets.token_hex(32)
    web = WebProfile(digest(password), (Assignment(space.corpus, space.reader, "benchmark"),))
    app = create_app(project_db, web=web)
    with TestClient(
        app, base_url=f"http://127.0.0.1:{project_db.api_port}", client=("127.0.0.1", 4000)
    ) as c:
        c.password = password
        yield c


def login(c):
    r = c.post("/api/v1/session", json={"password": c.password})
    assert r.status_code == 200
    c.headers["Authorization"] = "Bearer " + r.json()["token"]


def test_authentication_and_origin(client, space, monkeypatch):
    c = client
    for path in (
        "/corpora",
        "/corpora/" + str(space.corpus),
        "/corpora/" + str(space.corpus) + "/index-status",
        f"/documents/{uuid4()}?corpus={space.corpus}",
    ):
        assert c.get("/api/v1" + path).status_code == 401
    req = dict(corpus=str(space.corpus), query="fox")
    assert c.post("/api/v1/search", json=req).status_code == 401
    assert c.post("/api/v1/session", json={"password": "invalid"}).status_code == 401
    for headers in (
        {"Origin": "https://example.invalid"},
        {"Host": "example.invalid"},
        {"sec-fetch-site": "cross-site"},
    ):
        r = c.post("/api/v1/session", headers=headers, json={"password": c.password})
        assert r.status_code == 403 and "access-control-allow-origin" not in r.headers
    assert c.post("/api/v1/session", content="text").status_code == 400
    assert c.post("/api/v1/session", json={"password": "x" * 34000}).status_code == 400
    login(c)
    assert c.delete("/api/v1/session").status_code == 200
    assert c.get("/api/v1/corpora").status_code == 401
    login(c)
    monkeypatch.setattr("eks.web.monotonic", lambda: 10**15)
    assert c.get("/api/v1/corpora").status_code == 401


def test_authorized_flow_and_revocation(client, space, manager):
    login(client)
    root = "/api/v1"
    path = f"{root}/corpora/{space.corpus}"
    status = client.get(path + "/index-status").json()
    assert status["documents"] == status["covered"] == 3
    assert client.get(root + "/corpora").json() == [status]
    assert client.get(path).json() == status
    req = dict(corpus=str(space.corpus), query="river", top_k=1, language="en")
    first = client.post(root + "/search", json=req).json()
    hit = first["hits"][0]
    assert "external_id" not in hit and hit["title"] is None
    doc = f"{root}/documents/{hit['document_id']}?corpus={space.corpus}"
    assert client.get(doc).json()["body"] == "River fox"
    page = req | dict(cursor=first["cursor"])
    assert client.post(root + "/search", json=page).json()["hits"][0] != hit
    assert client.post(root + "/search", json=req | dict(language="zh")).json()["hits"] == []
    manager.set_grant(
        space.manager, space.corpus, space.reader.principal_id, read=False, write=False
    )
    assert client.get(root + "/corpora").json() == []
    for p in (doc, path, path + "/index-status"):
        assert client.get(p).status_code == 403
    for q in (req, page):
        assert client.post(root + "/search", json=q).status_code == 403


def test_cross_scope_and_validation_redaction(client, space, make_space, writer, caplog):
    login(client)
    other = make_space()
    private = writer.ingest(other.writer, other.corpus, other.item())
    req = dict(corpus=str(space.corpus), query="fox")
    url = "/api/v1/search"
    for outside in (space.other, other.corpus):
        assert client.post(url, json=req | dict(corpus=str(outside))).status_code == 403
        assert client.get(f"/api/v1/corpora/{outside}").status_code == 403
    assert (
        client.get(f"/api/v1/documents/{private.document_id}?corpus={space.corpus}").status_code
        == 403
    )
    marker = "sensitive-canary"
    for fields in (
        dict(tenant_id=marker),
        dict(principal_id=marker),
        dict(top_k=True),
        dict(top_k=51),
        dict(query=marker + "\0"),
        dict(query=marker * 200),
        dict(cursor=marker),
        dict(source=marker),
    ):
        r = client.post(url, json=req | fields)
        assert r.status_code == 422
        assert r.headers["cache-control"] == "no-store"
        for secret in (
            marker,
            client.password,
            space.reader.binding.get_secret_value(),
            "River fox",
            "postgresql",
        ):
            assert secret not in r.text + caplog.text
    assert client.get("/api/v1/corpora?principal_id=x").status_code == 400


def test_session_rate_limit(client):
    for _ in range(10):
        assert client.post("/api/v1/session", json={"password": "wrong"}).status_code == 401
    assert client.post("/api/v1/session", json={"password": "wrong"}).status_code == 429


def test_profile_discovery_authorization_and_cursor_isolation(
    client, project_db, space, manager, writer
):
    url = "/api/v1/search"
    profiles = f"/api/v1/corpora/{space.corpus}/profiles"
    query = dict(corpus=str(space.corpus), query="fox", top_k=1)
    bm = query | dict(profile=PROFILE)
    assert client.get(profiles).status_code == 401
    assert client.post(url, json=bm).status_code == 401
    login(client)
    assert client.get(profiles).json() == [FTS]
    assert client.post(url, json=bm).status_code == 403
    op = BM25Index(project_db, space.tenant, space.corpus)
    build = op.capture()
    op.build(build.generation)
    op.switch(build.generation, build.epoch)
    assert client.get(profiles).json() == [FTS, PROFILE]
    assert client.get(f"/api/v1/corpora/{uuid4()}/profiles").status_code == 403
    assert client.post(url, json=bm | dict(corpus=str(space.other))).status_code == 403
    for bad in (None, False, "unregistered", ["sensitive-canary"]):
        rejected = client.post(url, json=query | dict(profile=bad))
        assert rejected.status_code == 422 and "sensitive-canary" not in rejected.text
    default = client.post(url, json=query).json()
    assert (
        default["profile"] == FTS
        and default == client.post(url, json=query | dict(profile=FTS)).json()
    )
    first = client.post(url, json=bm).json()
    assert first["profile"] == PROFILE and first["cursor"] and default["cursor"]
    assert "external_id" not in first["hits"][0]
    next_request = bm | dict(cursor=first["cursor"])
    assert client.post(url, json=next_request).json()["hits"] != first["hits"]
    for req, token in ((bm, default["cursor"]), (query, first["cursor"]), (bm, "tampered")):
        assert client.post(url, json=req | dict(cursor=token)).status_code == 422
    assert client.post(url, json=bm | dict(language="zh")).json()["hits"] == []
    writer.ingest(space.writer, space.corpus, space.item(external_id="added", body="more fox"))
    assert client.get(profiles).json() == [FTS]
    assert client.post(url, json=bm).status_code == 403
    manager.set_grant(
        space.manager, space.corpus, space.reader.principal_id, read=False, write=False
    )
    assert client.get(profiles).status_code == 403
    assert client.post(url, json=next_request).status_code == 403


def test_client_assets_do_not_include_private_paths(client):
    from eks.settings import ROOT

    for path in (
        "/assets/.env",
        "/assets/%2e%2e/.eks-bindings/web_login",
        "/.eks-bindings/web_login",
    ):
        assert client.get(path).status_code == 404
    response = client.get("/")
    assert response.status_code == (200 if (ROOT / "web/dist/main.js").is_file() else 404)
    if response.status_code == 200:
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert "/assets/main.js" in response.text and client.password not in response.text
        for ext in ("js", "css"):
            asset = client.get("/assets/main." + ext)
            assert asset.status_code == 200 and client.password not in asset.text
