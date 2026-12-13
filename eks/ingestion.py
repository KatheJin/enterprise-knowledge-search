"""Sequential static ingestion. Every successful save has its own committed transaction."""

from dataclasses import replace
from hashlib import sha256
from time import perf_counter
from uuid import uuid5

from sqlalchemy import and_, select

from eks.authorization import AccessDenied, AuthorizationService
from eks.benchmark import IMPORTER, READERS, Benchmark, catalog, counts
from eks.models import CorpusMembership, Document, ImportObservation
from eks.services import CanonicalWriteService, DocumentService
from eks.static_sources import InvalidSource, records


class VerificationError(RuntimeError):
    pass


def prepare(sources, inputs, report, guard):
    """Complete both adapters once before any catalog or document writes."""
    for src in sources:
        guard()
        started = perf_counter()
        size = 0
        for item in records(src, inputs[src.archive]):
            guard()
            item.content_json().encode()
            item.metadata_json().encode()
            size += 1
        report[src.archive] = dict(validated=size, preflight_parse_s=perf_counter() - started)


def ingest(sources, inputs, bench: Benchmark, writer: CanonicalWriteService, report, guard):
    actor = bench.actor(IMPORTER)
    for src in sources:
        metrics = report[src.archive]
        metrics.update(committed=0, replayed=0, parse_s=0.0, write_s=0.0)
        events = records(src, inputs[src.archive])
        while True:
            guard()
            start = perf_counter()
            item = next(events, None)
            metrics["parse_s"] += perf_counter() - start
            if item is None:
                break
            start = perf_counter()
            saved = writer.ingest(actor, src.corpus, item)
            metrics["write_s"] += perf_counter() - start
            metrics["committed"] += 1
            metrics["replayed"] += int(saved.replayed)
        if metrics["committed"] != src.expected:
            raise InvalidSource()


def checked(condition):
    if not condition:
        raise VerificationError()


def links(settings, bench, src):
    # The trusted read-only audit returns only identity and lineage. Fetch every
    # actual payload through DocumentService on an independent runtime session.
    d, m, o = Document, CorpusMembership, ImportObservation
    stmt = (
        select(o.event_key, d.external_id, d.document_id, o.raw_payload_digest)
        .join_from(d, m, and_(m.tenant_id == d.tenant_id, m.document_id == d.document_id))
        .join(
            o,
            and_(
                o.tenant_id == m.tenant_id,
                o.document_id == m.document_id,
                o.corpus_id == m.corpus_id,
                o.revision == d.current_revision,
            ),
        )
        .where(
            d.tenant_id == src.tenant,
            d.source_id == src.source,
            m.active,
            m.corpus_id == src.corpus,
            o.release_id == src.release,
            d.current_revision == 1,
        )
    )
    with catalog(settings, bench) as db:
        rows = {key: (external, doc, digest) for key, external, doc, digest in db.execute(stmt)}
    checked(len(rows) == src.expected)
    return rows


def must_deny(operation, *args):
    try:
        operation(*args)
    except AccessDenied:
        return
    raise VerificationError()


def verify(sources, inputs, bench, auth: AuthorizationService, report, guard):
    expected = sum(s.expected for s in sources)
    checked(all(value == expected for value in counts(auth.settings, bench).values()))
    documents = DocumentService(auth)
    writer = CanonicalWriteService(auth)
    for src in sources:
        reader = bench.actor(READERS[src.archive])
        other = next(s for s in sources if s != src)
        rows = links(auth.settings, bench, src)
        metrics = report[src.archive]
        metrics["verified"] = 0
        for item in records(src, inputs[src.archive]):
            guard()
            checked(item.event_key in rows)
            external, doc_id, raw = rows.pop(item.event_key)
            checked(external == item.external_id and raw == item.raw_digest())
            version = documents.read(reader, src.corpus, doc_id)
            checked(
                version.tenant_id == src.tenant
                and version.document_id == doc_id
                and version.revision == 1
            )
            for field in (
                "title",
                "body",
                "source_metadata",
                "source_locator",
                "language",
                "language_source",
                "parser_revision",
                "source_revision",
                "source_created_at",
                "source_updated_at",
            ):
                checked(getattr(version, field) == getattr(item, field))
            checked(version.content_hash == sha256(item.content_json().encode()).digest())
            checked(version.metadata_fingerprint == sha256(item.metadata_json().encode()).digest())
            if metrics["verified"] == 0:
                # A replay would be a no-op even if the reader were misconfigured.
                must_deny(writer.ingest, reader, src.corpus, item)
                must_deny(documents.read, bench.actor(IMPORTER), src.corpus, doc_id)
                must_deny(documents.read, bench.actor(READERS[other.archive]), src.corpus, doc_id)
                forged = replace(reader, tenant_id=uuid5(bench.tenant, "nonmember"))
                must_deny(documents.read, forged, src.corpus, doc_id)
                metrics["denials"] = 4
            metrics["verified"] += 1
        checked(not rows and metrics["verified"] == src.expected)
