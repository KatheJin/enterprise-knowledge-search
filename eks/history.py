"""Bounded reader views. Historical originals stay behind the operator boundary."""

from difflib import SequenceMatcher

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from eks.authorization import AccessDenied


def difference(a, b):
    """Count edited Unicode code points in this window, not the whole document."""
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    edits = [
        dict(left=[i, j], right=[k, end])
        for op, i, j, k, end in matcher.get_opcodes()
        if op != "equal"
    ]
    return dict(
        added=sum(x["right"][1] - x["right"][0] for x in edits),
        removed=sum(x["left"][1] - x["left"][0] for x in edits),
        changes=edits,
    )


def view(source, body, verify):
    params = body.model_dump()
    compare = any(params[k] is not None for k in ("left", "right", "permit"))
    if compare and (
        not all(params[k] for k in ("left", "right", "permit")) or body.left == body.right
    ):
        raise AccessDenied()
    try:
        with source.read() as db:
            timeline = db.scalar(text("SELECT library.timeline(:document,:expected)"), params)
            if not timeline:
                raise AccessDenied()
            result = dict(versions=timeline)
            if compare:
                allowed = {v["version"] for v in timeline}
                if not {str(body.left), str(body.right)} <= allowed:
                    raise AccessDenied()
                a, b = db.execute(
                    text("""
                    SELECT library.fragment(:document,:expected,:left,:permit,:start),
                           library.fragment(:document,:expected,:right,:permit,:start)
                """),
                    params,
                ).one()
                if not a or not b or body.start >= max(a["length"], b["length"], 1):
                    raise AccessDenied()
                result.update(left=a, right=b, **difference(a["text"], b["text"]))
        verify()
        with source.read() as db:
            if db.scalar(text("SELECT library.timeline(:document,:expected)"), params) != timeline:
                raise AccessDenied()
        verify()
        return result
    except DBAPIError:
        raise AccessDenied() from None
