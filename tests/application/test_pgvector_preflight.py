"""Exercise the read-only path with synthetic resources and recorded substitutes only."""

import copy
import io
import json
import subprocess
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from test_pgvector_linux_engine import compose
from test_pgvector_linux_resources import tick
from test_pgvector_preflight_identity import HEAD, MERGE
from test_pgvector_preflight_identity import approval as approval

from experiments.pgvector import database, fixtures, linux_ci, linux_engine, linux_inspect, trial
from experiments.pgvector import linux_resources as lr
from experiments.pgvector import preflight as pf
from experiments.pgvector.contract import Rejected

CANARY = "should-stay-private"


@pytest.fixture
def lab(approval, tmp_path, monkeypatch):
    fake = Mock(root=tmp_path, nonce="a" * 32)
    fake.provision_files.return_value = fake
    fake.interpreter.side_effect = lambda name: tmp_path / name / "bin" / "python"
    fake.worker.return_value = tmp_path / "math" / "bin" / "python"
    monkeypatch.setattr(pf, "LinuxRun", lambda _: fake)
    monkeypatch.setattr(pf, "bind", nullcontext)
    monkeypatch.setattr(pf, "private", Mock())
    for mod in (pf, fixtures, linux_inspect):
        monkeypatch.setattr(mod, "current", lambda: fake)
    for mod in (linux_inspect, linux_engine):
        monkeypatch.setattr(mod, "secret", lambda _: CANARY)
    sock = MagicMock()
    monkeypatch.setattr(linux_inspect, "socket", SimpleNamespace(socket=lambda: sock))
    path = Mock()
    path.read_text.return_value = "Iface Destination Mask\neth0 00000000 0 0 0 0 0 00000000"
    monkeypatch.setattr(linux_inspect, "Path", lambda _: path)
    trace = SimpleNamespace(fault=None, samples=[], docker=[], jobs=[], run=fake, socket=sock)

    monkeypatch.setattr(
        pf.linux_docker, "endpoint", lambda: (1, 2 if trace.jobs and trace.fault == "socket" else 1)
    )

    def docker(*args, **kw):
        trace.docker.append(args)
        if args[0] == "version":
            version = "28.0.4" if trace.fault == "engine" and trace.jobs else "28.0.0"
            return json.dumps(
                dict(
                    Version=version,
                    MinAPIVersion="1.24",
                    ApiVersion="1.49" if trace.jobs and trace.fault == "api" else "1.48",
                    Os="linux",
                    Arch="amd64",
                )
            )
        if args[0] == "info":
            if args[-1] == "{{.MemTotal}}":
                return str(lr.MIB * (1535 if trace.fault == "headroom" else 6144))
            return "/var/lib/docker 2"
        if args[:2] == ("compose", "version"):
            return "v2.38.2"
        if args[0] == "compose":
            assert args[-3:] == ("config", "--format", "json")
            assert CANARY.encode() in kw["source"]
            doc = compose(fake)
            if trace.fault == "compose":
                doc["services"]["postgres"]["ports"][0]["host_ip"] = "0.0.0.0"
            return json.dumps(doc)
        if args[0] == "network":
            if args[1] == "ls":
                return "a" * 12
            subnet = "10.246.211.0/28" if trace.fault == "network" else "172.17.0.0/16"
            return json.dumps([dict(Name="bridge", IPAM=dict(Config=[dict(Subnet=subnet)]))])
        assert args[0] in ("volume", "ps", "stats")
        return ""

    monkeypatch.setattr(pf.linux_docker, "command", docker)

    def measure(mode, engine, db):
        assert db is None
        row = tick(len(trace.samples), mode)
        if mode in lr.CAPACITY_SAMPLES:
            row["docker"] = engine()
        if trace.jobs:
            row["free"]["1"] -= lr.MIB
        if trace.fault == "disk":
            row["free"]["1"] -= 1
        if trace.fault == "growth" and trace.jobs:
            row["free"]["1"] -= 4 * lr.GIB
        if trace.fault == mode:
            row["available_kib"] = 4351 * 1024
        trace.samples.append(row)
        return row

    monkeypatch.setattr(lr, "measure", measure)
    monkeypatch.setattr(
        lr, "time", SimpleNamespace(monotonic_ns=lambda: trace.samples[-1]["ns"], sleep=Mock())
    )

    def spawn(args, **kwargs):
        trace.jobs.append(args)
        assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["stderr"] == subprocess.DEVNULL
        assert not any(k.startswith(("GITHUB", "PG")) for k in kwargs["env"])
        if args[-1] == "--digest":
            data = [] if trace.fault == "worker" else fixtures.FINGERPRINTS
            proc = Mock(stdout=io.BytesIO(json.dumps(data).encode()), returncode=0)
            proc.poll.return_value = 0
            return proc
        assert kwargs["stdout"] == subprocess.DEVNULL and kwargs["start_new_session"]
        if trace.fault == "cancel":
            raise KeyboardInterrupt
        if trace.fault == "output":
            print(CANARY)
        proc = Mock()
        proc.wait.return_value = proc.poll.return_value = int(
            trace.fault == "install" and "install" in args
        )
        return proc

    monkeypatch.setattr(subprocess, "Popen", spawn)
    forbidden = Mock(side_effect=AssertionError("unexpected operation"))
    for module, names in (
        (linux_ci, ("run", "execute", "perform")),
        (linux_engine, ("create", "image", "post_start")),
        (trial, ("qualify",)),
        (database, ("connect", "provision")),
    ):
        for name in names:
            monkeypatch.setattr(module, name, forbidden)
    yield trace
    forbidden.assert_not_called()
    for args in trace.docker:
        assert not set(args) & {
            "pull",
            "exec",
            "create",
            "up",
            "run",
            "start",
            "stop",
            "build",
            "prune",
            "rm",
        }
    assert all(row["mode"] not in ("m0", "boot", "active", "enter") for row in trace.samples)


def test_complete_preflight(lab, capsys, monkeypatch):
    local = Mock(wraps=pf.identity.local)
    verify = Mock(wraps=pf.identity.verify)
    monkeypatch.setattr(pf.identity, "local", local)
    monkeypatch.setattr(pf.identity, "verify", verify)
    assert pf.main() == 0
    assert local.call_count == verify.call_count == 3
    original = verify.call_args_list[0].args[0]
    assert all(call.args[0] is original for call in verify.call_args_list)
    out, err = capsys.readouterr()
    assert not err and CANARY not in out and str(lab.run.root) not in out
    report = json.loads(out)
    assert report["name"] == "Linux Runner Preflight" and report["result"] == "preflight_passed"
    assert (
        report["head"] == HEAD and report["merge_sha"] == MERGE and report["workflow_sha"] == MERGE
    )
    assert report["run_number"] == report["run_attempt"] == 1
    assert report["resources"]["stable_samples"] == 31
    assert report["resources"]["total_growth_bytes"] == lr.MIB
    assert report["resources"]["docker_min_mib"] == 6144
    assert "database_cgroup" in report["unmeasured"] and "scoring" in report["unmeasured"]
    assert not {"format", "complete", "status", "receipt"} & report.keys()
    assert lab.samples[0]["mode"] == "prepare" and lab.samples[-1]["mode"] == "preflight"
    assert len(lab.jobs) == 7
    for i, (name, lock) in enumerate(pf.LOCKS):
        venv, install, verify = lab.jobs[3 * i : 3 * i + 3]
        assert "--copies" in venv and "--system-site-packages" not in venv
        assert install[0] == verify[0] == str(lab.run.root / name / "bin" / "python")
        assert {
            "--isolated",
            "--require-hashes",
            "--only-binary=:all:",
            "--no-cache-dir",
            "--no-deps",
        } <= set(install)
        assert install[-1] == str(pf.ROOT / lock) and verify[-1] == "check"
    assert lab.jobs[-1][-1] == "--digest"
    lab.socket.__enter__.return_value.bind.assert_called_once_with(("127.0.0.1", 5434))


@pytest.mark.parametrize("change", ["revoke", "branch", "main", "draft", "replace", "timeout"])
def test_recheck_after_stability(lab, approval, monkeypatch, capsys, change):
    event = copy.deepcopy(approval["event"])
    measure = lr.measure
    public = pf.identity.public
    stable = 0
    reads = []

    def sample(mode, *args):
        nonlocal stable
        row = measure(mode, *args)
        if mode == "stable":
            stable += 1
            if stable == 16:
                live = approval["live"]
                if change == "revoke":
                    live["labels"].clear()
                elif change in ("branch", "main"):
                    approval[change] = "c" * 40
                elif change == "draft":
                    live["draft"] = False
                elif change == "replace":
                    live["labels"][0]["id"] += 1
        return row

    def lookup(path, **kwargs):
        reads.append((stable, lab.samples[-1]["mode"] if lab.samples else None, path))
        if change == "timeout" and stable >= 16 and path == "pulls/17":
            raise TimeoutError(CANARY)
        return public(path, **kwargs)

    monkeypatch.setattr(lr, "measure", sample)
    monkeypatch.setattr(pf.identity, "public", lookup)
    code = pf.main()
    out, err = capsys.readouterr()
    assert approval["event"] == event
    assert stable == 31 and lab.samples[-1]["mode"] == "preflight"
    assert len(lab.jobs) == 7 and lab.jobs[-1][-1] == "--digest"
    assert (code, "preflight_passed" in out) == (1, False)
    assert (out, err) == ("PREFLIGHT_REJECTED FINAL_APPROVAL\n", "")
    assert sum(n == 0 and path == "pulls/17" for n, _, path in reads) == 2
    expected = {
        "main": "git/ref/heads/main",
        "branch": f"git/ref/heads/{pf.identity.BRANCH}",
    }.get(change, "pulls/17")
    assert reads[-1] == (31, "preflight", expected)


@pytest.mark.parametrize("fault", ["local_drift", "stop_during_read"])
def test_final_approval_requires_original_state_and_live_guard(lab, monkeypatch, capsys, fault):
    guard = lr.Guard(pf.capacity, preflight=True)
    monkeypatch.setattr(pf, "Guard", Mock(return_value=guard))
    local = pf.identity.local
    public = pf.identity.public
    final_reads = []

    def checkout():
        state = local()
        if guard.mode == "preflight" and fault == "local_drift":
            state["image"] = "20261202.1.0"
        return state

    def lookup(path, **kwargs):
        if guard.mode == "preflight" and path == "pulls/17":
            final_reads.append(path)
            guard.stop.set()
        return public(path, **kwargs)

    monkeypatch.setattr(pf.identity, "local", checkout)
    monkeypatch.setattr(pf.identity, "public", lookup)
    assert pf.main() == 1
    assert capsys.readouterr() == ("PREFLIGHT_REJECTED FINAL_APPROVAL\n", "")
    assert final_reads == ([] if fault == "local_drift" else ["pulls/17"])
    assert guard.failed.is_set() == (fault == "stop_during_read")
    assert not guard.thread.is_alive()


@pytest.mark.parametrize(
    "fault,count,stage",
    [
        ("headroom", 0, "ADMISSION"),
        ("disk", 0, "ADMISSION"),
        ("precheck", 0, "ADMISSION"),
        ("install", 2, "INSTALL"),
        ("engine", 6, "ENGINE"),
        ("socket", 6, "ENGINE"),
        ("api", 6, "ENGINE"),
        ("worker", 7, "WORKER"),
        ("compose", 7, "COMPOSE"),
        ("network", 7, "COMPOSE"),
        ("growth", 7, "STABILITY"),
        ("stable", 7, "STABILITY"),
        ("preflight", 7, "STABILITY"),
        ("output", 7, "SUMMARY"),
        ("cancel", 1, None),
    ],
)
def test_failure_never_publishes(lab, capsys, fault, count, stage):
    lab.fault = fault
    assert pf.main() != 0
    expected = "PREFLIGHT_CANCELLED" if fault == "cancel" else f"PREFLIGHT_REJECTED {stage}"
    assert capsys.readouterr() == (expected + "\n", "")
    assert len(lab.jobs) == count


@pytest.mark.parametrize("fault", ["timeout", "guard", "cancel"])
def test_reap_owned_child(monkeypatch, tmp_path, fault):
    monkeypatch.setattr(pf, "current", lambda: SimpleNamespace(root=tmp_path))
    proc = Mock(pid=1234)
    proc.wait.side_effect = [subprocess.TimeoutExpired("private", 1), -9]
    proc.poll.return_value = None
    monkeypatch.setattr(subprocess, "Popen", Mock(return_value=proc))
    kill = Mock()
    monkeypatch.setattr(pf, "os", SimpleNamespace(devnull="sink", killpg=kill))
    monkeypatch.setattr(pf, "signal", SimpleNamespace(SIGKILL=9))
    times = iter([0, 0, 11])
    monkeypatch.setattr(pf, "time", SimpleNamespace(monotonic=lambda: next(times)))
    check = Mock(
        side_effect=[
            None,
            None,
            {"guard": Rejected("monitor"), "cancel": KeyboardInterrupt()}.get(fault),
        ]
    )
    with pytest.raises((Rejected, KeyboardInterrupt)):
        pf.child(["synthetic"], check, 10)
    kill.assert_called_once_with(1234, 9)
    proc.wait.assert_called_with(timeout=5)
    assert check.call_count == 3


@pytest.mark.parametrize(
    "action", ["pull", "create", "exec", "up", "start", "run", "build", "stop", "prune", "rm"]
)
def test_read_only_docker(monkeypatch, action):
    command = Mock()
    monkeypatch.setattr(pf.linux_docker, "command", command)
    with pytest.raises(Rejected):
        pf.read_only(action)
    with pytest.raises(Rejected):
        pf.read_only("compose", action)
    command.assert_not_called()


def test_no_mode(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["preflight.py", "qualify"])
    monkeypatch.setattr(pf, "preflight", Mock())
    assert pf.main() == 1 and capsys.readouterr() == ("PREFLIGHT_REJECTED\n", "")
    pf.preflight.assert_not_called()
