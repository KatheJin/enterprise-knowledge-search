"""Round trips, event identity and independent version axes."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from threading import Barrier
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from eks import repository
from eks.authorization import AccessDenied, bind_identity
from eks.canonical import CanonicalInput
from eks.models import CorpusMembership, Document, DocumentVersion, ImportObservation
from eks.services import ImportConflict, WriteRejected

db = pytest.mark.postgres


def count_rows(as_owner, tenant):
    with as_owner(tenant) as session:
        return tuple(
            session.scalar(select(func.count()).select_from(model))
            for model in (Document, DocumentVersion, CorpusMembership, ImportObservation)
        )


def test_serialization_contract():
    values = dict(
        source_id=uuid4(),
        release_id=uuid4(),
        external_id=" 01",
        event_key="0",
        title=None,
        body="e\u0301 \u00e9 😀",
        parser_revision="p1",
    )
    item = CanonicalInput(**values)
    assert item.content_json() == '{"body":"e\u0301 \u00e9 😀","title":null,"v":1}'
    assert item.raw_digest() is None
    assert item.metadata_json() == (
        '{"language":null,"language_source":null,"parser_revision":"p1","source_created_at":null,'
        '"source_locator":null,"source_metadata":null,"source_revision":null,'
        '"source_updated_at":null,"v":1}'
    )
    assert item.content_json() != item.model_copy(update={"title": ""}).content_json()
    for key, value in (
        ("cursor", "1"),
        ("ingested_at", "today"),
        ("analyzer", "v2"),
        ("source_created_at", datetime(2026, 1, 1)),
    ):
        with pytest.raises(ValidationError):
            CanonicalInput(**values, **{key: value})


@db
@pytest.mark.parametrize(
    ("body", "language"),
    [
        ("Plain English", "en"),
        ("简体中文", "zh-Hans"),
        ("日本語の資料", "ja"),
        ("Guide 指南 と 手引き", None),
        ("😀 🧑‍💻", None),
        ("e\u0301", None),
        ("é", None),
    ],
)
def test_unicode_and_digest(space, writer, documents, body, language):
    item = space.item(
        body=body,
        title=body,
        language=language,
        language_source="source" if language else None,
        source_metadata={"label": body},
        source_locator="synthetic://entry",
    )
    result = writer.ingest(space.writer, space.corpus, item)
    version = documents.read(space.reader, space.corpus, result.document_id)
    assert (version.body, version.title, version.source_metadata["label"]) == (body, body, body)
    assert (version.language, version.language_source) == (language, item.language_source)
    assert version.content_hash == sha256(item.content_json().encode()).digest()
    assert version.metadata_fingerprint == sha256(item.metadata_json().encode()).digest()
    assert version.serialization_version == 1
    assert version.source_locator == item.source_locator


@db
def test_identity_scopes_and_precise_strings(space, make_space, writer, documents, as_owner):
    other = make_space()
    first = writer.ingest(space.writer, space.corpus, space.item())
    repeated = writer.ingest(space.writer, space.corpus, space.item())
    assert first == repeated
    results = [
        first,
        writer.ingest(space.writer, space.corpus, space.item(source_id=space.other_source)),
        writer.ingest(other.writer, other.corpus, other.item()),
    ]
    for external in ("0007", "007", "A", "a", "e\u0301", "é"):
        results.append(writer.ingest(space.writer, space.corpus, space.item(external_id=external)))
    assert len({r.document_id for r in results}) == len(results)
    with as_owner(space.tenant) as s:
        assert s.get(Document, (space.tenant, first.document_id)).external_id == " 0007 "
        assert len(set(s.scalars(select(DocumentVersion.content_hash)))) == 1
    with pytest.raises(AccessDenied):
        documents.read(space.reader, space.corpus, results[2].document_id)


@db
def test_versions_reversion_and_observations(space, writer, documents, as_owner):
    def ingest(**attrs):
        return writer.ingest(space.writer, space.corpus, space.item(**attrs))

    initial = ingest()
    v = documents.read(space.reader, space.corpus, initial.document_id)
    assert all(
        x is None
        for x in (
            v.title,
            v.language,
            v.source_metadata,
            v.source_locator,
            v.source_created_at,
            v.source_updated_at,
            v.source_revision,
        )
    )
    assert ingest(raw_payload=b"different envelope") == initial
    assert ingest(body="changed").revision == 2
    assert ingest(body="changed", source_metadata={"b": 2, "a": 1}).revision == 3
    assert ingest(body="changed", source_metadata={"a": 1, "b": 2}).revision == 3
    last = ingest()
    assert last.revision == 4 and last.document_id == initial.document_id
    assert count_rows(as_owner, space.tenant) == (1, 4, 1, 6)
    with as_owner(space.tenant) as session:
        versions = session.scalars(select(DocumentVersion).order_by(DocumentVersion.revision)).all()
        assert len({v.version_id for v in versions}) == 4
        assert versions[0].content_hash == versions[3].content_hash != versions[1].content_hash
        assert versions[1].content_hash == versions[2].content_hash
        assert versions[1].metadata_fingerprint != versions[2].metadata_fingerprint
        observations = session.scalars(
            select(ImportObservation).order_by(ImportObservation.observed_at)
        ).all()
        assert observations[0].observed_at < observations[-1].observed_at
        assert observations[1].raw_payload_digest == sha256(b"different envelope").digest()
        assert session.get(Document, (space.tenant, initial.document_id)).current_revision == 4


@db
def test_metadata_timezones_and_language_revision(space, writer, documents):
    timestamp = datetime(2026, 6, 1, 12, tzinfo=UTC)
    attrs = dict(source_created_at=timestamp, source_updated_at=timestamp, source_revision="S1")
    first = writer.ingest(space.writer, space.corpus, space.item(**attrs))
    attrs["source_created_at"] = timestamp.astimezone(timezone(timedelta(hours=9)))
    assert writer.ingest(space.writer, space.corpus, space.item(**attrs)) == first
    second = writer.ingest(
        space.writer, space.corpus, space.item(**attrs, language="ja", language_source="source")
    )
    assert second.document_id == first.document_id and second.revision == 2
    assert (
        documents.read(space.reader, space.corpus, second.document_id).source_created_at
        == timestamp
    )
    assert writer.ingest(space.writer, space.corpus, space.item(body="é")).revision == 3
    assert writer.ingest(space.writer, space.corpus, space.item(body="e\u0301")).revision == 4


@db
def test_replay_of_old_event_never_rewinds(space, writer, as_owner, documents, caplog):
    item = space.item(raw_payload=b"exact")
    first = writer.ingest(space.writer, space.corpus, item)
    writer.ingest(space.writer, space.corpus, space.item(body="latest"))
    again = writer.ingest(space.writer, space.corpus, item)
    assert again.replayed and again.revision == 1
    assert documents.read(space.reader, space.corpus, first.document_id).body == "latest"
    for changes in (
        {"body": "secret conflict"},
        {"parser_revision": "p2"},
        {"raw_payload": b"other"},
        {"external_id": "different"},
        {"release_id": uuid4()},
    ):
        with pytest.raises(ImportConflict):
            writer.ingest(space.writer, space.corpus, item.model_copy(update=changes))
    with pytest.raises(ImportConflict):
        writer.ingest(space.writer, space.other, item)
    assert "event_key_reused" in caplog.text
    assert "secret conflict" not in caplog.text and item.event_key not in caplog.text
    assert count_rows(as_owner, space.tenant) == (1, 2, 1, 2)


@db
def test_multicorpus_detach_and_replay(space, writer, documents, corpora, manager, as_owner):
    manager.set_grant(space.manager, space.other, space.reader.principal_id, read=True, write=False)
    original = space.item()
    a = writer.ingest(space.writer, space.corpus, original)
    b = writer.ingest(space.writer, space.other, space.item())
    assert a == b and count_rows(as_owner, space.tenant) == (1, 1, 2, 2)
    corpora.remove(space.writer, space.corpus, a.document_id)
    assert writer.ingest(space.writer, space.corpus, original).replayed
    with pytest.raises(AccessDenied):
        documents.read(space.reader, space.corpus, a.document_id)
    assert documents.read(space.reader, space.other, b.document_id).body == original.body
    manager.set_grant(
        space.manager, space.corpus, space.writer.principal_id, read=False, write=False
    )
    with pytest.raises(AccessDenied):
        writer.ingest(space.writer, space.other, space.item(body="overwrite"))
    assert count_rows(as_owner, space.tenant) == (1, 1, 2, 2)


@db
@pytest.mark.parametrize("failure", ["version", "observation", "application"])
def test_rollback_new_and_existing(space, writer, auth, as_owner, failure):
    def fail():
        if failure == "application":
            with (
                pytest.raises(RuntimeError, match="cancel"),
                auth.authorized(space.writer, space.other, "import") as s,
            ):
                repository.save(s, space.item(body="uncommitted"))
                raise RuntimeError("cancel")
        else:
            bad = {"release_id": uuid4()} if failure == "observation" else {"parser_revision": ""}
            with pytest.raises(WriteRejected):
                writer.ingest(
                    space.writer, space.other, space.item(body="failed").model_copy(update=bad)
                )

    fail()
    assert count_rows(as_owner, space.tenant) == (0, 0, 0, 0)
    ok = writer.ingest(space.writer, space.corpus, space.item())
    fail()
    assert count_rows(as_owner, space.tenant) == (1, 1, 1, 1)
    with as_owner(space.tenant) as s:
        assert s.get(Document, (space.tenant, ok.document_id)).current_revision == 1


@db
@pytest.mark.parametrize("failure", ["membership", "current"])
def test_late_constraint_failure_rolls_back_entire_import(space, as_owner, failure):
    # Inject invalid links inside the provisioning transaction. Use the same
    # database function as the runtime, then fail before or during commit.
    with pytest.raises(IntegrityError) as err, as_owner(space.tenant) as s:
        bind_identity(s, space.writer, space.corpus)
        result = repository.save(s, space.item())
        if failure == "membership":
            s.add(
                CorpusMembership(
                    tenant_id=space.tenant,
                    corpus_id=uuid4(),
                    document_id=result.document_id,
                    active=True,
                )
            )
        else:
            s.get(Document, (space.tenant, result.document_id)).current_revision = 2
        s.flush()
    assert err.value.orig.sqlstate == "23503"
    assert count_rows(as_owner, space.tenant) == (0, 0, 0, 0)


@db
def test_foreign_keys_and_current_version(space, make_space, writer, as_owner):
    foreign = make_space()
    a = writer.ingest(space.writer, space.corpus, space.item())
    b = writer.ingest(space.writer, space.corpus, space.item(external_id="b"))
    writer.ingest(space.writer, space.corpus, space.item(external_id="b", body="v2"))
    outsider = writer.ingest(foreign.writer, foreign.corpus, foreign.item())
    for corpus, doc in ((foreign.corpus, a.document_id), (space.corpus, outsider.document_id)):
        with pytest.raises(IntegrityError) as err, as_owner(space.tenant) as s:
            s.add(
                CorpusMembership(
                    tenant_id=space.tenant, corpus_id=corpus, document_id=doc, active=True
                )
            )
        assert err.value.orig.sqlstate == "23503"
    with pytest.raises(IntegrityError) as err, as_owner(space.tenant) as s:
        s.get(Document, (space.tenant, a.document_id)).current_revision = b.revision + 1
        s.flush()
        s.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    assert err.value.orig.diag.constraint_name == "current_version_fk"
    assert count_rows(as_owner, space.tenant) == (2, 3, 2, 3)


@db
@pytest.mark.parametrize("mode", ["same_event", "same_document", "different_versions", "conflict"])
def test_concurrent_writers(space, writer, as_owner, mode):
    barrier = Barrier(3, timeout=10)

    def task(number):
        key = str(number) if mode in ("same_document", "different_versions") else "constant"
        body = str(number) if mode in ("different_versions", "conflict") else "same"
        item = space.item(event_key=key, body=body)
        barrier.wait()
        try:
            return writer.ingest(space.writer, space.corpus, item)
        except ImportConflict:
            return None

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(task, range(3)))
    records = [r for r in results if r]
    assert len({r.document_id for r in records}) == 1
    assert len(records) == (1 if mode == "conflict" else 3)
    assert sum(r.replayed for r in records) == (2 if mode == "same_event" else 0)
    revisions = 3 if mode == "different_versions" else 1
    events = 3 if mode in ("different_versions", "same_document") else 1
    assert count_rows(as_owner, space.tenant) == (1, revisions, 1, events)
    with as_owner(space.tenant) as s:
        assert s.scalar(select(Document.current_revision)) == revisions
        assert sorted(s.scalars(select(DocumentVersion.revision))) == list(range(1, revisions + 1))
