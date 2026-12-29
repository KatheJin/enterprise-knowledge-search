"""Build a self-contained, generated-only inspection desk from two local aggregates."""

import json
from pathlib import Path
from threading import Event
from time import monotonic
from uuid import UUID

from eks.authorization import AccessDenied
from eks.grounded import GroundedSearch
from eks.history import difference
from eks.mcp_read import Session
from eks.passages import Document
from eks.web import PassageQuery
from experiments.workbench.compare_scores import compare
from experiments.workbench.matrix import Fixture
from experiments.workbench.mcp_fixture import Sample
from experiments.workbench.orchard import Orchard
from experiments.workbench.quality import check_quotes
from experiments.workbench.scorecard import ensure

ROOT = Path("artifacts/Delivery-026")


def evidence(query, lines):
    offsets = []
    body = ""
    for n, line in enumerate(lines, 1):
        if n > 1:
            body += "\n"
        offsets.append(dict(unit="page", number=n, start=len(body), end=len(body) + len(line)))
        body += line
    source = Orchard.__new__(Orchard)
    doc = Document(UUID(int=10), UUID(int=11), "sample", body, offsets)
    source.docs = [doc]
    engine = GroundedSearch(Fixture())
    req = PassageQuery(corpus=source.scope[2], query=query)
    result = engine.run(source, req, mode="extract", verify_session=lambda: None)
    check_quotes(result, {doc.document: doc})
    quotes = []
    for c in result["claims"]:
        page = result["hits"][c["source"] - 1]["page"]
        quotes.append([page, c["start"], c["end"], c["quote"]])
    return dict(
        question=query, quotes=quotes, pages=lines, status=result["status"], reason=result["reason"]
    )


def revoke():
    src = Orchard.__new__(Orchard)
    src.docs = [Document(UUID(int=3), UUID(int=4), "generated", "Route entry requires a pass.")]
    engine = GroundedSearch(Fixture())
    req = PassageQuery(corpus=src.scope[2], query="Route entry")
    ensure(engine.run(src, req, mode="extract", verify_session=lambda: None)["claims"])

    def deny():
        raise AccessDenied()

    src.stamp = deny
    try:
        engine.run(src, req, mode="extract", verify_session=lambda: None)
    except AccessDenied:
        return "denied"
    raise ValueError("Revocation failure")


def reader_replay(case):
    sample = Sample()
    sample.text = case["pages"][0]
    session = Session(sample, ["search_documents", "read_evidence"], seconds=10, enabled=True)

    def read(name, **args):
        return session.invoke(name, dict(library=session.alias, **args), Event(), monotonic() + 3)

    hit = read("search_documents", query=case["question"], limit=1)["hits"][0]
    _, start, end, quote = case["quotes"][0]
    item = dict(document=hit["document"], version=hit["version"], start=start, length=end - start)
    first = read("read_evidence", **item)
    ensure(first["untrusted_text"] == quote and first["version"] == item["version"])
    session.revoked.set()
    try:
        read("read_evidence", **item)
    except AccessDenied:
        return dict(quote=quote, matched=True, rejected=True)
    raise ValueError("Reader revocation failure")


def scenarios():
    cases = [
        evidence("Flight fee", ["Flight fee is 27", "credits per visitor."]),
        evidence("Flight fee", ["🌿 Notice. Flight fee is 27 credits per visitor."]),
        evidence("车轮重量和颜色", ["车轮重量为7公斤。前车轮颜色为黑色。"]),
        evidence("窓の幅と棚の高さ", ["窓の幅は80センチです。", "棚の高さは95センチです。"]),
    ]
    ensure([len(c["quotes"]) for c in cases] == [0, 1, 0, 2])
    left, right = "🌱 北区站点每天 08:30 开放。", "🌱 北区站点工作日 09:00 开放。"
    return dict(
        cases=cases,
        diff=dict(a=left, b=right, **difference(left, right)),
        access=revoke(),
        reader=reader_replay(cases[1]),
        damaged=compare({}, {})["status"],
    )


def render(pair):
    payload = json.dumps(
        dict(**scenarios(), scores=pair), ensure_ascii=True, separators=(",", ":")
    ).replace("<", r"\u003c")
    return (
        Path(__file__)
        .with_name("desk.html")
        .read_text(encoding="utf-8")
        .replace("/*GENERATED*/null", payload)
    )


def read():
    try:
        before, after = [
            json.loads((ROOT / (name + ".json")).read_text("utf-8")) for name in ("before", "after")
        ]
        return compare(before, after)
    except (OSError, ValueError):
        return dict(status="INCOMPLETE")


if __name__ == "__main__":
    data = read()
    page = render(data)
    with (ROOT / "Start-here.html").open("x", encoding="utf-8") as out:
        out.write(page)
    print("Generated desk", data["status"])
    ensure(data["status"] == "COMPLETE")
