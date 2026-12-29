"""Bounded private passage projection. All offsets index original Unicode code points."""

import math
import re
import unicodedata
from array import array
from collections import Counter
from dataclasses import dataclass, field
from hashlib import blake2b
from uuid import UUID

from eks import bm25

MAX_DOCS = 512
MAX_CHARS = 524288
MAX_CHUNKS = 1536
MAX_SPARSE_ENTRIES = 160_000
WIDTH = 480
OVERLAP = 64
BATCH = 8
SPARSE = "tfidf-passages-v1"
DENSE = "local-dense-v1"


class LimitReached(Exception):
    """Never rank a partial collection."""


class ModelUnavailable(Exception):
    """Sanitized local inferencing failure."""

    code = "model_invalid"


class CapabilityMismatch(ModelUnavailable):
    code = "model_capability"


class MissingModel(ModelUnavailable):
    code = "model_missing"


class Offline(ModelUnavailable):
    code = "model_offline"


class ModelTimeout(ModelUnavailable):
    code = "model_timeout"


class InvalidCitation(ModelUnavailable):
    code = "citation_invalid"


class LowMemory(LimitReached):
    pass


@dataclass(frozen=True, repr=False)
class Document:
    document: UUID
    version: UUID
    name: str
    body: str
    pages: list[dict] | None = None


@dataclass(frozen=True, repr=False)
class Passage:
    document: UUID
    version: UUID
    name: str
    start: int
    end: int
    page: int | None
    text: str
    cut_left: bool = False
    cut_right: bool = False

    def public(self, score):
        return dict(
            document_id=self.document,
            version_id=self.version,
            name=self.name,
            start=self.start,
            end=self.end,
            page=self.page,
            quote=self.text,
            score=round(score, 8),
        )


def regions(doc):
    if doc.pages is None:
        yield 0, len(doc.body), None
        return
    if not isinstance(doc.pages, list) or not 1 <= len(doc.pages) <= 100:
        raise LimitReached()
    last = 0
    for i, page in enumerate(doc.pages, 1):
        if (
            not isinstance(page, dict)
            or page.get("unit") != "page"
            or any(type(page.get(k)) is not int for k in ("number", "start", "end"))
            or page["number"] != i
            or not last <= page["start"] <= page["end"] <= len(doc.body)
            or doc.body[last : page["start"]].strip()
        ):
            raise LimitReached()
        last = page["end"]
        yield page["start"], last, i
    if doc.body[last:].strip():
        raise LimitReached()


_ABBREVIATION = re.compile(
    r"(?:\b(?:[a-z]\.)+[a-z]|\b(?:mr|mrs|dr|prof|no|approx|vs|etc))\.$", re.I
)


def sentence_break(text, at):
    char = text[at]
    if char in "\r\n":
        # A single physical line break (including CRLF) can wrap a fact.
        if text.startswith("\r\n", at):
            return False
        return bool(re.match(r"[ \t]*(?:\r|\n)", text[at + 1 : at + 481]))
    if char != ".":
        return char in "!?。！？"
    if text[at + 1 : at + 2].isdecimal() or re.match(r"[A-Za-z]\.", text[at + 1 : at + 3]):
        return False
    return not _ABBREVIATION.search(text[max(0, at - 16) : at + 1])


def _page_cuts(doc):
    """Check adjacent nonblank pages once, independently of chunk overlap."""
    pages = list(regions(doc))
    cuts = set()
    previous = None
    for left, right, page in pages:
        value = doc.body[left:right].strip()
        if not value:
            continue
        if previous:
            last, tail = previous
            # A short, marked heading and a new capitalized sentence are
            # independent. Otherwise require explicit sentence termination.
            heading = (
                unicodedata.category(tail[0]) == "So"
                and re.fullmatch(r"\s*[A-Z][a-zA-Z]* [a-zA-Z]+", tail[1:])
                and not re.search(r"\b(?:may|can|is|are|must|not|only)\b", tail, re.I)
                and re.match(r"[A-Z][a-z]+ [a-z]+s\b", value)
            )
            if not heading and (
                not sentence_break(tail, len(tail) - 1)
                or (re.search(r"\d\.$", tail) and value[0].isdecimal())
            ):
                cuts.add((last, "end"))
                cuts.add((page, "start"))
        previous = page, value
    for start, stop, page in pages:
        yield start, stop, page, (page, "start") in cuts, (page, "end") in cuts


def passages(docs):
    result = []
    count = 0
    for n, doc in enumerate(docs, 1):
        count += len(doc.body)
        if n > MAX_DOCS or count > MAX_CHARS:
            raise LimitReached()
        for start, stop, number, left_cut, right_cut in _page_cuts(doc):
            first = start
            content_start = first + len(doc.body[first:stop]) - len(doc.body[first:stop].lstrip())
            content_stop = first + len(doc.body[first:stop].rstrip())
            while start < stop:
                end = min(stop, start + WIDTH)
                if end < stop:
                    boundary = max(
                        doc.body.rfind(s, start + WIDTH // 2, end)
                        for s in ("\n", ". ", "。", "！", "？", " ")
                    )
                    if boundary >= 0:
                        end = boundary + 1
                raw = doc.body[start:end]
                value = raw.strip()
                begin = start + len(raw) - len(raw.lstrip())
                if value:
                    if len(result) >= MAX_CHUNKS:
                        raise LimitReached()
                    before = begin - 1
                    while (
                        before >= first
                        and doc.body[before] in " \t\r\n"
                        and not sentence_break(doc.body, before)
                    ):
                        before -= 1
                    last = begin + len(value)
                    after = last
                    while after < stop and doc.body[after] in " \t":
                        after += 1
                    result.append(
                        Passage(
                            doc.document,
                            doc.version,
                            doc.name,
                            begin,
                            begin + len(value),
                            number,
                            value,
                            (before >= first and not sentence_break(doc.body, before))
                            or (begin == content_start and left_cut),
                            (last == content_stop and right_cut)
                            or not sentence_break(doc.body, last - 1)
                            and (
                                after < stop
                                and not (
                                    doc.body[after] in "\r\n" and sentence_break(doc.body, after)
                                )
                            ),
                        )
                    )
                if end == stop:
                    break
                start = end - OVERLAP
    return result


# Keep complete alphabetic words and split unsegmented CJK text into adjacent pairs.
_TERMS = re.compile(
    r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+|[^\W_\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+"
)
_STOP = bm25.STOP | {
    "what",
    "where",
    "when",
    "who",
    "which",
    "how",
    "does",
    "did",
    "please",
    "why",
    "can",
    "could",
    "should",
    "about",
}


def terms(value):
    for word in _TERMS.findall(unicodedata.normalize("NFC", value).casefold()):
        if word in _STOP:
            continue
        if len(word) >= 2 and "\u3040" <= word[0] <= "\ud7af":
            yield from (word[i : i + 2] for i in range(len(word) - 1))
        else:
            yield word


def features(text):
    # The in-process index retains weighted feature IDs, never raw passage text.
    return Counter(blake2b(t.encode(), digest_size=16).digest() for t in terms(text))


def sparse_unit(freq, weights):
    row = {key: (1 + math.log(tf)) * weights.get(key, 1.0) for key, tf in freq.items()}
    length = math.sqrt(math.fsum(n * n for n in row.values()))
    return {k: v / length for k, v in row.items()}


def dense_unit(row, dim=None):
    if (
        not isinstance(row, list)
        or not 1 <= len(row) <= 4096
        or dim is not None
        and len(row) != dim
        or any(type(v) not in (int, float) or abs(v) > 1e30 or not math.isfinite(v) for v in row)
    ):
        raise ModelUnavailable()
    length = math.hypot(*row)
    if not length:
        raise ModelUnavailable()
    return array("d", (x / length for x in row))


@dataclass(frozen=True, repr=False)
class Projection:
    rows: tuple
    weights: dict | None = field(default=None)

    @classmethod
    def build(cls, parts, embed=None):
        if embed is None:
            counts = []
            size = 0
            for part in parts:
                row = features(part.text)
                size += len(row)
                if size > MAX_SPARSE_ENTRIES:
                    raise LimitReached()
                counts.append(row)
            df = Counter(k for row in counts for k in row)
            weights = {k: 1 + math.log((len(parts) + 1) / (n + 1)) for k, n in df.items()}
            return cls(tuple(sparse_unit(row, weights) for row in counts), weights)
        rows = []
        for i in range(0, len(parts), BATCH):
            batch = [p.text for p in parts[i : i + BATCH]]
            vectors = embed(batch)
            if not isinstance(vectors, list) or len(vectors) != len(batch):
                raise ModelUnavailable()
            for v in vectors:
                rows.append(dense_unit(v, len(rows[0]) if rows else None))
        return cls(tuple(rows))

    def score(self, query, embed=None):
        if self.weights is not None:
            q = sparse_unit(features(query), self.weights)
            return [
                min(1.0, math.fsum(row.get(k, 0) * v for k, v in q.items())) for row in self.rows
            ]
        vectors = embed([query])
        if not isinstance(vectors, list) or len(vectors) != 1:
            raise ModelUnavailable()
        q = dense_unit(vectors[0], len(self.rows[0]))
        return [max(-1.0, min(1.0, math.sumprod(q, row))) for row in self.rows]


def rank(parts, scores, top_k, lexical=None, *, query="", strict=False):
    """Best passage per document, stable UUID ties. Optional BM25 reciprocal-rank fusion."""
    best = {}
    for part, score in zip(parts, scores, strict=True):
        if part.document not in best or score > best[part.document][1]:
            best[part.document] = (part, score)
    order = sorted(best, key=lambda d: (-best[d][1], d))
    positive = [d for d in order if best[d][1] > 0]
    if lexical is None:
        return [best[d] for d in positive[:top_k]]
    fusion = {d: 1 / (60 + i) for i, d in enumerate(positive[:50], 1)}
    # Lexical-only hits require matching body evidence. Answer generation keeps
    # the same support floor regardless of a document's BM25 rank.
    query_terms = set(bm25.tokens(query))
    candidates = {}
    wanted = set(lexical) - fusion.keys()
    if not strict and wanted:
        for part in parts:
            if part.document in wanted:
                overlap = len(query_terms.intersection(bm25.tokens(part.text)))
                if overlap > candidates.get(part.document, 0):
                    candidates[part.document] = overlap
                    best[part.document] = (part, 0.0)
    for i, doc in enumerate(lexical, 1):
        if doc in fusion or doc in candidates:
            fusion[doc] = fusion.get(doc, 0) + 1 / (60 + i)
    return [(best[d][0], fusion[d]) for d in sorted(fusion, key=lambda d: (-fusion[d], d))[:top_k]]


def evidence_rank(parts, scores, top_k, lexical, query):
    """Keep document fusion, then share a document's score across its best spans."""
    top = rank(parts, scores, top_k, lexical, query=query, strict=True)
    weights = {p.document: score for p, score in top}
    peaks = {}
    for p, score in zip(parts, scores, strict=True):
        peaks[p.document] = max(score, peaks.get(p.document, 0))
    candidates = [
        (p, weights[p.document] * (score / peaks[p.document]))
        for p, score in zip(parts, scores, strict=True)
        if score > 0 and p.document in weights
    ]
    selected = []
    for p, score in sorted(
        candidates, key=lambda pair: (-pair[1], pair[0].document, pair[0].start)
    ):
        if any(
            p.text == q.text
            or (
                p.document == q.document
                and min(p.end, q.end) - max(p.start, q.start) >= min(len(p.text), len(q.text)) / 2
            )
            for q, _ in selected
        ):
            continue
        selected.append((p, score))
        if len(selected) == top_k:
            break
    return selected
