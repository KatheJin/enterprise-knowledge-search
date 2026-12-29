"""Fresh isolated generated work only."""

import pytest

from experiments.workbench.pulse import Watch, compare


@pytest.mark.parametrize(
    "case,reason",
    [
        ("normal", ""),
        ("paused", "no_progress"),
        ("slow", "sampler_gap"),
        ("lost", "monitor_exit"),
        ("cancel", "cancelled"),
    ],
)
def test_independent_observer(case, reason):
    result = compare(case)
    assert result["reason"] == reason and result["accepted"] == (case == "normal")
    assert result["clean"]
    if case == "normal":
        assert result["elapsed_ms"] >= 2000 and min(result["internal"], result["external"]) > 1
    if case == "paused":
        assert result["internal"] > 1 and result["progress"] == 1
    if case == "slow":
        assert result["progress"] > 1 and result["internal"] == 1


def test_first_failure_stays_latched():
    for time, memory, reason in (
        (0.1, 2047, "memory"),
        (2.001, 4096, "observer_gap"),
        (1.1, 4096, "timeout"),
    ):
        w = Watch(0, 0, 0, 1)
        w.observe(time, memory)
        w.observe(time + 0.1, 4096)
        w.stop("later_error")
        assert w.failure == reason
    w = Watch(0, 0, 0, 10)
    w.observe(2, 2048)
    assert not w.failure
