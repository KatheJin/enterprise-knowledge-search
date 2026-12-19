"""Offline adversarial tests. No Docker, PostgreSQL or real model process."""

import hashlib
import io
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from experiments.pgvector import audit, cli, fixtures, host
from experiments.pgvector.contract import PIN, Rejected

DISK = 40 * host.GIB
START = (4600, 5000, DISK, DISK, 6000)


def monitor(monkeypatch, win=4600):
    guard = host.Monitor("mock", (win, *START[1:]))
    monkeypatch.setattr(host, "windows", lambda: win)
    monkeypatch.setattr(host, "storage", lambda: DISK)
    monkeypatch.setattr(host, "docker_free", lambda: 5800)
    monkeypatch.setattr(guard, "_guest", lambda: (4800, 100, 0, 42, 0, DISK))
    guard.sample()
    return guard


@pytest.mark.parametrize("when", ["checkpoint", "last_sample"])
def test_recompute(monkeypatch, when):
    guard = monitor(monkeypatch, 4200)
    monkeypatch.setattr(host, "windows", lambda: 3100)
    guard.check()
    previous = guard.snapshot()[0]
    assert host.allowed(host.expansion(guard.initial, previous, 0, 5800))
    monkeypatch.setattr(host, "windows", lambda: 2400)
    if when == "checkpoint":
        guard.check()
        monkeypatch.setattr(host, "windows", lambda: 4100)
    with pytest.raises(Rejected, match="stage_b_budget"):
        guard.enter_b(0)
    assert guard.decision["windows_remaining"] == 1860
    assert guard.snapshot()[0]["windows_min"] == 2400
    assert previous["windows_min"] == 3100
    monkeypatch.setattr(host, "windows", lambda: 5000)
    with pytest.raises(Rejected):
        guard.check()


def test_fresh_transition_and_totals(monkeypatch):
    guard = monitor(monkeypatch)
    monkeypatch.setattr(host, "windows", lambda: 3650)
    guard.check()
    total, a, budget = guard.enter_b(0)
    assert total == a and budget["windows_delta"] == 2100
    monkeypatch.setattr(host, "windows", lambda: 4300)
    guard.sample()
    cumulative, b, failed = guard.snapshot()
    assert not failed and b["windows_min"] == 4300 and cumulative["windows_min"] == 3650
    assert cumulative["samples"] == a["samples"] + b["samples"]
    with pytest.raises(Rejected, match="stage_replay"):
        guard.enter_b(0)


def test_no_stage_b_transaction_on_late_drop(monkeypatch):
    from experiments.pgvector import trial

    guard = monitor(monkeypatch, 4200)
    monkeypatch.setattr(trial, "proof", lambda *args: "generated")
    monkeypatch.setattr(host, "windows", lambda: 2400)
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
    writer.transaction.assert_not_called()
    writer.execute.assert_not_called()


def test_unstable_start_keeps_all_samples(monkeypatch):
    values = iter([4352] * 15 + [4351] + [4500] * 15)
    monkeypatch.setattr(host.time, "sleep", lambda _: None)
    monkeypatch.setattr(host, "windows", lambda: next(values))
    with pytest.raises(Rejected, match="unstable_host"):
        host.stability()


def test_boundary(monkeypatch):
    guard = monitor(monkeypatch)
    budget = host.expansion(START, guard.snapshot()[0], 0, 1536)
    for name, floor in (
        ("windows_remaining", 2048 + budget["additional_mib"]),
        ("linux_remaining", 1024),
        ("docker_headroom", 1536),
        ("disk_remaining", 30 * host.GIB),
    ):
        assert host.allowed({**budget, name: floor})
        assert not host.allowed({**budget, name: floor - 1})
    assert not host.allowed({**budget, "container_mib": 513})
    assert not host.allowed({**budget, "disk": 3 * host.GIB + 1})


@pytest.mark.parametrize(
    "field,value", [(0, 1023), (1, 513), (4, 1), (5, 29 * host.GIB), (5, 36 * host.GIB)]
)
def test_guest_latches(monkeypatch, field, value):
    guard = monitor(monkeypatch)
    reading = list(guard._guest())
    reading[field] = value
    monkeypatch.setattr(guard, "_guest", lambda: reading)
    with pytest.raises(Rejected):
        guard.sample()
    assert guard.failed.is_set()


def test_swap_stale_and_sampler(monkeypatch):
    guard = monitor(monkeypatch)
    for value in (1, 2, 3):
        monkeypatch.setattr(guard, "_guest", lambda v=value: (5000, 20, v, 50, 0, DISK))
        if value < 3:
            guard.sample()
        else:
            with pytest.raises(Rejected, match="pressure"):
                guard.sample()
    guard = monitor(monkeypatch)
    guard.last -= 13
    with pytest.raises(Rejected):
        guard.enter_b(0)
    guard = monitor(monkeypatch)
    monkeypatch.setattr(guard, "_guest", Mock(side_effect=OSError))
    with pytest.raises(OSError):
        guard.sample()
    assert guard.snapshot()[2]


def test_racing_observations(monkeypatch):
    guard = monitor(monkeypatch)
    barrier = threading.Barrier(4, timeout=3)
    readings = iter([3400, 3001, 4100, 3102])
    monkeypatch.setattr(host, "windows", lambda: next(readings))

    def tick(i):
        barrier.wait()
        (guard.sample if i % 2 else guard.check)()

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(tick, range(4)))
    total, stage, failed = guard.snapshot()
    assert total == stage and total["samples"] == 3
    assert total["windows_min"] == 3001 and not failed


class Blocked:
    def __init__(self):
        self.event = threading.Event()
        self.stdout = self
        self.returncode = None
        self.waited = False

    def read(self, n):
        self.event.wait(2)
        return b""

    def close(self):
        pass

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -1
        self.event.set()

    def wait(self, timeout):
        assert self.event.is_set() and timeout <= 5
        self.waited = True


@pytest.mark.parametrize("cause", ["deadline", "guard"])
def test_blocked_read(cause):
    proc = Blocked()

    def check():
        if cause == "guard":
            raise Rejected("latched")

    with pytest.raises(Rejected, match="latched" if cause == "guard" else "worker_timeout"):
        fixtures.collect(proc, check, time.monotonic() + 0.02)
    assert proc.waited and proc.returncode == -1


def test_abnormal_worker_and_corruption():
    proc = Mock(stdout=io.BytesIO(b"partial"), returncode=3)
    proc.poll.return_value = 3
    with pytest.raises(Rejected, match="worker_exit"):
        fixtures.collect(proc, lambda: None, time.monotonic() + 1)
    proc.kill.assert_not_called()
    proc.wait.assert_called_once()
    head = json.dumps(fixtures.FINGERPRINTS).encode() + b"\n"
    for payload in (b"x" * 128, b"partial" + hashlib.sha256(b"partial").digest()):
        with pytest.raises(Rejected):
            fixtures.decode(head + payload)


def test_reader_start_failure_still_reaps(monkeypatch):
    proc = Blocked()
    monkeypatch.setattr(threading.Thread, "start", Mock(side_effect=RuntimeError))
    with pytest.raises(RuntimeError):
        fixtures.collect(proc, lambda: None, time.monotonic() + 1)
    assert proc.waited and proc.returncode == -1


@pytest.mark.parametrize("fault", ["none", "early", "mixed", "stale", "epoch", "revived"])
def test_reader_publisher_protocol(monkeypatch, fault):
    """Exercise the event protocol against adversarial pages without a database."""
    from contextlib import contextmanager, nullcontext

    import psycopg

    from experiments.pgvector import trial

    state = {"epoch": 0, "pending": False, "allowed": []}

    @contextmanager
    def transaction():
        yield
        state.update(epoch=2, pending=False)

    class Simulation:
        def __init__(self, *args):
            self.counts = args[-1]["checks"]

        def seed(self):
            pass

        def build(self, g):
            pass

        def stage(self, g):
            pass

        def publish(self, g, back=False):
            state["epoch"] = 3 if back else 1

        def switch(self, g, db=None):
            if g == 3:
                if fault == "epoch":
                    state["epoch"] += 1
                raise psycopg.errors.RaiseException()
            state["pending"] = True
            return 2

        def metrics(self):
            return dict(epoch=state["epoch"], events=state["epoch"])

        def policy(self, actor, mode, ids):
            state["allowed"] = ids

        def page(self, actor=1):
            old = [(1, 1, 0.0), (2, 1, 1.0), (3, 1, 2.0)]
            new = [(2, 1, 0.0), (3, 1, 1.0), (1, 1, 2.0)]
            rows = new if state["epoch"] == 2 else old
            if state["pending"]:
                if fault == "early":
                    rows = new
                if fault == "mixed":
                    rows = [old[0], new[1], old[2]]
            elif fault == "stale" and state["epoch"] == 2:
                rows = old
            if actor == 2 and not (fault == "revived" and state["epoch"] == 3):
                rows = [x for x in rows if x[0] in state["allowed"]]
            return rows, 0, 0

    monkeypatch.setattr(trial, "Trial", Simulation)
    monkeypatch.setattr(trial, "connect", lambda _: nullcontext(Mock(transaction=transaction)))
    report = {"checks": {}}
    edge = Mock(docs=list(range(184)))
    with nullcontext() if fault == "none" else pytest.raises(Rejected):
        trial.publication_boundary(edge, Mock(), None, None, None, report, 1)
    assert ("reader_publisher" in report["checks"]) == (fault == "none")


def test_resume_only_reads(monkeypatch):
    observed = []
    for name in (
        "endpoint",
        "active_wsl",
        "local_credentials",
        "docker",
        "verified",
        "network_check",
        "preflight",
    ):
        monkeypatch.setattr(
            cli, name, lambda *args, key=name, **kw: observed.append((key, args, kw))
        )
    cli.check_resume()
    assert ("network_check", (), {"resume": True}) in observed
    assert ("verified", (False,), {}) in observed
    assert ("preflight", (), {"full": True}) in observed
    assert [args[0] for key, args, _ in observed if key == "docker"] == ["info"]


def series(n, x=1):
    return dict(n=n, max=x, p50=x, p95=x, p99=x)


def stage(n, window):
    def storage(epoch):
        return dict(
            epoch=epoch,
            events=epoch,
            vector_bytes=n * 1544 * min(epoch, 2),
            relations=5000000 + epoch * 100,
            projection=4000000,
            policy=2,
            wal=(5000 if n == 100 else 5060) + epoch * 20,
            retained=100,
            database=6000000,
        )

    result = dict(resource_window=window, latency={})
    for i, key in enumerate(audit.EPOCHS, 1):
        phase = dict(
            before=storage(i - 1), storage=storage(i), relation_delta=100, wal_delta=20, switch_ms=1
        )
        if i < 3:
            phase.update(load_ms=10, build_ms=11, rows_per_s=n * 100)
        for mode, m in (("full", n), ("selective", n // 3)):
            k = {
                str(k): dict(ordered=100, sets=100, db=series(100), client=series(100))
                for k in (1, 10, 50)
            }
            rnd = dict(by_k=k, db_ms=series(300), client_ms=series(300))
            phase[mode] = dict(
                eligible=m,
                rounds=[rnd] * 3,
                error=series(m * 100, 0),
                ordered=900,
                sets=900,
                near_tie_pages=0,
            )
            result["latency"][mode] = {
                **{f"{x}_ms": series(2700) for x in ("db", "client")},
                **{f"{x}_k{k}": series(900) for k in (1, 10, 50) for x in ("db", "client")},
            }
        result[key] = phase
    return result


def synthetic():
    s = host.window()
    s.update(
        windows_min=4000,
        windows_max=4600,
        linux_min=4500,
        disk_min=DISK,
        virtual_min=DISK,
        samples=5,
        container_max=100,
        cpu_usec=10,
    )
    report = {
        "format": 2,
        "status": "complete",
        "run": "b" * 32,
        "code": "a" * 40,
        "checkpoint": 2,
        "stage": 1000,
        "checks": audit.EXPECTED,
        "initial": START,
        "primary": 10800,
        "exit": audit.EXIT,
        "profile": PIN,
        "image": host.IMAGE,
        "inputs": fixtures.FINGERPRINTS,
        "100": stage(100, s),
        "1000": stage(1000, s),
        "admission_snapshot": s,
        "resources": {**s, "samples": 10, "cpu_usec": 20},
        "stage_b_estimate": host.expansion(START, s, 100, 6000),
    }
    return json.loads(json.dumps(report))


@pytest.mark.parametrize(
    "path,value",
    [
        ("stage", 100),
        ("primary", 10800.0),
        ("profile", "wrong"),
        ("image", "wrong"),
        ("code", "c" * 40),
        ("checks.diagnostics", 1200),
        ("checks.race_winner", True),
        ("checks.failed_activation", 0),
        ("100.g2.full.error.max", 1e-4),
        ("100.g1.full.error.p95", math.nan),
        ("1000.rollback.selective.eligible", 332),
        ("1000.g2.storage.retained", -1),
        ("1000.rollback.storage.vector_bytes", 0),
        ("1000.g2.wal_delta", 10),
        ("1000.g1.rows_per_s", math.inf),
        ("100.g2.full.near_tie_pages", 1),
        ("1000.g1.selective.ordered", 899),
        ("1000.g1.full.sets", 0),
        ("resources.windows_min", 4100),
        ("resources.samples", 5),
        ("resources.oom", 1),
        ("stage_b_estimate.windows_delta", 0),
        ("exit.container_exit", 1),
        ("exit.client_log_clean", False),
    ],
)
def test_invalid_record(path, value):
    r = synthetic()
    node = r
    *steps, field = path.split(".")
    for key in steps:
        node = node[key]
    node[field] = value
    with pytest.raises((Rejected, ValueError)):
        audit.validate(r, "a" * 40)


def receipts(tmp_path, monkeypatch, doc):
    folder = tmp_path / doc["run"]
    folder.mkdir()

    def write(name, value):
        raw = json.dumps(value).encode()
        (folder / name).write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    second = {**doc, "status": "stopped"}
    first = {
        **second,
        "primary": 5400,
        "stage": 100,
        "checkpoint": 1,
        "checks": {**audit.EXPECTED, "row_roundtrips": 2412, "diagnostics": 624},
        "resources": doc["admission_snapshot"],
    }
    for field in ("1000", "exit", "admission_snapshot"):
        del first[field]
    parts = [write("part-1.json", first), write("part-2.json", second)]
    marker = dict(
        parts=parts,
        checkpoint=2,
        code=doc["code"],
        run=doc["run"],
        sha256=write("aggregate.json", doc),
    )
    monkeypatch.setattr(audit, "git_read", lambda *args: doc["code"])
    return folder, write, marker


def test_success_and_receipts(tmp_path, monkeypatch):
    doc = synthetic()
    folder, write, marker = receipts(tmp_path, monkeypatch, doc)
    with pytest.raises(Rejected):
        audit.audit_folder(folder)
    write("complete.json", marker)
    (folder / "part-1.json").touch()
    assert audit.audit_folder(folder)["distances"] == 439800
    write("complete.json", {**marker, "run": "c" * 32})
    with pytest.raises(Rejected):
        audit.audit_folder(folder)
    write("complete.json", marker)
    write("aggregate.json", {**doc, "primary": 5400})
    with pytest.raises(Rejected):
        audit.audit_folder(folder)
    (folder / "part-3.json").write_bytes(b"{")
    with pytest.raises(ValueError):
        audit.audit_folder(folder)


def test_malformed_counts_and_json():
    for bad in ('{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}'):
        with pytest.raises((Rejected, ValueError)):
            audit.parse(bad)
    r = synthetic()
    del r["100"]["g2"]["full"]["rounds"][0]["by_k"]["50"]
    with pytest.raises(Rejected):
        audit.validate(r, "a" * 40)


@pytest.mark.parametrize(
    "k,matched,error,wal_shift,reason",
    [
        (1, 100, 1e-7, 0, "singleton_order"),
        (50, 99, 1e-7, 0, "full_coverage"),
        (10, 100, 0, 0, "exact_order"),
        (10, 99, 0, 0, "exact_order"),
        (None, 100, 0, -60, "stage_wal"),
        (None, 100, 0, -1, "stage_wal"),
        (None, 100, 0, 0, None),
        (1, 99, 1e-7, 1, None),
        (10, 100, 1e-7, 0, None),
        (10, 99, 1e-7, 0, None),
        (50, 100, 1e-7, 0, None),
    ],
)
def test_consistent_receipts(tmp_path, monkeypatch, k, matched, error, wal_shift, reason):
    doc = synthetic()
    for epoch in audit.EPOCHS:
        for field in ("before", "storage"):
            doc["1000"][epoch][field]["wal"] += wal_shift
        if k is not None:
            scope = doc["100"][epoch]["selective"]
            scope["error"]["max"] = error
            # One differing prefix propagates through every larger ordered page.
            for rnd in scope["rounds"]:
                for size in (1, 10, 50):
                    if size >= k:
                        rnd["by_k"][str(size)].update(
                            ordered=99, sets=matched if size == k else 100
                        )
            misses = 3 * sum(size >= k for size in (1, 10, 50))
            scope.update(ordered=900 - misses, sets=600 + 3 * matched, near_tie_pages=misses)

    # Rebuild both checkpoints, the aggregate and every hash after each mutation.
    folder, write, marker = receipts(tmp_path, monkeypatch, doc)
    write("complete.json", marker)
    if reason:
        with pytest.raises(Rejected, match=reason):
            audit.validate(doc, doc["code"])
        with pytest.raises(Rejected, match=reason):
            audit.audit_folder(folder)
    else:
        result = audit.validate(doc, doc["code"])
        assert result["ordered"] == {None: 10800, 1: 10773, 10: 10782, 50: 10791}[k]
        assert result["sets"] == 10800 - 9 * (100 - matched)
        assert result == audit.audit_folder(folder)


def prefix_counts(doc, ordered, sets):
    for epoch in audit.EPOCHS:
        scope = doc["1000"][epoch]["full"]
        scope["error"]["max"] = 1e-7
        for rnd in scope["rounds"]:
            for k, exact, matched in zip(("1", "10", "50"), ordered, sets, strict=True):
                rnd["by_k"][k].update(ordered=exact, sets=matched)
        scope.update(
            ordered=3 * sum(ordered), sets=3 * sum(sets), near_tie_pages=900 - 3 * sum(ordered)
        )


PREFIX_CASES = [
    ((99, 100, 100), (99, 100, 100), False),
    ((100, 99, 100), (100, 99, 100), False),
    ((99, 99, 99), (99, 100, 100), True),
]


@pytest.mark.parametrize("ordered,sets,valid", PREFIX_CASES)
@pytest.mark.parametrize("files", [False, True])
def test_windows_prefix(tmp_path, monkeypatch, ordered, sets, valid, files):
    doc = synthetic()
    prefix_counts(doc, ordered, sets)
    folder, write, marker = receipts(tmp_path, monkeypatch, doc)
    write("complete.json", marker)

    def check():
        return audit.audit_folder(folder) if files else audit.validate(doc, doc["code"])

    if valid:
        result = check()
        assert (result["ordered"], result["sets"]) == (10773, 10791)
    else:
        with pytest.raises(Rejected, match="ordered_prefix"):
            check()
