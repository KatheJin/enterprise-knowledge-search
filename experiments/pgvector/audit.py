"""Offline aggregate reconciliation. SHA-256 detects damage, it does not authenticate a run."""

import hashlib
import json
import math
import re
from itertools import pairwise

from .contract import EPS, KS, PIN, require
from .fixtures import FINGERPRINTS
from .host import GIB, IMAGE, OUTPUT, allowed, expansion, window
from .host import run as git_read


def statistics(series, n):
    fields(series, "n p50 p95 p99 max")
    require(integer(series["n"]) == n, "sample_count")
    previous = 0
    for key in ("p50", "p95", "p99", "max"):
        value = series[key]
        require(number(value) >= previous, "statistics")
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


EXPECTED = {
    "acl_boundaries": 6,
    "atomic_batch": 10,
    "bad_mode": 1,
    "bad_stage": 1,
    "bad_write": 1,
    "cancelled": 1,
    "conflicting_replay": 1,
    "corrupt_build": 1,
    "diagnostics": 1224,
    "foreign_document": 1,
    "inactive": 1,
    "interrupted_build": 1,
    "invalid_query": 10,
    "lifecycle": 5,
    "limit": 1,
    "no_grant": 1,
    "probe_pages": 72,
    "race_winner": 1,
    "rollback_denied": 3,
    "row_roundtrips": 4412,
    "runtime_privilege": 11,
    "shared_version": 2,
    "stale_generation": 4,
    "stale_predecessor": 5,
    "stale_rollback": 1,
    "unavailable": 1,
    "unbound": 1,
    "wrong_scope": 6,
    "reader_publisher": 1,
    "failed_activation": 1,
    "concurrent_pages": 6,
}
EXIT = {
    "worker_reaped": True,
    "monitor_clean": True,
    "container_exit": 0,
    "docker_log_clean": True,
    "client_log_clean": True,
}
EPOCHS = ("g1", "g2", "rollback")
SCOPES = ("full", "selective")


def fields(value, names):
    keys = set(names.split() if isinstance(names, str) else names)
    require(type(value) is dict and set(value) == keys, "fields")


def number(x):
    require(type(x) in (int, float) and math.isfinite(x) and x >= 0, "metric")
    return x


def integer(x):
    require(type(x) is int and x >= 0, "integer")
    return x


def same(actual, expected):
    require(
        json.dumps(actual, sort_keys=True, allow_nan=False)
        == json.dumps(expected, sort_keys=True, allow_nan=False),
        "mismatch",
    )


def combined(series, parts):
    statistics(series, sum(v["n"] for v in parts))
    require(series["max"] == max(v["max"] for v in parts), "maximum")
    for key in ("p50", "p95", "p99"):
        require(
            min(v[key] for v in parts) <= series[key] <= max(v[key] for v in parts), "percentile"
        )


def inspect_scope(data, n):
    fields(data, "eligible rounds error ordered sets near_tie_pages")
    require(
        integer(data["eligible"]) == n
        and type(data["rounds"]) is list
        and len(data["rounds"]) == 3,
        "round_count",
    )
    statistics(data["error"], 100 * n)
    require(data["error"]["max"] <= EPS, "error")
    ordered = sets = 0
    baseline = None
    for rnd in data["rounds"]:
        fields(rnd, "by_k db_ms client_ms")
        fields(rnd["by_k"], map(str, KS))
        buckets = list(rnd["by_k"].values())
        for k in KS:
            v = rnd["by_k"][str(k)]
            fields(v, "ordered sets db client")
            require(integer(v["ordered"]) <= integer(v["sets"]) <= 100, "rank")
            require(k != 1 or v["ordered"] == v["sets"], "singleton_order")
            require(k < n or v["sets"] == 100, "full_coverage")
            require(data["error"]["max"] > 0 or v["ordered"] == 100, "exact_order")
            ordered += v["ordered"]
            sets += v["sets"]
            statistics(v["db"], 100)
            statistics(v["client"], 100)
        ranks = [(rnd["by_k"][str(k)]["ordered"], rnd["by_k"][str(k)]["sets"]) for k in KS]
        # Exact agreement on a longer ordered page implies agreement on every prefix.
        # Set agreement can recover when a near-tied pair spans the smaller cut.
        require(all(left[0] >= right[0] for left, right in pairwise(ranks)), "ordered_prefix")
        require(baseline is None or baseline == ranks, "repeat")
        baseline = ranks
        for metric in ("db", "client"):
            combined(rnd[metric + "_ms"], [x[metric] for x in buckets])
    require(
        integer(data["ordered"]) == ordered
        and integer(data["sets"]) == sets
        and integer(data["near_tie_pages"]) + ordered == 900,
        "totals",
    )
    return baseline


def verify_storage(phase, n, i):
    names = "full selective before storage relation_delta wal_delta switch_ms"
    fields(phase, names + (" build_ms load_ms rows_per_s" if i < 3 else ""))
    if i < 3:
        require(
            number(phase["build_ms"]) >= number(phase["load_ms"]) > 0
            and math.isclose(
                number(phase["rows_per_s"]) * phase["load_ms"], n * 1000, rel_tol=1e-10
            ),
            "throughput",
        )
    number(phase["switch_ms"])
    before, after = phase["before"], phase["storage"]
    for values, epoch in ((before, i - 1), (after, i)):
        fields(
            values, "epoch events vector_bytes relations projection policy wal retained database"
        )
        for value in values.values():
            integer(value)
        require(
            values["epoch"] == values["events"] == epoch
            and values["vector_bytes"] == 1544 * n * min(epoch, 2)
            and values["database"]
            >= values["relations"]
            >= values["projection"]
            >= values["vector_bytes"]
            and min(values["wal"], values["retained"], values["policy"]) > 0,
            "storage",
        )
    for field, delta in (("relations", "relation_delta"), ("wal", "wal_delta")):
        require(after[field] - before[field] == integer(phase[delta]), "delta")
    require(after["policy"] == before["policy"], "policy")


def verify_stage(stage, n):
    fields(stage, (*EPOCHS, "resource_window", "latency"))
    fields(stage["latency"], SCOPES)
    for i, name in enumerate(EPOCHS, 1):
        verify_storage(stage[name], n, i)
        if i > 1:
            prev = stage[EPOCHS[i - 2]]["storage"]
            require(
                stage[name]["before"]["wal"] >= prev["wal"]
                and stage[name]["before"]["policy"] == prev["policy"],
                "sequence",
            )
    for mode in SCOPES:
        ranks = []
        runs = []
        for name in EPOCHS:
            scope = stage[name][mode]
            ranks.append(inspect_scope(scope, n if mode == "full" else n // 3))
            same(scope["error"], stage["g1"][mode]["error"])
            runs.extend(scope["rounds"])
        require(ranks[0] == ranks[1] == ranks[2], "epochs")
        totals = stage["latency"][mode]
        fields(totals, ("db_ms", "client_ms", *(f"{m}_k{k}" for m in ("db", "client") for k in KS)))
        for metric in ("db", "client"):
            combined(totals[metric + "_ms"], [v[metric + "_ms"] for v in runs])
            for k in KS:
                combined(totals[f"{metric}_k{k}"], [v["by_k"][str(k)][metric] for v in runs])


def resources(s, initial):
    fields(s, window())
    for k, value in s.items():
        (number if k == "container_max" else integer)(value)
    require(
        s["samples"] > 0
        and s["oom"] == 0
        and s["swap_streak_max"] <= min(2, s["swap_samples"])
        and s["swap_samples"] <= s["samples"]
        and s["windows_max"] >= s["windows_min"] >= 2048
        and s["linux_min"] >= 1024
        and 0 < s["container_max"] <= 512,
        "resources",
    )
    for start, minimum, growth in (
        (initial[2], "disk_min", "disk_growth"),
        (initial[3], "virtual_min", "virtual_growth"),
    ):
        require(
            s[minimum] >= 30 * GIB and s[growth] == max(0, start - s[minimum]) <= 3 * GIB, "disks"
        )


def validate(r, commit):
    fields(
        r,
        "format run status profile inputs image code primary checks checkpoint initial resources stage 100 1000 stage_b_estimate admission_snapshot exit",
    )
    require(
        integer(r["format"]) == 2
        and r["status"] == "complete"
        and integer(r["stage"]) == 1000
        and integer(r["primary"]) == 10800
        and integer(r["checkpoint"]) == 2
        and r["code"] == commit
        and re.fullmatch("[0-9a-f]{40}", commit)
        and re.fullmatch("[0-9a-f]{32}", r["run"]),
        "identity",
    )
    verify_core(r)
    same(r["exit"], EXIT)
    initial = r["initial"]
    require(
        type(initial) is list
        and len(initial) == 5
        and all(
            integer(v) >= bound
            for v, bound in zip(initial, (4352, 1792, 33 * GIB, 33 * GIB, 1536), strict=True)
        ),
        "start",
    )
    a, b, total = r["100"]["resource_window"], r["1000"]["resource_window"], r["resources"]
    for stats in (a, b, total):
        resources(stats, initial)
    for key in total:
        combine = (
            sum
            if key in ("samples", "cpu_usec", "swap_samples")
            else min
            if key.endswith("_min")
            else max
        )
        require(total[key] == combine((a[key], b[key])), "cumulative")
    same(a, r["admission_snapshot"])
    budget = r["stage_b_estimate"]
    same(
        budget,
        expansion(initial, a, r["100"]["g2"]["relation_delta"], integer(budget["docker_headroom"])),
    )
    require(
        allowed(budget)
        and a["windows_min"] <= initial[0] <= a["windows_max"]
        and a["linux_min"] <= initial[1],
        "budget",
    )
    return totals(r)


def verify_core(r):
    same([r["profile"], r["inputs"], r["image"]], [PIN, FINGERPRINTS, IMAGE])
    same(r["checks"], EXPECTED)
    for n in (100, 1000):
        verify_stage(r[str(n)], n)
    require(
        r["1000"]["g1"]["before"]["wal"] >= r["100"]["rollback"]["storage"]["wal"],
        "stage_wal",
    )


def totals(r):
    return dict(
        complete=True,
        pages=10800,
        diagnostics=1200,
        distances=439800,
        ordered=sum(
            r[n][epoch][mode]["ordered"]
            for n in ("100", "1000")
            for epoch in EPOCHS
            for mode in SCOPES
        ),
        sets=sum(
            r[n][epoch][mode]["sets"]
            for n in ("100", "1000")
            for epoch in EPOCHS
            for mode in SCOPES
        ),
        max_error=max(r[n]["g1"][mode]["error"]["max"] for n in ("100", "1000") for mode in SCOPES),
    )


def parse(raw):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate")
        return obj

    def invalid(_):
        raise ValueError("nonfinite")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def checkpoints(folder):
    found = {}
    for p in folder.glob("part-*"):
        label = re.fullmatch(r"part-([1-9][0-9]*)\.json", p.name)
        require(label and p.is_file() and not p.is_symlink(), "checkpoint_file")
        found[int(label[1])] = p
    require(found and sorted(found) == list(range(1, len(found) + 1)), "sequence")
    return [found[i] for i in sorted(found)]


def audit_folder(folder):
    parts = checkpoints(folder)
    raw = [p.read_bytes() for p in parts]
    records = [parse(item) for item in raw]
    latest = records[-1]
    for i, record in enumerate(records, 1):
        require(record["status"] == "stopped", "checkpoint_status")
        if "format" in record:
            require(record["format"] != 3, "platform")
            same(record["checkpoint"], i)
            require(record["run"] == folder.name, "directory")
    marker = folder / "complete.json"
    aggregate = folder / "aggregate.json"
    if not marker.exists() and not aggregate.exists():
        require("exit" not in latest, "missing_completion")
        if "format" not in latest and "stage_b_estimate" in latest and latest.get("stage") == 100:
            return reconcile(latest)
        if (
            latest.get("format") == 2
            and latest.get("stage") == 100
            and "stage_b_estimate" in latest
        ):
            verify_stage(latest["100"], 100)
            same(latest["checks"], {**EXPECTED, "diagnostics": 624, "row_roundtrips": 2412})
            same(latest["primary"], 5400)
            budget = latest["stage_b_estimate"]
            derived = expansion(
                latest["initial"],
                latest["resources"],
                latest["100"]["g2"]["relation_delta"],
                integer(budget["docker_headroom"]),
            )
            return dict(
                complete=False,
                stage_a_pages=5400,
                distances=39900,
                windows_remaining_mib=derived["windows_remaining"],
            )
        return {"complete": False, "checkpoint": len(parts)}
    require(marker.is_file() and aggregate.is_file() and len(parts) == 2, "incomplete")
    payload = aggregate.read_bytes()
    doc = parse(payload)
    same(
        parse(marker.read_bytes()),
        dict(
            checkpoint=2,
            run=folder.name,
            code=doc["code"],
            sha256=hashlib.sha256(payload).hexdigest(),
            parts=[hashlib.sha256(x).hexdigest() for x in raw],
        ),
    )
    same(latest, {**doc, "status": "stopped"})
    first = records[0]
    for key in ("run", "code", "format", "image", "profile", "inputs", "initial"):
        same(first[key], doc[key])
    require(
        integer(first["stage"]) == 100
        and integer(first["primary"]) == 5400
        and "1000" not in first
        and "exit" not in first,
        "stage_order",
    )
    same(first["checks"], {**EXPECTED, "diagnostics": 624, "row_roundtrips": 2412})
    same(first["100"], {**doc["100"], "resource_window": first["resources"]})
    resources(first["resources"], doc["initial"])
    same(
        first["stage_b_estimate"],
        expansion(
            doc["initial"],
            first["resources"],
            doc["100"]["g2"]["relation_delta"],
            doc["initial"][4],
        ),
    )
    for key, old in first["resources"].items():
        final = doc["admission_snapshot"][key]
        require(final <= old if key.endswith("_min") else final >= old, "checkpoint_regression")
    require(re.fullmatch("[0-9a-f]{40}", doc["code"]), "commit")
    return validate(doc, git_read("git", "rev-parse", "--verify", doc["code"] + "^{commit}"))


def main():
    count = 0
    for folder in OUTPUT.iterdir():
        if re.fullmatch("[0-9a-f]{32}", folder.name):
            print(json.dumps(audit_folder(folder), allow_nan=False))
            count += 1
    require(count, "no_records")


if __name__ == "__main__":
    main()
