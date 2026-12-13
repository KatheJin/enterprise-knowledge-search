# Enterprise Knowledge Search Platform

**Under Active Development · Phase 1 — Static data ingestion**

This project aims to let people search across enterprise sources while respecting current access permissions. The first milestone is reproducible document retrieval. Generated answers and Model Context Protocol (MCP) tools will use the same retrieval and authorization services later.

## What runs today

The Python application exposes two loopback health endpoints. `GET /health/live` tests the process. `GET /health/ready` checks a scoped PostgreSQL 16 connection, project identity, role and migration revision. The foundation includes transactional sessions, Alembic, structured request logs and independent development and test databases. Search and document APIs are still planned.

Task 001B adds an internal [canonical store](docs/architecture/data-model.md) for exact source identities, immutable Unicode versions, corpus links and import observations. PostgreSQL enforces tenant keys and live access policies. The application services accept trusted internal identities. Synthetic integration tests provision only the test database. The [security decision](docs/adr/0005-canonical-persistence.md) is accepted for trusted local development.

Task 001C adds a [local static ingestion CLI](docs/static-ingestion.md) for the pinned Confluence sample and BEIR SciFact corpus. It verifies the source files, preserves their Unicode and provenance, commits one document at a time and verifies reads under live corpus grants. See the [Windows import report](docs/reports/static-ingestion.md) for measurements and recovery evidence.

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

## Planned platform

Further Phase 1 work covers corpus selection, PostgreSQL full-text search, a search API and a minimal web UI. BM25 experiments, vector retrieval, incremental updates, fine-grained permissions, RAG, MCP and scale tests have separate acceptance gates.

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
