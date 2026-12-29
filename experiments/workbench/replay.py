"""Generate a standalone, synthetic replay using the actual retrieval service."""

import json
import re
import subprocess
from dataclasses import replace
from pathlib import Path
from uuid import UUID

from eks.grounded import GroundedSearch
from eks.local_models import Models
from eks.passages import Document
from eks.web import PassageQuery
from experiments.workbench.orchard import Orchard
from experiments.workbench.quality import check_quotes


def snapshot(engine, source, query):
    req = PassageQuery(corpus=source.scope[2], query=query, top_k=4)
    search, quotes = (
        engine.run(source, req, mode=m, verify_session=lambda: None) for m in ("search", "extract")
    )
    docs = {d.document: d for d in source.docs}
    check_quotes(quotes, docs)

    def show(hit, span):
        doc = docs[hit["document_id"]]
        a, b = span["start"], span["end"]
        if doc.version != hit["version_id"] or doc.body[a:b] != span["quote"]:
            raise ValueError("Evidence mismatch")
        page = hit["page"]
        lo, hi = 0, len(doc.body)
        if page:
            region = doc.pages[page - 1]
            lo, hi = region["start"], region["end"]
        assert lo <= a < b <= hi
        return dict(
            name=doc.name,
            page=page,
            start=a,
            end=b,
            before=doc.body[lo:a],
            quote=doc.body[a:b],
            after=doc.body[b:hi],
        )

    return dict(
        status=quotes["status"],
        reason=quotes["reason"],
        hits=[show(h, h) for h in search["hits"]],
        claims=[show(quotes["hits"][c["source"] - 1], c) for c in quotes["claims"]],
    )


def cases():
    source = Orchard()
    pdf = next(d for d in source.docs if d.pages)
    engine = GroundedSearch(Models())
    results = []
    for i, (name, query, content, reason, count) in enumerate(
        [
            (
                "同一对象的两个属性",
                "风机重量和颜色",
                "装配区 🌿\n\n风机重量为12公斤。风机颜色为深蓝色。支架颜色为灰色。",
                "两条证据都指向风机。支架的颜色不能用来补充风机的属性。",
                2,
            ),
            (
                "换行中的单位与条件",
                "entry fee",
                "The entry fee is 12.5\n% of the invoice, only on weekdays.",
                "小数点和换行没有截断金额，百分号和仅限工作日的条件都保留在原句中。",
                1,
            ),
            (
                "不同对象，名称相近",
                "北館の重量と色",
                "北館の重量は8トンです。南館の色は白です。",
                "北馆的重量与南馆的颜色分属不同对象，不能拼在一起回答。",
                0,
            ),
            (
                "同一份 PDF 的两页",
                "map irrigation",
                None,
                "检索按文档去重，摘录可以引用两页。逐条打开引文，核对原始物理页码。",
                2,
            ),
            (
                "原文没有回答",
                "What color is the hatch?",
                "The hatch weighs 4 kg. <script>example</script>",
                "舱门的重量与问题相关，但文件没有说明颜色。检索保留命中，摘录拒答。",
                0,
            ),
            (
                "更新后的版本",
                "inspection date",
                "Inspection date is 2027-04-03.",
                "同一文档更新后再次搜索。旧日期只出现在历史对照中，新结果只引用当前版本。",
                1,
            ),
        ],
        1,
    ):
        doc = (
            pdf
            if content is None
            else Document(
                UUID(int=1000 + i), UUID(int=2000 + i), "Sample " + str(i) + ".txt", content
            )
        )
        source.docs = [doc]
        previous = None
        if i == 6:
            previous = snapshot(engine, source, query)
            source.docs = [
                replace(doc, version=UUID(int=3006), body="Inspection date is 2027-04-18.")
            ]
        current = snapshot(engine, source, query)
        if not current["hits"] or len(current["claims"]) != count:
            raise ValueError("Unexpected replay result")
        results.append(
            dict(name=name, query=query, explanation=reason, previous=previous, **current)
        )
    return results


def render(sha):
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError
    data = (
        json.dumps(cases(), ensure_ascii=False)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    template = Path(__file__).with_name("replay.html").read_text(encoding="utf-8")
    return template.replace("__REVISION__", sha).replace("__DATA__", data)


def main():
    if subprocess.check_output(["git", "status", "--porcelain"]):
        raise SystemExit("Use a clean revision")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    html = render(sha)
    base = Path("artifacts")
    dest = base / "Delivery-024-025"
    if dest.resolve().parent != Path.cwd() / "artifacts" or dest.is_symlink() or base.is_symlink():
        raise SystemExit("Unexpected destination")
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "Start-here.html").open("x", encoding="utf-8", newline="\n") as output:
        output.write(html)
    print("Verified six synthetic replays at", sha)


if __name__ == "__main__":
    main()
