import hashlib

import pytest

from tools import regression


def test_independent_bm25_digest_must_match_order_and_frozen_metrics(monkeypatch):
    ledger = "".join(f"synthetic-{i}\n" for i in range(807))
    digest = hashlib.sha256(ledger.encode()).hexdigest()
    quality = dict(manifest=regression.SPLIT, reserved=300, excluded=2)
    for name, values in regression.BM25_EXPECTED.items():
        quality[name] = dict(
            zip(("count", *regression.METRICS), values, strict=True), failed=0, empty=0
        )
    report = dict(recipe="bm25-en-v1", documents=5183, digest=regression.SNAPSHOT, quality=quality)
    monkeypatch.setattr(regression, "BM25_RANKING", None)
    assert regression.bm25_digest(report, ledger, verify_pinned=False) == digest
    with pytest.raises(RuntimeError):
        regression.bm25_digest(report, ledger)
    monkeypatch.setattr(regression, "BM25_RANKING", digest)
    assert regression.bm25_digest(report, ledger) == digest
    for changed in (ledger[::-1], ledger.rstrip(), ledger[12:] + ledger[:12], ledger + "extra\n"):
        with pytest.raises(RuntimeError):
            regression.bm25_digest(report, changed)
    with pytest.raises(RuntimeError):
        regression.verify(report, ledger)
    quality["validation"]["recall10"] = 0.5
    with pytest.raises(RuntimeError):
        regression.bm25_digest(report, ledger, verify_pinned=False)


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
