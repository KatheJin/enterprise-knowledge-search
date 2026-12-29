"""Private knowledge bases. Keep operator setup separate from runtime writes."""

import os
import re
import secrets
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid5

from pydantic import SecretStr
from sqlalchemy import text

from eks.authorization import AccessDenied, AuthorizationService, Identity, bind_identity
from eks.bm25_index import BM25Index
from eks.file_input import LocalFile
from eks.indexing import IndexOperator
from eks.local_library import BINDINGS, private_reader
from eks.services import CanonicalWriteService
from eks.settings import Settings

NAMESPACE = "urn:eks:local-files:v1"


@dataclass(frozen=True)
class Files:
    corpus: UUID
    actor: Identity

    @property
    def source(self):
        return uuid5(self.corpus, "files")

    @property
    def release(self):
        return uuid5(self.corpus, NAMESPACE)

    def put(
        self,
        auth: AuthorizationService,
        file: LocalFile,
        guard,
        *,
        reader=None,
        expected=None,
        review=None,
    ):
        guard()
        start = perf_counter()
        parsed = file.parse()
        item = file.canonical(parsed, self.source, self.release, self.corpus)
        parse_ms = (perf_counter() - start) * 1000
        guard()
        start = perf_counter()
        saved = CanonicalWriteService(auth).ingest(
            self.actor,
            self.corpus,
            item,
            original=True,
            reader=reader,
            expected=expected,
            review=review,
        )
        return dict(
            status="restored" if saved.restored else "unchanged" if saved.replayed else "saved",
            revision=saved.revision,
            parse_ms=round(parse_ms, 2),
            write_ms=round((perf_counter() - start) * 1000, 2),
        )


def importer(folder: Path, corpus: UUID):
    path = folder / ("import_" + corpus.hex)
    if folder.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size != 64:
        raise AccessDenied()
    secret = path.read_text("ascii")
    if not re.fullmatch("[a-f0-9]{64}", secret):
        raise AccessDenied()
    return Files(
        corpus, Identity(uuid5(corpus, "workspace"), uuid5(corpus, "importer"), SecretStr(secret))
    )


def enable(settings: Settings, folder: Path, corpus: UUID):
    """Only an operator may bootstrap. Never repair an existing grant or replace a secret."""
    if (settings.environment == "development") != (folder.resolve() == BINDINGS.resolve()):
        raise AccessDenied()
    reader = private_reader(folder, corpus).actor
    op = IndexOperator(settings, reader.tenant_id, corpus)
    p = dict(
        **op.scope,
        r=reader.principal_id,
        proof=sha256(reader.binding.get_secret_value().encode()).digest(),
    )
    with op.session() as db:
        if not db.scalar(
            text("""
          SELECT true FROM eks.principal p JOIN eks.tenant_membership USING(tenant_id,principal_id)
          JOIN eks.corpus_grant USING(tenant_id,principal_id)
          WHERE tenant_id=:t AND principal_id=:r AND corpus_id=:c AND binding_digest=:proof
          AND active AND can_read AND NOT can_import AND NOT can_manage FOR UPDATE OF p
        """),
            p,
        ):
            raise AccessDenied()
        path = folder / ("import_" + corpus.hex)
        first = not db.scalar(
            text("SELECT EXISTS(SELECT FROM eks.source_instance WHERE tenant_id=:t)"), p
        )
        if first and not path.exists():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(secrets.token_hex(32))
        files = importer(folder, corpus)
        p.update(
            i=files.actor.principal_id,
            key=sha256(files.actor.binding.get_secret_value().encode()).digest(),
            s=files.source,
            rel=files.release,
            ns=NAMESPACE,
            manifest=sha256(NAMESPACE.encode()).digest(),
        )
        if first:
            for sql in (
                "INSERT INTO eks.source_instance(tenant_id,source_id,name,namespace) VALUES(:t,:s,'Local files',:ns)",
                "INSERT INTO eks.dataset_release(tenant_id,release_id,manifest_digest,upstream_version) VALUES(:t,:rel,:manifest,:ns)",
                "INSERT INTO eks.principal(tenant_id,principal_id,binding_digest) VALUES(:t,:i,:key)",
                "INSERT INTO eks.tenant_membership(tenant_id,principal_id,active) VALUES(:t,:i,true)",
                "INSERT INTO eks.corpus_grant(tenant_id,principal_id,corpus_id,can_import) VALUES(:t,:i,:c,true)",
            ):
                db.execute(text(sql), p)
        if not db.scalar(
            text("""
            SELECT true FROM eks.principal JOIN eks.tenant_membership USING(tenant_id,principal_id)
            JOIN eks.corpus_grant USING(tenant_id,principal_id) JOIN eks.source_instance USING(tenant_id)
            JOIN eks.dataset_release USING(tenant_id)
            WHERE tenant_id=:t AND principal_id=:i AND binding_digest=:key AND active
              AND NOT can_manage AND NOT can_read AND can_import AND corpus_id=:c
              AND source_id=:s AND namespace=:ns AND release_id=:rel AND manifest_digest=:manifest
        """),
            p,
        ):
            raise AccessDenied()
        return files


def publish(
    auth: AuthorizationService, folder: Path, corpus: UUID, guard, *, bm25=False, epochs=None
):
    reader = private_reader(folder, corpus).actor
    writer = importer(folder, corpus).actor
    op = (BM25Index if bm25 else IndexOperator)(auth.settings, reader.tenant_id, corpus)
    actors = ((reader, "read"), (writer, "import"))

    def check():
        guard()
        for actor, action in actors:
            with auth.authorized(actor, corpus, action):
                pass

    def authorize(db):
        # Wait for competing edits before taking a fresh authorization snapshot.
        db.execute(
            text("""
            SELECT 1 FROM eks.principal p JOIN eks.tenant_membership m USING(tenant_id,principal_id)
            JOIN eks.corpus_grant g USING(tenant_id,principal_id)
            WHERE p.tenant_id=:t AND g.corpus_id=:c AND p.principal_id IN (:r,:w)
            ORDER BY p.principal_id FOR SHARE OF p,m,g
        """),
            dict(t=reader.tenant_id, c=corpus, r=reader.principal_id, w=writer.principal_id),
        )
        for actor, action in actors:
            bind_identity(db, actor, corpus)
            if not db.scalar(text("SELECT eks.allowed(:c,:action)"), dict(c=corpus, action=action)):
                raise AccessDenied()

    check()
    start = perf_counter()
    build = op.capture(epochs=epochs) if epochs is not None else op.capture()
    check()
    if bm25:
        op.build(build.generation, check)
    else:
        op.build(build.generation)
    check()
    extra = {"fts_epoch": epochs[0]} if epochs is not None else {}
    op.switch(build.generation, build.epoch, authorize=authorize, **extra)
    return dict(
        status="published",
        documents=build.documents,
        epoch=build.epoch + 1,
        index_ms=round((perf_counter() - start) * 1000, 2),
    )
