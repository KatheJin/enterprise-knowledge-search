"""Deterministic replay from ordinals and the independently verified snapshot."""

import json
from hashlib import sha256
from math import ceil

from tools.retrieval_metrics import METRICS, aggregate, timing

from .protocol import BASELINES, BATCH, GROUPS, K, require, token_pair


class ReproducibilityError(ValueError):
    """Independent executions of identical text disagree under the frozen recipe."""


def token_stats(pairs, query):
    for pair in pairs:
        token_pair(pair, query)

    def stats(i):
        values = sorted(pair[i] for pair in pairs)
        return dict(
            max=values[-1],
            **{f"p{p}": values[ceil(len(values) * p / 100) - 1] for p in (50, 95, 99)},
        )

    shortened = sum(a > b for a, b in pairs)
    return dict(
        count=len(pairs),
        original_tokens=stats(0),
        used_tokens=stats(1),
        truncated=shortened,
        truncated_fraction=shortened / len(pairs),
    )


def duration(value):
    require(type(value) is int and 0 < value < 2**63)
    return value / 1e9


def differences(name, metrics):
    return {
        method: {k: abs(metrics[k] - v) for k, v in zip(METRICS, groups[name][1:], strict=True)}
        for method, groups in BASELINES.items()
    }


def replay(snapshot, raw):
    require(
        type(raw) is dict
        and raw.keys()
        == {
            "import_ns",
            "load_ns",
            "warmup_ns",
            "batches_ns",
            "documents",
            "queries",
            "comparisons",
        }
    )
    cold = {key: duration(raw[key]) * 1000 for key in ("import_ns", "load_ns", "warmup_ns")}
    docs = snapshot.documents
    n = len(docs)
    batches = raw["batches_ns"]
    require(type(batches) is list and len(batches) == ceil(n / BATCH))
    elapsed = list(map(duration, batches))
    require(
        type(raw["documents"]) is list and len(raw["documents"]) == n == snapshot.pins.documents
    )
    document = dict(
        tokens=token_stats(raw["documents"], False),
        seconds=sum(elapsed),
        documents_s=n / sum(elapsed),
        batches=timing(elapsed),
    )
    ledger = raw["queries"]
    require(type(ledger) is list and len(ledger) == sum(size for size, _ in snapshot.pins.groups))
    ranking = sha256()
    repeated = {}
    offset = positions = 0
    results = {}
    for name, (size, _) in zip(GROUPS, snapshot.pins.groups, strict=True):
        questions = snapshot.groups[name]
        require(len(questions) == size > 0)
        samples = []
        encoding = []
        search = []
        tokens = []
        for i, item in enumerate(questions):
            row = ledger[offset]
            require(type(row) is list and len(row) == 6)
            group, index, pair, enc, scan, order = row
            require(group == name and type(index) is int and index == i)
            require(type(order) is list and len(order) == K)
            require(all(type(j) is int and 0 <= j < n for j in order))
            ranked = [docs[j].key for j in order]
            require(len(set(ranked)) == K)
            # Compare only replay evidence. Each ID retains its own timing and labels.
            token_pair(pair, True)
            evidence = (pair, order)
            if repeated.setdefault(item.text, evidence) != evidence:
                raise ReproducibilityError
            ranking.update(json.dumps([name, item.key, ranked]).encode() + b"\n")
            tokens.append(pair)
            encoding.append(duration(enc))
            search.append(duration(scan))
            samples.append(((enc + scan) / 1e9, ranked, item.labels))
            positions += len(ranked)
            offset += 1
        metrics = aggregate(samples)
        require(metrics["count"] == size and metrics["empty"] == metrics["failed"] == 0)
        results[name] = dict(
            tokens=token_stats(tokens, True),
            encoding=timing(encoding),
            search=timing(search),
            combined=metrics,
            absolute_gap=differences(name, metrics),
        )
    require(type(raw["comparisons"]) is int and raw["comparisons"] == offset * n)
    require(offset == len(ledger) and positions == K * offset)
    return dict(
        import_ms=cold["import_ns"],
        load_ms=cold["load_ns"],
        warmup_ms=cold["warmup_ns"],
        documents=document,
        groups=results,
        queries=offset,
        positions=positions,
        comparisons=raw["comparisons"],
        ranking_sha256=ranking.hexdigest(),
    )
