"""Regress delayed initial sampling without changing the heartbeat limit."""

import threading
import time

import pytest

from experiments.workbench import pulse


class Pipe:
    def __init__(self):
        self.messages = []

    def send(self, event):
        self.messages.append(event)

    def close(self):
        pass


def test_slow_injection_starts_after_successful_sample(monkeypatch):
    pipe = Pipe()

    def delayed():
        time.sleep(0.609)
        return 4096

    monkeypatch.setattr(pulse, "available", delayed)
    pulse.workload(pipe, threading.Event(), "slow")
    events = dict(pipe.messages)
    assert [key for key, _ in pipe.messages][:3] == ["ready", "sample", "work"]
    assert events["done"] - events["sample"] > pulse.FRESH


@pytest.mark.parametrize("fault", ["memory", "sample_error", "sampler_gap"])
def test_no_work_before_initial_admission(monkeypatch, fault):
    pipe = Pipe()

    def blocked():
        if fault == "memory":
            return 2047
        if fault == "sample_error":
            raise OSError
        time.sleep(pulse.FRESH + 0.3)
        return 4096

    monkeypatch.setattr(pulse, "available", blocked)
    pulse.workload(pipe, threading.Event(), "slow")
    events = dict(pipe.messages)
    assert fault in events and "work" not in events
    assert "monitor_exit" not in events
