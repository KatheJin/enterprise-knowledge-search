"""No real resource counters, external files, or inference."""

import io
import math
import os
import stat
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from scifact_clock import Machine
from scifact_samples import CANARY

from experiments.scifact_vector import cli, record
from experiments.scifact_vector.guard import FLOOR, IMPORT, RESERVE, START, WAIT, Guard
from experiments.scifact_vector.protocol import direct, read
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


def test_wait_deadline():
    m = Machine()
    m.ram = 4351
    with pytest.raises(ResourceError), m.guard:
        pytest.fail()
    assert m.now == WAIT and m.guard.failed and not m.live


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
