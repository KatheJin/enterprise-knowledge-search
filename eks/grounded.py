"""Query-time vector retrieval and evidence-checked local answers for private libraries."""

import math
import re
from dataclasses import dataclass
from threading import Lock
from time import monotonic

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from eks import bm25
from eks.authorization import AccessDenied
from eks.evidence_text import (
    covers_phrase,
    missing_attribute_term,
    relevant,
    requested_groups,
    review,
    spans,
    supports,
)
from eks.local_models import local_headroom
from eks.passages import (
    DENSE,
    MAX_CHARS,
    MAX_DOCS,
    Document,
    InvalidCitation,
    LimitReached,
    Projection,
    dense_unit,
    evidence_rank,
    passages,
    rank,
    terms,
)
from eks.search import InvalidPage, Request, SearchService


class Busy(Exception):
    pass


class Changed(Exception):
    pass


class PrivateSource:
    """No transaction or pooled connection survives a model call."""

    def __init__(self, library, corpus):
        self.actor = library.private(corpus)
        self.corpus = corpus
        self.auth = library.auth
        self.scope = (self.actor.tenant_id, self.actor.principal_id, corpus)

    def read(self):
        return self.auth.authorized(self.actor, self.corpus, "read")

    def stamp(self):
        with self.read() as db:
            value = db.scalar(text("SELECT stamp FROM library.indexes()"))
            if not value:
                raise AccessDenied()
            return value

    def load(self, expected):
        with self.read() as db:
            # Limit the aggregate before transferring any bodies. RLS filters to
            # the current versions in the bound reader scope, including new files.
            rows = db.execute(
                text("""
                WITH visible AS MATERIALIZED (
                    SELECT document_id,version_id,length(body) AS size
                    FROM eks.document_version WHERE tenant_id=:tenant
                    ORDER BY document_id LIMIT :stop
                ), budget AS (
                    SELECT count(*) AS n, coalesce(sum(size),0) AS chars FROM visible
                )
                SELECT i.stamp,b.n,b.chars,d.document_id,d.version_id,v.body,v.source_locator,
                    CASE WHEN v.source_metadata->>'format'='pdf'
                        THEN coalesce(v.source_metadata->'positions','[]'::jsonb) END AS pages
                FROM library.indexes() i CROSS JOIN budget b
                LEFT JOIN visible d ON b.n<=:docs AND b.chars<=:chars
                LEFT JOIN eks.document_version v ON v.tenant_id=:tenant
                    AND v.document_id=d.document_id AND v.version_id=d.version_id
                ORDER BY d.document_id
            """),
                dict(
                    tenant=self.actor.tenant_id, stop=MAX_DOCS + 1, docs=MAX_DOCS, chars=MAX_CHARS
                ),
            ).all()
            if not rows:
                raise AccessDenied()
            if rows[0].stamp != expected:
                raise Changed()
            if rows[0].n > MAX_DOCS or rows[0].chars > MAX_CHARS:
                raise LimitReached()
            if rows[0].n == 0:
                return []
            if len(rows) != rows[0].n or any(row.body is None for row in rows):
                raise AccessDenied()
            return [
                Document(
                    row.document_id,
                    row.version_id,
                    (row.source_locator or "Document").replace("\\", "/").rsplit("/", 1)[-1],
                    row.body,
                    row.pages,
                )
                for row in rows
            ]

    def lexical(self, query):
        page = SearchService(self.auth).search(
            self.actor, Request(self.corpus, query, top_k=50, profile=bm25.PROFILE)
        )
        return [hit.document_id for hit in page.hits]

    def verify(self, stamp, parts):
        """Verify the exact spans and full scope in one fresh, authorized statement."""
        with self.read() as db:
            row = db.execute(
                text("""
                SELECT i.stamp,
                    (SELECT count(*) FROM unnest(CAST(:docs AS uuid[]), CAST(:versions AS uuid[]),
                          CAST(:starts AS integer[]), CAST(:sizes AS integer[]), CAST(:quotes AS text[]))
                        AS p(doc,ver,first_char,amount,quote)
                     JOIN eks.document_version v ON v.tenant_id=:tenant
                        AND v.document_id=p.doc AND v.version_id=p.ver
                        AND substring(v.body,p.first_char,p.amount)=p.quote) AS matches
                FROM library.indexes() i
            """),
                dict(
                    tenant=self.actor.tenant_id,
                    docs=[p.document for p in parts],
                    versions=[p.version for p in parts],
                    starts=[p.start + 1 for p in parts],
                    sizes=[p.end - p.start for p in parts],
                    quotes=[p.text for p in parts],
                ),
            ).one_or_none()
            if row is None:
                raise AccessDenied()
            if row.stamp != stamp or row.matches != len(parts):
                raise Changed()


def cited_sentence(answer, quote, part, at):
    for begin, sentence in spans(part):
        if begin <= at and at + len(quote) <= begin + len(sentence):
            if supports(answer, quote, sentence):
                return sentence
    return None


def supported_phrase(answer, quote, part, at):
    return part.text.startswith(quote, at) and cited_sentence(answer, quote, part, at) is not None


def checked_claims(value, selected, question=None, *, dense=False):
    """Only the server binds citations to document identities, versions and offsets."""
    if (
        type(value) is not dict
        or set(value) != {"claims"}
        or type(value["claims"]) is not list
        or len(value["claims"]) > 3
    ):
        raise InvalidCitation()
    checked = []
    seen = set()
    for c in value["claims"]:
        if type(c) is not dict or set(c) != {"answer", "source", "quote"}:
            raise InvalidCitation()
        answer, key, quote = c["answer"], c["source"], c["quote"]
        if (
            type(key) is not int
            or not 1 <= key <= len(selected)
            or not isinstance(answer, str)
            or not answer.strip()
            or len(answer) > 400
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]|\r(?!\n)|\[\d+\]", answer)
            or not isinstance(quote, str)
            or len(quote.strip()) < 4
            or len(quote) > 480
        ):
            raise InvalidCitation()
        part = selected[key - 1]
        at = part.text.find(quote)
        if at < 0 or part.text.rfind(quote) != at or quote.strip() in seen:
            raise InvalidCitation()
        seen.add(quote.strip())
        sentence = cited_sentence(answer, quote, part, at)
        start = part.start + at
        checked.append(
            (
                dict(
                    answer=answer.strip(),
                    source=key,
                    quote=quote,
                    start=start,
                    end=start + len(quote),
                ),
                part,
                sentence,
            )
        )
    if any(not sentence for _, _, sentence in checked):
        return []
    if question is None:
        return [claim for claim, _, _ in checked]
    return [] if review(question, selected) else relevant(question, checked, dense=dense)


def extract(question, selected):
    """Select only complete evidence, without altering a source character."""
    candidates = []
    seen = set()
    for key, part in enumerate(selected, 1):
        for at, sentence in spans(part):
            if sentence in seen:
                continue
            seen.add(sentence)
            start = part.start + at
            claim = dict(
                answer=sentence, source=key, quote=sentence, start=start, end=start + len(sentence)
            )
            candidates.append((claim, part, sentence))
    return [] if review(question, selected) else relevant(question, candidates)


@dataclass(frozen=True, repr=False)
class Cached:
    key: tuple
    projection: Projection


class GroundedSearch:
    """Single bounded projection per API process. Never persist text, questions or answers."""

    def __init__(self, models, headroom=local_headroom):
        self.models = models
        self.headroom = headroom
        self.lock = Lock()
        self.cached = None

    def run(self, source, body, *, mode, verify_session):
        if not self.lock.acquire(blocking=False):
            raise Busy()
        try:
            return self._run(source, body, mode, verify_session)
        except SQLAlchemyError:
            self.cached = None
            raise AccessDenied() from None
        except Exception:
            self.cached = None
            raise
        finally:
            self.lock.release()

    def _run(self, source, body, mode, verify_session):
        if mode not in ("search", "ask", "extract"):
            raise InvalidPage()
        generate = mode == "ask"
        question = body.query.strip()
        if (
            not question
            or "\x00" in question
            or len(question) > 512
            or body.corpus != source.scope[2]
        ):
            raise InvalidPage()
        dense = body.profile == DENSE
        start = source.stamp()
        deadline = monotonic() + 110

        def check():
            verify_session()
            if source.stamp() != start:
                raise Changed()
            if monotonic() > deadline:
                raise LimitReached()
            if dense or generate:
                self.headroom()

        verify_session()
        parts = passages(source.load(start))
        check()
        lexical = source.lexical(question) if body.hybrid else None
        result = dict(
            checked_embedding=False,
            checked_generator=False,
            reason=None if mode == "search" else "no_evidence",
            profile=body.profile,
            hybrid=body.hybrid,
            passages=len(parts),
            hits=[],
            claims=[],
            status="search" if mode == "search" else "insufficient",
        )
        if not parts:
            self.cached = None
            check()
            return result
        version = self.models.identity(self.models.embedding, deadline) if dense else None
        key = (
            source.scope,
            start,
            body.profile,
            version,
            tuple((p.version, p.start, p.end) for p in parts),
        )

        def encode(batch):
            nonlocal sent
            if self.models.identity(self.models.embedding, deadline) != version:
                raise Changed()
            check()
            if sent < len(parts):
                group = parts[sent : sent + len(batch)]
                if batch != [p.text for p in group]:
                    raise Changed()
                source.verify(start, group)
                sent += len(group)
                verify_session()
            if monotonic() > deadline:
                raise LimitReached()
            return self.models.embed(batch, deadline)

        embed = encode if dense else None
        cached = self.cached
        sent = 0
        if not cached or cached.key != key:
            self.cached = cached = None
            projection = Projection.build(parts, embed)
        else:
            projection = cached.projection
            sent = len(parts)
        scores = projection.score(question, embed)
        if dense and self.models.identity(self.models.embedding, deadline) != version:
            raise Changed()
        if mode != "search":
            scores = self.supported(question, parts, scores, dense)
        ranked = (
            rank(parts, scores, body.top_k, lexical, query=question)
            if mode == "search"
            else evidence_rank(parts, scores, min(body.top_k, 4), lexical, question)
        )
        evidence = [part for part, _ in ranked]
        if evidence and mode != "search":
            result["reason"] = (
                "clipped"
                if all(not list(spans(p)) and (p.cut_left or p.cut_right) for p in evidence)
                else "incomplete"
            )
        if mode == "extract":
            result["claims"] = extract(question, evidence)
            if result["claims"]:
                result["status"] = "extracted"
        if evidence and generate:
            identity = self.models.identity(self.models.chat, deadline)
            check()
            source.verify(start, evidence)
            verify_session()
            if monotonic() > deadline:
                raise LimitReached()
            generated = self.models.generate(question, [p.text for p in evidence], deadline)
            if self.models.identity(self.models.chat, deadline) != identity:
                raise Changed()

            def confirm_synonym(part, sentence):
                # A passage vector says nothing about a particular sentence.
                check()
                source.verify(start, [part])
                vectors = encode([question, sentence])
                if self.models.identity(self.models.embedding, deadline) != version:
                    raise Changed()
                if not isinstance(vectors, list) or len(vectors) != 2:
                    raise InvalidCitation()
                dim = len(projection.rows[0])
                return math.sumprod(*(dense_unit(v, dim) for v in vectors)) >= 0.40

            result["claims"] = checked_claims(
                generated, evidence, question, dense=confirm_synonym if dense else False
            )
            if result["claims"]:
                result["status"] = "answered"
        if result["claims"]:
            result["reason"] = None
        elif result["reason"] == "incomplete" and missing_attribute_term(question, evidence):
            result["reason"] = "attribute_term_missing"
        elif evidence and mode != "search":
            result["reason"] = review(question, evidence) or result["reason"]
        check()
        source.verify(start, evidence)
        verify_session()
        if monotonic() > deadline:
            raise LimitReached()
        self.cached = Cached(key, projection)
        result["checked_embedding"] = dense
        result["checked_generator"] = bool(evidence and generate)
        result["hits"] = [p.public(s) for p, s in ranked]
        return result

    @staticmethod
    def supported(question, parts, scores, dense):
        if dense:
            return [score if score >= 0.40 else 0.0 for score in scores]
        required = set(terms(question))
        phrases = requested_groups(question)
        return [
            score
            if required
            and (
                len(required.intersection(terms(part.text))) / len(required) >= 0.35
                or covers_phrase(phrases, part.text)
            )
            else 0.0
            for part, score in zip(parts, scores, strict=True)
        ]
