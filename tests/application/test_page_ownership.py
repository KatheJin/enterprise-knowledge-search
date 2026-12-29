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


class Tied(Proposal):
    """Maximize distractor exposure independently of the question words."""

    def embed(self, items, deadline):
        return [[1, 0] for _ in items]

    def generate(self, question, excerpts, deadline):
        # The provider cannot cite a source excluded by the sparse candidate gate.
        visible = [q for q in self.quotes if any(q in text for text in excerpts)]
        return Proposal(visible).generate(question, excerpts, deadline)


def check(src, q, mode, quotes, expected, dense=False):
    req = PassageQuery(corpus=src.scope[2], query=q, profile=DENSE if dense else SPARSE)
    got = GroundedSearch(Tied(quotes), lambda: None).run(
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


OWNERS = [
    (
        "Pump price and " + attr,
        "Pump price and boiler " + attr,
        "Pump price is $23.",
        "Pump " + attr + " is " + value,
        "Boiler " + attr + " is " + value,
    )
    for attr, value in [
        ("warranty period", "two years."),
        ("service life", "two years."),
        ("operating temperature", "60 degrees."),
    ]
] + [
    (
        "电机重量和颜色",
        "电机重量和发电机颜色",
        "电机重量为23公斤。",
        "电机颜色为绿色。",
        "发电机颜色为绿色。",
    ),
    (
        "歯車の重量と色",
        "歯車の重量と小歯車の色",
        "歯車の重量は9キロです。",
        "歯車の色は青です。",
        "小歯車の色は青です。",
    ),
    (
        "Pump 2 price and service life",
        "Pump 2 price and Pump 3 service life",
        "Pump 2 price is $23.",
        "Pump 2 service life is long.",
        "Pump 3 service life is long.",
    ),
]


@pytest.mark.parametrize("idx", range(len(OWNERS)))
@pytest.mark.parametrize("mode", ["extract", "ask"])
@pytest.mark.parametrize("dense", [False, True])
def test_owner(idx, mode, dense):
    q, explicit, first, correct, wrong = OWNERS[idx]
    for query, second, ok in [(q, wrong, False), (q, correct, True), (explicit, wrong, True)]:
        for src in [
            Synthetic([first + " " + second]),
            Synthetic([second + " Interlude. " + first]),
            physical(first, second),
            Synthetic([second, first]),
        ]:
            check(src, query, mode, [first, second], [first, second] if ok else [], dense)
        line = first[:-1] + "; " + second
        check(Synthetic([line]), query, mode, [line], [line] if ok else [], dense)


def test_reject_entire_proposal_when_extra_quote_splits_a_soft_line():
    from eks.grounded import cited_sentence
    from eks.passages import passages
    from experiments.workbench.review_quality import CASES, FirstSentence, Orchard

    class Trace(FirstSentence):
        def generate(self, question, excerpts, deadline):
            self.offered = super().generate(question, excerpts, deadline)
            return self.offered

    model = Trace()
    src = Orchard()
    q = PassageQuery(corpus=src.scope[2], query=CASES[4].query, profile=SPARSE)
    got = GroundedSearch(model, lambda: None).run(src, q, mode="ask", verify_session=lambda: None)
    assert got["status"] == "insufficient" and not got["claims"]
    rejected = []
    parts = passages(src.docs)
    for c in model.offered["claims"]:
        hit = got["hits"][c["source"] - 1]
        part = next(
            p for p in parts if p.document == hit["document_id"] and p.start == hit["start"]
        )
        if not cited_sentence(c["answer"], c["quote"], part, part.text.index(c["quote"])):
            rejected.append("\n" in part.text and part.text.startswith(c["quote"]))
    assert 0 < len(rejected) < len(model.offered["claims"]) and all(rejected)
