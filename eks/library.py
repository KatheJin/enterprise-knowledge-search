"""Discovery within the reader assignments held by a trusted server profile."""

import base64
import hmac
import json
import unicodedata
from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid5

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from eks.authorization import AccessDenied, AuthorizationService, Identity
from eks.bm25_index import MAX_DOCUMENTS
from eks.search import InvalidPage, unpack


@dataclass(frozen=True)
class Assignment:
    corpus: UUID
    actor: Identity
    kind: Literal["benchmark", "knowledge_base"]


@dataclass(frozen=True)
class Summary:
    id: UUID
    name: str
    kind: str
    documents: int
    covered: int
    epoch: int
    state: str
    searchable: bool
    fresh: bool = False
    bm_state: str = "unbuilt"
    bm_epoch: int = 0
    can_build_bm25: bool = False


class Library:
    def __init__(self, auth: AuthorizationService, assignments: tuple[Assignment, ...]):
        self.auth = auth
        self.assignments = {a.corpus: a for a in assignments}
        if len(assignments) != len(self.assignments):
            raise ValueError("Ambiguous corpus scope")

    def select(self, corpus: UUID) -> Assignment:
        # Selection resolves an already held capability. Each consuming service
        # checks live access again, including when a saved choice is reused.
        if corpus not in self.assignments:
            raise AccessDenied()
        return self.assignments[corpus]

    def describe(self, corpus: UUID) -> Summary:
        a = self.select(corpus)
        try:
            with self.auth.authorized(a.actor, corpus, "read") as db:
                row = db.execute(
                    text("""
                    SELECT s.*,i.fresh,i.bm_state,i.bm_epoch FROM library.summary() s
                    CROSS JOIN library.indexes() i
                """)
                ).one_or_none()
                if row is None:
                    raise AccessDenied()
                if not row.published:
                    state = "unbuilt"
                elif row.covered != row.documents or not row.documents:
                    state = "stale"
                else:
                    state = "ready"
                return Summary(
                    corpus,
                    row.name,
                    a.kind,
                    row.documents,
                    row.covered,
                    row.epoch,
                    state,
                    row.covered > 0,
                    row.fresh,
                    row.bm_state,
                    row.bm_epoch,
                    row.fresh and 0 < row.documents <= MAX_DOCUMENTS,
                )
        except SQLAlchemyError:
            raise AccessDenied() from None

    def list(self) -> list[Summary]:
        result = []
        for corpus in self.assignments:
            try:
                result.append(self.describe(corpus))
            except AccessDenied:
                continue
        return result

    def private(self, corpus):
        a = self.select(corpus)
        if a.kind != "knowledge_base" or a.actor.tenant_id != uuid5(corpus, "workspace"):
            raise AccessDenied()
        return a.actor

    def check_version(self, corpus, document, version):
        actor = self.select(corpus).actor
        try:
            with self.auth.authorized(actor, corpus, "read") as db:
                if not db.scalar(
                    text("""
                    SELECT true FROM eks.document_version WHERE tenant_id=:t AND document_id=:d
                    AND version_id=:v
                """),
                    dict(t=actor.tenant_id, d=document, v=version),
                ):
                    raise AccessDenied()
        except SQLAlchemyError:
            raise AccessDenied() from None

    def files(self, corpus: UUID, needle: str, limit: int, cursor: str | None):
        actor = self.private(corpus)
        if not 1 <= limit <= 50 or len(needle) > 160 or "\0" in needle:
            raise InvalidPage()
        key = hmac.digest(
            actor.binding.get_secret_value().encode(),
            b"inventory-v1/"
            + json.dumps(
                [str(actor.tenant_id), str(actor.principal_id), str(corpus), needle, limit]
            ).encode(),
            "sha256",
        )
        stamp, after = unpack(cursor, key) if cursor is not None else (None, None)
        try:
            with self.auth.authorized(actor, corpus, "read") as db:
                rows = (
                    db.execute(
                        text("""
                    SELECT i.stamp,library.file_guard() AS guard,i.bm_state='ready' AS bm25,f.* FROM library.indexes() i
                    LEFT JOIN library.files(:needle,CAST(:after AS uuid),:amount) f ON true
                    ORDER BY f.document_id
                """),
                        dict(needle=needle, after=after, amount=limit + 1),
                    )
                    .mappings()
                    .all()
                )
                if not rows:
                    raise AccessDenied()
                current = rows[0]["stamp"]
                if cursor and stamp != current:
                    raise InvalidPage()
                items = [
                    {k: v for k, v in r.items() if k != "stamp"}
                    for r in rows[:limit]
                    if r["document_id"]
                ]
                more = None
                if len(rows) > limit:
                    raw = json.dumps([current, str(items[-1]["document_id"])]).encode()
                    more = base64.urlsafe_b64encode(hmac.digest(key, raw, "sha256") + raw).decode()
                return dict(items=items, cursor=more)
        except SQLAlchemyError:
            raise AccessDenied() from None

    def review(self, corpus: UUID, names: "list[str]"):
        """Resolve only selected root filenames under the same Unicode rules as file intake."""
        actor = self.private(corpus)
        names = [unicodedata.normalize("NFC", name).casefold() for name in names]
        if (
            not 1 <= len(names) <= 32
            or len(set(names)) != len(names)
            or any(not n or "/" in n or "\\" in n or "\0" in n for n in names)
        ):
            raise InvalidPage()
        try:
            with self.auth.authorized(actor, corpus, "read") as db:
                rows = db.execute(
                    text("""
                        SELECT library.file_guard() AS guard,d.external_id,v.version_id,v.revision
                        FROM (SELECT 1) anchor LEFT JOIN eks.document d ON d.tenant_id=:t
                            AND d.source_id=:src AND d.external_id=ANY(CAST(:names AS text[]))
                        LEFT JOIN eks.document_version v ON v.tenant_id=d.tenant_id
                            AND v.document_id=d.document_id AND v.revision=d.current_revision
                    """),
                    dict(t=actor.tenant_id, src=uuid5(corpus, "files"), names=names),
                ).all()
                if not rows[0].guard:
                    raise AccessDenied()
                versions = {
                    r.external_id: dict(version_id=r.version_id, revision=r.revision)
                    for r in rows
                    if r.version_id
                }
                return dict(guard=rows[0].guard, items=[versions.get(n) for n in names])
        except SQLAlchemyError:
            raise AccessDenied() from None
