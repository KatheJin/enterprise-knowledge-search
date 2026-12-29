"""Trusted operator only. The browser cannot request historical attachments."""

from hashlib import sha256

from sqlalchemy import text

from eks.authorization import AccessDenied, bind_identity
from eks.file_input import LocalFile
from eks.indexing import IndexOperator
from eks.services import StaleFile


def restore(auth, reader, files, command, guard):
    if (
        command.confirm != command.target
        or command.target == command.expected
        or command.corpus != files.corpus
    ):
        raise AccessDenied()
    guard()
    with IndexOperator(auth.settings, reader.tenant_id, files.corpus).session() as db:
        bind_identity(db, reader, files.corpus)
        row = db.execute(
            text("""
            SELECT v.source_locator,v.parser_revision,v.body,v.source_metadata,
                   o.payload, o.digest,v.source_revision
            FROM library.history_rows v JOIN library.original o USING(tenant_id,corpus_id,document_id,revision)
            WHERE v.document_id=:document AND v.expected=:expected AND v.permit=:permit
              AND v.version_id=:target AND v.allow_restore AND v.policy=:guard AND v.source_id=:src
        """),
            command.model_dump() | dict(src=files.source),
        ).one_or_none()
    if (
        row is None
        or sha256(row.payload).digest() != row.digest
        or row.source_revision != bytes(row.digest).hex()
    ):
        raise AccessDenied()
    file = LocalFile(row.source_locator, bytes(row.payload))
    guard()
    parsed = file.parse()
    item = file.canonical(parsed, files.source, files.release, files.corpus)
    if (
        item.body != row.body
        or item.parser_revision != row.parser_revision
        or item.source_metadata != row.source_metadata
    ):
        raise StaleFile()
    guard()
    from eks.services import CanonicalWriteService

    result = CanonicalWriteService(auth).ingest(
        files.actor,
        files.corpus,
        item,
        original=True,
        reader=reader,
        expected=command.expected,
        review=command.guard,
        restore=(command.document, command.target, command.permit),
    )
    return dict(status="unchanged" if result.replayed else "saved", revision=result.revision)
