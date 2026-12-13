"""HTTP and configuration tests that need no running database."""

import json
import logging
import socket
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import eks.settings
from eks.api import create_app
from eks.settings import Settings


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    for key in ("EKS_DB_PORT", "EKS_API_PORT", "EKS_ENVIRONMENT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(eks.settings, "SECRETS", tmp_path)
    for key in ("test_runtime", "cluster_id"):
        (tmp_path / key).write_text("a" * 64)
    return tmp_path


def config(**kwargs):
    values = {"api_port": 8001, "db_port": 5433, "environment": "test"}
    return Settings(_env_file=None, **(values | kwargs))


def test_dotenv_and_environment_precedence(isolated, monkeypatch):
    env = isolated / ".env"
    env.write_text("EKS_ENVIRONMENT=development\nEKS_DB_PORT=5440\nEKS_API_PORT=8081\n")
    assert Settings(_env_file=env).database == "eks_dev"
    monkeypatch.setenv("EKS_ENVIRONMENT", "test")
    settings = Settings(_env_file=env)
    assert settings.database == "eks_test"
    assert settings.db_port == 5440
    assert "a" * 64 not in repr(settings.password("runtime"))


@pytest.mark.parametrize(
    "overrides",
    [
        {"environment": "production"},
        {"environment": "typo"},
        {"db_port": 5432},
        {"api_port": 8000},
        {"db_port": 9090},
        {"api_port": 3000},
        {"db_port": 8001},
        {"db_port": 65536},
        {"api_port": -1},
        {"database_url": "sensitive-value"},
    ],
)
def test_invalid_configuration(isolated, overrides):
    with pytest.raises(ValidationError) as exc:
        config(**overrides)
    assert "sensitive-value" not in str(exc.value)


def test_missing_fields_and_secrets_fail_closed(isolated, monkeypatch):
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
    with pytest.raises(ValueError, match="credential"):
        config(environment="development").password("runtime")
    monkeypatch.setenv("PGHOSTADDR", "127.0.0.2")
    with pytest.raises(ValidationError):
        config()


def test_offline_health_and_redaction(isolated, caplog):
    # A bound, non-listening loopback socket refuses real PostgreSQL connections.
    with socket.socket() as unavailable:
        unavailable.bind(("127.0.0.1", 0))
        settings = config(db_port=unavailable.getsockname()[1])
        caplog.set_level(logging.INFO, logger="eks.requests")
        with TestClient(create_app(settings)) as client:
            live = client.get("/health/live", headers={"X-Request-ID": "untrusted"})
            down = client.get("/health/ready?token=private-tag")
            unknown = client.get("/private-path")
        assert live.status_code == 200 and live.json() == {"status": "live"}
        assert down.status_code == 503 and down.json() == {"status": "not_ready"}
        assert unknown.status_code == 404
        records = [json.loads(r.getMessage()) for r in caplog.records if r.name == "eks.requests"]
        assert [r["status"] for r in records] == [200, 503, 404]
        ids = [UUID(response.headers["X-Request-ID"]).hex for response in (live, down, unknown)]
        assert len(set(ids)) == 3
        assert [r["request_id"] for r in records] == ids
        for sensitive in (
            "a" * 64,
            "private-tag",
            "untrusted",
            "private-path",
            "postgresql",
            "127.0.0.1",
            str(isolated),
        ):
            assert sensitive not in down.text + json.dumps(records)
