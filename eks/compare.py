"""Two sequential result windows with a single disclosure boundary."""

from time import perf_counter
from types import SimpleNamespace
from typing import Literal

from sqlalchemy.exc import SQLAlchemyError

from eks import bm25, evidence
from eks.authorization import AccessDenied
from eks.grounded import Busy, Changed
from eks.passages import DENSE, SPARSE, LimitReached, LowMemory, ModelUnavailable
from eks.search import FTS, Request, SearchService

Method = Literal["fts", "bm25", "tfidf", "hybrid", "dense", "dense_hybrid"]


def lexical(source, method, query, limit):
    req = Request(
        source.corpus, query, top_k=limit, profile=FTS if method == "fts" else bm25.PROFILE
    )
    hits = SearchService(source.auth).search(source.actor, req).hits
    snippets = evidence.snippets(source.auth, source.actor, req, hits)
    for h in hits:
        span = snippets[h.version_id]
        yield dict(
            document_id=h.document_id,
            version_id=h.version_id,
            name=(h.source_locator or "Document").replace("\\", "/").rsplit("/", 1)[-1],
            excerpt=span.get("excerpt", h.excerpt),
            literal=span.get("literal"),
        )


def compare(library, source, vectors, body, verify):
    question = body.query.strip()
    verify()
    stamp = source.stamp()
    state = library.describe(body.corpus)

    def check():
        verify()
        if stamp != source.stamp():
            raise Changed()

    def ranking(method):
        if method == "fts" and (not state.fresh or not state.searchable):
            return state.state if state.state == "unbuilt" else "stale", []
        if method in {"bm25", "hybrid", "dense_hybrid"} and state.bm_state != "ready":
            return state.bm_state, []
        if method in ("fts", "bm25"):
            return "ready", list(lexical(source, method, question, body.top_k))
        dense = method.startswith("dense")
        if dense and not vectors.models.embedding:
            return "model_disabled", []
        request = SimpleNamespace(
            corpus=body.corpus,
            query=question,
            top_k=body.top_k,
            hybrid=method.endswith("hybrid"),
            profile=DENSE if dense else SPARSE,
        )
        response = vectors.run(source, request, mode="search", verify_session=check)
        return "ready", [
            dict(
                document_id=h["document_id"],
                version_id=h["version_id"],
                name=h["name"],
                excerpt=h["quote"],
                literal=dict(start=h["start"], end=h["end"], offset=0, page=h["page"]),
            )
            for h in response["hits"]
        ]

    windows = []
    versions = {}
    try:
        for method in (body.left, body.right):
            check()
            start = perf_counter()
            hits = []
            try:
                status, hits = ranking(method)
            except Busy:
                status = "busy"
            except LowMemory:
                status = "model_memory"
            except LimitReached:
                status = "limit"
            except ModelUnavailable as exc:
                status = exc.code
            except TimeoutError:
                status = "timeout"
            elapsed = round(1000 * (perf_counter() - start), 2)
            check()
            seen = set()
            for rank, h in enumerate(hits, 1):
                doc, version = h["document_id"], h["version_id"]
                if doc in seen or versions.setdefault(doc, version) != version:
                    raise Changed()
                seen.add(doc)
                h["rank"] = rank
            windows.append(dict(method=method, status=status, elapsed_ms=elapsed, hits=hits))
        for doc, version in versions.items():
            library.check_version(body.corpus, doc, version)
        check()
        verify()
    except SQLAlchemyError:
        raise AccessDenied() from None
    return dict(windows=windows, comparable=all(w["status"] == "ready" for w in windows))
