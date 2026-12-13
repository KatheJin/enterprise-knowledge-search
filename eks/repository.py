"""SQL for current-version reads and atomic mutations. Call only inside a scoped transaction."""

from uuid import UUID

from sqlalchemy import and_, select, text
from sqlalchemy.orm import Session

from eks.canonical import CanonicalInput, ImportResult
from eks.models import Corpus, Document, DocumentVersion


def corpus_name(session: Session, tenant: UUID, corpus: UUID) -> str | None:
    return session.scalar(
        select(Corpus.name).where(Corpus.tenant_id == tenant, Corpus.corpus_id == corpus)
    )


def current_version(session: Session, tenant: UUID, document: UUID) -> DocumentVersion | None:
    return session.scalar(
        select(DocumentVersion)
        .join(
            Document,
            and_(
                Document.tenant_id == DocumentVersion.tenant_id,
                Document.document_id == DocumentVersion.document_id,
                Document.current_revision == DocumentVersion.revision,
            ),
        )
        .where(
            Document.tenant_id == tenant,
            Document.document_id == document,
            Document.tombstoned_at.is_(None),
        )
    )


def detach(session: Session, document: UUID):
    session.execute(text("SELECT eks.detach(:doc)"), {"doc": document})


def save(session: Session, item: CanonicalInput) -> ImportResult:
    result = session.execute(
        text("""
        SELECT * FROM eks.ingest(:source, :external, :release, :event, :content, :meta, :raw)
    """),
        {
            "source": item.source_id,
            "external": item.external_id,
            "release": item.release_id,
            "event": item.event_key,
            "content": item.content_json(),
            "meta": item.metadata_json(),
            "raw": item.raw_digest(),
        },
    ).one()
    return ImportResult(*result)
