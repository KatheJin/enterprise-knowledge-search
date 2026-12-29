"""Read-only scoped saved passage search. No operator credential or inference."""

import json
from collections import Counter
from hashlib import sha256

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from eks.authorization import AccessDenied
from eks.grounded import Changed
from eks.passages import LimitReached, Passage, passages, terms

MODEL = sha256(b"tf-raw-sha256-first-byte-v1").hexdigest()
DIM = 256
RECIPE = "terms-v1-pages-480-64"
PROFILE = sha256(f"{MODEL}/{DIM}/{RECIPE}".encode()).hexdigest()
BATCH = 8
MAX_BODY = 32768


def vector(value):
    # Count within a single bounded passage. Distinct words can share a bucket.
    buckets = Counter()
    for token, count in Counter(terms(value)).items():
        buckets[str(sha256(token.encode()).digest()[0])] += count
    return dict(buckets)


def blocks(doc):
    if len(doc.body) > MAX_BODY:
        raise LimitReached()
    return [dict(s=p.start, e=p.end, p=p.page, v=vector(p.text)) for p in passages([doc])]


def state(source):
    with source.read() as db:
        row = db.scalar(text("SELECT library.saved_overview()"))
        if not row:
            raise AccessDenied()
        return row


def search(source, query, k, verify_session):
    before = state(source)
    if not before["active"]:
        raise Changed()
    try:
        with source.read() as db:
            rows = db.execute(
                text("""
                SELECT * FROM library.saved_hits(CAST(:q AS jsonb),:k,:epoch,:profile,:stamp)
            """),
                dict(
                    q=json.dumps(vector(query)),
                    k=k,
                    epoch=before["epoch"],
                    profile=PROFILE,
                    stamp=before["stamp"],
                ),
            ).all()
    except SQLAlchemyError:
        raise Changed() from None
    parts = [
        Passage(
            r.doc, r.ver, r.name.replace(chr(92), "/").split("/")[-1], r.lo, r.hi, r.page, r.quote
        )
        for r in rows
    ]
    source.verify(before["stamp"], parts)
    after = state(source)
    if any(before[key] != after[key] for key in ("epoch", "stamp", "active")):
        raise Changed()
    verify_session()
    return dict(
        status="search",
        profile="saved-tf-v1",
        hybrid=False,
        claims=[],
        hits=[p.public(r.score) for p, r in zip(parts, rows, strict=True)],
        passages=before["active_chunks"],
        epoch=before["epoch"],
        stale=before["stale"],
        coverage=before["coverage"],
    )
