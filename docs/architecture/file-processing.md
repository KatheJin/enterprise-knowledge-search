# Local file processing contract

The [input adapter](../../eks/file_input.py) accepts an explicitly chosen relative name and bytes. An [isolated parser](../../eks/extract.py) receives only an extension and the bytes on stdin. It returns a title if supported, Unicode text, versioned parser name and ordered source positions. It has no database, identity, host-path or networking interface. The parent supplies the tenant-local source instance, corpus and release. It converts the result to the existing [CanonicalInput](../../eks/canonical.py).

The logical source namespace belongs to a workspace and outlives physical batches. Document identity is the source instance plus a relative path key in NFC with Unicode case folding. Paths use forward slashes. Keep the submitted spelling as the locator. Reject absolute paths, empty or dot segments, backslashes, controls, Windows reserved names and alternate streams. Never construct an output path from a submitted locator. A rename to a different logical key creates a separate document. Equal bytes at different keys remain independent. No absence implies deletion.

Hash the original bytes with SHA-256. Include that digest in version metadata as well as on the observation, so even a binary-only change can produce a new revision. The unchanged v1 content hash covers the derived title and body. Keep parser revision, positions and digest separate from text. Positions are zero-based, half-open Unicode code point spans into the extracted body, with one-based source numbers. They are not byte offsets or glyph coordinates. Language remains unknown. The shared English retrieval recipe provides no cross-language guarantee.

## Supported inputs

| Format | Preserved text and position | Deliberate limits |
| --- | --- | --- |
| PDF | Metadata title and exact extracted text per physical page, including empty pages. Join with two line feeds. | Strict reader, 100 pages. Reject encrypted, malformed or entirely textless files. OCR, layout reconstruction and reliable reading order for complex tables are unavailable. No script execution, rendering or resource fetching. |
| DOCX | Body paragraphs, title or heading style, basic top-level table cell text and paragraph ordinals. | Standard transitional WordprocessingML. No physical page numbers, floating objects, headers, nested table fidelity or field evaluation. |
| Markdown / TXT | Strict UTF-8 with optional BOM. Preserve text and line endings. First level-one hash heading may supply a Markdown title. | Keep markup as text. No embedded resource loading. |
| HTML | Character data, source line and basic block boundaries. Use title or H1. | Strip markup and skip script, style and embedded object content. No browser execution, network fetch or CSS layout. Render text only. |
| CSV | UTF-8, comma delimiter, quoted fields, one-based logical records, tab-separated values. | 256 columns, no type inference or evaluation. |
| XLSX | Up to 32 visible standard worksheets, sheet label, row, cell addresses, shared and inline strings and stored values. | 256 cells per row. Omit hidden sheets. Cached formula values may be stale. Never calculate formulas, follow external targets or reconstruct formatted dates. |

## Dependency and resource review

Reviewed on 2026-12-14. [pypdf 7.3.1](https://pypi.org/project/pypdf/7.3.1/) is a pure Python BSD-3-Clause release published December 8 with Python 3.12 support. Only the base wheel is installed. Its [security limits](https://pypdf.readthedocs.io/en/stable/user/security.html) are tightened for decoded streams and page traversal. [defusedxml 0.7.1](https://pypi.org/project/defusedxml/0.7.1/) uses the PSF license. The latest stable release dates to 2021, so monitor maintenance and interpreter XML updates. Both universal wheels were tested on CPython 3.12.2 and pinned by SHA-256. Reject DTDs, entities and external references in parsed Office parts. See [Python XML security](https://docs.python.org/3.12/library/xml.html). The standard library handles ZIP, CSV and [HTML events](https://docs.python.org/3.12/library/html.parser.html). No office automation, model or OCR dependencies are required.

Enforce 4 MiB input, 500,000 body characters and 10,000 positions per file. Check ZIP entry paths, case collisions, links, compression method, 512 entries, 4 MiB per entry, 16 MiB total expanded and 150 to 1 compression. Never extract to disk. Reject embedded binaries, macros and external non-hyperlink relationships. The filename and package checks are not antivirus scanning. Preserve originals only behind access control.

Each production parse runs in a new Python isolated-mode process with a filtered environment, a 15-second timeout and a 256 MiB Windows process memory limit or Linux address-space limit. Parser errors return bounded codes. This resource boundary does not replace OS sandboxing. Use only trusted local inputs. The Windows core suite first passed 27 cases, then the seven-format, authorization and HTTP subset passed 43 tests. [Synthetic examples](../../tools/sample_docs.py) contain no external files.
