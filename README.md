# Enterprise Knowledge Search Platform

**Under Active Development · Phase 0 — Architecture & Feasibility**

This project aims to let people search across enterprise sources while respecting current access permissions. The first milestone is reproducible document retrieval. Generated answers and Model Context Protocol (MCP) tools will use the same retrieval and authorization services later.

## What runs today

A read-only Python 3.12 audit checks three local files against a [dataset manifest](docs/dataset-manifest.json). It verifies archive integrity, measures text quality, checks relevance labels and reports overlap between evaluation splits. The repository includes synthetic tests and [aggregate results](docs/reports/dataset-audit.md). No datasets are bundled.

Only **1 of 500** EnterpriseRAG-Bench questions has all its labeled documents in the 189-document slice. Treat it as an ingestion sample. BEIR SciFact has complete references, but train and test share two exact query texts. See the [evaluation rules](docs/datasets.md) before using either dataset.

## Run locally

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

Phase 1 targets two static connectors, a canonical document model, tenant isolation, corpus selection, PostgreSQL full-text search, a search API and a minimal web UI. None of these services is available yet. BM25 experiments, vector retrieval, incremental updates, fine-grained permissions, RAG, MCP and scale tests have separate acceptance gates.

| To review | Start here |
| --- | --- |
| Milestones and next task | [Roadmap](PLANS.md) |
| Boundaries and ranking | [Architecture](docs/architecture/overview.md) |
| Identity and rollback | [Data model](docs/architecture/data-model.md) · [Index lifecycle](docs/architecture/index-lifecycle.md) |
| Access and revocation | [Threat model](docs/security/threat-model.md) |
| Evidence and constraints | [JSON report](docs/reports/dataset-audit.json) · [Resource budget](docs/resource-budget.md) |
| Design rationale and contributions | [Decision records](docs/adr/README.md) · [Working agreements](AGENTS.md) |
