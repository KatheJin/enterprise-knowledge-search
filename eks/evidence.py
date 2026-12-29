"""Optional literal context for a ranked private page. No scoring changes."""

import re
import unicodedata

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from eks import bm25
from eks.authorization import AccessDenied

# Alphanumerics only. Never interpolate query syntax into a regular expression.
WORDS = re.compile(r"[^\W_]+")


def candidates(request):
    terms = WORDS.findall(unicodedata.normalize("NFC", request.query))
    allowed = set(bm25.tokens(request.query)) if request.profile == bm25.PROFILE else None
    return list(
        dict.fromkeys(
            term
            for term in terms
            if len(term) <= 64 and (allowed is None or term.casefold() in allowed)
        )
    )[:16]


def page_number(pages, start, end):
    if not isinstance(pages, list) or len(pages) > 100 or not 0 <= start < end:
        return None
    previous = 0
    match = None
    for i, p in enumerate(pages, 1):
        if (
            not isinstance(p, dict)
            or p.get("unit") != "page"
            or p.get("number") != i
            or any(type(p.get(k)) is not int for k in ("number", "start", "end"))
            or not previous <= p["start"] <= p["end"]
        ):
            return None
        if p["start"] <= start and end <= p["end"]:
            match = i
        previous = p["end"]
    return match


def snippets(auth, actor, request, hits):
    """One scoped, batched query for at most 50 current versions. Return bounded windows only."""
    if not hits:
        return {}
    try:
        with auth.authorized(actor, request.corpus, "read") as db:
            words = candidates(request)
            if request.profile != bm25.PROFILE:
                words = db.scalars(
                    text("""
                    SELECT term FROM unnest(CAST(:words AS text[])) term
                    WHERE length(to_tsvector('pg_catalog.english',term))>0
                """),
                    dict(words=words),
                ).all()
            pattern = r"\m(?:" + "|".join(words) + r")\M" if words else None
            rows = db.execute(
                text("""
                WITH locations AS MATERIALIZED (
                    SELECT v.version_id,v.body,v.source_metadata,
                      regexp_instr(v.body,CAST(:pattern AS text),1,1,0,'i') AS pos,
                      regexp_instr(v.title,CAST(:pattern AS text),1,1,0,'i') AS title_pos
                    FROM eks.document_version v
                    WHERE v.tenant_id=:tenant AND v.version_id=ANY(CAST(:versions AS uuid[]))
                )
                SELECT version_id,pos,title_pos,
                  CASE WHEN pos>0 THEN substring(body,greatest(1,pos-78),280) END AS excerpt,
                  CASE WHEN pos>0 THEN substring(body,pos,65) END AS prefix,
                  CASE WHEN pos>0 AND source_metadata->>'format'='pdf'
                    THEN source_metadata->'positions' END AS pages
                FROM locations
            """),
                dict(
                    pattern=pattern, tenant=actor.tenant_id, versions=[h.version_id for h in hits]
                ),
            )
            result = {}
            for row in rows:
                proof = {}
                if row.pos:
                    match = WORDS.match(row.prefix)
                    if (
                        match
                        and match[0].casefold() in {w.casefold() for w in words}
                        and not (
                            len(row.prefix) > match.end()
                            and unicodedata.combining(row.prefix[match.end()])
                        )
                    ):
                        start = row.pos - 1
                        end = start + match.end()
                        proof = dict(
                            excerpt=row.excerpt,
                            literal=dict(
                                start=start,
                                end=end,
                                offset=min(78, start),
                                page=page_number(row.pages, start, end),
                            ),
                        )
                elif row.title_pos:
                    proof = dict(title_literal=True)
                result[row.version_id] = proof
            if len(result) != len(hits):
                raise AccessDenied()
            return result
    except SQLAlchemyError:
        raise AccessDenied() from None
