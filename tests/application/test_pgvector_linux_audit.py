"""Format 3 records and caller expectations are synthetic, including in the subprocess."""

import copy
import json
from types import SimpleNamespace

import pytest
from test_pgvector_linux_resources import rows
from test_pgvector_resume import PREFIX_CASES, prefix_counts, synthetic

from experiments.pgvector import audit, linux_ci
from experiments.pgvector import linux_audit as la
from experiments.pgvector.contract import Rejected
from experiments.pgvector.linux_resources import replay


def context():
    job = dict(
        repository=linux_ci.REPOSITORY,
        pr=17,
        branch=linux_ci.BRANCH,
        base_ref="main",
        head="1" * 40,
        base="2" * 40,
        workflow_sha="3" * 40,
        run_id=123,
        attempt=1,
    )
    versions = dict(python="3.12.9", docker="28.1.0", compose="2.36.0")
    return la.identity(job, "a" * 32, la.digest(la.encode(rows()[0])), "b" * 64, versions, "2")


def example():
    expected = context()
    doc = synthetic()
    del doc["initial"]
    data = rows()
    a, b = data[:-1], data[-1:]
    delta = doc["100"]["g2"]["relation_delta"]
    doc.update(
        la.header(copy.deepcopy(expected)),
        resources=data,
        admission_snapshot=a,
        stage_b_estimate=replay(a).budget(delta),
        status="candidate",
        exit=la.EXIT.copy(),
    )
    doc["100"]["resource_window"] = a
    doc["1000"]["resource_window"] = b
    first = copy.deepcopy(doc)
    for k in ("exit", "1000", "admission_snapshot"):
        del first[k]
    pre = a[:-1]
    first.update(
        status="stopped",
        primary=5400,
        stage=100,
        checkpoint=1,
        resources=pre,
        stage_b_estimate=replay(pre).budget(delta),
    )
    first["100"]["resource_window"] = pre
    first["checks"].update(diagnostics=624, row_roundtrips=2412)
    return json.loads(json.dumps([doc, first, expected]))


def store(tmp_path, doc, first, expected):
    folder = tmp_path / expected["nonce"]
    folder.mkdir()
    la.write(folder, "part-1.json", first)
    return folder, expected, la.candidate(folder, doc)


def test_independent_process(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    args = store(tmp_path, *example())
    assert la.independent(*args) == dict(
        qualification="linux-ci-functional", result="PASS", **la.COUNTS
    )
    with pytest.raises(Rejected):
        audit.audit_folder(args[0])
    args[1]["job"]["run_id"] += 1
    with pytest.raises(Rejected):
        la.independent(*args)
    (args[0] / "candidate.json").unlink()
    with pytest.raises(Rejected):
        la.independent(*args)


def test_exit_zero_is_insufficient(monkeypatch):
    monkeypatch.setattr(
        la.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=b'{"complete":true}', stderr=b""),
    )
    with pytest.raises(Rejected):
        la.independent(None, context(), "c" * 64)


@pytest.mark.parametrize(
    "path,value",
    [
        ("status", "stopped"),
        ("format", 2),
        ("context.kind", "windows"),
        ("context.platform", "other"),
        ("context.job.head", "4" * 40),
        ("context.job.base", "4" * 40),
        ("context.job.attempt", 2),
        ("context.job.workflow_sha", "5" * 40),
        ("context.job.run_id", 124),
        ("code", "0" * 40),
        ("context.job.repository", "another"),
        ("context.policy", "relaxed"),
        ("context.locks", {}),
        ("context.nonce", "9" * 32),
        ("context.instance", "c" * 64),
        ("context.versions", {}),
        ("context.schema", "lab_0002"),
        ("context.volume_device", "1"),
        ("image", "floating"),
        ("inputs", []),
        ("profile", "other"),
        ("exit.cleanup", "unknown"),
        ("exit.start_http", 304),
        ("exit.worker_reaped", 1),
        ("exit.container_exit", False),
        ("exit.monitor_clean", False),
        ("exit", None),
        ("primary", 10800.0),
        ("primary", 5400),
        ("checks.diagnostics", 1200),
        ("checks.row_roundtrips", 4411),
        ("checks.reader_publisher", 0),
        ("1000.g1.before.wal", 0),
        ("1000.g1.full.rounds.0.by_k.1.ordered", 99),
        ("stage_b_estimate.e_mib", 0),
        ("stage_b_estimate.allowed", 1),
        ("1000.resource_window.0.db.cpu", 0),
        ("admission_snapshot.0.free.1", 0),
        ("resources.0.ns", 99),
        ("resources.36.db.oom", 1),
        ("first.checkpoint", 2),
        ("first.primary", 10800),
        ("first.stage_b_estimate.mode", "enter"),
        ("first.resources.0.available_kib", 1),
        ("first.checks.row_roundtrips", 2411),
    ],
)
def test_rehashed_contradiction(tmp_path, path, value):
    doc, first, expected = example()
    target = first if path.startswith("first.") else doc
    *parents, key = path.removeprefix("first.").split(".")
    for parent in parents:
        target = target[int(parent) if isinstance(target, list) else parent]
    if value is None:
        del target[key]
    else:
        target[key] = value
    args = store(tmp_path, doc, first, expected)
    with pytest.raises((Rejected, ValueError, KeyError)):
        la.audit_folder(*args)


@pytest.mark.parametrize(
    "fault", ["order", "missing", "extra", "duplicate", "NaN", "Infinity", "legacy"]
)
def test_corrupt_files_with_new_hashes(tmp_path, fault):
    folder, expected, seal = store(tmp_path, *example())
    first, second = folder / "part-1.json", folder / "part-2.json"
    if fault == "missing":
        first.unlink()
    elif fault == "extra":
        (folder / "part-3.json").write_bytes(first.read_bytes())
    else:
        if fault == "order":
            one, two = first.read_bytes(), second.read_bytes()
            first.write_bytes(two)
            second.write_bytes(one)
        elif fault == "legacy":
            first.write_bytes(b'{"complete":true}')
        elif fault == "duplicate":
            first.write_bytes(b'{"format":3,' + first.read_bytes()[1:])
        else:
            first.write_bytes(
                first.read_bytes().replace(b'"primary":5400', b'"primary":' + fault.encode())
            )
        receipt = la.encode(la.marker([(folder / n).read_bytes() for n in la.FILES[:3]]))
        (folder / "candidate.json").write_bytes(receipt)
        seal = la.digest(receipt)
    with pytest.raises((Rejected, ValueError)):
        la.audit_folder(folder, expected, seal)


@pytest.mark.parametrize("ordered,sets,valid", PREFIX_CASES)
@pytest.mark.parametrize("child", [False, True])
def test_linux_prefix(tmp_path, ordered, sets, valid, child):
    doc, first, expected = example()
    prefix_counts(doc, ordered, sets)
    args = store(tmp_path, doc, first, expected)
    check = la.independent if child else la.audit_folder
    if valid:
        verdict = check(*args)
        assert verdict["result"] == "PASS" if child else verdict["verdict"] == "verified"
    else:
        with pytest.raises(Rejected, match="offline_audit" if child else "ordered_prefix"):
            check(*args)


@pytest.mark.parametrize("child", [False, True])
def test_matching_obsolete_server(tmp_path, child):
    doc, first, expected = example()
    for context in (expected, doc["context"], first["context"]):
        context["versions"]["docker"] = "27.5.1"
    args = store(tmp_path, doc, first, expected)
    with pytest.raises(Rejected, match="offline_audit" if child else "engine_version"):
        (la.independent if child else la.audit_folder)(*args)
