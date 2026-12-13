"""Single-file parser subprocess. Only the format and bounded bytes enter this process."""

import csv
import io
import json
import logging
import os
import re
import stat
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import PureWindowsPath

MAX_TEXT = 500_000
MAX_ITEMS = 10_000
MAX_PAGES = 100
MAX_EXPANDED = 16 * 1024 * 1024
MAX_PART = 4 * 1024 * 1024


class Reject(Exception):
    pass


def require(value, code="invalid_format"):
    if not value:
        raise Reject(code)


def restrict_memory():
    limit = 256 * 1024 * 1024
    if os.name != "nt":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        return
    import ctypes as ct
    from ctypes import wintypes as w

    class Basic(ct.Structure):
        _fields_ = [
            ("process_time", ct.c_int64),
            ("job_time", ct.c_int64),
            ("flags", w.DWORD),
            ("minimum", ct.c_size_t),
            ("maximum", ct.c_size_t),
            ("active", w.DWORD),
            ("affinity", ct.c_size_t),
            ("priority", w.DWORD),
            ("scheduling", w.DWORD),
        ]

    class Limits(ct.Structure):
        _fields_ = [
            ("basic", Basic),
            ("io", ct.c_uint64 * 6),
            ("memory", ct.c_size_t),
            ("other_limits", ct.c_size_t * 3),
        ]

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, ct.c_int, ct.c_void_p, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    info = Limits()
    info.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    info.memory = limit
    require(
        job
        and kernel.SetInformationJobObject(job, 9, ct.byref(info), ct.sizeof(info))
        and kernel.AssignProcessToJobObject(job, w.HANDLE(-1)),
        "parser_limit",
    )


class Content:
    def __init__(self, fmt, version="1"):
        self.format = fmt
        self.revision = f"local-{fmt}/{version}"
        self.title = None
        self.parts = []
        self.positions = []
        self.size = 0

    def append(self, value, unit, number, separator="\n", **attrs):
        if self.positions:
            self.parts.append(separator)
            self.size += len(separator)
        start = self.size
        self.size += len(value)
        require(self.size <= MAX_TEXT and len(self.positions) < MAX_ITEMS, "text_limit")
        self.positions.append(dict(unit=unit, number=number, start=start, end=self.size, **attrs))
        self.parts.append(value)

    def finish(self):
        body = "".join(self.parts)
        require(body.strip(), "ocr_unavailable" if self.format == "pdf" else "no_text")
        require("\0" not in body and "\0" not in (self.title or ""), "encoding")
        return dict(
            body=body,
            format=self.format,
            revision=self.revision,
            positions=self.positions,
            title=self.title[:512] if self.title else None,
        )


def pdf(data):
    from pypdf import PdfReader, __version__, apply_configuration

    require(data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF"))
    out = Content("pdf", "1-pypdf-" + __version__)
    with apply_configuration(
        maximum_declared_stream_length=MAX_EXPANDED,
        zlib_maximum_output_length=MAX_EXPANDED,
        stream_decoding_work_maximum_length=2 * MAX_EXPANDED,
        page_tree_maximum_page_entries=2000,
        xform_maximum_invocations_per_extraction=500,
    ):
        reader = PdfReader(io.BytesIO(data), strict=True, xref_stream_maximum_entries=50000)
        require(not reader.is_encrypted, "encrypted")
        require(0 < len(reader.pages) <= MAX_PAGES, "page_limit")
        if reader.metadata and isinstance(reader.metadata.title, str):
            out.title = reader.metadata.title.strip()
        for number, page in enumerate(reader.pages, 1):
            out.append(page.extract_text(), "page", number, separator="\n\n")
    return out


def xml(data):
    from defusedxml.ElementTree import fromstring

    return fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)


def office(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        require(len(entries) <= 512, "archive_limit")
        total = 0
        seen = set()
        parts = {}
        for entry in entries:
            name = entry.filename
            low = name.lower()
            require(
                entry.orig_filename == name
                and not re.search(r"[:\\\x00-\x1f]", name)
                and not any(
                    p in ("", ".", "..")
                    or PureWindowsPath(p).is_reserved()
                    or p.endswith((" ", "."))
                    for p in name.removesuffix("/").split("/")
                )
                and low not in seen
                and not stat.S_ISLNK(entry.external_attr >> 16),
                "unsafe_archive",
            )
            seen.add(low)
            require(not entry.flag_bits & 1, "encrypted")
            require(
                not low.endswith((".bin", ".exe", ".vba"))
                and "/embeddings/" not in low
                and "/activex/" not in low,
                "active_content",
            )
            total += entry.file_size
            require(
                total <= MAX_EXPANDED
                and entry.file_size <= MAX_PART
                and entry.file_size <= max(1, entry.compress_size) * 150
                and entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                "archive_limit",
            )
            if entry.is_dir():
                continue
            with archive.open(entry) as stream:
                raw = stream.read(MAX_PART + 1)
            require(len(raw) == entry.file_size, "archive_limit")
            if low.endswith(".rels"):
                for rel in xml(raw):
                    require(
                        rel.get("TargetMode", "").lower() != "external"
                        or rel.get("Type", "").endswith("/hyperlink"),
                        "active_content",
                    )
            if low.endswith((".xml", ".rels")):
                parts[name] = raw
        types = xml(parts["[Content_Types].xml"])
        require(
            all("macroenabled" not in el.get("ContentType", "").lower() for el in types),
            "active_content",
        )
        return parts


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def word(data):
    parts = office(data)
    node = xml(parts["word/document.xml"])
    require(node.tag == W + "document")
    body = node.find(W + "body")
    require(body is not None)
    out = Content("docx")
    count = 0
    for block in body:
        if block.tag == W + "p":
            rows = [(block, {})]
        elif block.tag == W + "tbl":
            rows = (
                (p, {"table_row": r, "cell": c})
                for r, row in enumerate(block.findall(W + "tr"), 1)
                for c, cell in enumerate(row.findall(W + "tc"), 1)
                for p in cell.findall(W + "p")
            )
        else:
            continue
        for paragraph, attrs in rows:
            count += 1
            value = "".join(
                (el.text or "") if el.tag == W + "t" else "\t" if el.tag == W + "tab" else "\n"
                for el in paragraph.iter()
                if el.tag in {W + "t", W + "tab", W + "br", W + "cr"}
            )
            style = paragraph.find(W + "pPr/" + W + "pStyle")
            if style is not None:
                label = style.get(W + "val", "")[:64]
                attrs["style"] = label
                if not out.title and label.lower() in {"title", "heading1"}:
                    out.title = value.strip()
            out.append(value, "paragraph", count, **attrs)
    return out


class Markup(HTMLParser):
    hidden = {"script", "style", "iframe", "object", "template", "svg", "noscript"}
    blocks = {
        "p",
        "br",
        "div",
        "article",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "tr",
        "td",
        "section",
        "pre",
    }

    def __init__(self):
        super().__init__()
        self.out = Content("html")
        self.skip = None
        self.heading = None
        self.titles = {"title": [], "h1": []}
        self.break_line = True

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        if tag in self.hidden:
            self.skip = tag
        if tag in self.titles:
            self.heading = tag
        if tag in self.blocks:
            self.break_line = True

    def handle_endtag(self, tag):
        if tag == self.skip:
            self.skip = None
        if not self.skip:
            if tag == self.heading:
                self.heading = None
            if tag in self.blocks:
                self.break_line = True

    def handle_data(self, data):
        if self.skip:
            return
        if self.heading:
            self.titles[self.heading].append(data)
        if self.heading != "title" and (data.strip() or not self.break_line):
            self.out.append(
                data, "line", self.getpos()[0], separator="\n" if self.break_line else ""
            )
            self.break_line = False


def plain(fmt, data):
    require(not data.startswith((b"PK\x03\x04", b"%PDF-", b"\xd0\xcf\x11\xe0")))
    value = data.decode("utf-8-sig")
    require(len(value) <= MAX_TEXT and "\0" not in value, "text_limit")
    if fmt == "csv":
        out = Content(fmt)
        for i, row in enumerate(csv.reader(io.StringIO(value, newline=""), strict=True), 1):
            require(len(row) <= 256, "column_limit")
            out.append("\t".join(row), "row", i, columns=len(row))
        return out
    if fmt in ("htm", "html"):
        parser = Markup()
        parser.feed(value)
        parser.close()
        parser.out.title = "".join(parser.titles["title"] or parser.titles["h1"]).strip()
        return parser.out
    out = Content("markdown" if fmt in {"md", "markdown"} else "txt")
    for number, line in enumerate(value.splitlines(keepends=True), 1):
        if out.format == "markdown" and not out.title and line.startswith("# "):
            out.title = line[2:].strip()
        out.append(line, "line", number, separator="")
    return out


S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def workbook(data):
    parts = office(data)
    book = xml(parts["xl/workbook.xml"])
    require(book.tag == S + "workbook")
    links = {rel.get("Id"): rel.get("Target") for rel in xml(parts["xl/_rels/workbook.xml.rels"])}
    strings = []
    if "xl/sharedStrings.xml" in parts:
        strings = [
            "".join(t.text or "" for t in item.iter(S + "t"))
            for item in xml(parts["xl/sharedStrings.xml"]).findall(S + "si")
        ]
    out = Content("xlsx")
    sheets = book.findall(S + "sheets/" + S + "sheet")
    require(len(sheets) <= 32, "sheet_limit")
    for sheet in sheets:
        if sheet.get("state", "visible") != "visible":
            continue
        target = links[sheet.get(REL)]
        require(re.fullmatch(r"(?:/xl/)?worksheets/[A-Za-z0-9_-]+\.xml", target))
        root = xml(parts[target[1:] if target.startswith("/") else "xl/" + target])
        require(root.tag == S + "worksheet")
        label = sheet.attrib["name"]
        require(len(label) <= 64)
        for i, row in enumerate(root.findall(S + "sheetData/" + S + "row"), 1):
            cells = row.findall(S + "c")
            require(len(cells) <= 256, "column_limit")
            values = []
            for cell in cells:
                address = cell.get("r", "")
                require(re.fullmatch("[A-Z]{1,3}[1-9][0-9]{0,6}", address))
                kind = cell.get("t")
                value = cell.findtext(S + "v", "")
                if kind == "s":
                    require(value.isdecimal() and int(value) < len(strings))
                    value = strings[int(value)]
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iter(S + "t"))
                if value:
                    values.append(address + " " + value)
            if values:
                out.append("\t".join(values), "row", int(row.get("r", i)), sheet=label)
    return out


def parse(fmt, data):
    if fmt == "pdf":
        return pdf(data).finish()
    if fmt == "docx":
        return word(data).finish()
    if fmt == "xlsx":
        return workbook(data).finish()
    return plain(fmt, data).finish()


def main():
    logging.disable(logging.CRITICAL)
    try:
        restrict_memory()
        result = parse(sys.argv[1], sys.stdin.buffer.read(4 * 1024 * 1024 + 1))
    except Reject as exc:
        result = {"error": str(exc)}
    except UnicodeError:
        result = {"error": "encoding"}
    except MemoryError:
        result = {"error": "parser_limit"}
    except Exception:
        result = {"error": "invalid_format"}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode())


if __name__ == "__main__":
    main()
