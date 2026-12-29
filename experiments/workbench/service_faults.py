"""Exercise the real client parser with an in-process generated transport in a child."""

import json
from time import monotonic
from unittest.mock import patch

from eks.local_models import EMBEDDERS, Models
from eks.passages import CapabilityMismatch, ModelTimeout, Offline, Projection

FAULTS = {
    "service_ok": "",
    "service_restart": "restarted",
    "service_changed": "identity",
    "service_denied": "revoked",
    "service_cancel": "cancelled",
    "service_offline": "offline",
    "service_capability": "capability",
    "service_partial": "partial",
    "service_timeout": "timeout",
    "service_drift": "identity",
}


def exercise(case, ending, progress):
    client = Models(embedding=EMBEDDERS[0])
    epoch = 1
    digest = "a" * 64
    allowed = True
    calls = 0
    deadline = monotonic() + (0.2 if case == "service_timeout" else 1.8)

    def transport(path, payload, limit):
        nonlocal calls, epoch, digest, allowed
        assert limit == deadline
        if case == "service_offline":
            raise Offline()
        if path == "/api/tags":
            return {"models": [dict(name=client.embedding, digest=digest)]}
        if path == "/api/show":
            return dict(
                model_info={"family": "generated"},
                capabilities=[] if case == "service_capability" else ["embedding"],
            )
        assert path == "/api/embed" and len(payload["input"]) == 2
        calls += 1
        progress()
        if case == "service_timeout":
            ending.wait(0.25)
        if case == "service_cancel":
            ending.wait(1)
        if case == "service_restart":
            epoch += 1
        if case == "service_changed":
            digest = "b" * 64
        if case == "service_denied":
            allowed = False
        rows = [[1, 0], [0, 1]]
        return dict(
            model="other" if case == "service_drift" else client.embedding,
            embeddings=rows[:1] if case == "service_partial" else rows,
        )

    from types import SimpleNamespace

    from eks.passages import ModelUnavailable

    with patch("eks.local_models.local_call", transport):
        try:
            lease = epoch
            before = client.identity(client.embedding, deadline)
            if not allowed or ending.is_set():
                return "revoked"
            if monotonic() > deadline:
                return "timeout"

            def embed(batch):
                rows = client.embed(batch, deadline)
                if not isinstance(rows, list) or len(rows) != len(batch):
                    raise ValueError
                return rows

            projected = Projection.build(
                [SimpleNamespace(text="one"), SimpleNamespace(text="two")], embed
            )
            if calls != 1 or len(projected.rows) != 2:
                return "partial"
            if ending.is_set():
                return "cancelled"
            if not allowed:
                return "revoked"
            if monotonic() > deadline:
                return "timeout"
            if epoch != lease:
                return "restarted"
            if client.identity(client.embedding, deadline) != before:
                return "identity"
            if monotonic() > deadline:
                return "timeout"
            return ""
        except CapabilityMismatch:
            return "capability"
        except Offline:
            return "offline"
        except ModelTimeout:
            return "timeout"
        except ModelUnavailable:
            return "identity"
        except ValueError:
            return "partial"


if __name__ == "__main__":
    from experiments.workbench.pulse import compare

    for scenario, reason in {
        **FAULTS,
        "normal": "",
        "paused": "no_progress",
        "slow": "sampler_gap",
        "lost": "monitor_exit",
        "cancel": "cancelled",
    }.items():
        result = compare(scenario)
        print(json.dumps(result))
        if not result["clean"] or result["reason"] != reason or result["accepted"] != (not reason):
            raise SystemExit(1)
