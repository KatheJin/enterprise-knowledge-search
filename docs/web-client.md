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

Use **Method** to select **Full text** or **BM25**. A library opens in full-text mode. BM25 is disabled until a current projection is available to the reader. Switching preserves the query, clears old hits and resets pagination. Scores are method-specific. Refresh after a publication or access change. The FTS and BM25 cards use independent serving epochs. The signed [workbench](knowledge-base.md) can publish either method.

Follow the [knowledge base workflow](knowledge-base.md) for explicit operator startup, signing, uploads and publication. The ordinary reader can open extracted text, select a PDF page and download the matching original through an authenticated request. PDF selection counts Unicode code points in the stored body. React escapes all document text. No input markup is mounted. A temporary blob URL is revoked after the download begins.

## Workbench acceptance

Build the locked client and run `node web/workbench-check.mjs` with the existing Chrome installation. Playwright routes synthetic requests in an isolated browser context. It exercises queue cancellation, unknown outcomes, selection and focus, failed publication, late responses, narrow layouts and expiry. This mode never connects to a database. Optional screenshots under an ignored local directory require `EKS_SYNTHETIC_SCREENSHOTS` and exclude login fields.

The disposable Application runner can also run [the live check](../tests/application/test_workbench_browser.py) with temporary credentials, a fresh test-only workspace and a separate operator process. It uses a loopback socket and the test database, exercises seven generated formats, rejects a damaged PDF, verifies both publications, checks second-page navigation and download bytes, updates, removes and signs in again. A missing sandboxed Chrome is reported as a skip. Only the live check establishes browser-to-PostgreSQL behavior.

Private search adds one bounded context window per hit. The server checks current visibility again for the returned versions in one batch. It looks for up to 16 distinct literal candidates of at most 64 code points, omitting analyzed stop words. Stemming or normalization can produce a ranked hit without a literal match. In that case use the ordinary excerpt. Only a complete span within one known physical page qualifies for automatic PDF navigation. The reader uses code points for stored offsets and escapes markup. Its own literal search is case-insensitive and does not span page boundaries. A committed revocation blocks subsequent requests. Text already delivered to an open view cannot be recalled.

## Task 001H verification

Run `python -m tools.browser_check` on the qualified Windows machine with Chrome installed and the service port free. The harness binds an exclusive local server, sends the dedicated web password through a private pipe to a temporary browser profile and closes both. No browser download is required. Keep any generated screenshots under ignored `artifacts/ui` until reviewed. Never capture real hits, private libraries or filled credentials for publication.

Chrome 159 verified failed and successful login, both real corpora, five results per page, document details, forward and backward pagination, empty results, refresh, sign-out and same-origin requests. Desktop 1440 × 900 and mobile 390 × 844 layouts passed the horizontal bounds checks. Type checking, bundling and five PostgreSQL HTTP tests passed locally.
