"""Internal application services for the static corpus foundation."""

import logging
from dataclasses import replace
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from eks import repository
from eks.authorization import AccessDenied, AuthorizationService, Identity, bind_identity
from eks.canonical import CanonicalInput, ImportResult
from eks.models import DocumentVersion

logger = logging.getLogger("eks.persistence")


class ImportConflict(Exception):
    """An existing event key described a different effective import."""


class WriteRejected(Exception):
    """The requested transaction did not complete."""


class StaleFile(Exception):
    """The browser did not review this version."""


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

    def remove_file(self, actor, reader, corpus_id, source, document_id, expected, review):
        if actor.tenant_id != reader.tenant_id or not all(
            isinstance(x, UUID) for x in (source, document_id, expected)
        ):
            raise AccessDenied()
        try:
            with self.authorization.authorized(actor, corpus_id, "import") as db:
                bind_identity(db, reader, corpus_id)
                key = db.scalar(
                    text("""
                    SELECT external_id FROM eks.document
                    WHERE tenant_id=:t AND source_id=:s AND document_id=:d
                """),
                    dict(t=reader.tenant_id, s=source, d=document_id),
                )
                if not key or "/" in key:
                    raise AccessDenied()
                db.execute(text("SELECT library.pin_reader(:src,:ext)"), dict(src=source, ext=key))
                # Hold the target document, membership and reader through detach.
                if not review or db.scalar(text("SELECT library.file_guard()")) != review:
                    raise AccessDenied()
                bind_identity(db, actor, corpus_id)
                db.execute(
                    text("SELECT library.detach_file(:src,:doc,:expected)"),
                    dict(src=source, doc=document_id, expected=expected),
                )
        except SQLAlchemyError:
            raise AccessDenied() from None


class CanonicalWriteService:
    def __init__(self, authorization: AuthorizationService):
        self.authorization = authorization

    def ingest(
        self,
        actor: Identity,
        corpus_id: UUID,
        item: CanonicalInput,
        *,
        original: bool = False,
        reader: Identity | None = None,
        expected: UUID | None = None,
        review: str | None = None,
        restore: tuple[UUID, UUID, UUID] | None = None,
    ) -> ImportResult:
        if restore and not (reader and review and expected and original):
            raise AccessDenied()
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
                current = None
                if reader:
                    if reader.tenant_id != actor.tenant_id:
                        raise AccessDenied()
                    bind_identity(session, reader, corpus_id)
                    params = dict(src=item.source_id, ext=item.external_id, t=reader.tenant_id)
                    session.execute(text("SELECT library.pin_reader(:src,:ext)"), params)
                    if (
                        review is not None
                        and session.scalar(text("SELECT library.file_guard()")) != review
                    ):
                        raise StaleFile()
                    current = session.scalar(
                        text("""
                        SELECT v.version_id FROM eks.document d
                        JOIN eks.document_version v USING(tenant_id,document_id)
                        WHERE d.tenant_id=:t AND d.source_id=:src AND d.external_id=:ext
                        AND v.revision=d.current_revision
                    """),
                        params,
                    )
                    if expected is not None and current != expected:
                        raise StaleFile()
                    if restore:
                        doc, target, permit = restore
                        if not session.scalar(
                            text("""
                            SELECT library.pin_restore(:doc,:head,:target,:permit,:src,:ext,sha256(:payload))
                        """),
                            dict(
                                **params,
                                doc=doc,
                                head=current,
                                target=target,
                                permit=permit,
                                payload=item.raw_payload,
                            ),
                        ):
                            raise StaleFile()
                    bind_identity(session, actor, corpus_id)
                result = repository.save(session, item.model_copy(update={"event_key": event}))
                if current and not expected and not result.replayed:
                    # A create raced with an update. Roll the entire transaction back.
                    raise StaleFile()
                if result.replayed and session.scalar(
                    text("SELECT library.restore_file(:event,:payload)"),
                    dict(event=event, payload=item.raw_payload),
                ):
                    result = replace(result, restored=True)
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
