"""Read only sealed generated aggregates. No inferred scores for absent data."""

import math
from collections import Counter, defaultdict

from experiments.workbench.scorecard import (
    COUNTS,
    FROZEN,
    GRID,
    PROTOCOL,
    SEAL,
    SETS,
    digest,
    ensure,
    manifest,
)


def denominators():
    groups = {}
    for name in SETS:
        by = defaultdict(Counter)
        for _, _, (_, _, lang, intent, pos) in manifest(name):
            for k in ("all", "lang/" + lang, "intent/" + intent, lang + "/" + intent):
                by[k].update(n=1, positive=int(pos), negative=int(not pos))
        groups[name] = dict(by)
    return groups


def validate(value, groups):
    data = dict(value)
    expected = data.pop("digest")
    ensure(digest(data) == expected and set(data) == {"status", "protocol", "seals", "results"})
    ensure(data["status"] == "COMPLETE" and data["protocol"] == PROTOCOL)
    ensure(data["seals"] == FROZEN | {"harbor": SEAL})
    ensure(tuple(tuple(row["key"]) for row in data["results"]) == GRID)
    for entry in data["results"]:
        dataset, _, mode = entry["key"]
        ensure(entry["status"] == "COMPLETE" and set(entry) == {"key", "groups", "status"})
        totals = entry["groups"]
        ensure(totals.keys() == groups[dataset].keys())
        for k, t in totals.items():
            ensure(set(t) == set(COUNTS) | {"mrr10", "mean_ms"})
            ensure(all(type(t[key]) is int and 0 <= t[key] <= 10000 for key in COUNTS))
            ensure(all(t[key] == count for key, count in groups[dataset][k].items()))
            ensure(t["hits"] <= t["positive"] and t["extra"] <= t["exact"] == t["claims"])
            ensure(t["timeout"] == t["invalid"] == 0)
            ensure(t["qualifier"] + t["attribution"] <= t["wrong"])
            ensure(
                type(t["mean_ms"]) in (int, float)
                and math.isfinite(t["mean_ms"])
                and t["mean_ms"] >= 0
            )
            ensure(
                (isinstance(t["mrr10"], (float, int)) and 0 <= t["mrr10"] <= 1)
                if t["positive"]
                else t["mrr10"] is None
            )
            if mode == "search":
                ensure(not any(t[key] for key in ("facts", "correct", "missed", "wrong", "claims")))
            else:
                ensure(t["facts"] + t["missed"] <= t["positive"] and t["correct"] <= t["negative"])
                ensure(sum(t[key] for key in ("facts", "missed", "wrong", "correct")) == t["n"])
                ensure(t["facts"] + t["wrong"] <= t["claims"])
        for k, t in totals.items():
            if k == "all":
                children = [v for g, v in totals.items() if g.startswith("lang/")]
            elif k.startswith("lang/"):
                children = [v for g, v in totals.items() if g.startswith(k[5:] + "/")]
            elif k.startswith("intent/"):
                children = [
                    v
                    for g, v in totals.items()
                    if g.split("/", 1)[0] not in ("intent", "lang", "all")
                    and g.split("/", 1)[1] == k[7:]
                ]
            else:
                continue
            ensure(all(sum(v[m] for v in children) == t[m] for m in COUNTS))
            for metric, weight, eps in [("mrr10", "positive", 1.1e-6), ("mean_ms", "n", 1.1e-4)]:
                if t[weight]:
                    mean = sum((v[metric] or 0) * v[weight] for v in children) / t[weight]
                    ensure(abs(t[metric] - mean) <= eps)
    return data["results"]


def compare(before, after):
    try:
        groups = denominators()
        left, right = validate(before, groups), validate(after, groups)
        return dict(status="COMPLETE", before=left, after=right)
    except (TypeError, ValueError, KeyError, AttributeError, IndexError, OverflowError):
        return dict(status="INCOMPLETE")
