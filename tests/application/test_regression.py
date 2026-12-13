import hashlib

import pytest

from tools import regression


def test_aggregate_match_does_not_mask_rank_drift(monkeypatch):
    ledger = "synthetic\n" * 807
    monkeypatch.setattr(regression, "RANKING", hashlib.sha256(ledger.encode()).hexdigest())
    quality = dict(manifest=regression.SPLIT, reserved=300, excluded=2)
    for name, values in regression.EXPECTED.items():
        quality[name] = dict(
            zip(("count", *regression.METRICS), values, strict=True), failed=0, empty=0
        )
    report = dict(recipe="en-or-v1", documents=5183, digest=regression.SNAPSHOT, quality=quality)
    regression.verify(report, ledger)
    with pytest.raises(RuntimeError):
        regression.verify(report, ledger.replace("synthetic", "different", 1))
    with pytest.raises(RuntimeError):
        regression.verify(report | {"recipe": "other"}, ledger)
    quality["development"]["failed"] = 1
    with pytest.raises(RuntimeError):
        regression.verify(report, ledger)
