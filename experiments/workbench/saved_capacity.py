"""Bounded synthetic file pipeline. Measures no database, web or inference services."""

import argparse
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from heapq import nlargest
from math import sqrt
from pathlib import Path
from shutil import disk_usage
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID

from eks.passages import Document, passages, terms
from eks.saved import BATCH, PROFILE, blocks, vector
from tools.ingest_resources import peak_working_set, windows_memory

SIZES = (100, 1000, 5000)


def generated(i, change):
    suffix = "amended" if change and i % 100 == 0 else "original"
    text = (
        f"Station {i % 37} shelf {i % 11} {suffix}. "
        + "Check the blue filter and return the pump to the maintenance station. " * 4
        + f"Note {i} for unit {i % 29}."
    )
    return Document(UUID(int=i + 1), UUID(int=2 * i + 1 + int(suffix == "amended")), "", text)


def original(doc):
    # Original projection, before counting repeated terms ahead of hashing.
    return [
        dict(
            s=p.start,
            e=p.end,
            p=p.page,
            v=dict(Counter(str(sha256(t.encode()).digest()[0]) for t in terms(p.text))),
        )
        for p in passages([doc])
    ]


def write(path, start, stop, *, base=None, changed=False, encoder=blocks):
    # Simulate a stop after closing the last complete batch. Revalidate the
    # prefix against its saved digest in the caller before appending.
    computed = 0
    with path.open("ab" if start else "xb") as sink:
        prior = base.open("rb") if base else None
        try:
            for at in range(start, stop, BATCH):
                for i in range(at, min(stop, at + BATCH)):
                    doc = generated(i, changed)
                    line = prior.readline() if prior else None
                    if line and json.loads(line)[0] == doc.version.int:
                        sink.write(line)
                    else:
                        data = encoder(doc)
                        computed += len(data)
                        sink.write(
                            (
                                json.dumps(
                                    [doc.version.int, data], sort_keys=True, separators=(",", ":")
                                )
                                + "\n"
                            ).encode()
                        )
        finally:
            if prior:
                prior.close()
    return computed


def digest(path):
    with path.open("rb") as source:
        return sha256_stream(source)


def sha256_stream(source):
    result = sha256(PROFILE.encode())
    for line in source:
        result.update(line)
    return result.digest()


def query(path):
    q = vector("blue maintenance station 17")
    q2 = sum(x * x for x in q.values())

    def scored():
        with path.open("rb") as source:
            for i, line in enumerate(source):
                best = 0
                for block in json.loads(line)[1]:
                    row = block["v"]
                    product = sum(x * row.get(key, 0) for key, x in q.items())
                    best = max(best, product / sqrt(q2 * sum(x * x for x in row.values())))
                yield best, -i

    return nlargest(10, scored())


def measure(root, size, trial, concurrent):
    result = {"n": size, "trial": trial, "profile": PROFILE, "readers": 1, "complete": False}

    def timed(key, fn):
        now = perf_counter()
        output = fn()
        result[key + "_ms"] = round(1000 * (perf_counter() - now), 3)
        return output

    baseline, resumed, incremental, rebuilt, optimized = [
        root / name for name in ("old", "resumed", "reuse", "full", "new")
    ]

    def previous():
        return timed("original", lambda: write(baseline, 0, size, encoder=original))

    def new():
        return timed("optimized", lambda: write(optimized, 0, size))

    if trial % 2:
        before, after = previous(), new()
    else:
        after, before = new(), previous()
    first = timed("checkpoint", lambda: write(resumed, 0, BATCH))
    prefix = digest(resumed)

    def finish():
        if digest(resumed) != prefix:
            raise ValueError
        return write(resumed, BATCH, size)

    rest = timed("resume", finish)
    if not (
        before == after == first + rest == size
        and digest(resumed) == digest(baseline) == digest(optimized)
    ):
        raise ValueError
    changed = timed("incremental", lambda: write(incremental, 0, size, base=resumed, changed=True))
    full = timed("rebuild", lambda: write(rebuilt, 0, size, changed=True))
    if changed != size // 100 or full != size or digest(incremental) != digest(rebuilt):
        raise ValueError
    ranks = timed("first_query", lambda: query(incremental))
    if (
        len(ranks) != 10
        or query(rebuilt) != ranks
        or timed("repeat_query", lambda: query(incremental)) != ranks
    ):
        raise ValueError
    if concurrent:
        with ThreadPoolExecutor(max_workers=2) as pool:
            if timed("two_queries", lambda: list(pool.map(query, [incremental, incremental]))) != [
                ranks,
                ranks,
            ]:
                raise ValueError
        result["readers"] = 2
    result.update(
        prefix=first,
        resumed=rest,
        recomputed=changed,
        files_bytes=sum(f.stat().st_size for f in root.iterdir()),
        peak_working_mib=round(peak_working_set() / 2**20, 2) if os.name == "nt" else None,
        complete=True,
    )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("documents", type=int, choices=SIZES)
    parser.add_argument("--two-readers", action="store_true")
    options = parser.parse_args()
    for trial in range(1, 4):
        try:
            with TemporaryDirectory() as folder:
                root = Path(folder)
                if (
                    os.name != "nt"
                    or windows_memory() < 4352 * 2**20
                    or disk_usage(root).free < 31 * 2**30
                ):
                    raise RuntimeError
                report = measure(root, options.documents, trial, options.two_readers)
            print(json.dumps(report), flush=True)
        except Exception:
            raise SystemExit("INCOMPLETE: synthetic capacity trial stopped") from None


if __name__ == "__main__":
    main()
