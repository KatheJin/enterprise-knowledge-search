"""Service-level regressions, independent of the measurement sets."""

import pytest
from test_review_boundaries import Proposal, Synthetic

from eks.file_input import LocalFile
from eks.grounded import GroundedSearch
from eks.passages import DENSE, SPARSE
from eks.web import PassageQuery
from tools.sample_docs import pdf

SPLITS = [
    ("fee", "The fee is 15", "% of the total."),
    ("weight", "The weight is 15", "pounds per box."),
    ("temperature", "The temperature is 33", "degrees Celsius."),
    ("Can visitors enter?", "Visitors may enter", "when accompanied by an adult."),
    ("fee", "The fee is 15", "dollars per visit."),
    ("制限速度", "制限速度は30", "マイル毎時です。"),
    ("有效期", "有效期为12", "个月，自购买之日起算。"),
    ("entry", "Entry is permitted", "except on holidays."),
    ("duration", "Duration is 4", "–6 hours."),
    ("cost", "Cost is approx.", "5 credits."),
    ("cost", "Cost is 3.", "75 credits."),
]


def physical(*lines):
    body = ""
    pages = []
    for i, line in enumerate(lines, 1):
        if body:
            body += "\n"
        pages.append(dict(unit="page", start=len(body), end=len(body) + len(line), number=i))
        body += line
    return Synthetic([body], pages)


def check(src, q, mode, quotes, expected, dense=False):
    req = PassageQuery(corpus=src.scope[2], query=q, profile=DENSE if dense else SPARSE)
    got = GroundedSearch(Proposal(quotes), lambda: None).run(
        src, req, mode=mode, verify_session=lambda: None
    )
    assert got["status"] == (
        {"ask": "answered", "extract": "extracted"}[mode] if expected else "insufficient"
    )
    assert sorted(c["quote"] for c in got["claims"]) == sorted(expected)
    for c in got["claims"]:
        h = got["hits"][c["source"] - 1]
        d = next(d for d in src.docs if d.document == h["document_id"])
        assert d.version == h["version_id"]
        assert d.body[c["start"] : c["end"]] == c["answer"] == c["quote"]
        if d.pages:
            p = d.pages[h["page"] - 1]
            assert p["start"] <= c["start"] < c["end"] <= p["end"]
        else:
            assert h["page"] is None


@pytest.mark.parametrize("idx", range(len(SPLITS)))
@pytest.mark.parametrize("mode", ["extract", "ask"])
def test_page(idx, mode):
    q, a, b = SPLITS[idx]
    check(physical(a, b), q, mode, [a], [])


@pytest.mark.parametrize("mode", ["extract", "ask"])
def test_page_controls(mode):
    a = "The weight is 15"
    b = "pounds per box."
    check(physical("Mixed 🌿e\u0301。 " + a, "", b), "weight", mode, [a], [])
    check(physical(a, b), "pounds", mode, [b], [])
    for sep in (" ", "\r\n", "\n"):
        full = a + sep + b
        check(physical("🌿e\u0301。\n" + full, "Other page."), "weight", mode, [full], [full])
    full = a + " " + b
    check(physical(a, b + " " + full), "weight", mode, [full], [full])
    check(physical("Intro. " * 73 + a, b), "weight", mode, [a], [])
    parsed = LocalFile("sample.pdf", pdf()).parse()
    both = [parsed.body[p["start"] : p["end"]].strip() for p in parsed.positions]
    check(Synthetic([parsed.body], parsed.positions), "map irrigation", mode, both, both)
