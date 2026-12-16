"""Exercise the Windows pause rules without changing the machine or accessing a database."""

import pytest

from tools import ingest_resources as budget


@pytest.mark.parametrize("recover", [False, True])
def test_host_budget_boundary(monkeypatch, recover, capsys):
    elapsed = [0]
    observed = []

    def wait(seconds):
        observed.append(seconds)
        elapsed[0] += seconds

    def host():
        return 2 * budget.GIB - int(not recover or elapsed[0] < 60)

    monkeypatch.setattr(budget, "sleep", wait)
    monkeypatch.setattr(budget, "monotonic", lambda: elapsed[0])
    monkeypatch.setattr(budget, "windows_memory", host)
    monitor = budget.WindowsBudget.__new__(budget.WindowsBudget)
    monitor.output = {}
    if recover:
        monitor.host()
    else:
        with pytest.raises(budget.ReserveReached, match="Timed out after 600s.*Retry"):
            monitor.host()
    out, err = capsys.readouterr()
    assert not out and "2048 MiB required" in err and "Retrying in 30s" in err
    assert "Waited 30s" in err
    assert ("restored after 60s" in err) == recover
    assert observed == [30] * (2 if recover else 20)
    assert monitor.output["paused_s"] == (60 if recover else 600)
    assert monitor.next_check == 0
