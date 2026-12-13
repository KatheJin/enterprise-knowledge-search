from math import log2

import pytest

from tools.retrieval_metrics import aggregate, score, split, timing


def test_duplicate_hits_and_graded_gain():
    metrics = score(["miss", "low", "low", "high"], {"low": 1, "high": 2, "absent": 1})
    assert metrics["precision5"] == 2 / 5
    assert metrics["precision10"] == 2 / 10
    assert metrics["recall5"] == metrics["recall10"] == 2 / 3
    assert metrics["mrr10"] == 1 / 2
    assert metrics["ndcg10"] == pytest.approx((1 / log2(3) + 3 / 2) / (3 + 1 / log2(3) + 1 / 2))


def test_cutoffs_failure_and_zero_queries():
    qrels = {"good": 1}
    result = aggregate(
        [(0.01, [], qrels), (0.02, None, qrels), (0.03, ["a", "b", "c", "d", "e", "good"], qrels)]
    )
    assert result["failed"] == result["empty"] == 1 and result["count"] == 3
    assert result["recall5"] == 0 and result["recall10"] == 1 / 3
    assert result["mrr10"] == pytest.approx(1 / 18)
    assert result["p50_ms"] == 20 and result["p95_ms"] == result["p99_ms"] == 30
    assert result["qps"] == 50
    assert timing([1] * 99 + [4])["p99_ms"] == 1000
    with pytest.raises(ValueError):
        score([], {})


def test_grouped_split_is_stable_and_quarantines_test_collisions():
    queries = {"a": "plain", "b": "plain", "c": "collision", "d": "collision", "e": "untagged"}
    train = {key: {"positive": 1} for key in "abc"}
    train["e"] = {"zero": 0}
    test = {"d": {"positive": 1}}
    groups, digest = split(queries, train, test)
    assert groups["collision"] == ["c"] and groups["no_positive"] == ["e"]
    assert ["a", "b"] in groups.values()
    assert (groups, digest) == split(queries, dict(reversed(list(train.items()))), test)
    train["b"]["positive"] = 2
    assert split(queries, train, test)[1] != digest
    with pytest.raises(ValueError):
        split(queries, train, train)
