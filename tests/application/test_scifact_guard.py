"""No real resource counters, external files, or inference."""

import io
import json
import math
import os
import stat
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from threading import Event, current_thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from scifact_clock import Machine
from scifact_samples import CANARY

from experiments.scifact_vector import cli, record
from experiments.scifact_vector.guard import (
    FLOOR,
    IMPORT,
    INFERENCE,
    READ,
    RESERVE,
    START,
    WAIT,
    Failure,
    Guard,
    GuardStop,
    Origin,
    Phase,
    Point,
    Reason,
    resource_line,
)
from experiments.scifact_vector.protocol import direct, read, timed
from tools.embedding_check import ResourceError

SHA = "1" * 40


def test_boundaries():
    m = Machine()
    assert (START, RESERVE, FLOOR) == (4352, 2048, 31744)
    with m.guard as g:
        assert m.now == 30 and g.samples == 63 and g.admitted == 4352
        m.ram = 2048
        assert g.require(0) == 2048
        m.ram = RESERVE + math.ceil(IMPORT * 1.3)
        assert g.require(IMPORT) == m.ram
    assert g.evidence()["min_available_mib"] == 2048


@pytest.mark.parametrize("sample", [16, 32])
def test_stability_reset(sample):
    m = Machine()
    reads = 0

    def memory():
        nonlocal reads
        reads += 1
        # Initial monitor and each one-second tick precede the foreground sample.
        return (4351 if reads == (sample * 2 if sample == 16 else 63) else 4352, 110, 60)

    m.guard.memory = memory
    with m.guard as g:
        assert g.window == [START] * 31 and m.now == (46 if sample == 16 else 61)
        assert g.minimum == 4351


@pytest.mark.parametrize(
    "extra,drop,allowed",
    [
        (READ, 2200, False),
        (IMPORT, 2200, False),
        (INFERENCE, 2200, False),
        (IMPORT, 3900, True),
        (IMPORT, 2047, False),
    ],
)
def test_observer_during_disk(extra, drop, allowed):
    # Real observer, synthetic seconds. Block only the foreground disk call.
    tick = Event()
    published = Event()
    ram = 4500
    now = 0
    calls = []

    class Observed(Guard):
        def sample(self, *, monitor=False, **kwargs):
            try:
                return super().sample(monitor=monitor, **kwargs)
            finally:
                if monitor:
                    if self.minimum <= drop:
                        published.set()
                    tick.set()

    def step(seconds):
        nonlocal now
        now += seconds
        tick.clear()
        assert tick.wait(3)

    def disk():
        nonlocal ram
        if current_thread() is not guard.worker and guard.admitted and ram == 4500:
            ram = drop
            assert published.wait(3)
            assert guard.minimum == drop
        return FLOOR

    guard = Observed(memory=lambda: (ram, 100, 80), disk=disk, clock=lambda: now, pause=step)
    try:
        with guard:
            assert guard.window == [4500] * 31 and guard.admitted == 4500
            guard.waited = WAIT - 1
            timed(guard, extra, lambda: calls.append(ram))
    except ResourceError:
        assert not allowed
    assert published.is_set() and not guard.worker.is_alive()
    assert calls == ([drop] if allowed else [])
    assert guard.failed is not allowed
    if allowed:
        assert guard.first is None
    elif drop < RESERVE:
        assert guard.first.source is Origin.BACKGROUND
        assert guard.first.reason is Reason.MEMORY and guard.first.value == drop
    else:
        assert guard.first.source is Origin.FOREGROUND
        assert guard.first.reason is Reason.WAIT and guard.first.value == WAIT


@pytest.mark.parametrize("at", [15, 31, 32])
def test_dip_inside_stability_read(at):
    machine = Machine()
    g = machine.guard
    machine.ram = 4500
    reads = 0

    def disk():
        nonlocal reads
        reads += 1
        if reads == (2 * at if at < 32 else 63):
            machine.ram = 4300
            g.sample(monitor=True)
            machine.ram = 4400
        return FLOOR

    g.disk = disk
    with g:
        assert g.window == [4400] * 31 and g.admitted == 4400


@pytest.mark.parametrize("extra", [READ, IMPORT, INFERENCE])
def test_recovery_needs_new_admission(extra):
    machine = Machine()
    g = machine.guard
    with g:

        def disk():
            g.disk = lambda: FLOOR
            machine.ram = 2200
            g.sample(monitor=True)
            return FLOOR

        def recover(seconds):
            machine.ram = 4500
            machine.step(seconds)

        calls = []
        g.disk = disk
        g.pause = recover
        timed(g, extra, lambda: calls.append(machine.ram))
        assert calls == [4500] and g.waited == 31 and g.minimum == 2200
        assert g.first is None


@pytest.mark.parametrize("drop", [2200, 3900])
def test_publication_between_sample_and_decision(drop):
    machine = Machine()
    with machine.guard as guard:
        sample = guard.sample
        injected = False

        def interleaved(**kwargs):
            nonlocal injected
            value = sample(**kwargs)
            if not kwargs and not injected:
                injected = True
                machine.ram = drop
                sample(monitor=True)
                machine.ram = 4500
                sample(monitor=True)
            return value

        guard.sample = interleaved
        calls = []
        timed(guard, IMPORT, lambda: calls.append(machine.now))
        # A later high tick cannot erase the dip. A healthy overlap needs no retry.
        assert calls == [31 if drop == 2200 else 30]


def test_wait_deadline():
    m = Machine()
    m.ram = 4351
    with pytest.raises(ResourceError), m.guard:
        pytest.fail()
    assert m.now == WAIT and m.guard.failed and not m.live
    assert m.guard.first.fields() == dict(
        phase="admission",
        point="before",
        source="foreground",
        reason="wait_exhausted",
        elapsed_ms=600000,
        limit_ms=600000,
    )


@pytest.mark.parametrize(
    "failure",
    [
        "disk",
        "disk_error",
        "ram",
        "nan",
        "inf",
        "negative",
        "bool",
        "cancel",
        "stale",
        "dead",
        "slow",
    ],
)
def test_latched(failure):
    m = Machine()
    with pytest.raises(ResourceError), m.guard as g:
        match failure:
            case "disk":
                m.free = FLOOR - 1
            case "disk_error":
                g.disk = Mock(side_effect=OSError)
            case "ram":
                m.ram = 2047
            case "nan":
                m.ram = math.nan
            case "inf":
                m.ram = math.inf
            case "negative":
                m.ram = -1
            case "bool":
                m.ram = True
            case "cancel":
                g.stop.set()
            case "stale":
                m.tick = False
                m.step(3)
            case "dead":
                m.live = False
            case "slow":

                def delayed():
                    m.now += 3
                    return START, 10, 10

                g.memory = delayed
        with pytest.raises((ResourceError, OSError)):
            g.require(0)
        m.free = FLOOR
        m.ram = START
        m.live = True
        g.require(0)
    assert m.guard.failed
    expected = {
        "disk": Reason.DISK,
        "disk_error": Reason.COUNTER,
        "ram": Reason.MEMORY,
        "cancel": Reason.MONITOR,
        "dead": Reason.MONITOR,
        "stale": Reason.HEARTBEAT,
        "slow": Reason.SAMPLE,
    }
    assert m.guard.first.reason is expected.get(failure, Reason.INVALID)


def test_real_observer_synthetic_counters():
    g = Guard(memory=lambda: (START, 100, 100), disk=lambda: FLOOR)
    with patch.object(g, "admit"), g:
        assert g.worker.is_alive()
        g.require(0)
    assert g.exited and not g.failed
    g = Guard(memory=Mock(side_effect=OSError), disk=lambda: FLOOR)
    with pytest.raises(ResourceError), g:
        pytest.fail()
    assert g.failed and not g.worker.is_alive()
    assert g.first.source is Origin.BACKGROUND and g.first.reason is Reason.COUNTER


@pytest.mark.parametrize("publish", [False, True])
def test_exit_heartbeat_publication(publish):
    comparing = Event()
    probed = Event()
    now = 30.0
    comparisons = []

    class Observed(Guard):
        def fresh(self, now):
            if self.phase is Phase.EXIT and self.point is Point.DURING:
                comparing.set()
                if publish:
                    assert probed.wait(3)
                comparisons.append((now, self.beat))
            super().fresh(now)

        def sample(self, *, monitor=False, **kwargs):
            nonlocal now
            if monitor and publish and self.ready.is_set() and not probed.is_set():
                assert comparing.wait(3)
                now += 0.05
                if self.lock.acquire(blocking=False):
                    self.lock.release()
                    value = super().sample(monitor=True)
                    probed.set()
                    return value
                # Let the foreground finish before trying to publish under its lock.
                probed.set()
            return super().sample(monitor=monitor, **kwargs)

    g = Observed(memory=lambda: (START, 100, 80), disk=lambda: FLOOR, clock=lambda: now)
    try:
        with patch.object(g, "admit"), g:
            assert g.worker.is_alive()
    except GuardStop as error:
        pytest.fail(f"{comparisons}: {error.failure.fields()}")
    finally:
        assert g.exited and not g.worker.is_alive()
    assert comparisons == [(30.0, 30.0)]
    assert g.beat == (30.05 if publish else 30.0)
    assert not g.failed and g.first is None


@pytest.mark.parametrize(
    "delta,reason", [(-0.05, Reason.INVALID), (2, None), (2.0001, Reason.HEARTBEAT)]
)
def test_exit_clock_boundaries(delta, reason):
    m = Machine()
    g = m.guard

    def clock():
        if g.phase is Phase.EXIT and g.point is Point.DURING:
            return m.now + delta
        return m.now

    g.clock = clock
    if reason is None:
        with g:
            pass
        assert g.first is None
    else:
        with pytest.raises(GuardStop), g:
            pass
        assert g.first.phase is Phase.EXIT and g.first.point is Point.DURING
        assert g.first.reason is reason
    assert g.exited and not g.worker.is_alive()


@pytest.mark.parametrize("phase", ["start", "join", "exit"])
def test_lifecycle(phase):
    m = Machine()
    worker = m.guard.worker
    if phase == "start":
        worker.start = Mock(side_effect=RuntimeError)
    if phase == "join":
        worker.join = Mock()
    if phase == "exit":
        worker.join = lambda _: setattr(m, "live", False)
    with pytest.raises(RuntimeError), m.guard:
        pass
    assert m.guard.failed


@pytest.mark.parametrize("delay", [2, 2.0001])
@pytest.mark.parametrize("location", ["sample", "decision", "heartbeat"])
def test_timing_diagnostics(location, delay):
    m = Machine()
    g = m.guard

    def exercise():
        with g:
            g.set_phase(Phase.IMPORT)
            if location == "sample":

                def delayed():
                    m.now += delay
                    return FLOOR

                g.disk = delayed
            elif location == "decision":
                sample = g.sample

                def delayed(**kwargs):
                    value = sample(**kwargs)
                    m.now += delay
                    return value

                g.sample = delayed
            else:
                m.now += delay
            g.require(IMPORT)
            # Continue with fresh synthetic counters for normal shutdown.
            if location == "decision":
                g.sample = sample
            g.disk = lambda: FLOOR

    if delay == 2:
        exercise()
        assert g.first is None and g.exited
    else:
        with pytest.raises(GuardStop) as error:
            exercise()
        reason = {
            "sample": "slow_sample",
            "decision": "slow_decision",
            "heartbeat": "stale_heartbeat",
        }[location]
        assert json.loads(resource_line(error.value))["diagnostic"] == dict(
            reason=reason,
            source="foreground",
            phase="import",
            point="before",
            elapsed_ms=2001,
            limit_ms=2000,
        )


def test_active_work_does_not_consume_wait_budget():
    m = Machine()
    with m.guard as g:
        g.set_phase(Phase.DOCUMENTS)
        for _ in range(WAIT + 1):
            m.step(1)
        g.require(INFERENCE)
        assert g.waited == 30 and m.now > WAIT
    assert g.exited and g.first is None


def test_first_observation_survives_later_failures():
    m = Machine()
    with pytest.raises(GuardStop) as error, m.guard as g:
        g.set_phase(Phase.LOAD)
        g.require(IMPORT)
        m.ram = 2047.75
        with pytest.raises(GuardStop):
            g.sample(monitor=True)
        m.ram = START
        g.set_phase(Phase.RECORD)
        g.fail()
        m.free = 0
        g.worker.join = Mock(side_effect=RuntimeError(CANARY))
        g.require(0)
    assert error.value.failure is g.first
    assert g.first.fields() == dict(
        phase="model_load",
        point="during",
        source="background",
        reason="memory_floor",
        available_mib=2047,
        limit_mib=2048,
    )


@pytest.mark.parametrize(
    "field,bad",
    [
        ("phase", CANARY),
        ("point", CANARY),
        ("source", CANARY),
        ("reason", CANARY),
        ("value", CANARY),
        ("value", True),
        ("value", -1),
        ("value", math.nan),
        ("value", math.inf),
        ("value", 2**53),
    ],
)
def test_malformed_snapshot_never_reaches_stdout(field, bad):
    values = dict(
        phase=Phase.INPUT,
        point=Point.BEFORE,
        source=Origin.FOREGROUND,
        reason=Reason.MEMORY,
        value=2047,
    )
    values[field] = bad
    assert_resource_fallback(GuardStop(Failure(**values)))


def assert_resource_fallback(error):
    out, err = io.StringIO(), io.StringIO()
    with (
        patch.object(cli, "execute", side_effect=error),
        redirect_stdout(out),
        redirect_stderr(err),
    ):
        assert cli.main(["run", "--commit", SHA]) == 1
    assert out.getvalue() == '{"stage":"stopped","cause":"resources"}\n'
    assert not err.getvalue()


def test_unknown_failure_and_rendering_error():
    m = Machine()
    m.guard.fail()
    with pytest.raises(GuardStop) as error:
        m.guard.check()
    assert json.loads(resource_line(error.value))["diagnostic"] == dict(
        phase="admission", point="before", source="foreground", reason="unknown"
    )
    with patch.object(Failure, "fields", side_effect=OSError(CANARY)):
        assert_resource_fallback(error.value)
    assert_resource_fallback(ResourceError(CANARY))


def test_snapshot_capture_failure_still_latches():
    g = Machine().guard
    with patch("experiments.scifact_vector.guard.Failure", side_effect=MemoryError(CANARY)):
        g.fail(Reason.DISK)
    assert g.failed and g.first is None
    with pytest.raises(GuardStop) as error:
        g.check()
    assert_resource_fallback(error.value)


def test_files(tmp_path):
    root = tmp_path.resolve()
    file = root / "fixture"
    record.write(file, {"fixture": True})
    with pytest.raises(FileExistsError):
        record.write(file, {})
    with pytest.raises(ValueError):
        read(file, 1)
    with pytest.raises(ValueError):
        record.location("../" + "1" * 32)
    original = Path.lstat

    def linked(path):
        if path == file:
            return SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=2)
        return original(path)

    with patch.object(Path, "lstat", linked), pytest.raises(ValueError):
        read(file, 100)
    if os.name == "posix":
        os.link(file, root / "alias")
        with pytest.raises(ValueError):
            read(file, 100)
        (root / "symlink").symlink_to(file)
        with pytest.raises(ValueError):
            read(root / "symlink", 100)

    def junction(path):
        if path == root:
            return SimpleNamespace(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return original(path)

    with patch.object(Path, "lstat", junction), pytest.raises(ValueError):
        direct(root, directory=True)


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--help"],
        ["run"],
        ["run", "--commit", "a" * 39],
        ["run", "--commit", SHA, "--path", CANARY],
        ["audit", "--commit", SHA, "--run", "../" + CANARY],
    ],
)
def test_no_access(args):
    stream = io.StringIO()
    with patch.object(cli, "execute") as execute, redirect_stdout(stream), redirect_stderr(stream):
        assert cli.main(args) == (0 if args in ([], ["--help"]) else 1)
    execute.assert_not_called()
    assert CANARY not in stream.getvalue()


@pytest.mark.parametrize("head,status", [("2" * 40, b""), (SHA, b"?? path"), (SHA, b"M path")])
def test_checkout_change(head, status):
    responses = [os.fsencode(cli.ROOT), head.encode(), status]
    with (
        patch.object(cli.subprocess, "run", side_effect=[Mock(stdout=v) for v in responses]),
        pytest.raises(ValueError),
    ):
        cli.checkout(SHA)
