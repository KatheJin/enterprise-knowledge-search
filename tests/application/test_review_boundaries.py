"""Generated counterexamples at the live answer and sampler boundaries."""

import threading
from types import SimpleNamespace
from uuid import uuid4

import pytest

from eks.grounded import GroundedSearch
from eks.passages import DENSE, SPARSE, Document
from eks.web import PassageQuery
from experiments.workbench import pulse
from experiments.workbench.orchard import Orchard


class Synthetic(Orchard):
    def __init__(self, bodies, pages=None):
        self.docs = [Document(uuid4(), uuid4(), "sample", body, pages) for body in bodies]


class Proposal:
    chat = "synthetic"
    embedding = "fixture"

    def __init__(self, quotes):
        self.quotes = quotes

    def identity(self, model, deadline):
        return model

    def embed(self, items, deadline):
        return [
            [1, 0] if "pump" in s.lower() or "hydraulic" in s.lower() else [0, 1] for s in items
        ]

    def generate(self, question, excerpts, deadline):
        return {
            "claims": [
                dict(answer=q, quote=q, source=next(i for i, s in enumerate(excerpts, 1) if q in s))
                for q in self.quotes
            ]
        }


def run(query, bodies, quotes=(), mode="extract", pages=None, dense=False):
    src = Synthetic(bodies, pages)
    req = PassageQuery(corpus=src.scope[2], query=query, profile=DENSE if dense else SPARSE)
    return GroundedSearch(Proposal(quotes), lambda: None).run(
        src, req, mode=mode, verify_session=lambda: None
    )


BREAKS = [
    ("Can visitors enter?", "Visitors may enter\nonly with a staff escort.", "Visitors may enter"),
    ("fee", "The fee is 15\n% of the total.", "The fee is 15"),
    ("gate opens", "The gate opens at 9 a.m. only on weekdays.", "The gate opens at 9 a."),
    ("What is the price?", "The price is 3.75 U.S. dollars per box.", "The price is 3.75 U."),
    ("气温", "气温为−12.75\r\n摄氏度。", "气温为−12.75"),
    ("制限速度", "制限速度は+32\nキロです。", "制限速度は+32"),
]


@pytest.mark.parametrize("question,line,short", BREAKS)
@pytest.mark.parametrize("mode", ["extract", "ask"])
def test_soft_boundaries(question, line, short, mode):
    prefix = "🌿e\u0301。\n"
    body = prefix + line
    got = run(question, [body], [short], mode)
    if mode == "ask":
        assert got["status"] == "insufficient"
    else:
        assert got["claims"][0]["quote"] == line
    full = run(question, [body], [line], "ask")
    assert full["claims"][0]["start"] == len(prefix)
    assert full["claims"][0]["quote"] == line


GROUPS = [
    (
        "Pump price and warranty",
        "Pump price and boiler warranty",
        "Pump price is $23.",
        "Pump warranty is two years.",
        "The boiler warranty is two years.",
    ),
    (
        "电机重量和颜色",
        "电机重量和货架颜色",
        "电机重量为23公斤。",
        "电机颜色为绿色。",
        "货架颜色为银色。",
    ),
    (
        "歯車の重量と色",
        "歯車の重量と工具箱の色",
        "歯車の重量は9キロです。",
        "歯車の色は青です。",
        "工具箱の色は緑です。",
    ),
]


@pytest.mark.parametrize("q,explicit,first,correct,wrong", GROUPS)
@pytest.mark.parametrize("mode", ["extract", "ask"])
def test_bind_subjects(q, explicit, first, correct, wrong, mode):
    for query, last, ok in [(q, wrong, False), (q, correct, True), (explicit, wrong, True)]:
        response = run(query, [first + " " + last], [first, last], mode)
        assert len(response["claims"]) == (2 if ok else 0)


def test_dense_topic_must_match_claim():
    bad = "The tree color is green."
    got = run("pump", ["Pump weight is 8 kg. " + bad], [bad], "ask", dense=True)
    assert got["status"] == "insufficient"
    valid = "Hydraulic equipment circulates water."
    assert run("pump", [valid + " " + bad], [valid], "ask", dense=True)["status"] == "answered"


@pytest.mark.parametrize(
    "delay,cancel,ok",
    [(1.999, False, True), (2.0, False, True), (2.001, False, False), (1.99, True, False)],
)
def test_first_sample_deadline(monkeypatch, delay, cancel, ok):
    now = [0.0]
    events = []
    stop = threading.Event()

    def send(event):
        kind = event[0]
        events.append(kind)
        if kind == "work" or (kind == "sample" and cancel):
            stop.set()

    def first():
        now[0] = delay
        return 4096

    monkeypatch.setattr(pulse, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(pulse, "available", first)
    pulse.workload(SimpleNamespace(send=send, close=lambda: None), stop, "slow")
    assert ("work" in events) == ok
    if delay > 2:
        assert "sampler_gap" in events
    assert events[-1] == "done"


@pytest.mark.parametrize("location", ["page", "passage", "document"])
@pytest.mark.parametrize("mode", ["ask", "extract"])
def test_multiple_sources(location, mode):
    q, explicit, first, correct, wrong = GROUPS[0]
    for query, last, ok in [(q, correct, True), (q, wrong, False), (explicit, wrong, True)]:
        pages = None
        if location == "document":
            bodies = [first, last]
        else:
            filler = "\n\n" if location == "page" else "\n\n" + "Blank. " * 75 + "\n\n"
            bodies = [first + filler + last]
            if location == "page":
                pages = [
                    dict(unit="page", number=1, start=0, end=len(first)),
                    dict(unit="page", number=2, start=len(first) + 2, end=len(bodies[0])),
                ]
        got = run(query, bodies, [first, last] if ok else [first], mode, pages)
        assert len(got["claims"]) == (2 if ok else 0)
        if location == "page":
            assert len(run(query, bodies, mode="search", pages=pages)["hits"]) == 1


def test_exact_chunk_boundary_and_paragraph():
    line = "Price " + "x" * 473 + "."
    assert len(line) == 480
    # No whitespace after halfway. The terminator is the last code point.
    got = run("price", [line + "Other data."])
    assert got["claims"][0]["quote"] == line
    assert (
        run("limit", ["Limit is +13.12 kg\r\n\r\nDifferent text."])["claims"][0]["quote"]
        == "Limit is +13.12 kg"
    )


def test_no_contiguous_quote_across_physical_pages():
    a, b = "The fee is 15", "% of the total."
    body = a + "\n\n" + b
    pages = [
        dict(unit="page", number=1, start=0, end=len(a)),
        dict(unit="page", number=2, start=len(a) + 2, end=len(body)),
    ]
    assert run("fee", [body], pages=pages)["status"] == "insufficient"
