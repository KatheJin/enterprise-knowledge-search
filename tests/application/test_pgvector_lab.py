"""Synthetic only. These tests do not connect to Docker, WSL, PostgreSQL or a model."""

import json
import math
import time
from unittest.mock import patch

import psycopg
import pytest

from experiments.pgvector import audit, cli, host
from experiments.pgvector.contract import (
    PIN,
    PROFILE,
    ROW,
    Fixture,
    Rejected,
    admit,
    canonical,
    compare,
    digest,
    encode,
    page_result,
    tie,
    wire,
)
from experiments.pgvector.trial import CANARY, denied, summary


def test_digest_and_order():
    data = json.dumps(dict(reversed(list(PROFILE.items()))))
    assert digest(data) == PIN
    assert admit(data) == canonical(json.dumps(PROFILE))
    for key, value in PROFILE.items():
        replacement = value + 1 if isinstance(value, int) else value + " "
        other = json.dumps({**PROFILE, key: replacement})
        assert digest(other) != PIN
        with pytest.raises(Rejected):
            admit(other)


@pytest.mark.parametrize("value", [None, False, 384.0, math.nan, math.inf, "384"])
def test_invalid_profile(value):
    with pytest.raises(Rejected):
        digest(json.dumps({**PROFILE, "dimensions": value}))


def test_fields():
    good = json.dumps(PROFILE)
    for raw in (
        good[:-1] + ',"schema":1}',
        json.dumps({**PROFILE, "unit": "\ud800"}),
        json.dumps({**PROFILE, "extra": 1}),
        "{}",
        "null",
        "{",
    ):
        with pytest.raises(Rejected):
            admit(raw)


def test_wire_roundtrip():
    raw = ROW.pack(1, -0.0, *([0] * 382))
    assert wire(raw)[:4] == bytes.fromhex("01800000")
    assert encode(raw).startswith("[1,-0,")
    for value in (math.inf, -math.inf, math.nan, 0, 2):
        with pytest.raises(Rejected):
            encode(ROW.pack(value, *([0] * 383)))


def test_independent_authority():
    f = Fixture(6, 1, 2)
    assert f.eligible(1, 2, 2) == {(3, 1), (6, 1)}
    f.allowed[2].clear()
    assert not f.eligible(1, 2, 2)
    f.allowed.clear()
    assert not f.eligible(1, 2, 2)
    f.grants[2] = "unknown"
    assert not f.eligible(1, 2, 2)
    f.grants[2] = "CORPUS_READ"
    f.versions[1] = 2
    f.members.remove(2)
    f.deleted.add(3)
    assert f.eligible(1, 2, 2) == {(1, 2), (4, 1), (5, 1), (6, 1)}
    for args in ((2, 2, 2), (1, 1, 2), (1, 2, 3)):
        assert not f.eligible(*args)
    f.readers.remove(2)
    assert not f.eligible(1, 2, 2)


def test_full_domain_before_numeric_tolerance():
    eligible = {(1, 1), (2, 1)}
    scores = [0, 1e-6]
    actual = [(2, 1, 0), (1, 1, 1e-6)]
    errors, order = compare(eligible, scores, actual)
    assert errors == [1e-6] * 2
    assert page_result(actual[:1], actual, order, 1) == (False, False)
    assert page_result(actual, actual, order, 10) == (False, True)
    for rows in (
        actual[:1],
        actual * 2,
        [(1, 2, 0), actual[0]],
        [(3, 1, 0), actual[1]],
        [(1, 1, 0.001), actual[0]],
        [(1, 1, math.nan), actual[0]],
        actual[::-1],
    ):
        with pytest.raises(Rejected):
            compare(eligible, scores, rows)
    with pytest.raises(Rejected):
        page_result([], actual, order, 1)
    with pytest.raises(Rejected):
        compare(eligible, [0, 3e-5], actual)
    with pytest.raises(Rejected):
        compare(eligible, scores, actual, duplicates=True)


def test_duplicate_boundary():
    docs = sorted(range(1, 61), key=tie)
    same = [(d, 1, 0) for d in docs]
    _, expected = compare({(d, 1) for d in docs}, [0] * 60, same, True)
    assert page_result(same[:50], same, expected, 50) == (True, True)


def test_resource_admission():
    floor = [3328, 1792, 1536, 33 * host.GIB, 33 * host.GIB]
    host.admission(*floor)
    for i in range(5):
        short = floor.copy()
        short[i] -= 1
        with pytest.raises(Rejected):
            host.admission(*short)
    with pytest.raises(Rejected):
        host.disk_sample(34 * host.GIB, 30 * host.GIB)
    with pytest.raises(Rejected):
        host.disk_sample(31 * host.GIB, 29 * host.GIB)


def test_latched_sample():
    monitor = host.Monitor("", (4000, 4000, 35 * host.GIB, 35 * host.GIB))
    monitor.last = time.monotonic()
    with (
        patch.object(host, "windows", return_value=2047),
        patch.object(host, "storage", return_value=35 * host.GIB),
        pytest.raises(Rejected),
    ):
        monitor.check()
    with patch.object(host, "windows", return_value=5000), pytest.raises(Rejected):
        monitor.check()
    broken = host.Monitor("", monitor.initial)
    with patch.object(host, "docker", side_effect=OSError), pytest.raises(OSError):
        broken.sample()
    assert broken.failed.is_set()


def test_registry_pin():
    image = {"os": "linux", "architecture": "amd64", "size": 162557514, "digest": host.MANIFEST}
    tag = {"digest": host.INDEX, "images": [image]}
    host.verify_tag(tag)
    for field, value in (
        ("size", 201 * host.MIB),
        ("architecture", "arm64"),
        ("digest", "changed"),
    ):
        with pytest.raises(Rejected):
            host.verify_tag({**tag, "images": [{**image, field: value}]})
    with pytest.raises(Rejected):
        host.verify_tag({**tag, "digest": "mutable"})


def test_pending_or_substituted_cluster_is_not_servable(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "IDFILE", tmp_path / "resource")
    monkeypatch.setattr(cli, "COMPLETE", tmp_path / "ready")
    identity = {"container": "test"}
    state = dict(Status="exited", Running=False, OOMKilled=False, ExitCode=0)
    cli.save_once(cli.IDFILE, identity)
    with patch.object(cli, "identity", return_value=(identity, state)):
        with pytest.raises((Rejected, FileNotFoundError)):
            cli.verified(False)
        with pytest.raises(Rejected):
            cli.verified(True)
        cli.save_once(cli.COMPLETE, identity)
        assert cli.verified(False) == identity
    with patch.object(cli, "identity", return_value=({}, state)), pytest.raises(Rejected):
        cli.verified(False)


def test_safe_failure_and_log_canary():
    with patch.object(cli, "secret", return_value="private_synthetic"):
        cli.scan("one expected rejection")
        for bad in (CANARY, "private_synthetic", "[" + ("0.5," * 13) + "]", "SCRAM-SHA-256$"):
            with pytest.raises(Rejected):
                cli.scan(bad)
    assert CANARY not in json.dumps(cli.failure(psycopg.DataError(CANARY)))
    assert CANARY not in json.dumps(cli.failure(RuntimeError(CANARY)))
    with pytest.raises(Rejected), denied({}, "unexpected"):
        raise psycopg.DataError("other")
    with pytest.raises(Rejected), denied({}, "missing"):
        pass


def test_statistics():
    assert summary(range(1, 101)) == dict(n=100, max=100, p50=50, p95=95, p99=99)
    with pytest.raises(Rejected):
        summary([math.inf])


def test_stopped_statistics_require_ordered_finite_values():
    sample = summary(range(1, 101))
    audit.statistics(sample, 100)
    for wrong in ({"n": 99}, {"p95": 1}, {"p50": math.nan}, {"max": math.inf}):
        with pytest.raises(Rejected):
            audit.statistics({**sample, **wrong}, 100)
    with pytest.raises(Rejected):
        audit.reconcile({"status": "complete"})


def test_stopped_run_scans_driver_log(tmp_path, monkeypatch):
    import logging
    from contextlib import contextmanager

    @contextmanager
    def stopped(first):
        logging.getLogger("psycopg").warning(CANARY)
        raise Rejected("monitor")
        yield

    monkeypatch.setattr(cli, "OUTPUT", tmp_path)
    monkeypatch.setattr(cli, "run", lambda *args: "")
    monkeypatch.setattr(cli, "running", stopped)
    monkeypatch.setattr(cli, "secret", lambda k: "local_value")
    with pytest.raises(Rejected, match="log_leak"):
        cli.guarded_trial()
    assert len(list(tmp_path.glob("*/part-*.json"))) == 1
    assert not list(tmp_path.glob("*/complete.json"))
