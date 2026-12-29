import multiprocessing
from dataclasses import asdict
from time import monotonic
from uuid import uuid4

import pytest

from eks.saved import PROFILE
from experiments.workbench.takeover import Ticket, supervise


@pytest.mark.parametrize(
    "fault", ["off", "limit", "normal", "replace", "revoke", "service", "reserve", "replay"]
)
def test_delegation(fault):
    ticket = Ticket(
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        "s",
        2,
        0,
        monotonic() + 20,
        1 if fault == "limit" else 3,
    )
    state = dict(
        **asdict(ticket),
        profile=PROFILE,
        state="queued",
        processed=0,
        total=10,
        approved=True,
        outdated=False,
    )
    sent = []

    def reserve():
        if fault == "reserve" and sent:
            raise MemoryError

    def advance(grant, serial):
        assert grant == ticket and serial == len(sent) * 2
        sent.append(serial)
        if fault == "service":
            raise TimeoutError
        state.update(
            serial=serial + 2,
            processed=min(10, len(sent) * 8),
            state="ready" if len(sent) == 2 else "building",
        )
        if fault == "replace":
            state["candidate"] = uuid4()
        if fault == "revoke":
            state["approved"] = False
        if fault == "replay":
            state["serial"] = 0

    children = multiprocessing.active_children()

    def run():
        return supervise(ticket, state.copy, advance, reserve, enabled=fault != "off")

    if fault in ("normal", "limit"):
        assert run() == ("review" if fault == "normal" else "limit")
        assert sent == ([0, 2] if fault == "normal" else [0])
    else:
        with pytest.raises(
            {"service": TimeoutError, "reserve": MemoryError}.get(fault, PermissionError)
        ):
            run()
        assert sent == ([] if fault == "off" else [0])
    assert multiprocessing.active_children() == children
