"""One synthetic hosted event through the real entry, guard, lifecycle and audit child."""

import json
import subprocess
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_pgvector_linux_engine import CID
from test_pgvector_linux_engine import run as run
from test_pgvector_linux_engine import start as start
from test_pgvector_linux_resources import tick
from test_pgvector_preflight_identity import HEAD, LABEL, MERGE
from test_pgvector_preflight_identity import approval as approval
from test_pgvector_resume import synthetic

from experiments.pgvector import (
    database,
    fixtures,
    functional,
    host,
    linux_inspect,
    preflight,
    trial,
)
from experiments.pgvector import linux_audit as audit
from experiments.pgvector import linux_ci as ci
from experiments.pgvector import linux_engine as engine
from experiments.pgvector import linux_resources as lr
from experiments.pgvector import preflight_identity as identity
from experiments.pgvector.contract import Rejected

QF = identity.FUNCTIONAL
PRIVATE = "offline-private-canary"


@pytest.fixture
def authorized(approval, monkeypatch):
    event, env = approval["event"], approval["env"]
    label = dict(name="qf-1-" + HEAD, id=654)
    event["label"] = label
    # The old label remains on the PR and grants no new access.
    event["pull_request"]["labels"].append(label.copy())
    approval["live"]["labels"].append(label.copy())
    approval["run"].update(path=QF.path, name=QF.name)
    env.update(
        GITHUB_WORKFLOW=QF.name, GITHUB_WORKFLOW_REF=f"{ci.REPOSITORY}/{QF.path}@{identity.REF}"
    )
    approval.update(
        workflow=(identity.ROOT / QF.path).read_bytes(),
        entry=(identity.ROOT / QF.entry).read_bytes(),
    )
    get = identity.public

    def lookup(path, *, raw=False):
        if raw:
            return {
                f"contents/{QF.path}?ref={MERGE}": approval["workflow"],
                f"contents/{QF.entry}?ref={HEAD}": approval["entry"],
            }[path]
        return get(path)

    monkeypatch.setattr(identity, "public", lookup)
    monkeypatch.setattr(
        identity, "local", lambda policy=identity.PREFLIGHT: identity.context(event, env, policy)
    )
    monkeypatch.setattr(
        functional,
        "sys",
        SimpleNamespace(argv=["functional.py"], flags=SimpleNamespace(no_site=True)),
    )
    return approval


def test_workflows_are_disjoint(authorized):
    identity.verify(identity.local(QF), QF)
    with pytest.raises(Rejected):
        identity.local()
    source = authorized["workflow"].decode()
    assert "branches: [main]" in source and "types: [labeled]" in source
    assert "github.event.label.name == format('qf-{0}-{1}'" in source
    assert "github.run_attempt == '1'" in source and "github.run_number == '1'" in source
    assert "contents: read" in source and "persist-credentials: false" in source
    assert source.count("runs-on:") == 1 and "runs-on: ubuntu-24.04" in source
    assert source.count("run: ") == 1 and f"run: python -I -B -S {QF.entry}" in source
    assert not any(
        field in source
        for field in (
            "pf-",
            "pull_request_target",
            "workflow_dispatch",
            "secrets.",
            "upload-artifact",
            "self-hosted",
            "services:",
            "push:",
            "schedule:",
            "id-token",
        )
    )
    assert "qf-" not in (identity.ROOT / identity.WORKFLOW).read_text(encoding="utf8")


@pytest.mark.parametrize(
    "field,value",
    [
        ("event.repository.id", 0),
        ("event.sender.id", 2),
        ("event.number", 18),
        ("event.pull_request.draft", False),
        ("event.pull_request.head.repo.fork", True),
        ("event.action", "synchronize"),
        ("event.label.name", LABEL),
        ("event.label.id", 123),
        ("env.GITHUB_ACTOR", "other"),
        ("env.GITHUB_TRIGGERING_ACTOR", "other"),
        ("env.GITHUB_RUN_ATTEMPT", "2"),
        ("env.GITHUB_RUN_NUMBER", "2"),
        ("run.run_attempt", 2),
        ("run.run_number", 2),
        ("run.path", identity.WORKFLOW),
        ("env.GITHUB_WORKFLOW_SHA", "d" * 40),
        ("main", "c" * 40),
        ("branch", "d" * 40),
        ("run.head_sha", "0" * 40),
        ("workflow", b"drift"),
        ("entry", b"drift"),
        ("live.merge_commit_sha", "c" * 40),
        ("live.labels", []),
    ],
)
def test_no_setup_on_wrong_event(authorized, monkeypatch, capsys, field, value):
    data = authorized
    *keys, last = field.split(".")
    for key in keys:
        data = data[key]
    data[last] = value
    call = Mock()
    monkeypatch.setattr(ci, "run", call)
    assert functional.main() == 1
    call.assert_not_called()
    assert capsys.readouterr() == ("QUALIFICATION_REJECTED IDENTITY\n", "")


@pytest.fixture
def pipeline(authorized, start, tmp_path, monkeypatch):
    steps = []
    sim = SimpleNamespace(fault=None, steps=steps, start=start, writer=Mock(), modes=[])
    fake = Mock(root=tmp_path, nonce="d" * 32)
    fake.provision_files.return_value = fake
    start.device = "2"
    socket = (1, 2)
    details = ("28.0.4", "2.38.2", "1.24", "1.49")
    start.record.update(socket=socket, engine=details)
    start.state.update(Status="created")
    init = lr.Guard.__init__

    def initialize(guard, capacity):
        init(guard, capacity)
        sim.guard = guard

    monkeypatch.setattr(lr.Guard, "__init__", initialize)
    sim.guard = None
    for name, value in dict(
        runner=Mock(),
        LinuxRun=lambda _: fake,
        bind=nullcontext,
        current=lambda: fake,
        private=Mock(),
    ).items():
        monkeypatch.setattr(ci, name, value)

    lookup = identity.public

    def read(path, **kw):
        if path == "pulls/17":
            stage = ci.STEP.get()
            steps.append("verify:" + stage)
            guard = sim.guard
            assert not guard or not guard.lock._is_owned()
            if sim.fault == "api:" + stage:
                raise TimeoutError(PRIVATE)
            if sim.fault == "revoke:" + stage:
                authorized["live"]["labels"].pop()
            if stage == "START":
                # Simulate a background tick while the network read is in progress.
                with guard.lock:
                    guard._take(guard.mode)
        return lookup(path, **kw)

    monkeypatch.setattr(identity, "public", read)

    def sample(mode, *_):
        sim.modes.append(mode)
        row = tick(len(sim.modes), mode)
        if mode == "precheck":
            row["docker"] = dict(total_bytes=4096 * lr.MIB, used_bytes=0)
        if sim.fault == mode:
            row["available_kib"] = 4351 * 1024 if mode != "enter" else 2050 * 1024
        return row

    monkeypatch.setattr(
        lr, "time", SimpleNamespace(monotonic_ns=lambda: sim.guard.rows[-1]["ns"], sleep=Mock())
    )
    monkeypatch.setattr(lr, "measure", sample)

    def action(name):
        steps.append(name)
        if sim.fault == name:
            raise RuntimeError(PRIVATE)

    monkeypatch.setattr(ci.linux_client, "clean", Mock())
    monkeypatch.setattr(ci.linux_client, "bind_client", lambda check: action("client"))
    monkeypatch.setattr(preflight, "engine", lambda check: (*details, socket))
    monkeypatch.setattr(preflight, "install", lambda check: action("install"))
    monkeypatch.setattr(
        fixtures,
        "generate",
        lambda check, digest_only: action("digest" if digest_only else "unexpected"),
    )
    command = engine.command

    def docker(kind, *args, **kw):
        if kind == "exec" and args[1] == "test":
            assert args == (CID, "test", "-r", engine.BOOT)
            action("mounted_secret")
            return ""
        if kind == "image":
            assert args == ("inspect", host.IMAGE)
            return json.dumps(
                [
                    dict(
                        Os="linux",
                        Architecture="amd64",
                        Id=engine.IMAGE_ID if sim.fault != "image" else "sha256:" + "0" * 64,
                        RepoDigests=["pgvector/pgvector@" + host.MANIFEST],
                        Config={"Env": ["PG_VERSION=16.16-1.pgdg12+1"]},
                    )
                ]
            )
        if kind == "container" and args[-1] == "{{.Id}}":
            return CID
        if kind == "stop":
            steps.append("stop")
        return command(kind, *args, **kw)

    monkeypatch.setattr(engine, "SOCKET", "/run/docker.sock")
    monkeypatch.setattr(engine, "command", docker)
    monkeypatch.setattr(engine, "check_engine", lambda: details[:2])
    monkeypatch.setattr(
        linux_inspect,
        "resolved",
        lambda *_: (("compose",), b"fixture", dict(command=[], environment={})),
    )
    mock_inspect = engine.inspect

    def inspect(cid):
        record, state = mock_inspect(cid)
        if sim.fault == "drift" and ci.STEP.get() == "PROVISION":
            record = {**record, "socket": (2, 3)}
        return record, dict(State=state, Config=dict(Cmd=[], Env=[]))

    monkeypatch.setattr(engine, "inspect", inspect)

    def mutation(args, check, seconds, *, source):
        assert args[:3] == ["/usr/bin/docker", "--host", "unix:///run/docker.sock"]
        if "pull" in args:
            assert args[-3:] == ["pull", "--platform=linux/amd64", host.IMAGE] and source is None
            if sim.fault == "timeout":
                raise TimeoutError(PRIVATE)
            action("pull")
        else:
            assert args[-7:] == [
                "compose",
                "create",
                "--no-build",
                "--pull",
                "never",
                "--no-recreate",
                "postgres",
            ]
            assert source == b"fixture"
            action("create")

    monkeypatch.setattr(engine, "child", mutation)
    post = engine.post_start

    def launch(cid):
        steps.append("start")
        return post(cid)

    monkeypatch.setattr(engine, "post_start", launch)

    def provision():
        action("provision")
        if sim.fault == "cancel":
            raise KeyboardInterrupt
        if sim.fault == "leak":
            print(PRIVATE)

    monkeypatch.setattr(database, "provision", provision)
    monkeypatch.setattr(database, "verify_schema", lambda: action("schema"))
    records = synthetic()

    def score(self):
        name = str(self.f.size)
        action(name)
        self.report["primary"] += 5400
        self.counts.update(records["checks"])
        if name == "100":
            self.counts.update(diagnostics=624, row_roundtrips=2412)
        return records[name]

    monkeypatch.setattr(trial.Trial, "qualify", score)

    def frame(check):
        action("frame")
        return Mock(queries=["fixture"]), None

    for key, value in dict(
        scope=lambda *_: nullcontext(),
        generate=frame,
        proof=lambda *_: "test",
        connect=lambda role: nullcontext(sim.writer if role == "writer" else Mock()),
        reader_pool=nullcontext,
        negative=lambda *_: action("matrix"),
    ).items():
        monkeypatch.setattr(trial, key, value)
    independent = audit.independent

    def verify(*args):
        action("audit")
        verdict = independent(*args)
        if sim.fault == "mismatch":
            verdict["primary"] = 10800.0
        if sim.fault == "extra":
            verdict["debug"] = PRIVATE
        return verdict

    monkeypatch.setattr(audit, "independent", verify)
    yield sim
    assert not sim.guard or not sim.guard.thread.is_alive()
    assert start.stops <= 1
    assert all(steps.count(name) <= 1 for name in ("pull", "create", "start", "audit"))


def test_entry_to_real_audit(pipeline, capsys):
    assert functional.main() == 0
    out, err = capsys.readouterr()
    assert not err and json.loads(out) == dict(
        qualification="linux-ci-functional", result="PASS", **audit.COUNTS
    )
    assert pipeline.steps == [
        "verify:IDENTITY",
        "install",
        "client",
        "digest",
        "verify:PULL",
        "pull",
        "verify:CREATE",
        "create",
        "verify:START",
        "start",
        "mounted_secret",
        "verify:PROVISION",
        "provision",
        "schema",
        "frame",
        "100",
        "matrix",
        "verify:STAGE_B",
        "1000",
        "stop",
        "audit",
        "verify:FINAL_APPROVAL",
    ]
    assert pipeline.modes.count("stable") == 31 and pipeline.modes.count("m0") == 1
    assert pipeline.modes.index("ready") < pipeline.modes.index("m0")
    assert pipeline.modes.index("estimate") < pipeline.modes.index("enter")
    assert pipeline.writer.execute.call_count == 2


@pytest.mark.parametrize(
    "fault,stage,stops",
    [
        ("precheck", "SETUP", 0),
        ("client", "CLIENT", 0),
        ("digest", "WORKER", 0),
        ("timeout", "PULL", 0),
        ("image", "PULL", 0),
        ("pull_socket", "PULL", 0),
        ("create_socket", "CREATE", 0),
        ("start_socket", "START", 0),
        ("create", "CREATE", 0),
        ("stable", "START", 0),
        ("m0", "START", 0),
        ("external", "START", 0),
        ("unknown", "START", 0),
        ("mounted_secret", "START", 1),
        ("bootstrap", "PROVISION", 1),
        ("drift", "PROVISION", 0),
        ("provision", "PROVISION", 1),
        ("frame", "STAGE_A", 1),
        ("enter", "STAGE_B", 1),
        ("logs", "CLEANUP", 1),
        ("stop", "CLEANUP", 1),
        ("leak", "AUDIT", 1),
        ("mismatch", "AUDIT", 1),
        ("extra", "AUDIT", 1),
        ("audit", "AUDIT", 1),
        ("cancel", None, 1),
    ],
)
def test_entry_rejection(pipeline, monkeypatch, capsys, fault, stage, stops):
    sim = pipeline
    sim.fault = fault
    if fault.endswith("_socket"):
        engine.endpoint.side_effect = lambda: (
            (2, 3) if ci.STEP.get() == fault.split("_")[0].upper() else (1, 2)
        )
    if fault == "external":
        sim.start.status = 304
    if fault == "unknown":
        sim.start.status = TimeoutError(PRIVATE)
    if fault == "logs":
        sim.start.logs = trial.CANARY
    if fault == "stop":
        sim.start.stop_error = True
    if fault.endswith("_socket"):
        assert sim.start.state["Status"] == "created"
    if fault == "bootstrap":

        def read(key):
            if key == "bootstrap" and sim.start.state["Running"]:
                raise PermissionError(PRIVATE)

        ci.current().read.side_effect = read
    assert functional.main() == 1
    expected = "QUALIFICATION_CANCELLED" if not stage else "QUALIFICATION_REJECTED " + stage
    assert capsys.readouterr() == (expected + "\n", "")
    assert sim.start.stops == stops
    if stage in ("SETUP", "CLIENT", "WORKER"):
        assert "pull" not in sim.steps
    if stage == "PULL":
        assert "create" not in sim.steps
    if fault in ("bootstrap", "mounted_secret", "drift"):
        assert "provision" not in sim.steps
    if fault == "enter":
        assert sim.writer.execute.call_count == 1 and sim.guard.split is None


@pytest.mark.parametrize("reason", ["api", "revoke"])
@pytest.mark.parametrize(
    "stage,blocked,stops",
    [
        ("IDENTITY", "install", 0),
        ("PULL", "pull", 0),
        ("CREATE", "create", 0),
        ("START", "start", 0),
        ("PROVISION", "provision", 1),
        ("STAGE_B", "1000", 1),
        ("FINAL_APPROVAL", "public", 1),
    ],
)
def test_live_authorization(pipeline, capsys, stage, blocked, stops, reason):
    pipeline.fault = reason + ":" + stage
    assert functional.main() == 1
    assert capsys.readouterr() == ("QUALIFICATION_REJECTED " + stage + "\n", "")
    assert "verify:" + stage in pipeline.steps and blocked not in pipeline.steps
    assert pipeline.start.stops == stops
    if stage == "STAGE_B":
        assert pipeline.writer.execute.call_count == 1 and "enter" not in pipeline.modes
    if stage == "FINAL_APPROVAL":
        assert pipeline.steps[-3:] == ["stop", "audit", "verify:FINAL_APPROVAL"]


def test_entry_no_arguments(authorized, monkeypatch, capsys):
    functional.sys.argv.append("--preflight")
    call = Mock()
    monkeypatch.setattr(ci, "run", call)
    assert functional.main() == 1
    call.assert_not_called()
    assert capsys.readouterr() == ("QUALIFICATION_REJECTED IDENTITY\n", "")


@pytest.mark.parametrize("fault", ["ok", "timeout", "guard", "exit"])
def test_compose_stdin_sent_once(monkeypatch, tmp_path, fault):
    proc = Mock(pid=9876, returncode=int(fault == "exit"))
    proc.communicate.side_effect = [subprocess.TimeoutExpired("compose", 0.25), (None, None)]
    proc.poll.return_value = None if fault in ("guard", "timeout") else proc.returncode
    spawn = Mock(return_value=proc)
    kill = Mock()
    check = Mock()
    if fault == "guard":
        check.side_effect = [None, None, Rejected("stop")]
    clock = iter([0, 0, 2 if fault == "timeout" else 0, 0])
    monkeypatch.setattr(preflight, "current", lambda: SimpleNamespace(root=tmp_path))
    monkeypatch.setattr(preflight, "os", SimpleNamespace(devnull="sink", killpg=kill))
    monkeypatch.setattr(preflight, "signal", SimpleNamespace(SIGKILL=9))
    monkeypatch.setattr(preflight, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(subprocess, "Popen", spawn)
    with nullcontext() if fault == "ok" else pytest.raises(Rejected):
        preflight.child(["synthetic"], check, 1, source=b"fixture")
    spawn.assert_called_once()
    assert spawn.call_args.kwargs["stdin"] == subprocess.PIPE
    assert proc.communicate.call_args_list[0].kwargs["input"] == b"fixture"
    if fault in ("guard", "timeout"):
        kill.assert_called_once_with(proc.pid, 9)
        proc.wait.assert_called_once_with(timeout=5)
    else:
        assert proc.communicate.call_args_list[1].kwargs["input"] is None
        kill.assert_not_called()
