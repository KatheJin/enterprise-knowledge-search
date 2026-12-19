"""Simulated Engine and caller boundaries. No Unix socket or CLI invocation."""

import json
import logging
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from experiments.pgvector import database, host, linux_inspect, trial
from experiments.pgvector import linux_ci as ci
from experiments.pgvector import linux_engine as engine
from experiments.pgvector.contract import Rejected

CID = "a" * 64
T0 = "2026-01-01T01:00:00Z"
T1 = "2026-01-01T01:00:01Z"


@pytest.fixture
def run(monkeypatch, tmp_path):
    fake = SimpleNamespace(root=tmp_path, nonce="c" * 32)
    monkeypatch.setattr(linux_inspect, "current", lambda: fake)
    monkeypatch.setattr(linux_inspect, "secret", lambda key: "synthetic-secret-" + key)
    monkeypatch.setattr(engine, "current", lambda: fake)
    monkeypatch.setattr(engine, "secret", lambda key: "synthetic-secret-" + key)
    return fake


def compose(run):
    name = engine.project()
    label = {"eks.lab.instance": engine.secret("instance")}
    command = (
        linux_inspect.source().decode().split("    command:\n")[1].split("    healthcheck:")[0]
    )
    service = dict(
        image=host.IMAGE,
        platform="linux/amd64",
        pull_policy="never",
        container_name=name + "-postgres-1",
        labels=label,
        cpus=1,
        pids_limit=64,
        restart="no",
        mem_limit=str(512 * host.MIB),
        memswap_limit=str(512 * host.MIB),
        environment=dict(
            POSTGRES_DB="eks_vector_lab",
            POSTGRES_USER="lab_bootstrap",
            POSTGRES_PASSWORD_FILE=engine.BOOT,
            POSTGRES_INITDB_ARGS="--auth-host=scram-sha-256 --encoding=UTF8 --locale=C",
        ),
        networks={"database": {}},
        secrets=[{"source": "bootstrap"}],
        ports=[dict(target=5432, published="5434", host_ip="127.0.0.1", protocol="tcp")],
        volumes=[
            dict(source="pgdata", type="volume", target=engine.DATA, volume=dict(nocopy=True))
        ],
        command=[s.strip()[2:] for s in command.splitlines()],
    )
    return dict(
        name=name,
        services=dict(postgres=service),
        secrets=dict(bootstrap=dict(file=str(run.root / "secrets" / "bootstrap"))),
        networks=dict(
            database=dict(
                labels=label, name=name + "_database", ipam=dict(config=[dict(subnet=host.CIDR)])
            )
        ),
        volumes=dict(pgdata=dict(labels=label, name=name + "_pgdata")),
    )


@pytest.mark.parametrize(
    "drift", ["network", "volume", "target", "port", "image", "label", "cpu", "log", "secret"]
)
def test_config(run, drift):
    raw = linux_inspect.source()
    assert host.PROJECT.encode() not in raw and b"../" not in raw and b"./secrets/bootstrap" in raw
    doc = compose(run)
    svc = linux_inspect.config(doc)
    if drift == "network":
        doc["networks"]["database"]["external"] = True
    elif drift == "volume":
        doc["volumes"]["pgdata"]["name"] = host.VOLUME
    elif drift == "target":
        svc["environment"]["POSTGRES_DB"] = "other"
    elif drift == "port":
        svc["ports"][0]["host_ip"] = "0.0.0.0"
    elif drift == "image":
        svc["image"] = "unpinned"
    elif drift == "label":
        svc["labels"] = {}
    elif drift == "cpu":
        svc["cpus"] = 2
    elif drift == "log":
        svc["command"].append("log_statement=all")
    else:
        doc["secrets"]["bootstrap"]["file"] = "unexpected"
    with pytest.raises(Rejected):
        linux_inspect.config(doc)


def test_api_and_headroom(monkeypatch):
    server = dict(
        Os="linux", Arch="amd64", MinAPIVersion="1.44", ApiVersion="1.49", Version="28.1.0"
    )

    def call(key, *args, **kw):
        if key == "version":
            return json.dumps(server)
        if key == "info":
            return "/var/lib/docker 2" if "DockerRoot" in args[-1] else str(2048 * host.MIB)
        return dict(compose="v2.30.0", ps=CID, stats=CID + " 30MiB / 512MiB")[key]

    monkeypatch.setattr(engine, "command", call)
    assert engine.check_engine() == ("28.1.0", "2.30.0")
    assert engine.capacity() == dict(total_bytes=2048 * host.MIB, used_bytes=30 * host.MIB)
    server["MinAPIVersion"] = "1.48"
    with pytest.raises(Rejected):
        engine.check_engine()
    server.update(MinAPIVersion="1.24", ApiVersion="1.46")
    with pytest.raises(Rejected):
        engine.check_engine()


@pytest.fixture
def start(monkeypatch, run):
    state = dict(
        StartedAt="never",
        FinishedAt="never",
        Status="created",
        Running=False,
        OOMKilled=False,
        ExitCode=0,
        Pid=0,
        Health={"Status": "healthy"},
    )
    sim = SimpleNamespace(
        status=204,
        events=CID,
        cid=CID,
        record={"container": CID, "socket": (1, 2)},
        state=state,
        device="12",
        logs="",
        stops=0,
        stop_error=False,
        when=T1,
    )

    def command(action, *args, **kw):
        if action == "container":
            return f"{sim.cid} /{engine.project()}-postgres-1 0 " + json.dumps(state)
        if action == "stop":
            assert args == ("--timeout", "30", CID)
            sim.stops += 1
            if sim.stop_error:
                raise TimeoutError()
            state.update(Status="exited", Running=False, Pid=0, FinishedAt="done")
            return ""
        return dict(info=T0, events=sim.events, port=engine.PORT, exec=sim.device, logs=sim.logs)[
            action
        ]

    def request(cid):
        assert cid == CID
        state.update(Pid=42, StartedAt=sim.when, Running=True, Status="running")
        if isinstance(sim.status, BaseException):
            raise sim.status
        return sim.status

    monkeypatch.setattr(engine, "command", command)
    monkeypatch.setattr(engine, "inspect", lambda cid: (sim.record, state))
    monkeypatch.setattr(engine, "post_start", request)
    monkeypatch.setattr(engine, "endpoint", Mock(return_value=(1, 2)))
    sim.guard = Mock()
    sim.guard.ledger.mounts = {"docker": "12"}
    sim.guard.admit.side_effect = lambda before: before()
    sim.start = engine.LinuxStart(CID, {}, "")
    return sim


@pytest.mark.parametrize("reply", [204, 304, 500, TimeoutError(), KeyboardInterrupt()])
def test_start_ownership(start, reply):
    start.status = reply
    life = start.start
    if reply == 204:
        assert life.boot(start.record, start.guard) == "12"
        life.finish(start.record, None)
        assert start.stops == 1 and life.cleanup == "verified_stopped"
    else:
        with pytest.raises((Rejected, TimeoutError, KeyboardInterrupt)) as error:
            life.boot(start.record, start.guard)
        life.finish(start.record, error.value)
        assert error.value.lab_lifecycle["request"] == ("external" if reply == 304 else "pending")
        assert start.stops == 0 and life.cleanup != "verified_stopped"


@pytest.mark.parametrize(
    "fault", ["time", "events", "cid", "pid", "restart", "identity", "stop", "logs", "volume"]
)
def test_lifecycle_failure(start, fault):
    life = start.start
    record = start.record.copy()
    if fault == "time":
        start.when = "2025-12-31T00:00:00Z"
    if fault == "events":
        start.events = CID + "\n" + CID
    if fault == "volume":
        start.device = "13"
    if fault in ("events", "time", "volume"):
        with pytest.raises(Rejected) as err:
            life.boot(record, start.guard)
        life.finish(record, err.value)
        assert start.stops == int(fault == "volume")
        return
    life.boot(record, start.guard)
    if fault == "cid":
        start.cid = "b" * 64
    elif fault == "pid":
        start.state["Pid"] += 1
    elif fault == "restart":
        start.state["StartedAt"] = "other"
    elif fault == "identity":
        start.record["container"] = "other"
    elif fault == "stop":
        start.stop_error = True
    else:
        start.logs = trial.CANARY
    with pytest.raises((Rejected, TimeoutError)):
        life.finish(record, None)
    assert start.stops == int(fault in ("stop", "logs"))


def test_initialization_interrupt(monkeypatch, start):
    fake = Mock()
    fake.provision_files.return_value = fake
    for attr, val in dict(
        runner=Mock(),
        LinuxRun=lambda _: fake,
        bind=nullcontext,
        current=lambda: fake,
        Guard=lambda _: nullcontext(start.guard),
        perform=lambda *_: (start.start, start.record, {}),
    ).items():
        monkeypatch.setattr(ci, attr, val)
    monkeypatch.setattr(database, "provision", Mock(side_effect=KeyboardInterrupt()))
    monkeypatch.setattr(database, "verify_schema", Mock())
    monkeypatch.setattr(trial, "qualify", Mock())
    assert ci.run({}, Mock()) == {"result": "CANCELLED"}
    assert start.stops == 1
    database.provision.assert_called_once()
    database.verify_schema.assert_not_called()
    trial.qualify.assert_not_called()


@pytest.mark.parametrize(
    "value",
    [
        "synthetic-secret-runtime",
        trial.CANARY,
        "parameters: redacted",
        "$1 = hidden",
        "statement: hidden",
        "[1," + "2," * 14 + "3]",
    ],
)
def test_no_raw_output(run, monkeypatch, value, capsys, caplog):
    with pytest.raises(Rejected):
        engine.clean_log(value)

    def fail(*_):
        print(value)
        print(value, file=sys.stderr)
        logging.getLogger("fake").warning(value)
        raise RuntimeError(value)

    monkeypatch.setattr(ci, "execute", fail)
    assert ci.run({}, Mock()) == {"result": "REJECTED"}
    assert capsys.readouterr() == ("", "")
    assert value not in caplog.text


def test_offline_pipeline(monkeypatch, start, tmp_path):
    """Use the real trial loop, seed gate, Guard, lifecycle and audit with synthetic I/O."""
    from test_pgvector_linux_audit import context
    from test_pgvector_linux_resources import tick
    from test_pgvector_resume import synthetic

    from experiments.pgvector import linux_resources as lr

    job = context()["job"]
    fake = Mock(root=tmp_path, nonce="d" * 32)
    fake.provision_files.return_value = fake
    start.device = "2"
    version = dict(python="3.12.8", docker="28.1.0", compose="2.30.0")
    for key, val in dict(
        runner=Mock(),
        LinuxRun=lambda _: fake,
        bind=nullcontext,
        current=lambda: fake,
        private=Mock(),
        perform=lambda *_: (start.start, start.record, version),
    ).items():
        monkeypatch.setattr(ci, key, val)

    clock = SimpleNamespace(ns=0, sleep=Mock())
    clock.monotonic_ns = lambda: clock.ns

    def sample(mode, *args):
        clock.ns += lr.SECOND
        return tick(clock.ns // lr.SECOND, mode)

    monkeypatch.setattr(lr, "time", clock)
    monkeypatch.setattr(lr, "measure", sample)
    monkeypatch.setattr(database, "provision", Mock())
    monkeypatch.setattr(database, "verify_schema", Mock())
    records = synthetic()

    def score(self):
        stage = str(self.f.size)
        self.report["primary"] += 5400
        self.counts.update(records["checks"])
        if stage == "100":
            self.counts.update(diagnostics=624, row_roundtrips=2412)
        return records[stage]

    monkeypatch.setattr(trial.Trial, "qualify", score)
    for key, val in dict(
        scope=lambda *_: nullcontext(),
        generate=lambda *_: (Mock(queries=["fixture"]), None),
        proof=lambda *_: "test",
        connect=lambda *_: nullcontext(Mock()),
        reader_pool=nullcontext,
        negative=Mock(),
    ).items():
        monkeypatch.setattr(trial, key, val)
    result = ci.run(job, Mock())
    assert result["result"] == "PASS" and result["distances"] == 439800
    assert start.stops == 1
    database.verify_schema.assert_called_once()
    trial.negative.assert_called_once()


def test_wrong_runner_before_setup(monkeypatch):
    from test_pgvector_linux_audit import context

    job = context()["job"]
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    prepare = Mock()
    assert ci.run(job, prepare) == {"result": "REJECTED"}
    prepare.assert_not_called()
    for key, value in (("pr", 17.0), ("branch", "other"), ("run_id", True), ("attempt", 2)):
        with pytest.raises(Rejected):
            ci.job_check({**job, key: value})


def test_guard_failure_after_confirmed_start_still_cleans_up(start):
    life = start.start

    def check():
        if life.request == "confirmed":
            raise Rejected("stale_or_failed")

    start.guard.check.side_effect = check
    with pytest.raises(Rejected, match="stale_or_failed") as exc:
        life.boot(start.record, start.guard)
    start.guard.attach.assert_not_called()
    life.finish(start.record, exc.value)
    assert start.stops == 1 and life.cleanup == "verified_stopped"


def test_creation_refuses_engine_drift(monkeypatch):
    monkeypatch.setattr(engine, "check_engine", lambda: ("28.0.4", "2.38.2"))
    monkeypatch.setattr(engine, "command", Mock())
    with pytest.raises(Rejected, match="engine_drift"):
        engine.create(Mock(), ("28.0.0", "2.38.2"))
    engine.command.assert_not_called()
