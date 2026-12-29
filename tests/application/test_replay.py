"""No files, external data, model calls or services."""

from experiments.workbench.replay import cases, render


def test_local_replay():
    data = cases()
    assert [len(c["claims"]) for c in data] == [2, 1, 0, 2, 0, 1]
    assert {h["page"] for h in data[3]["claims"]} == {1, 2}
    assert data[-1]["claims"] != data[-1]["previous"]["claims"]
    html = render("b" * 40)
    assert all(
        x not in html.lower()
        for x in (
            "http:",
            "https:",
            "file:",
            "fetch(",
            "<script>example",
            "__data__",
            "__revision__",
        )
    )
    assert r"\u003cscript" in html and "default-src 'none'" in html
