"""Generate small public, synthetic examples. No third-party files."""

import io
import zipfile


def package(
    parts,
    content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    main="word/document.xml",
):
    payload = io.BytesIO()
    parts = {
        **parts,
        "[Content_Types].xml": f"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
        <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
        <Default Extension="xml" ContentType="application/xml"/>
        <Override PartName="/{main}" ContentType="{content_type}"/></Types>""".replace(
            "</Types>",
            (
                '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                if main.startswith("xl/")
                else ""
            )
            + "</Types>",
        ),
        "_rels/.rels": f"""<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
        <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="{main}"/></Relationships>""",
    }
    with zipfile.ZipFile(payload, "w") as archive:
        for name, xml in parts.items():
            entry = zipfile.ZipInfo(name)
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, xml)
    return payload.getvalue()


def word(**extra):
    doc = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
      <w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>Field notes</w:t></w:r></w:p>
      <w:p><w:r><w:t>Orchard observations · 果园 · 観察記録</w:t></w:r></w:p>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Apricot</w:t></w:r></w:p></w:tc>
      <w:tc><w:p><w:r><w:t>East terrace</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
    </w:body></w:document>"""
    return package({"word/document.xml": doc, **extra})


def pdf(pages=2, encrypted=False, blank=False):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    writer.add_metadata({"/Title": "Orchard field guide"})
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for i in range(pages):
        page = writer.add_blank_page(612, 792)
        if blank:
            continue
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        content = DecodedStreamObject()
        line = (
            "Orchard map and spring planting plan."
            if not i
            else "Orchard irrigation starts on the east terrace."
        )
        content.set_data(f"BT /F1 14 Tf 54 690 Td ({line}) Tj ET".encode())
        page.replace_contents(content)
    if encrypted:
        writer.encrypt("sample")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def sheet():
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    parts = {
        "xl/workbook.xml": f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets><sheet name="East" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f"""<worksheet xmlns="{ns}"><sheetData><row r="1">
        <c r="A1" t="inlineStr"><is><t>Orchard trees · 果樹</t></is></c>
        <c r="B1"><v>12</v></c><c r="C1"><f>B1*2</f><v>24</v></c></row></sheetData></worksheet>""",
    }
    types = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    return package(parts, types + ".sheet.main+xml", "xl/workbook.xml")


def examples():
    return {
        "Field guide.pdf": pdf(),
        "Trees.xlsx": sheet(),
        "Plots.csv": b"Section,Name\nNorth,Orchard",
        "Observations.docx": word(),
        "Schedule.md": "# Planting calendar\n\nOrchard work starts in March.\n春季种植 · 春の作業".encode(),
        "Checklist.html": b"<title>Spring checklist</title><p>Orchard tools and seed trays are ready.</p>",
        "Notes.txt": "Orchard notes\n中文 · 日本語".encode(),
    }
