"""Application-level retrieval, with a signed seek cursor and no dataset dependencies."""

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from eks import bm25
from eks.authorization import AccessDenied, AuthorizationService, Identity
from eks.indexing import RECIPE

FTS = "fts-en-or-v1"
PROFILES = {FTS: RECIPE, bm25.PROFILE: bm25.PROFILE}


class InvalidPage(ValueError):
    """Invalid request, or the reader must restart at the first page."""


@dataclass(frozen=True)
class Request:
    corpus: UUID
    query: str
    top_k: int = 10
    language: str | None = None
    source: UUID | None = None
    profile: str = FTS


@dataclass(frozen=True)
class Hit:
    document_id: UUID
    version_id: UUID
    external_id: str
    score: float
    title: str | None
    excerpt: str
    source_locator: str | None


@dataclass(frozen=True)
class Page:
    hits: tuple[Hit, ...]
    cursor: str | None
    generation: UUID


class RetrievalBackend(Protocol):
    def retrieve(self, session: Session, request: Request, after: tuple) -> dict: ...


class PostgresFTS:
    def retrieve(self, session: Session, request: Request, after: tuple) -> dict:
        score, tie, doc = after
        return session.scalar(
            text("""
            SELECT lex.search(:words,:amount,:lang,:src,CAST(:score AS real),:tie,:doc)
        """),
            dict(
                words=request.query,
                amount=request.top_k,
                lang=request.language,
                src=request.source,
                score=score,
                tie=tie,
                doc=UUID(doc) if doc else None,
            ),
        )


class PostgresBM25:
    def retrieve(self, session: Session, request: Request, after: tuple) -> dict:
        score, tie, doc = after
        return session.scalar(
            text("""
            SELECT bm25.search(CAST(:terms AS text[]),:amount,:lang,:src,
                               CAST(:score AS double precision),:tie,:doc)
        """),
            dict(
                terms=sorted(set(bm25.tokens(request.query))),
                amount=request.top_k,
                lang=request.language,
                src=request.source,
                score=score,
                tie=tie,
                doc=UUID(doc) if doc else None,
            ),
        )


def signing_key(actor, request):
    scope = [
        str(actor.tenant_id),
        str(actor.principal_id),
        str(request.corpus),
        request.query,
        request.top_k,
        request.language,
        str(request.source),
        request.profile,
        PROFILES[request.profile],
    ]
    return hmac.digest(
        actor.binding.get_secret_value().encode(),
        b"search-v1/" + json.dumps(scope).encode(),
        "sha256",
    )


def unpack(token, key):
    try:
        if not isinstance(token, str) or len(token) > 1024:
            raise InvalidPage()
        raw = base64.b64decode(token, altchars=b"-_", validate=True)
        mac, payload = raw[:32], raw[32:]
        if not hmac.compare_digest(mac, hmac.digest(key, payload, hashlib.sha256)):
            raise InvalidPage()
        return json.loads(payload)
    except (ValueError, TypeError):
        raise InvalidPage("Restart search") from None


class SearchService:
    def __init__(self, auth: AuthorizationService, backend: RetrievalBackend | None = None):
        self.auth = auth
        self.backends: dict[str, RetrievalBackend] = {
            FTS: backend or PostgresFTS(),
            bm25.PROFILE: PostgresBM25(),
        }

    def search(self, actor: Identity, request: Request, cursor: str | None = None) -> Page:
        if (
            not isinstance(request.query, str)
            or not isinstance(request.profile, str)
            or request.profile not in self.backends
            or len(request.query) > 2048
            or "\0" in request.query
            or type(request.top_k) is not int
            or not 1 <= request.top_k <= 50
            or (
                request.language is not None
                and (
                    not isinstance(request.language, str)
                    or len(request.language) > 64
                    or "\0" in request.language
                )
            )
            or (request.source is not None and not isinstance(request.source, UUID))
        ):
            raise InvalidPage("Invalid search parameters")
        try:
            with self.auth.authorized(actor, request.corpus, "read") as session:
                key = signing_key(actor, request)
                state, after = (
                    unpack(cursor, key) if cursor is not None else (None, (None, None, None))
                )
                data = self.backends[request.profile].retrieve(session, request, after)
                stamp = [data["generation"], data["epoch"], data["policy"]]
                if state is not None and state != stamp:
                    raise InvalidPage("Restart search")
                hits = []
                rows = data["hits"]
                for row in rows[: request.top_k]:
                    hits.append(
                        Hit(
                            UUID(row["document_id"]),
                            UUID(row["version_id"]),
                            row["external_id"],
                            float(row["score"]),
                            row["title"],
                            row["excerpt"],
                            row["source_locator"],
                        )
                    )
                token = None
                if len(rows) > request.top_k:
                    last = rows[request.top_k - 1]
                    payload = json.dumps(
                        [stamp, [last["score"], last["tie"], last["document_id"]]]
                    ).encode()
                    token = base64.urlsafe_b64encode(
                        hmac.digest(key, payload, "sha256") + payload
                    ).decode()
                return Page(tuple(hits), token, UUID(stamp[0]))
        except (SQLAlchemyError, UnicodeError):
            raise AccessDenied() from None
