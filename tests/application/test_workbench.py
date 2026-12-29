"""Prove that the optional companion adds no implicit workspace authority."""

import base64
import hmac
import json
import secrets
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from eks.api import create_app
from eks.authorization import AccessDenied
from eks.benchmark import IMPORTER, Benchmark, ProvisioningError
from eks.bridge import MAX_MESSAGE
from eks.library import Library
from eks.local_library import private_reader, profile
from eks.web import WebProfile, digest
from tools.workbench import Operator, operator_key


@pytest.fixture
def setup(auth, tmp_path):
    key = operator_key(tmp_path, pair=True)
    assert operator_key(tmp_path, pair=True) == key
    op = Operator(auth, tmp_path, lambda: None)
    return op, key


def envelope(action, **extra):
    return json.dumps(
        dict(action=action, nonce=str(uuid4()), issued=int(time.time() * 1000)) | extra
    ).encode()


def sign(key, challenge, body):
    return hmac.digest(key, (challenge + ".").encode() + body, "sha256")


pytestmark = pytest.mark.postgres


def test_separate_keys(setup, tmp_path):
    _, key = setup
    (tmp_path / "web_login").write_bytes(key)
    with pytest.raises(AccessDenied):
        operator_key(tmp_path)


def test_personal_install_without_benchmark(tmp_path, project_db, monkeypatch):
    from eks.settings import Settings
    from tools import pair

    folder = tmp_path / "bindings"
    login = folder / "web_login"
    dev = Settings(
        environment="development", db_port=project_db.db_port, api_port=project_db.api_port
    )
    monkeypatch.setattr("eks.local_library.BINDINGS", folder)
    monkeypatch.setattr("eks.web.LOGIN", login)
    monkeypatch.setattr(pair, "LOGIN", login)
    monkeypatch.setattr(pair, "Settings", lambda: dev)
    assert pair.main() == 0 and profile(dev) == ()
    web_key = login.read_bytes()
    identifier = uuid4()
    (folder / ("kb_" + identifier.hex)).write_text(secrets.token_hex(32), encoding="ascii")
    assert [a.corpus for a in profile(dev)] == [identifier]
    bench = Benchmark(uuid4(), folder)
    with pytest.raises(ProvisioningError):
        bench.credentials(existing=True)
    assert not (folder / IMPORTER).exists()
    assert len(bench.credentials(existing=False)) == 3
    assert len(profile(dev)) == 3 and login.read_bytes() == web_key


def test_partial_benchmark_does_not_bootstrap(tmp_path, project_db, monkeypatch):
    monkeypatch.setattr("eks.local_library.BINDINGS", tmp_path)
    (tmp_path / IMPORTER).write_text(secrets.token_hex(32), encoding="ascii")
    with pytest.raises(ProvisioningError):
        profile(project_db.model_copy(update={"environment": "development"}))
    with pytest.raises(ProvisioningError):
        Benchmark(uuid4(), tmp_path).credentials(existing=False)
    assert len(list(tmp_path.iterdir())) == 1


def test_binding_and_replay(setup):
    op, key = setup
    session = secrets.token_bytes(32)
    challenge = op.instance + session.hex()
    body = envelope("unlock")
    proof = sign(key, challenge, body)
    for token, raw in ((session, body + b" "), (secrets.token_bytes(32), body)):
        with pytest.raises(AccessDenied):
            op.submit(token, proof, raw)
    assert op.submit(session, proof, body) == {"status": "unlocked"}
    with pytest.raises(AccessDenied):
        op.submit(session, proof, body)
    for raw in [
        envelope("unlock", issued=0),
        envelope("unlock", issued=10**15),
        b"0" * (MAX_MESSAGE + 1),
        envelope("create", name="Project", principal=str(uuid4())),
        envelope("destroy"),
    ]:
        with pytest.raises((AccessDenied, ValueError)):
            op.submit(session, sign(key, challenge, raw), raw)


def test_management_boundaries(setup, auth, tmp_path, as_owner, space):
    op, key = setup
    token = secrets.token_bytes(32)

    def call(action, **data):
        body = envelope(action, **data)
        return op.submit(token, sign(key, op.instance + token.hex(), body), body)

    from uuid import UUID

    c = call("create", name="Private")["corpus"]
    a = private_reader(tmp_path, UUID(c))
    raw = base64.b64encode(b"Orchard").decode()
    guard = Library(auth, (a,)).review(UUID(c), ["a.txt"])["guard"]

    def upload(name, corpus=c):
        return call("upload", corpus=corpus, name=name, data=raw, guard=guard)

    for name in ("../file.txt", "a/b.txt", "C:/data.txt"):
        with pytest.raises(AccessDenied):
            upload(name)
    assert upload("a\\b.txt")["status"] == "failed"
    assert upload("a.bad")["error"] == "unsupported"
    with pytest.raises(ValueError):
        upload("a.txt", str(space.corpus))
    with pytest.raises(ValueError):
        call("publish", corpus=str(space.corpus))
    assert upload("a.txt")["status"] == "saved"
    assert upload("a.txt")["status"] == "unchanged"
    assert call("publish", corpus=c)["documents"] == 1
    with as_owner(a.actor.tenant_id) as db:
        db.execute(text("UPDATE eks.corpus_grant SET can_read=false"))
    with pytest.raises(AccessDenied):
        upload("b.txt")
    with pytest.raises(AccessDenied):
        call("publish", corpus=c)


@pytest.mark.parametrize("active", [False, True])
def test_optional_web_operator(auth, setup, active):
    op, key = setup
    password = secrets.token_hex(32)
    web = WebProfile(digest(password), (), op if active else None)
    app = create_app(auth.settings, web=web)
    host = f"http://127.0.0.1:{auth.settings.api_port}"
    url = "/api/v1/workspace"
    with TestClient(app, base_url=host, client=("127.0.0.1", 4040)) as client:
        data = client.post("/api/v1/session", json={"password": password}).json()
        body = envelope("unlock")
        headers = {"Origin": host, "Content-Type": "application/json"}
        if not active:
            assert "challenge" not in data
            assert client.post(url, headers=headers, content=body).status_code == 404
            return
        assert client.post(url, content=body, headers=headers).status_code == 401
        headers["Authorization"] = "Bearer " + data["token"]

        def call(message, changed=None):
            return client.post(url, headers=headers | (changed or {}), content=message)

        assert call(body).status_code == 403
        proof = sign(key, data["challenge"], body).hex()
        headers["X-EKS-Proof"] = sign(password.encode(), data["challenge"], body).hex()
        assert call(body).status_code == 403
        headers["X-EKS-Proof"] = proof
        assert call(body, {"Origin": "https://example.invalid"}).status_code == 403
        assert call(body, {"Origin": ""}).status_code == 403
        assert (
            client.post(
                url, headers={k: v for k, v in headers.items() if k != "Origin"}, content=body
            ).status_code
            == 400
        )
        assert call(body, {"Content-Encoding": "gzip"}).status_code == 400
        assert call(body, {"Content-Length": str(MAX_MESSAGE + 1)}).status_code == 400
        assert call(body + b" ").status_code == 403
        assert call(body).json() == {"status": "unlocked"}
        assert call(body).status_code == 403
        assert client.delete("/api/v1/session", headers=headers).status_code == 200
        assert call(body).status_code == 401
