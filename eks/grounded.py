"""Query-time vector retrieval and evidence-checked local answers for private libraries."""

import re
from dataclasses import dataclass
from threading import Lock
from time import monotonic

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from eks import bm25
from eks.authorization import AccessDenied
from eks.local_models import local_headroom
from eks.passages import (
    DENSE,
    MAX_CHARS,
    MAX_DOCS,
    Document,
    InvalidCitation,
    LimitReached,
    Projection,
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


def supported_phrase(answer, quote, part, at):
    """Conservative lexical check. Exact citation alone cannot validate a claim."""
    sentence = (
        re.split(r"[\n.!?。！？]", part.text[:at])[-1]
        + quote
        + re.split(r"[\n.!?。！？]", part.text[at + len(quote) :])[0]
    )
    if re.search(
        r"ignore\s+(?:all|previous|prior|these)|system\s*prompt|ignore-this-command|忽略.*指令|指示を無視",
        sentence,
        re.I,
    ):
        return False

    def phrase(value):
        return re.sub(r"\bstarts\b", "start", value.casefold().strip().rstrip(".!?。！？"))

    claim, fact, context = map(phrase, (answer, quote, sentence))
    if not claim or not fact or not set(terms(quote)).intersection(terms(answer)):
        return False
    # Do not allow a short quotation to erase a qualifier or reverse polarity.
    if re.search(r"\b(no|never|not|except|unless|without|if|only)\b|n't|不|未|無|ない", context):
        return claim == context
    return re.search(r"(?<!\w)" + re.escape(claim) + r"(?!\w)", context) is not None and (
        fact in claim or claim in fact
    )


def checked_claims(value, selected):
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
            or re.search(r"[\x00-\x08\x0b-\x1f\ud800-\udfff]|\[\d+\]", answer)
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
        if not supported_phrase(answer, quote, part, at):
            return []
        start = part.start + at
        checked.append(
            dict(
                answer=answer.strip(), source=key, quote=quote, start=start, end=start + len(quote)
            )
        )
    return checked


def extract(question, selected):
    """Choose one directly matching sentence per passage. Never synthesize a quote."""
    wanted = set(terms(question))
    claims = []
    for key, part in enumerate(selected, 1):
        choices = []
        for m in re.finditer(r"[^\n.!?。！？]+[.!?。！？]*", part.text):
            sentence = m[0].strip()
            matched = len(wanted.intersection(terms(sentence)))
            if matched:
                choices.append((matched, -m.start(), m))
        if choices:
            m = max(choices)[2]
            quote = m[0].strip()
            if any(c["quote"] == quote for c in claims):
                continue
            start = part.start + m.start() + len(m[0]) - len(m[0].lstrip())
            claims.append(
                dict(answer=quote, source=key, quote=quote, start=start, end=start + len(quote))
            )
    return claims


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
            result["claims"] = checked_claims(generated, evidence)
            if result["claims"]:
                result["status"] = "answered"
        check()
        source.verify(start, evidence)
        verify_session()
        if monotonic() > deadline:
            raise LimitReached()
        self.cached = Cached(key, projection)
        result["hits"] = [p.public(s) for p, s in ranked]
        return result

    @staticmethod
    def supported(question, parts, scores, dense):
        if dense:
            return [score if score >= 0.40 else 0.0 for score in scores]
        required = set(terms(question))
        return [
            score
            if required and len(required.intersection(terms(part.text))) / len(required) >= 0.35
            else 0.0
            for part, score in zip(parts, scores, strict=True)
        ]
