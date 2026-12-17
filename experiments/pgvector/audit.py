"""Reconcile a partial, stopped Stage A checkpoint without promoting it to a complete run."""

import json
import math
import re
from pathlib import Path

from .contract import EPS, KS, PIN, require
from .fixtures import FINGERPRINTS
from .host import IMAGE, OUTPUT


def statistics(series, n):
    require(series["n"] == n, "sample_count")
    previous = 0
    for key in ("p50", "p95", "p99", "max"):
        value = series[key]
        require(math.isfinite(value) and previous <= value, "statistics")
        previous = value


def reconcile(r):
    require(
        r["status"] == "stopped"
        and r["stage"] == 100
        and "1000" not in r
        and r["image"] == IMAGE
        and r["profile"] == PIN
        and r["inputs"] == FINGERPRINTS
        and re.fullmatch("[0-9a-f]{40}", r["code"]),
        "scope",
    )
    stage = r["100"]
    requests = ordered = sets = pairs = 0
    max_error = 0
    for i, name in enumerate(("g1", "g2", "rollback"), 1):
        phase = stage[name]
        storage = phase["storage"]
        require(
            storage["epoch"] == storage["events"] == i
            and storage["vector_bytes"] == 154400 * min(i, 2),
            "generation",
        )
        if i < 3:
            require(math.isclose(phase["rows_per_s"] * phase["load_ms"], 100000), "throughput")
        for mode, n in (("full", 100), ("selective", 33)):
            data = phase[mode]
            require(data["eligible"] == n and len(data["rounds"]) == 3, "rounds")
            statistics(data["error"], n * 100)
            pairs += n * 100
            max_error = max(max_error, data["error"]["max"])
            same = matched = 0
            for run in data["rounds"]:
                for k in KS:
                    bucket = run["by_k"][str(k)]
                    statistics(bucket["db"], 100)
                    statistics(bucket["client"], 100)
                    require(0 <= bucket["ordered"] <= bucket["sets"] <= 100, "matches")
                    same += bucket["sets"]
                    matched += bucket["ordered"]
                    requests += 100
                for metric in ("db_ms", "client_ms"):
                    statistics(run[metric], 300)
                    statistics(stage["latency"][mode][metric], 2700)
            require(
                matched == data["ordered"]
                and same == data["sets"]
                and matched + data["near_tie_pages"] == 900,
                "page_totals",
            )
            ordered += matched
            sets += same
    require(
        requests == r["primary"] == 5400 and max_error <= EPS and pairs == 39900, "stage_totals"
    )
    checks = r["checks"]
    require(
        checks["diagnostics"] == 624
        and checks["probe_pages"] == 72
        and checks["row_roundtrips"] == 2406
        and checks["race_winner"] == 1
        and checks["atomic_batch"] == checks["invalid_query"] == 10,
        "matrix",
    )
    window = stage["resource_window"]
    win = r["initial"][0]
    projected = math.ceil(1.3 * (win - window["windows_min"]))
    require(r["stage_b_estimate"]["windows_delta"] == projected, "reserve")
    return dict(
        stage_a_pages=requests,
        ordered=ordered,
        sets=sets,
        distances=pairs,
        max_error=max_error,
        windows_remaining_mib=win - projected,
        complete=False,
    )


def main():
    # Only reconcile stopped attempts that reached the post-matrix boundary.
    count = 0
    for folder in OUTPUT.iterdir():
        if not re.fullmatch("[0-9a-f]{32}", folder.name) or (folder / "complete.json").exists():
            continue
        parts = sorted(folder.glob("part-*.json"), key=lambda p: p.stat().st_mtime_ns)
        if not parts:
            continue
        latest = Path(parts[-1])
        report = json.loads(latest.read_text(encoding="ascii"))
        if "stage_b_estimate" in report and "1000" not in report and report.get("stage") == 100:
            print(json.dumps(reconcile(report), allow_nan=False))
            count += 1
    require(count > 0, "missing_stage_a")


if __name__ == "__main__":
    main()
