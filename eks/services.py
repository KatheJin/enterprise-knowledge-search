"""Internal application services for the static corpus foundation."""

import logging
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from eks import repository
from eks.authorization import AccessDenied, AuthorizationService, Identity
from eks.canonical import CanonicalInput, ImportResult
from eks.models import DocumentVersion

logger = logging.getLogger("eks.persistence")


class ImportConflict(Exception):
    """An existing event key described a different effective import."""


class WriteRejected(Exception):
    """The requested transaction did not complete."""


class DocumentService:
    def __init__(self, authorization: AuthorizationService):
        self.authorization = authorization

    def read(self, actor: Identity, corpus_id: UUID, document_id: UUID) -> DocumentVersion:
        try:
            with self.authorization.authorized(actor, corpus_id, "read") as session:
                version = repository.current_version(session, actor.tenant_id, document_id)
                if version is None:
                    raise AccessDenied()
                # Return a detached snapshot with no lazy path back to a pooled session.
                session.expunge(version)
                return version
        except SQLAlchemyError:
            raise AccessDenied() from None

    def original(
        self, actor: Identity, corpus_id: UUID, document_id: UUID, version_id: UUID
    ) -> bytes:
        try:
            with self.authorization.authorized(actor, corpus_id, "read") as session:
                payload = session.scalar(
                    text("SELECT library.download(:doc,:version)"),
                    dict(doc=document_id, version=version_id),
                )
                if payload is None:
                    raise AccessDenied()
                return payload
        except SQLAlchemyError:
            raise AccessDenied() from None


class CorpusService:
    def __init__(self, authorization: AuthorizationService):
        self.authorization = authorization

    def name(self, actor: Identity, corpus_id: UUID) -> str:
        try:
            with self.authorization.authorized(actor, corpus_id, "read") as session:
                name = repository.corpus_name(session, actor.tenant_id, corpus_id)
                if name is None:
                    raise AccessDenied()
                return name
        except SQLAlchemyError:
            raise AccessDenied() from None

    def remove(self, actor: Identity, corpus_id: UUID, document_id: UUID):
        try:
            with self.authorization.authorized(actor, corpus_id, "import") as session:
                repository.detach(session, document_id)
        except SQLAlchemyError:
            raise AccessDenied() from None


class CanonicalWriteService:
    def __init__(self, authorization: AuthorizationService):
        self.authorization = authorization

    def ingest(
        self, actor: Identity, corpus_id: UUID, item: CanonicalInput, *, original: bool = False
    ) -> ImportResult:
        try:
            with self.authorization.authorized(actor, corpus_id, "import") as session:
                if not original:
                    return repository.save(session, item)
                if not item.raw_payload:
                    raise WriteRejected("Missing original")
                event = session.scalar(
                    text("SELECT library.file_event(:source,:ext,:base)"),
                    dict(source=item.source_id, ext=item.external_id, base=item.event_key),
                )
                result = repository.save(session, item.model_copy(update={"event_key": event}))
                session.execute(
                    text("SELECT library.store_original(:event,:payload)"),
                    dict(event=event, payload=item.raw_payload),
                )
                return result
        except DBAPIError as exc:
            code = getattr(exc.orig, "sqlstate", None)
            if code == "EK001":
                logger.warning('{"event":"import_conflict","reason":"event_key_reused"}')
                raise ImportConflict("Import event conflict") from None
            if code == "42501":
                raise AccessDenied() from None
            raise WriteRejected("Import failed") from None
