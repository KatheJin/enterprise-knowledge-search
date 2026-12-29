"""Single-workstation login and versioned JSON API. No database operator in the client."""

import asyncio
import hashlib
import hmac
import os
import re
import secrets
from collections import deque
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from eks import bm25, evidence, history, saved
from eks.authorization import AccessDenied, AuthorizationService
from eks.bridge import MAX_MESSAGE, Workspace
from eks.compare import Method, compare
from eks.grounded import Busy, Changed, GroundedSearch, PrivateSource
from eks.library import Assignment, Library
from eks.local_library import BINDINGS, profile
from eks.local_models import Models
from eks.passages import DENSE, SPARSE, LimitReached, LowMemory, ModelUnavailable
from eks.search import FTS, InvalidPage, SearchService
from eks.search import Request as Search
from eks.services import DocumentService
from eks.settings import ROOT, Settings

LOGIN = BINDINGS / "web_login"


def digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


@dataclass(frozen=True)
class WebProfile:
    proof: bytes = field(repr=False)
    assignments: tuple[Assignment, ...]
    workspace: Workspace | None = None
    saved_enabled: bool = False

    @classmethod
    def workstation(cls, settings: Settings, workspace: Workspace | None = None):
        if LOGIN.is_symlink() or not LOGIN.is_file() or LOGIN.stat().st_size != 64:
            raise ValueError("Run the local pairing command first")
        key = LOGIN.read_text("ascii")
        if not re.fullmatch("[a-f0-9]{64}", key):
            raise ValueError("Invalid web credential")
        return cls(
            digest(key),
            profile(settings),
            workspace,
            workspace is not None and os.getenv("EKS_SAVED_INDEX") == "1",
        )


class Sessions:
    def __init__(self, proof):
        self.proof = proof
        self.tokens = {}
        self.failed = deque()
        self.lock = Lock()

    def login(self, password: str):
        with self.lock:
            now = monotonic()
            while self.failed and self.failed[0] <= now - 60:
                self.failed.popleft()
            if len(self.failed) >= 10:
                raise HTTPException(429, "Try again later")
            if not hmac.compare_digest(self.proof, digest(password)):
                self.failed.append(now)
                raise HTTPException(401, "Authentication required")
            self.tokens = {k: v for k, v in self.tokens.items() if v > now}
            if len(self.tokens) >= 16:
                del self.tokens[next(iter(self.tokens))]
            token = secrets.token_urlsafe(32)
            self.tokens[digest(token)] = now + 1800
            return {"token": token, "expires_in": 1800}

    def verify(self, request: Request):
        headers = request.headers.getlist("authorization")
        if len(headers) == 1 and re.fullmatch("Bearer [A-Za-z0-9_-]{43}", headers[0]):
            key = digest(headers[0][7:])
            with self.lock:
                if self.tokens.get(key, 0) > monotonic():
                    return key
        raise HTTPException(401, "Authentication required")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Login(Body):
    password: str = Field(min_length=1, max_length=128)


class Inventory(Body):
    name: str = Field(default="", max_length=160)
    limit: StrictInt = Field(default=10, ge=1, le=50)
    cursor: str | None = Field(default=None, max_length=1024)


class Timeline(Body):
    document: UUID
    expected: UUID
    left: UUID | None = None
    right: UUID | None = None
    permit: UUID | None = None
    start: StrictInt = Field(default=0, ge=0, le=2000000)


class Review(Body):
    names: list[str] = Field(min_length=1, max_length=32)


class Current(Body):
    corpus: UUID
    version: UUID


class PassageQuery(Body):
    corpus: UUID
    query: str = Field(min_length=1, max_length=512)
    profile: Literal["tfidf-passages-v1", "local-dense-v1"] = SPARSE
    hybrid: bool = Field(default=False, strict=True)
    top_k: StrictInt = Field(default=5, ge=1, le=10)


class SavedQuery(Body):
    corpus: UUID
    query: str = Field(min_length=1, max_length=512)
    top_k: StrictInt = Field(default=8, ge=1, le=10)


class Comparison(Body):
    corpus: UUID
    query: str = Field(min_length=1, max_length=512)
    top_k: StrictInt = Field(default=8, ge=1, le=10)
    left: Method
    right: Method


class Query(Body):
    corpus: UUID
    query: str = Field(max_length=2048)
    profile: str = Field(default=FTS, min_length=1, max_length=64)
    top_k: StrictInt = Field(default=10, ge=1, le=50)
    language: str | None = Field(default=None, max_length=64)
    source: UUID | None = None
    cursor: str | None = Field(default=None, max_length=1024)


def check_request(request: Request, port: int, managed=False):
    host = f"127.0.0.1:{port}"
    headers = request.headers
    if (
        not request.client
        or request.client.host != "127.0.0.1"
        or headers.getlist("host") != [host]
        or headers.getlist("origin") not in ([], ["http://" + host])
        or headers.get("sec-fetch-site", "none") not in ("none", "same-origin")
    ):
        return JSONResponse({"detail": "Access denied"}, status_code=403)
    if request.url.path.startswith("/api/") and request.query_params:
        expected = {"corpus", "version"} if request.url.path.endswith("/original") else {"corpus"}
        if not (
            request.url.path.startswith("/api/v1/documents/")
            and set(request.query_params) == expected
            and all(len(request.query_params.getlist(key)) == 1 for key in expected)
        ):
            return JSONResponse({"detail": "Invalid request"}, status_code=400)
    if request.method == "POST":
        size = headers.get("content-length", "")
        operation = managed and request.url.path == "/api/v1/workspace"
        limit = MAX_MESSAGE if operation else 32768
        if (
            not re.fullmatch("[0-9]{1,7}", size)
            or headers.getlist("content-length") != [size]
            or int(size) > limit
            or "content-encoding" in headers
            or (operation and headers.getlist("origin") != ["http://" + host])
            or "transfer-encoding" in headers
            or headers.get("content-type", "").split(";")[0].strip().lower() != "application/json"
        ):
            return JSONResponse({"detail": "Invalid request"}, status_code=400)


def install(app: FastAPI, settings: Settings, web: WebProfile):
    sessions = Sessions(web.proof)
    models = Models.configured() if settings.environment == "development" else Models()
    vectors = GroundedSearch(models)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(InvalidPage)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Invalid request or page. Restart search."}, status_code=422)

    @app.exception_handler(AccessDenied)
    async def denied(request, exc):
        return JSONResponse({"detail": "Resource unavailable"}, status_code=403)

    @app.post("/api/v1/session")
    def login(body: Login):
        data = sessions.login(body.password)
        if web.workspace:
            data["challenge"] = web.workspace.instance + digest(data["token"]).hex()
        return data

    def library():
        auth = AuthorizationService(app.state.engine, settings)
        return Library(auth, profile(settings) if web.workspace else web.assignments)

    routes = APIRouter(prefix="/api/v1", dependencies=[Depends(sessions.verify)])

    if web.workspace:
        pending = asyncio.Lock()

        @routes.post("/workspace")
        async def operate(request: Request):
            proofs = request.headers.getlist("x-eks-proof")
            if len(proofs) != 1 or not re.fullmatch("[0-9a-f]{64}", proofs[0]):
                raise AccessDenied()
            if pending.locked():
                raise HTTPException(429, "Operator busy")
            async with pending:
                async with asyncio.timeout(15):
                    body = await request.body()
                if len(body) != int(request.headers["content-length"]) or len(body) > MAX_MESSAGE:
                    raise AccessDenied()
                session = sessions.verify(request)
                return await asyncio.to_thread(
                    web.workspace.submit, session, bytes.fromhex(proofs[0]), body
                )

    @routes.delete("/session")
    def logout(request: Request):
        key = sessions.verify(request)
        with sessions.lock:
            sessions.tokens.pop(key, None)
        return {"signed_out": True}

    @routes.get("/corpora")
    def corpora():
        return library().list()

    @routes.get("/corpora/{corpus}/passages")
    def capabilities(corpus: UUID):
        source = PrivateSource(library(), corpus)
        source.stamp()
        result = dict(semantic=bool(models.embedding), generate=bool(models.chat))
        if web.saved_enabled:
            result["saved"] = True
        return result

    @routes.post("/corpora/{corpus}/history")
    def timeline(corpus: UUID, body: Timeline, request: Request):
        return history.view(
            PrivateSource(library(), corpus), body, lambda: sessions.verify(request)
        )

    @routes.get("/corpora/{corpus}/saved")
    def saved_state(corpus: UUID, request: Request):
        source = PrivateSource(library(), corpus)
        if not web.saved_enabled:
            source.stamp()
            return dict(enabled=False)
        data = saved.state(source)
        sessions.verify(request)
        return dict(enabled=True, **data)

    @routes.post("/saved/search")
    def saved_search(body: SavedQuery, request: Request):
        if not web.saved_enabled:
            raise AccessDenied()
        if not body.query.strip() or "\x00" in body.query:
            raise InvalidPage()
        try:
            return saved.search(
                PrivateSource(library(), body.corpus),
                body.query,
                body.top_k,
                lambda: sessions.verify(request),
            )
        except Changed:
            raise HTTPException(409, "saved_unavailable") from None

    def retrieve(body, request, mode):
        source = PrivateSource(library(), body.corpus)
        if (body.profile == DENSE and not models.embedding) or (mode == "ask" and not models.chat):
            raise HTTPException(503, "model_disabled")
        try:
            return vectors.run(
                source, body, mode=mode, verify_session=lambda: sessions.verify(request)
            )
        except Busy:
            raise HTTPException(429, "Another vector request is running") from None
        except Changed:
            raise HTTPException(409, "Refresh the library before searching again") from None
        except LowMemory:
            raise HTTPException(503, "model_memory") from None
        except LimitReached:
            raise HTTPException(413, "Passage processing budget reached") from None
        except ModelUnavailable as exc:
            raise HTTPException(503, exc.code) from None

    @routes.post("/compare")
    def comparison(body: Comparison, request: Request):
        if body.left == body.right or not body.query.strip() or "\x00" in body.query:
            raise InvalidPage()
        lib = library()
        try:
            return compare(
                lib,
                PrivateSource(lib, body.corpus),
                vectors,
                body,
                lambda: sessions.verify(request),
            )
        except Changed:
            raise HTTPException(409, "Refresh the library before comparing again") from None

    @routes.post("/vector/search")
    def vector_search(body: PassageQuery, request: Request):
        return retrieve(body, request, "search")

    @routes.post("/extract")
    def extract(body: PassageQuery, request: Request):
        return retrieve(body, request, "extract")

    @routes.post("/ask")
    def ask(body: PassageQuery, request: Request):
        return retrieve(body, request, "ask")

    @routes.get("/corpora/{corpus}")
    @routes.get("/corpora/{corpus}/index-status")
    def details(corpus: UUID):
        return library().describe(corpus)

    @routes.get("/corpora/{corpus}/profiles")
    def available_profiles(corpus: UUID):
        lib = library()
        assignment = lib.select(corpus)
        summary = lib.describe(corpus)
        available = [FTS] if summary.searchable else []
        if summary.bm_state == "ready":
            # Check the live serving path with zero terms. A revoked reader, missing
            # publication or stale statistics must never enable a BM25 selection.
            try:
                SearchService(lib.auth).search(
                    assignment.actor, Search(corpus, "", top_k=1, profile=bm25.PROFILE)
                )
            except AccessDenied:
                pass
            else:
                available.append(bm25.PROFILE)
        return available

    @routes.post("/corpora/{corpus}/files")
    def files(corpus: UUID, body: Inventory):
        return library().files(corpus, body.name, body.limit, body.cursor)

    @routes.post("/corpora/{corpus}/review")
    def review(corpus: UUID, body: Review):
        if any(len(name) > 160 for name in body.names):
            raise InvalidPage()
        return library().review(corpus, body.names)

    @routes.post("/search")
    def search(body: Query):
        lib = library()
        a = lib.select(body.corpus)
        req = Search(body.corpus, body.query, body.top_k, body.language, body.source, body.profile)
        page = SearchService(lib.auth).search(a.actor, req, body.cursor)
        private = a.kind == "knowledge_base"
        windows = evidence.snippets(lib.auth, a.actor, req, page.hits) if private else {}
        return {
            "profile": req.profile,
            "hits": [
                dict(
                    document_id=h.document_id,
                    version_id=h.version_id,
                    title=h.title,
                    excerpt=h.excerpt,
                    score=h.score,
                    source_locator=basename(h.source_locator) if private else h.source_locator,
                )
                | windows.get(h.version_id, {})
                for h in page.hits
            ],
            "cursor": page.cursor,
        }

    def basename(locator):
        return locator.replace("\\", "/").rsplit("/", 1)[-1] if locator else None

    @routes.post("/documents/{document}/check")
    def check_version(document: UUID, body: Current):
        lib = library()
        lib.check_version(body.corpus, document, body.version)
        return {"current": True}

    @routes.get("/documents/{document}")
    def read(document: UUID, corpus: UUID):
        lib = library()
        a = lib.select(corpus)
        v = DocumentService(lib.auth).read(a.actor, corpus, document)
        meta = v.source_metadata or {}
        file = {}
        if a.kind == "knowledge_base" and "raw_sha256" in meta:
            file["file"] = dict(format=meta.get("format"), positions=meta.get("positions"))
        return dict(
            **file,
            document_id=v.document_id,
            version_id=v.version_id,
            title=v.title,
            body=v.body,
            language=v.language,
            source_locator=basename(v.source_locator)
            if a.kind == "knowledge_base"
            else v.source_locator,
        )

    @routes.get("/documents/{document}/original")
    def download(document: UUID, corpus: UUID, version: UUID):
        lib = library()
        a = lib.select(corpus)
        raw = DocumentService(lib.auth).original(a.actor, corpus, document, version)
        return Response(
            raw,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": 'attachment; filename="original.download"',
            },
        )

    app.include_router(routes)

    web_root = ROOT / "web"
    if (web_root / "dist/main.js").is_file():
        app.mount("/assets", StaticFiles(directory=web_root / "dist"), name="assets")

        @app.get("/")
        def home():
            return FileResponse(web_root / "index.html")
