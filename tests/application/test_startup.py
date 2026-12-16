"""Simulated faults never modify workstation resources or a project database."""

import asyncio
import subprocess
from types import SimpleNamespace

import pytest
import uvicorn
from sqlalchemy.exc import SQLAlchemyError

from eks import __main__ as cli
from eks import startup
from eks.database import EXPECTED_REVISION, RevisionMismatch
from tools import ingest_resources as budget
from tools import workbench


@pytest.fixture
def settings(monkeypatch):
    config = SimpleNamespace(database="eks_test", environment="test", db_port=5433, api_port=8001)
    for entry in (cli, workbench):
        monkeypatch.setattr(entry, "Settings", lambda: config)
        monkeypatch.setattr(entry, "serve", lambda *_a, **_k: pytest.fail("unexpected listener"))
    return config


@pytest.mark.parametrize("entry,argv", [(cli, ["--status", "--library"]), (workbench, ["serve"])])
@pytest.mark.parametrize(
    "failure,expected",
    [
        (RevisionMismatch, "revision mismatch"),
        (SQLAlchemyError, "PostgreSQL"),
        (RuntimeError, "identity"),
    ],
)
def test_preflight_failure(settings, monkeypatch, capsys, entry, argv, failure, expected):
    def offline(_):
        raise failure("sensitive-canary")

    monkeypatch.setattr(startup, "ready", offline)
    assert entry.main(argv) == 1
    out, err = capsys.readouterr()
    assert expected in err and "Ready" not in out and "sensitive-canary" not in err + out


def test_web_assets(settings, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(startup, "ROOT", tmp_path)
    monkeypatch.setattr(startup, "ready", lambda s: None)
    assert workbench.main(["serve"]) == 1
    assert "npm.cmd" in capsys.readouterr().err
    assert cli.main(["--status"]) == 0
    out = capsys.readouterr().out
    assert "missing" in out and "Ready" not in out and EXPECTED_REVISION in out


def test_port_reserved_once(capsys):
    with startup.listener(0) as sock:
        sock.listen()
        port = sock.getsockname()[1]
        assert sock.getsockname()[0] == "127.0.0.1"
        with pytest.raises(startup.StartupError, match="busy"):
            with startup.listener(port):
                pytest.fail("duplicate listener")
    assert "Ready" not in capsys.readouterr().out


@pytest.mark.parametrize("healthy", [True, False])
def test_no_early_announcement(monkeypatch, capsys, healthy):
    server = startup.LocalServer(uvicorn.Config("unused", port=8765))
    server.library = True

    async def bind(self, sockets=None):
        self.started = True

    def ready(port):
        assert server.started and port == 8765
        assert "Ready" not in capsys.readouterr().out
        return healthy

    monkeypatch.setattr(uvicorn.Server, "startup", bind)
    monkeypatch.setattr(startup, "probe", ready)
    asyncio.run(server.startup())
    message = capsys.readouterr().out
    assert ("Ready at http://127.0.0.1:8765/" in message) == healthy
    assert message.encode("cp932").decode("cp932") == message
    assert server.should_exit != healthy


@pytest.mark.parametrize("online,healthy", [(False, False), (True, False), (True, True)])
def test_local_engine(monkeypatch, capsys, online, healthy):
    def docker(*args):
        if args == ("context", "show"):
            return "desktop-linux"
        if args[:2] == ("context", "inspect"):
            return "npipe:////./pipe/dockerDesktopLinuxEngine"
        if "version" in args and not online:
            raise subprocess.CalledProcessError(1, "sensitive-canary")
        if "inspect" in args:
            state = "running healthy" if healthy else "exited unhealthy"
            return f"local {state} eks-foundation 536870912"
        if "port" in args:
            return "127.0.0.1:5433"
        return "engine"

    monkeypatch.setattr(budget, "docker", docker)
    monitor = budget.WindowsBudget.__new__(budget.WindowsBudget)
    monitor.verbose = True
    if healthy:
        monitor.inspect_project(5433)
        assert "healthy" in capsys.readouterr().err
    else:
        with pytest.raises(
            budget.ReserveReached, match="PostgreSQL" if online else "Docker"
        ) as error:
            monitor.inspect_project(5433)
        assert "sensitive-canary" not in str(error.value)


def test_status_does_not_wait(monkeypatch):
    monitor = budget.WindowsBudget.__new__(budget.WindowsBudget)
    monitor.output = {}
    monitor.wait = False
    monkeypatch.setattr(budget, "windows_memory", lambda: budget.GIB)
    monkeypatch.setattr(budget, "sleep", lambda _: pytest.fail("unexpected pause"))
    with pytest.raises(budget.ReserveReached, match="2048"):
        monitor.host()
