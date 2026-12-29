"""Explicit, generated-only capacity ladder. Never migrate or start a service."""

import argparse
import json
import math
import os
import shutil
import sys
from hashlib import sha256
from statistics import median
from time import perf_counter, process_time

from eks.bm25 import frequencies
from eks.bm25_index import MAX_DOCUMENTS, MAX_POSTINGS, MAX_TERMS
from eks.settings import ROOT
from tools.ingest_resources import (
    DISK_MIN,
    GIB,
    HOST_MIN,
    ReserveReached,
    peak_working_set,
    windows_memory,
)

TIERS = (100, 1000, 5000)
ROW_LIMIT = 64
BYTE_LIMIT = 64 * 1024
TRIALS = 3


def sample(i):
    return dict(
        ordinal=i,
        title=f"Orchard register {i}",
        body=f"Plot {i % 37} · irrigation marker{i} season{i % 4} spring planting. 果園 🌱 " * 3,
    )


def batches(n, *, byte_limit=BYTE_LIMIT):
    if n not in TIERS or n > MAX_DOCUMENTS:
        raise ValueError("Unsupported tier")
    rows = []
    size = 0
    for i in range(n):
        row = sample(i)
        encoded = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        if len(encoded) > byte_limit:
            raise ValueError("Oversized generated row")
        if rows and (len(rows) >= ROW_LIMIT or size + len(encoded) > byte_limit):
            yield b"".join(rows)
            rows = []
            size = 0
        size += len(encoded)
        rows.append(encoded)
    if rows:
        yield b"".join(rows)


def measure(values):
    ordered = sorted(values)
    if not ordered or not all(math.isfinite(x) and x >= 0 for x in ordered):
        raise ValueError("Empty or invalid measurement")
    return {f"p{p}": round(ordered[math.ceil(len(ordered) * p / 100) - 1], 3) for p in (50, 95, 99)}


def decode(block):
    # The generator escapes embedded newlines. Decode once per bounded JSONL block.
    if not block.endswith(b"\n") or len(block) > BYTE_LIMIT:
        raise ValueError("Invalid block")
    return json.loads(b"[" + block[:-1].replace(b"\n", b",") + b"]")


def generated(n, guard, *, per_row=False):
    start = perf_counter()
    cpu = process_time()
    size = position = pairs = count = 0
    fingerprint = sha256()
    terms = set()
    for block in batches(n):
        guard()
        count += 1
        fingerprint.update(block)
        size += len(block)
        for row in map(json.loads, block.splitlines()) if per_row else decode(block):
            if row != sample(position):
                raise ValueError("Input mismatch")
            tf = frequencies(row["title"], row["body"])
            pairs += len(tf)
            terms.update(tf)
            if pairs > MAX_POSTINGS or len(terms) > MAX_TERMS:
                raise ValueError("Projection budget")
            position += 1
    if position != n:
        raise ValueError("Incomplete stream")
    guard()
    return dict(
        documents=n,
        batches=count,
        bytes=size,
        terms=len(terms),
        postings=pairs,
        digest=fingerprint.hexdigest(),
        cpu_ms=round(1000 * (process_time() - cpu), 3),
        elapsed_ms=round(1000 * (perf_counter() - start), 3),
        failures=0,
    )


class Host:
    def __init__(self):
        self.minimum = math.inf
        self.free = shutil.disk_usage(ROOT).free
        self.disk_min = self.free
        self()

    def __call__(self):
        self.minimum = min(self.minimum, windows_memory())
        self.disk_min = min(self.disk_min, shutil.disk_usage(ROOT).free)
        if self.minimum < HOST_MIN + 128 * 1024**2 or self.disk_min < DISK_MIN:
            raise ReserveReached()

    def report(self):
        return dict(
            host_min_mib=self.minimum // 2**20,
            process_peak_mib=round(peak_working_set() / 2**20, 2),
            free_disk_min_gib=round(self.disk_min / GIB, 2),
            drive_delta_mib=round((self.free - shutil.disk_usage(ROOT).free) / 2**20, 2),
        )


def ladder(database=False, readers=1, per_row=False):
    if os.name != "nt" or readers not in (1, 2, 4):
        raise ReserveReached()
    previous = None
    for n in TIERS:
        runs = []
        guard = Host()
        for _ in range(TRIALS):
            runs.append(generated(n, guard, per_row=per_row))
        if len({r["digest"] for r in runs}) != 1:
            raise ValueError("Unstable fixture")
        print(
            json.dumps(
                dict(
                    mode="generation_only",
                    per_row=per_row,
                    runs=runs,
                    median_ms=median(r["elapsed_ms"] for r in runs),
                    **guard.report(),
                )
            ),
            flush=True,
        )
        if database:
            from experiments.workbench.database_capacity import trial

            for i in range(1, TRIALS + 1):
                report = trial(n, i, readers, previous)
                print(json.dumps(report), flush=True)
                prior_rate = previous or 0
                previous = max(prior_rate, report["db_growth_bytes"] / n)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-postgres", action="store_true")
    parser.add_argument("--per-row", action="store_true")
    parser.add_argument("--readers", type=int, choices=(1, 2, 4), default=1)
    args = parser.parse_args()
    try:
        ladder(args.test_postgres, args.readers, args.per_row)
    except (Exception, KeyboardInterrupt):
        print('{"status":"stopped"}', file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
