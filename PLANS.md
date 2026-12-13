# Delivery plan

Phase 0 architecture is approved. Task 001A delivers the application foundation for review. Mark a gate complete only with a reproducible command, a reviewed result and a linked change.

## Phase 0 — Architecture & Feasibility

- Reproduce the [audit](docs/reports/dataset-audit.md) from [pinned inputs](docs/dataset-manifest.json). Reject broken archives, invalid records and unresolved SciFact references. Verify coverage with four synthetic cases.
- Explain data rights, split hygiene, identity, tenant boundaries, build recovery and resource limits. Keep public reports free of source text and private paths.
- Architecture approved on 2026-12-13 at [PR #1](https://github.com/KatheJin/enterprise-knowledge-search/pull/1) after [successful synthetic CI](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49106784327). The [decision register](docs/adr/README.md) records the reviewed revision.

## Phase 1 — Static Retrieval MVP

1. **Task 001A — engineering foundation.** [Setup and acceptance](docs/development.md) cover locked packages, loopback health, structured request logs, role isolation, guarded migrations and CI. Require fresh runner integration tests, clean checkout setup and a separate Windows startup check within the resource budget. Record any deferred workstation checks. A worker process waits for an actual background job.
2. **Task 001B — canonical persistence.** Introduce tenant-scoped keys, current authorization and denial tests at the first domain read and write. Define source identity, corpus membership, immutable versions and replay behavior with synthetic fixtures. Then add the Confluence and BEIR connectors in a separate increment. Preserve external IDs and provenance. Replaying either import must create no duplicate identities or versions. Exclude questions and qrels from searchable content.
3. Build a PostgreSQL FTS generation and surface paginated document hits via FastAPI and a minimal React/TypeScript UI. Support explicit corpus switching and authorized reads.

Exit with end-to-end tests for both formats, repeatable ranking and ties, corpus switching, missing scope, cross-tenant denial, post-commit revocation and failed build isolation. A fresh database must migrate and load synthetic fixtures in CI.

## Phase 2 — Retrieval Quality

Implement separate BM25 and vector experiments, then hybrid fusion and reranking. Compare each with the frozen FTS baseline using [the same evaluation contract](docs/architecture/overview.md). Group identical train texts, exclude test collisions, freeze validation and document every parameter. Exit with reproducible document-level metrics, latency and resource measurements, error analysis and a recorded adopt/defer decision for each approach. Reserve test for a predeclared final comparison.

## Phase 3 — Data Lifecycle

Add a dynamic GitHub connector with scoped read access, durable cursors, retry limits, reconciliation, versioning and tombstones. Exit after simulating replay, out-of-order events, interrupted imports, concurrent activation and rollback. The resulting live document set must match a clean rebuild. Failed or partial scans must never imply deletion.

## Phase 4 — Enterprise Security

Extend basic tenant and corpus grants to RBAC, group membership and document ACLs. Exercise real database roles, RLS, pooled connections, cached candidates and historical reads with the [denial matrix](docs/security/threat-model.md). Exit with no observed unauthorized output after a committed revocation across supported surfaces and documented in-flight limits.

## Phase 5 — RAG & MCP

Compose answers only from authorized evidence. Verify each citation against its version and span. Test abstention, deleted evidence, prompt injection and mid-stream revocation. Exit with protocol tests using a real MCP client and server, covering initialization, tool discovery, invocation, input validation, cancellation and denied access. Verify parity with the API on the same fixtures.

## Phase 6 — Scale & Production Engineering

Follow the [resource ladder](docs/resource-budget.md). Record ingest throughput, build cost, tail latency, quality and recovery on the same release and machine profile. Add monitoring, backup/restore drills and failure runbooks. Exit with a reproducible capacity envelope, including the first limiting resource and any unattempted tiers. A 500,000-document run is a target subject to earlier gates.
