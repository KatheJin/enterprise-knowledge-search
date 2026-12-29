from copy import deepcopy

import pytest

from experiments.workbench import compare_scores as c
from experiments.workbench.showcase import scenarios


def test_generated_service_cases():
    data = scenarios()
    assert data["damaged"] == "INCOMPLETE" and data["access"] == "denied"
    assert data["diff"]["changes"]


def test_incompatible_aggregates(monkeypatch):
    key = ("original", "tfidf", "extract")
    monkeypatch.setattr(c, "GRID", (key,))
    size = dict(n=1, positive=1, negative=0)
    groups = {"original": dict.fromkeys(["all", "lang/ja", "intent/demo", "ja/demo"], size)}
    row = dict.fromkeys(c.COUNTS, 0) | size | dict(hits=1, mrr10=1, mean_ms=2, missed=1)
    record = dict(
        status="COMPLETE",
        protocol=c.PROTOCOL,
        seals=c.FROZEN | {"harbor": c.SEAL},
        results=[
            dict(status="COMPLETE", key=key, groups={k: dict(row) for k in groups["original"]})
        ],
    )

    def seal(r):
        return r | dict(digest=c.digest(r))

    assert c.validate(seal(record), groups)
    for field, value in [
        ("key", ("original", "unknown", "extract")),
        ("status", "INCOMPLETE"),
        ("groups", {}),
    ]:
        bad = deepcopy(record)
        bad["results"][0][field] = value
        with pytest.raises(ValueError):
            c.validate(seal(bad), groups)
    for field, value in [
        ("n", 2),
        ("mean_ms", float("inf")),
        ("mrr10", -1),
        ("wrong", 1),
        ("hits", 0),
    ]:
        bad = deepcopy(record)
        bad["results"][0]["groups"]["all"][field] = value
        with pytest.raises(ValueError):
            c.validate(seal(bad), groups)
