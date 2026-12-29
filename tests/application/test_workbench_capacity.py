"""No database or external files required for stream verification."""

import json

import pytest

from experiments.workbench import capacity


def test_bounded_and_deterministic_stream():
    x = capacity.generated(100, lambda: None)
    assert x["batches"] == 2 and x["documents"] == 100
    assert x["digest"] == capacity.generated(100, lambda: None)["digest"]
    small = list(capacity.batches(100, byte_limit=700))
    assert all(capacity.decode(b) == list(map(json.loads, b.splitlines())) for b in small)
    with pytest.raises(ValueError):
        capacity.decode(b"{}")
    assert all(len(chunk) <= 700 for chunk in small)
    assert [json.loads(line)["ordinal"] for block in small for line in block.splitlines()] == list(
        range(100)
    )
    for n, limit in ((100, 4), (10001, 2**20)):
        with pytest.raises(ValueError):
            list(capacity.batches(n, byte_limit=limit))


def test_truncation_and_posting_limit(monkeypatch):
    with monkeypatch.context() as mp:
        mp.setattr(capacity, "batches", lambda n: iter(()))
        with pytest.raises(ValueError, match="Incomplete"):
            capacity.generated(100, lambda: None)
    monkeypatch.setattr(capacity, "MAX_POSTINGS", 1)
    with pytest.raises(ValueError, match="budget"):
        capacity.generated(100, lambda: None)


def test_latency_summary():
    assert capacity.measure(list(range(1, 101))) == dict(p50=50, p95=95, p99=99)
    for values in ([], [-1], [float("nan")], [float("inf")]):
        with pytest.raises(ValueError):
            capacity.measure(values)


def test_database_lane_refuses_wrong_target_before_docker(monkeypatch):
    from types import SimpleNamespace

    from experiments.workbench import database_capacity as live

    monkeypatch.setattr(live, "Settings", lambda **kwargs: SimpleNamespace(database="eks_dev"))
    monkeypatch.setattr(live, "WindowsBudget", lambda *args, **kwargs: pytest.fail("Wrong target"))
    with pytest.raises(capacity.ReserveReached):
        live.trial(100, 1, 1, None)
