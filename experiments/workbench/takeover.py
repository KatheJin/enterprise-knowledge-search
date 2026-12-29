"""Isolated, one-candidate operator protocol. No browser or product entry point."""

import json
from dataclasses import dataclass
from multiprocessing import get_context
from time import monotonic
from uuid import UUID

from eks.saved import BATCH, PROFILE


@dataclass(frozen=True, repr=False)
class Ticket:
    operator: UUID
    reader: UUID
    library: UUID
    candidate: UUID
    stamp: str
    epoch: int
    serial: int
    expires: float
    batches: int


def _driver(pipe, limit):
    # No credentials, signing key, database connection or raw material in this child.
    with pipe:
        try:
            for sequence in range(limit):
                pipe.send_bytes(json.dumps(["advance", sequence]).encode())
                if not pipe.poll(30) or pipe.recv_bytes(16) != b"next":
                    return
        except (OSError, EOFError):
            return


def supervise(ticket, read, signed_step, reserve, *, enabled=False):
    """Trusted test operator alone approves a fresh batch against a live ticket."""
    if (
        not enabled
        or not 1 <= ticket.batches <= 625
        or ticket.operator == ticket.reader
        or not 0 < ticket.expires - monotonic() <= 300
    ):
        raise PermissionError

    def check(sequence):
        reserve()
        live = read()
        if (
            monotonic() >= ticket.expires
            or not live["approved"]
            or live["profile"] != PROFILE
            or live["outdated"]
            or live["serial"] != ticket.serial + sequence * 2
            or any(
                live[k] != getattr(ticket, k)
                for k in ("operator", "reader", "library", "candidate", "stamp", "epoch")
            )
        ):
            raise PermissionError
        return live

    check(0)
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    task = ctx.Process(target=_driver, args=(child, ticket.batches))
    task.start()
    child.close()
    try:
        for i in range(ticket.batches):
            if not parent.poll(max(0, min(5, ticket.expires - monotonic()))):
                raise TimeoutError
            if json.loads(parent.recv_bytes(64)) != ["advance", i]:
                raise PermissionError
            before = check(i)
            if before["state"] not in ("building", "queued", "paused", "failed"):
                raise PermissionError
            signed_step(ticket, before["serial"])
            after = check(i + 1)
            if (
                not 0 < after["processed"] - before["processed"] <= BATCH
                or after["processed"] > after["total"]
                or after["total"] != before["total"]
            ):
                raise PermissionError
            if after["state"] == "ready" and after["total"] == after["processed"]:
                return "review"
            if after["state"] != "building":
                raise PermissionError
            parent.send_bytes(b"next")
        return "limit"
    finally:
        parent.close()
        task.join(2)
        if task.is_alive():
            task.terminate()
            task.join(2)
        if task.exitcode != 0:
            raise RuntimeError("Operator worker did not close normally")
        task.close()
