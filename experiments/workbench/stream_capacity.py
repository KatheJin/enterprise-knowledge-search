"""Generated file-pipeline trials. Neither PostgreSQL nor an inference runtime."""

import ctypes
import json
import math
import os
import shutil
import sys
from contextlib import contextmanager
from hashlib import shake_256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from eks.authorization import AccessDenied
from eks.passages import LimitReached
from eks.stream_index import Position, Recipe, StreamIndex, digest


class Material:
    def __init__(self, n, updated=False):
        self.n = n
        self.snapshot = "revised" if updated else "initial"
        self.denied = set()
        self.updated = updated

    def identity(self):
        return "sandbox", "library", self.snapshot

    def allowed(self, p):
        return p.document not in self.denied

    def read(self, p):
        if not self.allowed(p):
            raise AccessDenied()
        return "Generated tile " + p.document + " · " + p.version

    def positions(self):
        for i in range(self.n):
            doc = f"{i:06}"
            version = "b" if self.updated and i % 100 == 0 else "a"
            line = "Generated tile " + doc + " · " + version
            yield Position(doc, version, 0, len(line), 1, digest(line))

    @contextmanager
    def commit(self, snapshot, rows):
        if self.snapshot != snapshot or not all(self.allowed(p) for p in rows):
            raise AccessDenied()
        yield


class Encoder:
    def __init__(self, dim):
        self.model = digest("generated projection v1")
        self.dim = dim
        self.calls = self.items = self.largest = 0

    def identity(self):
        return "synthetic", self.model, self.dim

    def vector(self, text):
        return [n - 127 for n in shake_256(text.encode()).digest(self.dim)]

    def encode(self, work):
        self.calls += 1
        self.items += len(work)
        self.largest = max(self.largest, len(work))
        return [(i, self.vector(line)) for i, line in work]


def build(root, tag, source, encoder, guard=lambda: 8):
    recipe = Recipe(
        "sandbox",
        "library",
        tag,
        source.snapshot,
        encoder.model,
        encoder.dim,
        "one-480",
        "verbatim",
    )
    return StreamIndex(root, recipe, source, encoder, guard, enabled=True)


def reference(source, encoder, q, k):
    # Deliberately independent full materialization for small synthetic comparisons.
    pairs = [(p, encoder.vector(source.read(p))) for p in source.positions() if source.allowed(p)]

    def norm(row):
        return math.sqrt(sum(x * x for x in row))

    scored = [
        (math.fsum(a * b for a, b in zip(row, q, strict=True)) / (norm(row) * norm(q)), p)
        for p, row in pairs
    ]
    return sorted(scored, key=lambda x: (-x[0], x[1].document, x[1].start))[:k]


def available():
    if os.name == "nt":
        status = (ctypes.c_uint64 * 8)()
        status[0] = 64
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise LimitReached()
        return status[2] // 2**20
    return (
        int(
            next(
                s.split()[1]
                for s in Path("/proc/meminfo").read_text().splitlines()
                if s.startswith("MemAvailable:")
            )
        )
        // 1024
    )


def peak():
    if os.name == "nt":
        data = (ctypes.c_size_t * 10)()
        if not ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.c_void_p(-1), ctypes.byref(data), ctypes.sizeof(data)
        ):
            raise LimitReached()
        return data[1] / 2**20
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def trial(folder, n, number):
    if n not in (100, 1000, 5000) or number not in (1, 2, 3):
        raise ValueError()
    record = dict(
        n=n,
        trial=number,
        dimension=32,
        kind="synthetic-file",
        repeat=5,
        minimum=available(),
        disk=shutil.disk_usage(folder).free // 2**20,
    )
    if record["minimum"] < 4352 or record["disk"] < 31 * 1024:
        raise LimitReached()

    def guard():
        record["minimum"] = min(record["minimum"], available())
        if record["minimum"] < 2048:
            raise LimitReached()
        return 8 if record["minimum"] >= 4352 else 2

    def timed(name, f):
        guard()
        start = perf_counter()
        value = f()
        record[name + "_ms"] = round((perf_counter() - start) * 1000, 3)
        record["disk"] = min(record["disk"], shutil.disk_usage(folder).free // 2**20)
        if record["disk"] < 30 * 1024:
            raise LimitReached()
        return value

    source = Material(n)
    encoder = Encoder(32)
    baseline = build(folder, "full", source, encoder, guard)
    timed("full", baseline.build)
    record.update(full_calls=encoder.calls, full_items=encoder.items)
    provider = Encoder(32)
    resume = build(folder, "resume", source, provider, guard)

    def interruption(count):
        if count >= n // 2:
            raise InterruptedError

    def start():
        try:
            resume.build(on_checkpoint=interruption)
        except InterruptedError:
            return
        raise ValueError

    timed("prefix", start)
    record.update(prefix_items=provider.items, prefix_calls=provider.calls)
    recovery = build(folder, "resume", source, provider, guard)
    info = timed("resume", recovery.build)
    record.update(
        resume_calls=provider.calls - record["prefix_calls"],
        resume_items=provider.items - record["prefix_items"],
    )
    updated = Material(n, True)
    delta = Encoder(32)
    fresh = build(folder, "edited", updated, delta, guard)
    changed = timed("change", lambda: fresh.build(reuse=recovery))
    record.update(changed_calls=delta.calls, changed_items=delta.items, reused=changed["reused"])
    q = encoder.vector("generated request")

    def query():
        return fresh.search(q, 10)

    result = timed("query", query)
    repeated = timed("five", lambda: [query() for _ in range(5)])
    record["pipeline_peak_mib"] = round(peak(), 3)
    record["file_bytes"] = sum(f.stat().st_size for f in fresh.path.iterdir())
    expected = reference(updated, delta, q, 10)
    if not (
        provider.items == n == encoder.items
        and info["prefix"] == record["prefix_items"]
        and delta.items == n // 100
        and changed["reused"] == n - delta.items
        and all(row == result for row in repeated)
        and all(
            p == t and abs(a - b) < 1e-12 for (a, p), (b, t) in zip(result, expected, strict=True)
        )
    ):
        raise ValueError("Inconsistent run")
    guard()
    return record | dict(status="COMPLETE", peak_with_reference_mib=round(peak(), 3))


if __name__ == "__main__":
    with TemporaryDirectory(dir="artifacts") as temp:
        print(json.dumps(trial(Path(temp), int(sys.argv[1]), int(sys.argv[2]))))
