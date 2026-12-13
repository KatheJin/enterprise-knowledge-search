"""Only tiny synthetic fixtures. No local benchmark files or development database."""

import hashlib
import io
import json
import zipfile
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select

from eks.benchmark import (
    IMPORTER,
    LOCAL_TENANT,
    READERS,
    Benchmark,
    ProvisioningError,
    counts,
    initialize,
)
from eks.ingestion import ingest, prepare, verify
from eks.models import CorpusGrant, TenantMembership
from eks.services import ImportConflict, WriteRejected
from eks.static_sources import CORPUS, MAX_RECORD, InvalidSource, records, verified_inputs
from tools import static_ingest
from tools.dataset_audit import QUESTIONS, SCIFACT, SLICE

db = pytest.mark.postgres
EXTERNAL = "dsid_" + "e" * 32
TXT = f"confluence/{EXTERNAL}__example.txt"
BODY = "English 中文 日本語 e\u0301 😀\r\n"
SCI = {"_id": "0001", "text": BODY, "title": "例", "metadata": {"flag": True}}


def packed(files, compression=zipfile.ZIP_STORED):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", compression=compression) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return result.getvalue()


def line(row):
    return json.dumps(row, ensure_ascii=False).encode() + b"\r\n"


@pytest.fixture
def sample(tmp_path):
    question = dict(
        question_id="qst_" + "0001",
        question_type="basic",
        source_types=["jira"],
        question="Not knowledge",
        expected_doc_ids=[EXTERNAL],
        gold_answer="Excluded",
        answer_facts=["Absent"],
    )
    header = "query-id\tcorpus-id\tscore\n"
    payloads = {
        SLICE: packed({TXT: BODY}),
        QUESTIONS: line(question),
        SCIFACT: packed(
            {
                CORPUS: line(SCI),
                "scifact/queries.jsonl": line({"_id": "2", "text": "Query"})
                + line({"_id": "3", "text": "Test"}),
                "scifact/qrels/train.tsv": header + "2\t0001\t1\n",
                "scifact/qrels/test.tsv": header + "3\t0001\t1\n",
            }
        ),
    }
    manifest = dict(files={}, datasets={})
    for name, data in payloads.items():
        (tmp_path / name).write_bytes(data)
        manifest["files"][name] = dict(
            bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), dataset=name
        )
        manifest["datasets"][name] = dict(release=None)
    manifest["id"] = "synthetic"
    bench = Benchmark(uuid4(), tmp_path / "bindings")
    sources = bench.sources(manifest, counts=(1, 1))
    return bench, sources, manifest, payloads


def guard():
    pass


def test_mapping_and_exclusion(tmp_path, sample):
    bench, sources, manifest, payloads = sample
    inputs = verified_inputs(tmp_path, manifest)
    assert set(inputs) == {SLICE, SCIFACT}
    a, b = sources
    (doc,) = records(a, inputs[SLICE])
    (paper,) = records(b, inputs[SCIFACT])
    assert doc.external_id == EXTERNAL and paper.external_id == "0001"
    assert doc.body == paper.body == BODY
    assert doc.title is None and doc.source_metadata is None and doc.language is None
    assert doc.source_locator == TXT and paper.source_locator == CORPUS + "#line=1"
    assert doc.raw_digest() == hashlib.sha256(BODY.encode()).digest()
    assert paper.raw_digest() == hashlib.sha256(line(SCI)).digest()
    assert paper.title == SCI["title"] and paper.source_metadata == SCI["metadata"]
    assert doc.event_key == next(records(a, payloads[SLICE])).event_key
    assert doc.event_key != a.event_key(EXTERNAL + "2")
    for field in ("tenant", "source", "release", "corpus", "parser"):
        value = "v2" if field == "parser" else uuid4()
        assert doc.event_key != replace(a, **{field: value}).event_key(EXTERNAL)
    manifest["files"][SLICE]["sha256"] = "0" * 64
    assert a.release != bench.sources(manifest, (1, 1))[0].release


def test_absent_metadata_and_final_line_without_newline(sample):
    _, (_, src), _, _ = sample
    raw = b'{"_id":"1","text":"Text"}'
    (item,) = records(src, packed({CORPUS: raw}))
    assert item.title is None and item.source_metadata is None
    assert item.raw_digest() == hashlib.sha256(raw).digest()


def test_literal_unicode_escape_is_preserved(sample):
    _, (_, src), _, _ = sample
    (doc,) = records(src, packed({CORPUS: line(dict(SCI, text=r"\u0000"))}))
    assert doc.body == r"\u0000"
    with pytest.raises(InvalidSource):
        list(records(src, packed({CORPUS: line(dict(SCI, metadata={"nested": ["\0"]}))})))


@pytest.mark.parametrize("name", [SLICE, SCIFACT, QUESTIONS])
def test_fail_closed_manifest(tmp_path, sample, name):
    _, _, manifest, _ = sample
    manifest["files"][name]["sha256"] = "0" * 64
    with pytest.raises(InvalidSource):
        verified_inputs(tmp_path, manifest)


@pytest.mark.parametrize(
    "raw",
    [
        b"\xff",
        b"{}",
        b'{"_id":"1","text":""}',
        b'{"_id":1,"text":"ok"}',
        b'{"_id":"01","_id":"02","text":"bad"}',
        b'{"_id":"1","text":"\\u0000"}',
        b'{"_id":"1","text":"bad","gold_answer":"x"}',
        line(SCI) + line(SCI),
        b"x" * (MAX_RECORD + 1),
    ],
)
def test_invalid_scifact(sample, raw):
    _, (_, src), _, _ = sample
    with pytest.raises(InvalidSource):
        list(
            records(replace(src, expected=2 if raw == line(SCI) * 2 else 1), packed({CORPUS: raw}))
        )


@pytest.mark.parametrize(
    "files",
    [
        {"../escape.txt": "bad"},
        {"confluence/no-id.txt": "bad"},
        {TXT: b"\xff"},
        {TXT: "A", TXT.replace("example", "second"): "B"},
        {TXT: "x" * 100000},
        {"questions.jsonl": "bad"},
    ],
)
def test_invalid_confluence_or_unsafe_archive(sample, files):
    _, (src, _), _, _ = sample
    with pytest.raises(InvalidSource):
        list(records(replace(src, expected=len(files)), packed(files, zipfile.ZIP_DEFLATED)))


@db
def test_provision_reuse_drift_and_permissions(sample, project_db, as_owner):
    bench, sources, manifest, _ = sample
    with pytest.raises(ProvisioningError):
        initialize(project_db, replace(bench, tenant=LOCAL_TENANT), sources, manifest)
    assert initialize(project_db, bench, sources, manifest) == "created"
    original = bench.actor(IMPORTER)
    assert initialize(project_db, bench, sources, manifest) == "reused"
    assert original == bench.actor(IMPORTER)
    with as_owner(bench.tenant) as session:
        assert session.scalars(select(TenantMembership.can_manage)).all() == [False] * 3
        grant = session.get(CorpusGrant, (bench.tenant, original.principal_id, sources[0].corpus))
        grant.can_import = False
    with pytest.raises(ProvisioningError):
        initialize(project_db, bench, sources, manifest)
    with as_owner(bench.tenant) as session:
        assert not session.get(
            CorpusGrant, (bench.tenant, original.principal_id, sources[0].corpus)
        ).can_import


@db
def test_binding_loss_never_rotates(sample, project_db):
    bench, sources, manifest, _ = sample
    initialize(project_db, bench, sources, manifest)
    binding = bench.bindings / READERS[SLICE]
    binding.write_text("0" * 64, encoding="ascii")
    with pytest.raises(ProvisioningError):
        initialize(project_db, bench, sources, manifest)
    assert binding.read_text() == "0" * 64


@db
def test_two_adapters_replay_and_authorized_reads(sample, project_db, auth, writer, tmp_path):
    bench, sources, manifest, _ = sample
    inputs = verified_inputs(tmp_path, manifest)
    metrics = {}
    prepare(sources, inputs, metrics, guard)
    initialize(project_db, bench, sources, manifest)
    for repeats in (0, 1):
        ingest(sources, inputs, bench, writer, metrics, guard)
        assert all(row["replayed"] == repeats for row in metrics.values())
        assert set(counts(project_db, bench).values()) == {2}
    verify(sources, inputs, bench, auth, metrics, guard)
    assert all(row["verified"] == 1 and row["denials"] == 4 for row in metrics.values())
    with pytest.raises(ImportConflict):
        ingest(sources, {**inputs, SLICE: packed({TXT: "Changed"})}, bench, writer, metrics, guard)
    assert set(counts(project_db, bench).values()) == {2}


@db
def test_recover_after_late_fk_failure(sample, project_db, writer):
    bench, sources, manifest, inputs = sample
    initialize(project_db, bench, sources, manifest)
    metrics = {}
    prepare(sources, inputs, metrics, guard)
    first, second = sources
    broken = replace(second, release=uuid4())
    with pytest.raises(WriteRejected):
        ingest((first, broken), inputs, bench, writer, metrics, guard)
    assert set(counts(project_db, bench).values()) == {1}
    ingest(sources, inputs, bench, writer, metrics, guard)
    assert metrics[first.archive]["replayed"] == 1
    assert metrics[second.archive]["replayed"] == 0
    assert set(counts(project_db, bench).values()) == {2}


@db
def test_partial_run_and_safe_retry(sample, project_db, writer, tmp_path, monkeypatch, capsys):
    bench, sources, manifest, inputs = sample
    initialize(project_db, bench, sources, manifest)
    monkeypatch.setattr(static_ingest, "ROOT", tmp_path)

    def interrupted(action, root, report):
        metrics = report["sources"]
        prepare(sources, inputs, metrics, guard)

        def interrupt_after_commit():
            if metrics[SLICE].get("committed"):
                raise KeyboardInterrupt(EXTERNAL)

        ingest(sources, inputs, bench, writer, metrics, interrupt_after_commit)

    monkeypatch.setattr(static_ingest, "execute", interrupted)
    assert static_ingest.run("import", tmp_path) == 1
    printed = capsys.readouterr().out
    assert json.loads(printed)["status"] == "partial" and EXTERNAL not in printed
    assert set(counts(project_db, bench).values()) == {1}
    metrics = {}
    prepare(sources, inputs, metrics, guard)
    ingest(sources, inputs, bench, writer, metrics, guard)
    assert metrics[SLICE]["replayed"] == 1 and metrics[SCIFACT]["replayed"] == 0
    assert set(counts(project_db, bench).values()) == {2}


def test_real_cli_refuses_test_environment_without_io(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(static_ingest, "ROOT", tmp_path)
    for key, value in (
        ("EKS_ENVIRONMENT", "test"),
        ("EKS_API_PORT", "8001"),
        ("EKS_DB_PORT", "5433"),
    ):
        monkeypatch.setenv(key, value)
    assert static_ingest.run("import", tmp_path) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "failed" and result["error"] == "ValueError"
    assert result["sources"] == {} and result["resources"] == {}
