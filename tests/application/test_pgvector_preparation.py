"""No real dependency setup, Docker commands, workers or database connections."""

import json
from itertools import count
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_pgvector_linux_resources import tick

from experiments.pgvector import fixtures, preflight
from experiments.pgvector import linux_ci as ci
from experiments.pgvector import linux_engine as engine
from experiments.pgvector import linux_resources as lr
from experiments.pgvector.contract import Rejected


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    server = dict(
        Os="linux", Arch="amd64", MinAPIVersion="1.24", ApiVersion="1.47", Version="28.0.0"
    )

    def command(action, *args, **kwargs):
        if action == "version":
            assert args == ("--format", "{{json .Server}}")
            return json.dumps(server)
        return {"info": "/var/lib/docker 2", "compose": "2.38.2"}[action]

    run = Mock(root=tmp_path)
    calls = Mock()
    calls.create.return_value = {
        "container": "a" * 64,
        "engine": ("28.0.0", "2.38.2", "1.24", "1.47"),
        "socket": (1, 2),
    }
    monkeypatch.setattr(ci, "current", lambda: run)
    monkeypatch.setattr(ci, "runner", Mock())
    monkeypatch.setattr(ci.linux_client, "clean", Mock())
    monkeypatch.setattr(ci.linux_client, "bind_client", Mock())
    monkeypatch.setattr(ci.linux_docker, "endpoint", lambda: (1, 2))
    monkeypatch.setattr(preflight, "install", lambda check: calls.prepare(tmp_path, check))
    monkeypatch.setattr(engine, "acquire", calls.acquire)
    monkeypatch.setattr(ci.linux_docker, "command", command)
    monkeypatch.setattr(engine, "command", command)
    monkeypatch.setattr(engine, "create", calls.create)
    monkeypatch.setattr(engine.LinuxStart, "boot", calls.boot)
    monkeypatch.setattr(fixtures, "generate", calls.worker)
    ticks = count(1)
    guard = lr.Guard(Mock())

    def read(mode, *_):
        row = tick(next(ticks), mode)
        if mode == "precheck":
            row["docker"] = dict(total_bytes=2048 * lr.MIB, used_bytes=0)
        return row

    monkeypatch.setattr(lr, "measure", read)
    monkeypatch.setattr(lr, "time", SimpleNamespace(monotonic_ns=lambda: guard.rows[-1]["ns"]))
    return SimpleNamespace(guard=guard, calls=calls, server=server, root=tmp_path)


def proceed(p):
    p.calls.create.return_value["engine"] = (p.server.get("Version"), "2.38.2", "1.24", "1.47")
    start, record, _ = ci.perform({}, p.calls.approve, p.guard)
    start.boot(record, p.guard)


@pytest.mark.parametrize("fault", ["latched", "stale", "empty", "stopped"])
def test_no_setup_after_failure(pipeline, fault):
    p = pipeline
    with pytest.raises(Rejected, match="stale_or_failed"), p.guard:
        if fault == "latched":
            p.guard.failed.set()
        elif fault == "stale":
            lr.time.monotonic_ns = lambda: p.guard.rows[-1]["ns"] + lr.TTL
        elif fault == "empty":
            p.guard.rows.clear()
        else:
            p.guard.stop.set()
            p.guard.thread.join(2)
        proceed(p)
    assert p.guard.failed.is_set()
    assert p.calls.prepare.call_count == 0
    p.calls.worker.assert_not_called()
    p.calls.create.assert_not_called()
    p.calls.boot.assert_not_called()


@pytest.mark.parametrize(
    "version",
    [
        "27.5.1",
        "28.0.0-rc.1",
        "28.0.0+vendor",
        "28.0.4-ce",
        "28.0.0rc1",
        " 28.0.0",
        "028.0.0",
        "28.0",
        "28.0.0.0",
        "v28.0.4",
        "bad",
        28,
        True,
        None,
    ],
)
def test_engine_release_rejection(pipeline, version):
    p = pipeline
    if version is None:
        del p.server["Version"]
    else:
        p.server["Version"] = version
    with pytest.raises(Rejected, match="engine_version"):
        engine.check_engine()
    with pytest.raises(Rejected, match="engine_version"), p.guard:
        proceed(p)
    p.calls.prepare.assert_not_called()
    p.calls.worker.assert_not_called()
    p.calls.create.assert_not_called()
    p.calls.boot.assert_not_called()


@pytest.mark.parametrize(
    "key,value",
    [("MinAPIVersion", "1.48"), ("ApiVersion", "1.46"), ("Os", "windows"), ("Arch", "arm64")],
)
def test_independent_engine_conditions(pipeline, key, value):
    p = pipeline
    p.server.update(Version="28.0.4")
    p.server[key] = value
    with pytest.raises(Rejected, match="engine_api"), p.guard:
        proceed(p)
    p.calls.prepare.assert_not_called()
    p.calls.worker.assert_not_called()
    p.calls.create.assert_not_called()
    p.calls.boot.assert_not_called()


def test_failure_in_first_step_latches(pipeline):
    p = pipeline

    def prepare(root, check):
        assert root == p.root
        check()
        p.calls.first()
        p.guard.failed.set()
        # A fresh, ample sample cannot unlock a previous failure.
        p.guard.rows[-1]["available_kib"] = 8192 * 1024
        check()
        p.calls.second()

    p.calls.prepare.side_effect = prepare
    with pytest.raises(Rejected, match="stale_or_failed"), p.guard:
        proceed(p)
    p.calls.first.assert_called_once()
    p.calls.second.assert_not_called()
    p.calls.worker.assert_not_called()
    p.calls.create.assert_not_called()
    p.calls.boot.assert_not_called()
    assert p.guard.failed.is_set()


@pytest.mark.parametrize(
    "boundary,expected",
    [("prepare", (1, 0, 0, 0)), ("worker", (1, 1, 0, 0)), ("create", (1, 1, 1, 0))],
)
def test_late_failure_stops_pipeline(pipeline, boundary, expected):
    p = pipeline

    def fail(*args, **kwargs):
        p.guard.failed.set()
        return {"container": "a" * 64}

    getattr(p.calls, boundary).side_effect = fail
    with pytest.raises(Rejected, match="stale_or_failed"), p.guard:
        proceed(p)
    assert (
        tuple(getattr(p.calls, k).call_count for k in ("prepare", "worker", "create", "boot"))
        == expected
    )


@pytest.mark.parametrize("release", ["28.0.0", "28.0.4", "29.1.0", "100.0.0"])
def test_normal_order(pipeline, release):
    p = pipeline
    p.server["Version"] = release

    def prepare(root, check):
        assert root == p.root
        check()
        p.calls.first()
        check()
        p.calls.second()
        check()

    p.calls.prepare.side_effect = prepare
    assert engine.check_engine() == (release, "2.38.2")
    with p.guard:
        proceed(p)
    assert [entry[0] for entry in p.calls.mock_calls] == [
        "prepare",
        "first",
        "second",
        "worker",
        "approve",
        "acquire",
        "approve",
        "create",
        "boot",
    ]
    p.calls.worker.assert_called_once_with(p.guard.check, digest_only=True)


def test_preparation_cannot_change_server(pipeline):
    p = pipeline
    p.calls.prepare.side_effect = lambda *_: p.server.update(Version="28.0.4")
    with pytest.raises(Rejected, match="engine_drift"), p.guard:
        proceed(p)
    p.calls.worker.assert_not_called()
    p.calls.create.assert_not_called()
    p.calls.boot.assert_not_called()
