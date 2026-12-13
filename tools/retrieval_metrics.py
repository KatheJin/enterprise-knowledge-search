"""Frozen SciFact eligibility, exact-text grouping and macro document metrics."""

import hashlib
import json
from collections import defaultdict
from math import ceil, log2

SEED = "eks-scifact-fts-v1"
METRICS = ("recall5", "recall10", "precision5", "precision10", "mrr10", "ndcg10")


def split(queries, train, test):
    if train.keys() & test.keys():
        raise ValueError("Overlapping split IDs")
    frozen = {queries[k] for k in test}
    groups = defaultdict(list)
    for key, labels in train.items():
        text = queries[key]
        digest = hashlib.sha256((SEED + "\0" + text).encode()).hexdigest()
        if text in frozen:
            name = "collision"
        elif not any(score > 0 for score in labels.values()):
            name = "no_positive"
        else:
            name = "validation" if int(digest, 16) % 5 == 0 else "development"
        groups[name].append((digest, key, sorted(labels.items())))
    manifest = {k: sorted(rows) for k, rows in groups.items()}
    fingerprint = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {name: [key for _, key, _ in rows] for name, rows in manifest.items()}, fingerprint


def score(ranked, labels):
    docs = list(dict.fromkeys(ranked))[:10]
    grades = [labels.get(doc, 0) for doc in docs]
    positive = [v for v in labels.values() if v > 0]
    if not positive:
        raise ValueError("No positive judgments")
    result = {}
    for k in (5, 10):
        hits = sum(v > 0 for v in grades[:k])
        result[f"recall{k}"] = hits / len(positive)
        result[f"precision{k}"] = hits / k
    result["mrr10"] = next((1 / rank for rank, value in enumerate(grades, 1) if value > 0), 0)

    def dcg(values):
        return sum((2**gain - 1) / log2(rank + 1) for rank, gain in enumerate(values[:10], 1))

    result["ndcg10"] = dcg(grades) / dcg(sorted(positive, reverse=True))
    return result


def timing(elapsed):
    ordered = sorted(elapsed)
    return dict(
        count=len(ordered),
        qps=len(ordered) / sum(ordered),
        **{f"p{p}_ms": ordered[ceil(len(ordered) * p / 100) - 1] * 1000 for p in (50, 95, 99)},
    )


def aggregate(samples):
    # None represents a failed call. Empty successful rankings count separately.
    totals = dict.fromkeys(METRICS, 0.0)
    failures = empty = 0
    elapsed = []
    for seconds, ranked, labels in samples:
        elapsed.append(seconds)
        if ranked is None:
            failures += 1
        elif not ranked:
            empty += 1
        else:
            for name, value in score(ranked, labels).items():
                totals[name] += value
    return dict(
        failed=failures,
        empty=empty,
        **timing(elapsed),
        **{name: total / len(elapsed) for name, total in totals.items()},
    )
