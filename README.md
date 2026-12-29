# Enterprise Knowledge Search Platform

**Accepted retrieval methods · PostgreSQL full-text search and BM25**

Search authorized documents in a local React workspace, through the REST API or from the command line. PostgreSQL checks live access and document versions for each page. The [Windows qualification](docs/reports/static-mvp.md) covers 5,372 documents and reproduces 807 frozen SciFact rankings.

Create a private knowledge base, import local files, publish a search index and open matching pages. The [Phase 1.5 qualification](docs/reports/local-knowledge.md) covers seven formats, original bytes, authorization and benchmark integrity.

**Private library preview.** Open [Vector & answers](docs/architecture/vector-answers.md) to rank passages, optionally combine them with BM25, and jump to an exact quote. TF-IDF and quote extraction work without a model. Semantic retrieval and single-turn RAG require separately configured local models. Their real-world quality is unmeasured.

Choose **Full text** (default) or **BM25** for a corpus with a current BM25 publication. In the [Windows comparison](docs/reports/scifact-bm25.md), BM25 reached validation Recall@10 of **0.751423** against **0.588313** for FTS. The 807 frozen FTS rankings matched exactly. All 300 Test queries remain held out. The [review follow-up](docs/reports/bm25-qualification.md) records the independent BM25 reference and separates coverage checks, ranking and service latency.

Task 020B-1 adds an [isolated CPU embedding experiment](docs/architecture/embedding.md) with [synthetic qualification results](docs/reports/embedding-cpu.md). It runs outside the web application. No model is needed to use search. See the [separate setup](docs/development.md#isolated-embedding-experiment) for the local experiment.

![BM25 results from generated Orchard Atlas files](docs/screenshots/orchard-bm25.png)

[Sign-in screen](docs/screenshots/signin.png) · [Mobile view](docs/screenshots/mobile.png) · [Web client guide](docs/web-client.md) · [API contract](docs/local-api.md)

For personal documents, follow the [private workspace guide](docs/knowledge-base.md). Check [format limits](docs/architecture/file-processing.md) before selecting files. See [import results](docs/screenshots/import.png) and a [PDF page](docs/screenshots/page.png).

## Start the local workspace

On the qualified Windows checkout, use the existing virtual environment, local credentials, healthy project PostgreSQL and built web client. Check [available resources](docs/resource-budget.md) and confirm the configured API port is free. From the repository root run the following commands.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m eks --status --library
& $python -m tools.workbench serve
```

The [status check](docs/development.md#startup-feedback) starts no listener. Wait for **Ready at** after the HTTP probe succeeds. Open `http://127.0.0.1:8001/` after your own server starts. Use the configured port if different. Enter the private web key from `.eks-bindings/web_login`. Choose **Manage files** and unlock with the separate key in `.eks-bindings/web_operator`. Create or select a knowledge base, import files and review errors before **Build and publish**. Try a keyword and open a result. Keep keys out of command lines and logs. Stop the server with Ctrl+C. For reader-only startup use `python -m eks --library`.

For a fresh personal library, complete [Python and PostgreSQL setup](docs/development.md) through the latest migration. No dataset is required. Install the npm lock with Node 22 or later, build and pair each key once. Rebuild after frontend updates. To qualify the optional benchmarks separately, see [static ingestion](docs/static-ingestion.md) and [first index publication](docs/architecture/lexical-retrieval.md#first-build-or-intentional-rebuild). Never repeat provisioning on an already qualified corpus.

```powershell
npm.cmd --prefix web ci --ignore-scripts --no-audit --no-fund
npm.cmd --prefix web run build
& $python -m tools.pair
& $python -m tools.workbench pair
```

## Architecture

```mermaid
flowchart LR
  Files[Verified static inputs] --> Adapters[Two connectors] --> Write[Canonical write service]
  Local[Selected local files] --> Intake[Bounded file adapter and isolated parsers]
  Intake --> Write
  Write --> Store[(PostgreSQL 16 with forced RLS)]
  Store --- Originals[Original bytes bound to versions and observations]
  Store --> Build[Snapshot and index operator]
  Build --> Index[(Active FTS generation)]
  Build --> Snapshot[Published immutable snapshot]
  Snapshot --> BM25[(Independent BM25 generation)]
  React[React and TypeScript] --> API[FastAPI loopback and web login]
  API -->|Signed command over a private pipe| Operator[Optional local companion]
  Operator -->|Import-only binding| Intake
  Operator -->|Private workspace| Build
  API --> Library[Authorized corpus selection]
  Library --> Services[Search and document services]
  CLI[Local CLI] --> Services
  Eval[Private evaluator] --> Services
  Services --> Auth[Live authorization]
  Auth --> Store
  Services --> Index
  Services --> BM25
  Services --> Store
```

## Limits of this release

- One trusted local reader profile uses short-lived sessions. Production authentication, remote hosting and multi-user administration remain open.
- The two fixed benchmark adapters accept up to 64 MiB per input. Personal files have a 4 MiB limit each and 32 MiB per selection. PDF requires extractable text. No OCR, formula execution, folder watching or automatic deletion.
- English document-level FTS uses `ts_rank`. The [GIN investigation](docs/reports/gin-plans.md) found a scan under the current security predicate. No large-scale latency claim follows from this sample.
- BM25 accepts up to 10,000 documents, 200,000 terms and two million postings per generation. Changes to membership or current versions require fresh BM25 publication. Compare scores only within a single query and method.
- Index operations are explicit. Retained generations consume storage. A stale generation can temporarily omit changed documents. Rollback cannot restore access.
- Generated answers are off by default. The optional local model service must be managed separately. The application keeps no conversation history.

## What runs today

The Python application exposes two loopback health endpoints. `GET /health/live` tests the process. `GET /health/ready` checks a scoped PostgreSQL 16 connection, project identity, role and migration revision. The foundation includes transactional sessions, Alembic, structured request logs and independent development and test databases. The [local search API](docs/local-api.md) requires explicit startup and a separate web login.

Task 001B adds an internal [canonical store](docs/architecture/data-model.md) for exact source identities, immutable Unicode versions, corpus links and import observations. PostgreSQL enforces tenant keys and live access policies. The application services accept trusted internal identities. Synthetic integration tests provision only the test database. The [security decision](docs/adr/0005-canonical-persistence.md) is accepted for trusted local development.

Task 001C adds a [local static ingestion CLI](docs/static-ingestion.md) for the pinned Confluence sample and BEIR SciFact corpus. It verifies the source files, preserves their Unicode and provenance, commits one document at a time and verifies reads under live corpus grants. See the [Windows import report](docs/reports/static-ingestion.md) for measurements and recovery evidence.

Task 001D adds a [local search CLI](docs/architecture/lexical-retrieval.md) with authorized, paginated document hits over immutable corpus snapshots. See [SciFact quality](docs/reports/scifact-fts.md) and [Windows index and query measurements](docs/reports/lexical-performance.md). Search output is private. Default startup exposes health checks only.

On a qualified workstation with the active generations, run either command from the project root and enter search terms at the prompt.

```powershell
.\.venv\Scripts\python.exe -m tools.search scifact --top-k 10
.\.venv\Scripts\python.exe -m tools.search confluence --top-k 5
```

See the [developer setup and verification guide](docs/development.md) for the locked environment, Windows resource checks and upgrades. A clean checkout can run the offline subset with Python 3.12.

```powershell
python -m venv .venv  # Only when the project environment does not yet exist
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r requirements.lock
.\.venv\Scripts\python.exe -m pytest -q -m "not postgres"
```

## Offline dataset audit

A read-only Python 3.12 audit checks three local files against a [dataset manifest](docs/dataset-manifest.json). It verifies archive integrity, measures text quality, checks relevance labels and reports overlap between evaluation splits. The repository includes synthetic tests and [aggregate results](docs/reports/dataset-audit.md). No datasets are bundled.

Only **1 of 500** EnterpriseRAG-Bench questions has all its labeled documents in the 189-document slice. Treat it as an ingestion sample. BEIR SciFact has complete references, but train and test share two exact query texts. See the [evaluation rules](docs/datasets.md) before using either dataset.

### Run the audit

From the repository root with Python 3.12 on your path, run the synthetic suite without external data, services or third-party packages.

```powershell
python -m unittest discover -s tests -v
```

If you have the [three pinned inputs](docs/datasets.md) in a separate sibling directory, run the audit with a separate output directory.

```powershell
python -m tools.dataset_audit --data-dir ../enterprise-knowledge-search-data --output-dir artifacts/audit
```

Open `dataset-audit.md` or consume `dataset-audit.json` in that directory. An exit code of 1 indicates failed checks. A passing audit establishes integrity within the documented checks. It says nothing about search quality.

## Select a retrieval profile

The CLI, REST API and browser share [the BM25 retrieval profile](docs/architecture/bm25.md), live reader authorization and cursor checks. Existing installations should stay on the qualified main branch until review. This branch requires forward revision `0008_bm25`.

Use an existing current snapshot. Set `$corpus` to a verified local corpus UUID, `scifact` or `confluence`. Inspect status before building and keep identifiers and hit output private. The two benchmark profiles were already published on the qualification machine.

```powershell
& $python -m tools.corpora list
$corpus = 'scifact'
& $python -m tools.bm25 $corpus status
# First publication only, after verifying scope and resources
# & $python -m tools.bm25 $corpus build
& $python -m tools.search $corpus --profile bm25-en-v1
& $python -m tools.search $corpus --profile fts-en-or-v1
```

For a changed library publish FTS first, then deliberately request `tools.bm25 $corpus build --new-generation` with the same interpreter. The [comparison and reproduction guide](docs/reports/scifact-bm25.md) covers independent measurements and startup checks. Vector retrieval, incremental updates, fine-grained permissions, RAG, MCP and scale tests have separate [acceptance gates](PLANS.md). Future evaluation retains the full 511,962-document EnterpriseRAG-Bench goal.

The [language-agnostic design](docs/architecture/overview.md#language-agnostic-architecture) calls for preserving original Unicode and allowing unknown document language. Phase 2B will compare English-specific and multilingual retrieval, including Chinese and Japanese queries over English documents, after establishing an English baseline.

| To review | Start here |
| --- | --- |
| Milestones and next task | [Roadmap](PLANS.md) |
| Application verification | [Foundation on Windows](docs/reports/windows-qualification.md) · [Canonical persistence](docs/reports/canonical-persistence.md) |
| Boundaries and ranking | [Architecture](docs/architecture/overview.md) |
| Identity and rollback | [Data model](docs/architecture/data-model.md) · [Index lifecycle](docs/architecture/index-lifecycle.md) |
| Access and revocation | [Threat model](docs/security/threat-model.md) |
| Evidence and constraints | [JSON report](docs/reports/dataset-audit.json) · [Resource budget](docs/resource-budget.md) |
| Design rationale and contributions | [Decision records](docs/adr/README.md) · [Working agreements](AGENTS.md) |
