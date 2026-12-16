"""Record and check local CPU qualification aggregates without importing the model."""

import json
import math
import re
import subprocess
import sys
from collections import defaultdict
from contextlib import redirect_stdout
from pathlib import Path
from statistics import median
from uuid import uuid4

from eks.bge_assets import BGE, CPU_PROFILE

ROOT = Path(__file__).resolve().parents[1]
TRIALS = (1, 2, 3)
BATCHES = (1, 4, 8, 16)
DOCUMENTS = ((10, 32), (100, 32), (100, 128), (1000, 32))
CONFIG = {
    "schema": 1,
    "profile": CPU_PROFILE,
    "model_revision": BGE.revision,
    "content_policy": "retained-body-v1",
    "threads": 2,
    "padded_limit": 2048,
    "trials": list(TRIALS),
    "query": {"count": 100, "width": 12, "alternating": 2},
    "documents": [list(shape) for shape in DOCUMENTS],
    "batches": list(BATCHES),
}


def directory():
    path = ROOT / "artifacts" / "embedding-020b1" / "runs"
    if path.resolve() != path:
        raise ValueError("Unexpected record directory")
    return path


def revision():
    def git(*args):
        return subprocess.check_output(
            ["git", "--no-optional-locks", *args], cwd=ROOT, stderr=subprocess.DEVNULL
        ).strip()

    if git("status", "--porcelain"):
        raise ValueError("Clean checkout required")
    return git("rev-parse", "HEAD").decode("ascii")


def record(qualify):
    """Only a successful return and closed stream can publish a finished file."""
    try:
        commit = revision()
        folder = directory()
        folder.mkdir(parents=True, exist_ok=True)
        partial = folder / (uuid4().hex + ".partial")
        print("Recording", partial.name, file=sys.stderr)
        with partial.open("x", encoding="utf-8", newline="\n") as stream, redirect_stdout(stream):
            print(json.dumps(dict(stage="config", commit=commit, **CONFIG)), flush=True)
            status = qualify()
        if status == 0:
            read_record(partial)
            finished = partial.with_suffix(".jsonl")
            partial.rename(finished)
            print("Recorded", finished.name, file=sys.stderr)
        return status
    except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt):
        print("Recording stopped. Check clean Git state and local storage.", file=sys.stderr)
        return 1


def require(condition):
    if not condition:
        raise ValueError("Incomplete or inconsistent CPU record")


def summarize(events):
    """Validate the full ordered protocol before returning any statistics."""
    rows = iter(events)

    def take(stage):
        row = next(rows, None)
        while row and row["stage"] == "waiting":
            row = next(rows, None)
        require(row and row["stage"] == stage)
        return row

    header = take("config")
    commit = header["commit"]
    require(
        re.fullmatch("[0-9a-f]{40}", commit)
        and header == dict(stage="config", commit=commit, **CONFIG)
    )
    admission = take("admitted")
    require(min(admission["import_available_mib"], admission["available_mib"]) >= 2496)
    load = take("load")
    require(load["load_ms"] > 0 and load["import_ms"] >= 0)
    first = take("first_query")
    require(first["tokens"] == 12 and first["ms"] > 0)
    groups = defaultdict(list)
    totals = {
        kind: dict(trials=0, calls=0, records=0, tokens=0, seconds=0.0)
        for kind in ("query", "documents")
    }

    def trial(stage, index, count, width, batch):
        row = take(stage)
        calls = math.ceil(count / batch)
        tokens = count * width
        expected = dict(
            trial=index, count=count, width=width, batch=batch, calls=calls, tokens=tokens
        )
        require(all(row[key] == value for key, value in expected.items()))
        elapsed = row["seconds"]
        require(
            math.isfinite(elapsed)
            and elapsed > 0
            and math.isfinite(row["cpu_s"])
            and row["cpu_s"] >= 0
        )
        require(row["records_s"] == round(count / elapsed, 2))
        require(row["tokens_s"] == round(tokens / elapsed, 2))
        require(row["cpu_cores"] == round(row["cpu_s"] / elapsed, 3))
        require(0 <= row["p50_ms"] <= row["p95_ms"] <= row["p99_ms"] <= elapsed * 1000 + 0.001)
        require(row["min_available_mib"] >= 2048)
        groups[stage, count, width, batch].append(row)
        total = totals[stage]
        total["trials"] += 1
        total["calls"] += calls
        total["records"] += count
        total["tokens"] += tokens
        total["seconds"] += elapsed

    for index in TRIALS:
        trial("query", index, 100, 12, 1)
    require(0 <= take("parity")["max_absolute_delta"] <= 2e-5)
    for count, width in DOCUMENTS:
        for index in TRIALS:
            for batch in BATCHES:
                trial("documents", index, count, width, batch)
    require(take("complete")["min_available_mib"] >= 2048)
    require(not list(rows))

    summaries = []
    for (stage, count, width, batch), group in groups.items():
        rates = [r["records_s"] for r in group]
        metrics = ("calls", "records_s", "tokens_s", "p50_ms", "p95_ms", "p99_ms", "cpu_cores")
        summaries.append(
            dict(
                stage=stage,
                count=count,
                width=width,
                batch=batch,
                medians={k: median(r[k] for r in group) for k in metrics},
                records_s_range=[min(rates), max(rates)],
            )
        )
    return dict(commit=commit, profile=CPU_PROFILE, totals=totals, summaries=summaries)


def read_record(path):
    try:
        require(path.resolve() == path and path.stat().st_size <= 2**20)
        with path.open(encoding="utf-8") as stream:
            return summarize(json.loads(line) for line in stream)
    except (TypeError, KeyError, ArithmeticError) as exc:
        raise ValueError("Invalid aggregate fields") from exc


def main():
    try:
        require(len(sys.argv) == 2 and re.fullmatch(r"[0-9a-f]{32}\.jsonl", sys.argv[1]))
        result = read_record(directory() / sys.argv[1])
        print(json.dumps(result, allow_nan=False))
    except (OSError, ValueError):
        print("Expected a complete, consistent local CPU record.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
