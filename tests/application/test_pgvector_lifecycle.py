"""Offline fault injection for the retained lab. No service or subprocess access."""

import json
import subprocess
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from experiments.pgvector import cli
from experiments.pgvector.contract import Rejected

CID = "a" * 64
RECORD = {"container": CID, "network": "lab", "volume": "retained"}


class Engine:
    def __init__(self):
        self.state = dict(
            Running=False,
            OOMKilled=False,
            ExitCode=0,
            Status="exited",
            StartedAt="previous",
            FinishedAt="old",
            Pid=0,
            Health={"Status": "healthy"},
        )
        self.starts = self.stops = self.reads = self.down = 0
        self.response = b"204\r\n"
        self.error = self.stop_error = None
        self.cid = self.events = CID
        self.activate = True
        self.identity = RECORD

    def start(self, command, **kw):
        assert "POST /v1.47/containers/" + CID + "/start " in command[-1]
        assert kw == dict(check=True, capture_output=True, timeout=45)
        self.starts += 1
        if self.activate:
            self.state.update(Running=True, Status="running", StartedAt="new", Pid=7)
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(command, 0, self.response)

    def docker(self, action, *args, **kw):
        if action == "info":
            return "now"
        if action == "events":
            assert "container=" + CID in args and "event=start" in args and kw["timeout"] == 5
            return self.events
        if action == "port":
            assert args[0] == CID
            return "127.0.0.1:5434"
        if action == "container":
            assert args[:2] == ("inspect", CID) and kw["timeout"] == 4
            if self.starts:
                self.reads += 1
                if self.down:
                    self.down -= 1
                    raise OSError("private")
            return f"{self.cid if self.starts else CID} /{cli.NAME} 0 " + json.dumps(self.state)
        assert action == "stop" and args == ("--timeout", "30", CID) and kw["timeout"] == 45
        self.stops += 1
        if self.stop_error:
            raise self.stop_error
        self.state.update(Running=False, Status="exited", Pid=0, FinishedAt="done")


@pytest.fixture
def engine(monkeypatch):
    lab = Engine()
    for name in (
        "endpoint",
        "active_wsl",
        "network_check",
        "local_credentials",
        "preflight",
        "check_logs",
        "scan",
    ):
        monkeypatch.setattr(cli, name, Mock())
    monkeypatch.setattr(cli, "windows", lambda: 4800)
    monkeypatch.setattr(cli, "stability", lambda: [4800] * 31)
    monkeypatch.setattr(cli, "verified", lambda _: RECORD)
    monkeypatch.setattr(cli, "identity", lambda: (lab.identity, lab.state.copy()))
    monkeypatch.setattr(cli, "Monitor", lambda *args: nullcontext(Mock()))
    monkeypatch.setattr(cli.time, "sleep", Mock())
    monkeypatch.setattr(cli, "docker", lab.docker)
    monkeypatch.setattr(cli.subprocess, "run", lab.start)
    return lab


def rejected(kind):
    with pytest.raises(kind) as error, cli.running(False):
        pytest.fail("unexpected admission")
    return cli.failure(error.value)


def test_verified_stop(engine, capsys):
    with cli.running(False):
        assert engine.state["Running"]
    assert engine.starts == engine.stops == 1
    assert not engine.state["Running"]
    cli.check_logs.assert_called_once_with(CID)
    assert capsys.readouterr().out.strip() == "verified_lab_stopped"


def test_no_dispatch(engine, monkeypatch):
    monkeypatch.setattr(cli, "windows", lambda: 4351)
    assert rejected(Rejected)["reason"] == "final_host"
    assert engine.starts == engine.stops == 0 and not engine.state["Running"]


def test_already_running(engine):
    engine.state.update(Running=True, Status="running")
    assert rejected(Rejected)["reason"] == "external_start"
    assert engine.starts == engine.stops == 0


@pytest.mark.parametrize("kind", [subprocess.TimeoutExpired, subprocess.CalledProcessError])
@pytest.mark.parametrize("outage", [0, 2, 3])
def test_lost_exit_with_receipt(engine, kind, outage):
    engine.error = kind("private", 45, output=engine.response, stderr=b"private")
    engine.down = outage
    result = rejected(kind)
    assert "private" not in json.dumps(result)
    assert result["kind"] == kind.__name__
    assert result["lifecycle"] == dict(
        request="confirmed", cleanup="engine_unavailable" if outage == 3 else "verified_stopped"
    )
    assert engine.starts == 1 and engine.stops == (outage < 3)
    assert engine.reads == (3 if outage == 3 else outage + 3)


@pytest.mark.parametrize("running", [False, True])
@pytest.mark.parametrize("kind", [subprocess.TimeoutExpired, KeyboardInterrupt])
def test_unattributed_start(engine, running, kind, capsys):
    engine.activate = running
    engine.error = kind("private", 45)
    result = rejected(kind)
    assert result["lifecycle"] == dict(
        request="pending", cleanup="start_unattributed" if running else "start_unknown"
    )
    assert engine.reads and engine.stops == 0 and not capsys.readouterr().out


@pytest.mark.parametrize(
    "scenario,reason",
    [
        ("race", "external_start"),
        ("id", "identity_drift"),
        ("duplicate", "start_unattributed"),
        ("missing", "start_unattributed"),
        ("network", "identity_drift"),
        ("restart", "external_restart"),
    ],
)
def test_ownership_loss(engine, scenario, reason, capsys):
    if scenario == "race":
        engine.response = b"304\r\n"
    elif scenario == "id":
        engine.cid = "b" * 64
    elif scenario == "duplicate":
        engine.events += "\n" + CID
    elif scenario == "missing":
        engine.events = ""
    with pytest.raises(Rejected) as error, cli.running(False):
        assert scenario in ("network", "restart")
        if scenario == "network":
            engine.identity = {**RECORD, "network": "other"}
        else:
            engine.state.update(StartedAt="later", Pid=8)
    assert cli.failure(error.value)["lifecycle"]["cleanup"] == reason
    assert engine.stops == 0 and not capsys.readouterr().out


def test_interrupt_after_start(engine):
    with pytest.raises(KeyboardInterrupt) as error, cli.running(False):
        raise KeyboardInterrupt
    assert cli.failure(error.value)["lifecycle"]["cleanup"] == "verified_stopped"
    assert engine.stops == 1


@pytest.mark.parametrize("timeout", [True, False])
def test_double_failure(engine, timeout, capsys):
    engine.stop_error = subprocess.TimeoutExpired("private", 45) if timeout else OSError("private")
    with pytest.raises(Rejected) as error, cli.running(False):
        raise Rejected("original")
    result = cli.failure(error.value)
    assert result["reason"] == "original" and "private" not in json.dumps(result)
    assert result["lifecycle"]["cleanup"] == (
        "stop_timeout_running" if timeout else "stop_failed_running"
    )
    assert engine.stops == 1 and not capsys.readouterr().out


@pytest.mark.parametrize("fault", ["start", "interrupt", "stop"])
def test_no_completion_on_failure(engine, tmp_path, monkeypatch, capsys, fault):
    monkeypatch.setattr(cli, "OUTPUT", tmp_path)
    monkeypatch.setattr(cli, "run", lambda *args: "" if "status" in args else "c" * 40)
    monkeypatch.setattr(cli, "verify_schema", Mock())
    guard = Mock(initial=[1], decision=None)
    guard.snapshot.return_value = ({}, {}, False)
    monkeypatch.setattr(cli, "Monitor", lambda *args: nullcontext(guard))

    def finish(_, report, checkpoint, seed):
        if fault == "interrupt":
            raise KeyboardInterrupt
        report.update(primary=10800, stage=1000)
        report["1000"] = {}

    monkeypatch.setattr(cli, "qualify", finish)
    if fault == "start":
        engine.error = subprocess.TimeoutExpired("private", 45, output=engine.response)
    elif fault == "stop":
        engine.stop_error = OSError("private")
    with pytest.raises((KeyboardInterrupt, OSError, subprocess.TimeoutExpired)):
        cli.guarded_trial()
    (folder,) = tmp_path.iterdir()
    (part,) = folder.iterdir()
    assert part.name == "part-1.json"
    record = json.loads(part.read_bytes())
    assert record["status"] == "stopped" and "exit" not in record
    assert record["failure"]["lifecycle"]["cleanup"] == (
        "stop_failed_running" if fault == "stop" else "verified_stopped"
    )
    output = capsys.readouterr().out
    assert "private" not in output + part.read_text() and "qualified" not in output
    assert fault != "stop" or "verified_lab_stopped" not in output


@pytest.mark.parametrize(
    "field,value",
    [
        ("Running", True),
        ("ExitCode", 1),
        ("OOMKilled", True),
        ("StartedAt", "foreign"),
        ("FinishedAt", "old"),
    ],
)
def test_stop_needs_exit_evidence(engine, monkeypatch, capsys, field, value):
    def unreliable(action, *args, **kw):
        result = engine.docker(action, *args, **kw)
        if action == "stop":
            engine.state[field] = value
        return result

    monkeypatch.setattr(cli, "docker", unreliable)
    with pytest.raises(Rejected, match="stop_unverified"), cli.running(False):
        pass
    assert engine.stops == 1 and not capsys.readouterr().out
    cli.check_logs.assert_not_called()


def test_preserve_both_causes(engine):
    engine.error = subprocess.TimeoutExpired("private", 45, output=engine.response)
    cli.check_logs.side_effect = Rejected("log_read")
    result = rejected(subprocess.TimeoutExpired)
    assert result["lifecycle"] == dict(
        request="confirmed", cleanup="verified_stopped", cleanup_error="log_read"
    )
    assert engine.stops == 1
