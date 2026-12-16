# Local search client

The client uses React and TypeScript compiled by esbuild. The application workflow installs the committed npm lock and builds the client before the Python suite. The browser gets a static bundle from the existing FastAPI origin. The checkout, credentials and reports are outside the mounted asset directory. No frontend development server or third-party asset host is required.

## Start on Windows

Use Node 22 or later with npm, the locked Python 3.12 environment and the [current local stack](development.md). Check port and resource reserves first. Run the install step on a clean checkout or after lock changes. The project uses no global npm installations.

```powershell
npm.cmd --prefix web ci --ignore-scripts --no-fund --no-audit
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe -m tools.pair
.\.venv\Scripts\python.exe -m eks --library
```

Open `http://127.0.0.1:8001/` on the configured port. Use the [local web key](local-api.md) in the private password field. Browser storage holds no application sessions. Reloading the page requires login again. Sign out before leaving a shared screen. Press `/` to focus search. Choose a corpus, use a suggested keyword or enter a query, and choose a page size. The optional English filter matches only explicit `en` metadata. Leave all languages selected for unknown-language records.

Refresh reloads grants and coverage. Changing corpus discards the results, pagination and detail state. Pages are retrieved again under live authorization, including previous pages. Opening a hit calls the current document endpoint and checks its version. The client renders plain text and treats missing titles explicitly. Scores are lexical rank values. The page time includes the browser round trip.

## Working with local documents

Use **Method** to select **Full text** or **BM25**. A library opens in full-text mode. BM25 is disabled until a current projection is available to the reader. Switching preserves the query, clears old hits and resets pagination. Scores are method-specific. Refresh after a publication or access change. The coverage and epoch in the corpus summary refer to FTS. See [independent publication commands](reports/scifact-bm25.md#reproduce-on-windows).

Follow the [knowledge base workflow](knowledge-base.md) for explicit operator startup, signing, uploads and publication. The ordinary reader can open extracted text, select a PDF page and download the matching original through an authenticated request. PDF selection counts Unicode code points in the stored body. React escapes all document text. No input markup is mounted. A temporary blob URL is revoked after the download begins.

## Task 001H verification

Run `python -m tools.browser_check` on the qualified Windows machine with Chrome installed and the service port free. The harness binds an exclusive local server, sends the dedicated web password through a private pipe to a temporary browser profile and closes both. No browser download is required. Keep any generated screenshots under ignored `artifacts/ui` until reviewed. Never capture real hits, private libraries or filled credentials for publication.

Chrome 159 verified failed and successful login, both real corpora, five results per page, document details, forward and backward pagination, empty results, refresh, sign-out and same-origin requests. Desktop 1440 × 900 and mobile 390 × 844 layouts passed the horizontal bounds checks. Type checking, bundling and five PostgreSQL HTTP tests passed locally.
