import hashlib
from uuid import uuid4

import pytest

from eks.file_input import MAX_BYTES, FileRejected, LocalFile
from tools.sample_docs import pdf, word


def test_real_pages():
    file = LocalFile("sub/test.PDF", pdf())
    parsed = file.parse()
    assert parsed.title == "Orchard field guide"
    assert [(p["unit"], p["number"]) for p in parsed.positions] == [("page", 1), ("page", 2)]
    for p, term in zip(parsed.positions, ("planting", "irrigation"), strict=True):
        assert term in parsed.body[p["start"] : p["end"]]
    s, r, c = uuid4(), uuid4(), uuid4()
    item = file.canonical(parsed, s, r, c)
    assert item.raw_digest() == hashlib.sha256(file.data).digest()
    assert item.source_locator == "sub/test.PDF" and item.external_id == "sub/test.pdf"
    assert item.event_key == file.canonical(parsed, s, r, c).event_key
    assert item.event_key != file.canonical(parsed, s, r, uuid4()).event_key


def test_cells_and_rows():
    from tools.sample_docs import sheet

    rows = LocalFile("a.csv", b'col1,col2\n"Hi, there",09').parse()
    assert rows.body == "col1\tcol2\nHi, there\t09"
    book = LocalFile("x.xlsx", sheet()).parse()
    assert book.positions[0]["sheet"] == "East"
    assert "A1 Orchard trees" in book.body and "C1 24" in book.body and "*2" not in book.body
    with pytest.raises(FileRejected):
        LocalFile("x.xlsx", word()).parse()


def test_word_tables():
    parsed = LocalFile("a.docx", word()).parse()
    assert parsed.title == "Field notes"
    assert "果园 · 観察記録" in parsed.body and "Apricot\nEast terrace" in parsed.body
    assert parsed.positions[3]["cell"] == 2
    assert all(p["unit"] == "paragraph" for p in parsed.positions)


def test_text_and_markup():
    data = "# 素材\r\n**原文** 🐝\r\n日本語"
    for fmt in ("txt", "md"):
        out = LocalFile("guide." + fmt, data.encode()).parse()
        assert out.body == data and out.positions[-1]["number"] == 3
        assert out.title == ("素材" if fmt == "md" else None)
    page = LocalFile(
        "p.html",
        b"<h1>Hi</h1>\n<p>one &amp; <b>two</b></p><script>evil()</script><style>secret</style><img src='file:///never'>",
    ).parse()
    assert page.title == "Hi" and page.body == "Hi\none & two"
    assert page.positions[-1]["number"] == 2


@pytest.mark.parametrize(
    "name",
    [
        "../a.txt",
        "x/../../a.md",
        "/a.txt",
        "c:x.pdf",
        r"a\b.txt",
        "foo:bar.txt",
        "con.txt",
        "a//b.txt",
        "a /b.md",
        "a\0b.txt",
    ],
)
def test_unsafe_names(name):
    with pytest.raises(FileRejected, match="unsafe_path"):
        LocalFile(name, b"x")


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        ("a.pdf", lambda: pdf(encrypted=True), "encrypted"),
        ("a.pdf", lambda: pdf(blank=True), "ocr_unavailable"),
        ("a.pdf", lambda: pdf(pages=101), "page_limit"),
        ("a.pdf", lambda: b"%PDF-bad", "invalid_format"),
        ("a.docx", lambda: b"broken", "invalid_format"),
        ("a.docx", lambda: word(**{"../outside": "never"}), "unsafe_archive"),
        ("a.docx", lambda: word(**{"word/vbaProject.bin": "bad"}), "active_content"),
        (
            "a.docx",
            lambda: word(**{"word/document.xml": '<!DOCTYPE x [<!ENTITY a "bad">]><x/>'}),
            "invalid_format",
        ),
        ("a.docx", lambda: word(**{"media/blob": "a" * 1000000}), "archive_limit"),
        ("a.txt", lambda: b"\xff", "encoding"),
        ("a.txt", lambda: b"x" * (MAX_BYTES + 1), "file_size"),
        ("a.txt", lambda: b"x" * 500001, "text_limit"),
        ("a.exe", lambda: b"no", "unsupported"),
        ("a.md", lambda: b"\n", "no_text"),
    ],
)
def test_rejections(name, content, reason):
    with pytest.raises(FileRejected, match=reason):
        LocalFile(name, content()).parse()
