"""Pure Linux measurements, replay and guarded transaction tests."""

import threading
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from experiments.pgvector import linux_resources as lr
from experiments.pgvector import trial
from experiments.pgvector.contract import Rejected
from experiments.pgvector.linux_resources import GIB, MIB, SECOND


def tick(i, mode):
    db = None
    if mode in ("active", "estimate", "enter"):
        db = dict(
            cpu=i,
            peak=None,
            current=100 * MIB,
            limit=512 * MIB,
            pids=64,
            swap_limit=0,
            quota=100000,
            period=100000,
            swap=0,
            oom=0,
            killed=0,
        )
    docker = None
    if mode in ("m0", "estimate", "enter"):
        docker = dict(total_bytes=2048 * MIB, used_bytes=512 * MIB)
    return dict(
        ns=i * SECOND,
        mode=mode,
        available_kib=4352 * 1024,
        levels=[["max", 123]],
        free={"1": 8 * GIB, "2": 8 * GIB},
        mounts=dict(workspace="1", temp="1", docker="2"),
        db=db,
        docker=docker,
        oom=1,
        swap_in=10,
        swap_out=1,
    )


def rows():
    phases = ["prepare"] + ["stable"] * 31 + ["m0", "boot", "active", "estimate", "enter", "active"]
    return [tick(i, mode) for i, mode in enumerate(phases)]


def test_linux_hierarchy(monkeypatch, tmp_path):
    proc = tmp_path / "proc"
    cg = tmp_path / "cg"
    monkeypatch.setattr(lr, "PROC", proc)
    monkeypatch.setattr(lr, "CG", cg)
    (proc / "self").mkdir(parents=True)
    (proc / "self" / "cgroup").write_text("0::/user/job")
    (proc / "meminfo").write_text("MemAvailable:  6000000 kB\n")
    node = cg / "user" / "job"
    node.mkdir(parents=True)
    for path, limit in ((node, "max"), (node.parent, str(5000 * MIB))):
        (path / "memory.max").write_text(limit)
        (path / "memory.current").write_text(str(500 * MIB))
    assert lr.effective(*lr.host_memory()) == 4500
    assert lr.effective(4352 * 1024, []) == 4352
    (node.parent / "memory.max").unlink()
    with pytest.raises(OSError):
        lr.host_memory()
    (proc / "self" / "cgroup").write_text("0::/../outside")
    with pytest.raises(Rejected):
        lr.host_memory()


def test_container_separate(monkeypatch, tmp_path):
    path = tmp_path / ("a" * 64)
    path.mkdir()
    monkeypatch.setattr(lr, "group", lambda pid: path)
    for file, value in {
        "memory.events": "oom 0\noom_kill 0",
        "memory.max": 512 * MIB,
        "memory.current": MIB,
        "cpu.max": "100 100",
        "cpu.stat": "usage_usec 1",
        "pids.max": 64,
        "memory.swap.current": 0,
        "memory.swap.max": 0,
    }.items():
        (path / file).write_text(str(value))
    db = lr.charge(7, path.name)
    assert db["peak"] is None and db["current"] == MIB
    (path / "memory.peak").write_text(str(2 * MIB))
    assert lr.charge(7, path.name)["peak"] == 2 * MIB
    with pytest.raises(Rejected):
        lr.charge(8, "b" * 64)
    (path / "memory.events").unlink()
    with pytest.raises(OSError):
        lr.charge(7, path.name)


@pytest.mark.parametrize(
    "index,path,value",
    [
        (0, "free.1", 8 * GIB - 1),
        (30, "available_kib", 4352 * 1024 - 1),
        (32, "available_kib", 4352 * 1024 - 1),
        (33, "available_kib", 2048 * 1024 - 1),
        (32, "docker.used_bytes", 512 * MIB + 1),
        (36, "docker.total_bytes", 2048 * MIB - 1),
        (34, "mode", "prepare"),
        (35, "mounts.temp", "2"),
        (35, "free.1", 4 * GIB - 1),
        (33, "ns", 44 * SECOND),
        (5, "ns", 4 * SECOND + 1),
        (34, "oom", 2),
        (34, "swap_in", 9),
        (35, "db.oom", 1),
        (35, "db.killed", 1),
        (35, "db.swap", 1),
        (35, "db.swap_limit", 1),
        (35, "db.limit", 513 * MIB),
        (35, "db.pids", 65),
        (35, "db.cpu", 0),
        (35, "db.quota", 99999),
        (35, "db.peak", 101 * MIB),
        (35, "db.current", 0),
        (35, "db.current", 512 * MIB + 1),
        (36, "levels", [[4352 * MIB, 3000 * MIB]]),
        (0, "available_kib", True),
    ],
)
def test_reject(index, path, value):
    data = rows()
    obj = data[index]
    *parents, k = path.split(".")
    for parent in parents:
        obj = obj[parent]
    obj[k] = value
    with pytest.raises(Rejected):
        lr.replay(data)


def test_global_high_water_and_cumulative():
    data = rows()
    data[1]["free"]["1"] -= 2 * GIB
    data[15]["free"]["2"] -= 2 * GIB
    data[33]["available_kib"] = 2048 * 1024
    ledger = lr.replay(data[:-1])
    assert ledger.growth == 4 * GIB
    assert not ledger.budget(0)["allowed"]
    assert ledger.minimum == 2048
    data[-1]["free"]["1"] -= 2 * GIB + 1
    with pytest.raises(Rejected, match="disk_runtime"):
        lr.replay(data)


def test_disk_and_peak_projection():
    data = rows()[:-1]
    extra = 177 * MIB
    data[-1]["free"]["2"] = 4 * GIB + extra
    # 1.3 * (peak + 8 MiB) <= 512 MiB
    cap = 512 * MIB * 10 // 13 - 8 * MIB
    for row in data:
        if row["db"]:
            row["db"]["peak"] = cap
    b = lr.replay(data).budget(0)
    assert b["allowed"] and b["source"] == "memory.peak" and b["cap_mib"] == 512
    assert (b["additional_bytes"], b["b_mib"], b["e_mib"]) == (extra, 2100, 43)
    data[-1]["db"]["peak"] += 1
    assert not lr.replay(data).budget(0)["allowed"]
    data[-1]["db"]["peak"] -= 1
    data[-1]["free"]["2"] -= 1
    assert not lr.replay(data).budget(0)["allowed"]


def test_paging_and_m0():
    data = rows()
    for i, row in enumerate(data[-3:], 1):
        row["swap_out"] += i
    assert lr.replay(data[:-1]).streak == 2
    with pytest.raises(Rejected, match="paging"):
        lr.replay(data)
    data = rows()[:-1]
    data[1]["available_kib"] = 10000 * 1024
    data[33]["available_kib"] = (4352 + 1700) * 1024
    b = lr.replay(data).budget(0)
    assert b["b_mib"] == 2210 and b["m0_mib"] == 4352
    assert b["source"] == "sampled" and b["allowed"]
    data[33]["available_kib"] += 100 * 1024
    assert not lr.replay(data).budget(0)["allowed"]


def transition(monkeypatch, late=4352):
    guard = lr.Guard(Mock())
    data = rows()
    time = SimpleNamespace(monotonic_ns=lambda: guard.rows[-1]["ns"], sleep=Mock())
    monkeypatch.setattr(lr, "time", time)
    data[-2]["available_kib"] = late * 1024

    def read(mode, *_):
        row = data[len(guard.rows)]
        assert row["mode"] == mode
        return row

    monkeypatch.setattr(lr, "measure", read)
    guard._take("prepare")
    guard.thread = Mock()
    guard.thread.is_alive.return_value = True
    guard.admit()
    assert time.sleep.call_count == 30
    guard.attach(7, "a" * 64)
    total, stage, failed = guard.checkpoint_snapshot()
    assert total == stage and not failed and guard.estimate(total, 0)["allowed"]
    return guard


def test_late_decline_prevents_first_transaction(monkeypatch):
    guard = transition(monkeypatch, 2500)
    monkeypatch.setattr(trial, "proof", lambda *_: "generated")
    writer = Mock()
    job = trial.Trial(
        trial.Fixture(1000, 2, 1),
        Mock(queries=["synthetic"]),
        guard,
        None,
        writer,
        None,
        {"checks": {}},
    )
    with pytest.raises(Rejected, match="stage_b_budget"):
        job.seed({"g2": {"relation_delta": 0}})
    assert guard.failed.is_set() and not guard.decision["allowed"] and guard.split is None
    with pytest.raises(Rejected):
        guard.enter_b(0)
    writer.transaction.assert_not_called()
    writer.execute.assert_not_called()


def test_transition_and_latch(monkeypatch):
    guard = transition(monkeypatch)
    all_a, a, estimate = guard.enter_b(0)
    assert all_a == a and estimate["mode"] == "enter"
    guard._take("active")
    total, b, failed = guard.snapshot()
    assert a + b == total and not failed
    with pytest.raises(Rejected):
        guard.enter_b(0)
    assert guard.failed.is_set()


def test_failed_sample_stale_and_oom(monkeypatch):
    guard = transition(monkeypatch)
    monkeypatch.setattr(lr, "measure", Mock(side_effect=PermissionError()))
    with pytest.raises(PermissionError):
        guard.enter_b(0)
    assert guard.failed.is_set()
    guard = transition(monkeypatch)
    lr.time.monotonic_ns = lambda: guard.rows[-1]["ns"] + lr.TTL
    with pytest.raises(Rejected):
        guard.check()
    assert guard.failed.is_set()


@pytest.mark.parametrize(
    "fault", ["none", "requested", "exited", "missing", "during_sample", "during_budget"]
)
def test_live_sampler_at_seed(monkeypatch, fault):
    guard = lr.Guard(Mock())
    release = threading.Event()
    if fault == "requested":
        monkeypatch.setattr(guard, "loop", lambda: release.wait(5))

    def measure(mode, *_):
        if fault == "during_sample" and mode == "enter":
            guard.stop.set()
        return tick(len(guard.rows), mode)

    monkeypatch.setattr(lr, "measure", measure)
    monkeypatch.setattr(
        lr, "time", SimpleNamespace(monotonic_ns=lambda: guard.rows[-1]["ns"], sleep=Mock())
    )
    monkeypatch.setattr(trial, "proof", lambda *_: "generated")
    scope = Mock(return_value=nullcontext())
    monkeypatch.setattr(trial, "scope", scope)
    writer = Mock()
    task = trial.Trial(
        trial.Fixture(1000, 2, 1),
        Mock(queries=["synthetic"]),
        guard,
        None,
        writer,
        None,
        {"checks": {}},
    )
    with (
        nullcontext() if fault == "none" else pytest.raises(Rejected, match="stale_or_failed"),
        guard,
    ):
        guard.admit()
        guard.attach(7, "a" * 64)
        guard.checkpoint_snapshot()
        worker = guard.thread
        try:
            if fault == "requested":
                guard.stop.set()
                assert worker.is_alive()
            elif fault == "exited":
                guard.stop.set()
                worker.join(2)
                assert not worker.is_alive()
            elif fault == "missing":
                guard.thread = None
            elif fault == "during_budget":
                budget = guard.ledger.budget

                def interrupt(growth):
                    result = budget(growth)
                    guard.stop.set()
                    return result

                monkeypatch.setattr(guard.ledger, "budget", interrupt)
            assert not guard.failed.is_set()
            task.seed({"g2": {"relation_delta": 0}})
        finally:
            guard.thread = worker
            release.set()
            if fault != "none":
                assert (scope.call_count, writer.execute.call_count) == (0, 0)
    if fault == "none":
        assert guard.decision["allowed"] and guard.split
        assert (scope.call_count, writer.execute.call_count) == (1, 1)
        assert guard.snapshot()[1][-1]["mode"] == "active"
        assert not worker.is_alive()
    else:
        assert guard.failed.is_set() and guard.split is None
        guard.rows[-1]["available_kib"] = 8192 * 1024
        with pytest.raises(Rejected):
            task.seed({"g2": {"relation_delta": 0}})
        scope.assert_not_called()
        writer.execute.assert_not_called()


@pytest.mark.parametrize("boundary", ["admit", "attach", "checkpoint"])
def test_stopped_sampler_blocks_foreground(monkeypatch, boundary):
    guard = lr.Guard(Mock())
    monkeypatch.setattr(lr, "measure", lambda mode, *_: tick(len(guard.rows), mode))
    monkeypatch.setattr(
        lr, "time", SimpleNamespace(monotonic_ns=lambda: guard.rows[-1]["ns"], sleep=Mock())
    )
    with pytest.raises(Rejected, match="stale_or_failed"), guard:
        if boundary == "admit":
            guard.stop.set()
        guard.admit()
        if boundary == "attach":
            guard.stop.set()
        guard.attach(7, "a" * 64)
        guard.stop.set()
        guard.checkpoint_snapshot()
    assert guard.failed.is_set() and guard.split is None
