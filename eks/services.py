"""Internal application services for the static corpus foundation."""

import logging
from uuid import UUID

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

    def ingest(self, actor: Identity, corpus_id: UUID, item: CanonicalInput) -> ImportResult:
        try:
            with self.authorization.authorized(actor, corpus_id, "import") as session:
                return repository.save(session, item)
        except DBAPIError as exc:
            code = getattr(exc.orig, "sqlstate", None)
            if code == "EK001":
                logger.warning('{"event":"import_conflict","reason":"event_key_reused"}')
                raise ImportConflict("Import event conflict") from None
            if code == "42501":
                raise AccessDenied() from None
            raise WriteRejected("Import failed") from None
