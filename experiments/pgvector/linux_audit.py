"""Format 3 is a candidate until a separate interpreter verifies this exact job."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import audit
from .audit import fields, integer, parse, same
from .contract import PIN, require
from .database import REV, schema_hash
from .fixtures import FINGERPRINTS
from .host import IMAGE
from .linux_resources import POLICY, replay
from .session import ROOT

REPOSITORY = "KatheJin/enterprise-knowledge-search"
BRANCH = "codex/pgvector-exact-qualification"
EXIT = {
    **audit.EXIT,
    "start_http": 204,
    "start_events": 1,
    "process_stable": True,
    "schema_verified": True,
    "cleanup": "verified_stopped",
}
FILES = ("part-1.json", "part-2.json", "aggregate.json", "candidate.json")
COUNTS = dict(
    primary=10800, candidates=1200, distances=439800, diagnostics=1224, row_roundtrips=4412
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode("ascii")


def job_check(job):
    fields(job, "repository pr branch base_ref head base workflow_sha run_id attempt")
    same(
        [job["repository"], job["pr"], job["branch"], job["base_ref"], job["attempt"]],
        [REPOSITORY, 17, BRANCH, "main", 1],
    )
    require(
        integer(job["run_id"]) > 0
        and all(re.fullmatch("[a-f0-9]{40}", job[k]) for k in ("head", "base", "workflow_sha")),
        "job",
    )


def identity(job, nonce, baseline, instance, versions):
    job_check(job)
    fields(versions, "python docker compose")
    require(
        re.fullmatch(r"3\.12\.\d+", versions["python"])
        and all(re.fullmatch(r"\d+\.\d+\.\d+[-+.\w]*", versions[k]) for k in ("docker", "compose")),
        "software",
    )
    require(
        re.fullmatch("[a-f0-9]{32}", nonce)
        and all(re.fullmatch("[a-f0-9]{64}", x) for x in (baseline, instance)),
        "run_identity",
    )
    locks = {
        name: digest((ROOT / name).read_text(encoding="utf8").encode())
        for name in ("requirements.lock", "requirements-embedding-math.lock")
    }
    return dict(
        job=job,
        nonce=nonce,
        baseline=baseline,
        instance=instance,
        versions=versions,
        kind="linux-ci-functional",
        platform="linux-amd64",
        runner="github-hosted",
        os="ubuntu-24.04",
        schema=REV,
        ddl=schema_hash().hex(),
        locks=locks,
        postgres="16.16",
        vector="1.0.0",
        namespace="vext",
        numpy="2.5.5",
        psycopg="3.3.10",
        sqlalchemy="2.0.59",
        policy=POLICY,
    )


def header(expected):
    return dict(
        format=3,
        context=expected,
        run=expected["nonce"],
        code=expected["job"]["head"],
        image=IMAGE,
        inputs=FINGERPRINTS,
        profile=PIN,
    )


def validate(doc, first, expected):
    same(
        expected,
        identity(*(expected[k] for k in ("job", "nonce", "baseline", "instance", "versions"))),
    )
    base = header(expected)
    fields(
        doc,
        (
            *base,
            "status",
            "checkpoint",
            "stage",
            "primary",
            "checks",
            "exit",
            "100",
            "1000",
            "resources",
            "admission_snapshot",
            "stage_b_estimate",
        ),
    )
    same({k: doc[k] for k in base}, base)
    same(
        [doc[k] for k in ("status", "checkpoint", "stage", "primary", "exit")],
        ["candidate", 2, 1000, 10800, EXIT],
    )
    audit.verify_core(doc)
    rows = doc["resources"]
    a, b = doc["100"]["resource_window"], doc["1000"]["resource_window"]
    require(type(a) is list and type(b) is list and a and b, "windows")
    same(a, doc["admission_snapshot"])
    same(rows, a + b)
    same(digest(encode(rows[0])), expected["baseline"])
    modes = [r["mode"] for r in rows]
    require(
        modes.count("estimate") == modes.count("enter") == 1
        and a[-1]["mode"] == "enter"
        and all(r["mode"] == "active" for r in b)
        and "active" in modes[: modes.index("estimate")],
        "transition",
    )
    replay(rows)
    delta = doc["100"]["g2"]["relation_delta"]
    final = replay(a).budget(delta)
    same(doc["stage_b_estimate"], final)
    require(final["allowed"], "refused")
    pre = a[: modes.index("estimate") + 1]
    same(
        first,
        dict(
            **base,
            status="stopped",
            checkpoint=1,
            stage=100,
            primary=5400,
            checks={**audit.EXPECTED, "diagnostics": 624, "row_roundtrips": 2412},
            resources=pre,
            stage_b_estimate=replay(pre).budget(delta),
            **{"100": {**doc["100"], "resource_window": pre}},
        ),
    )


def write(folder, name, data):
    require(name in FILES, "filename")
    with (folder / name).open("xb") as out:
        out.write(encode(data))


def marker(raw):
    return {name: digest(data) for name, data in zip(FILES[:3], raw, strict=True)}


def candidate(folder, report):
    write(folder, FILES[1], {**report, "checkpoint": 2, "status": "stopped"})
    write(folder, FILES[2], report)
    receipt = marker([(folder / n).read_bytes() for n in FILES[:3]])
    write(folder, FILES[3], receipt)
    return digest(encode(receipt))


def audit_folder(folder, expected, seal):
    require(
        folder.name == expected["nonce"]
        and folder.resolve(strict=True) == folder
        and {p.name for p in folder.iterdir()} == set(FILES),
        "candidate_files",
    )
    data = []
    for name in FILES:
        path = folder / name
        require(
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_nlink == 1
            and path.stat().st_size <= 16 * 1024**2,
            "candidate_file",
        )
        data.append(path.read_bytes())
    require(digest(data[-1]) == seal, "receipt")
    same(parse(data[-1]), marker(data[:3]))
    first, second, doc = map(parse, data[:3])
    same(second, {**doc, "status": "stopped"})
    validate(doc, first, expected)
    return result(expected, seal)


def result(expected, seal):
    return dict(
        format=3,
        verdict="verified",
        context_sha256=digest(encode(expected)),
        receipt=seal,
        counts=COUNTS,
    )


def independent(folder, expected, seal):
    # Use the current interpreter and trusted checkout only. No service or runner environment.
    code = (
        "import sys;sys.path.insert(0,sys.argv[1]);"
        "from experiments.pgvector.linux_audit import child;sys.exit(child())"
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-c", code, str(ROOT)],
        cwd=ROOT,
        env={k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ},
        input=encode([str(folder), expected, seal]),
        capture_output=True,
        timeout=30,
    )
    require(
        proc.returncode == 0 and not proc.stderr and proc.stdout == encode(result(expected, seal)),
        "offline_audit",
    )
    return {"qualification": "linux-ci-functional", "result": "PASS", **COUNTS}


def child():
    try:
        folder, expected, seal = parse(sys.stdin.buffer.read())
        sys.stdout.buffer.write(encode(audit_folder(Path(folder), expected, seal)))
    except BaseException:
        return 1
    return 0
