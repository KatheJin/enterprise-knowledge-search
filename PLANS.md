# Delivery plan

Phase 0 architecture is approved. Task 001A passed [Windows qualification](docs/reports/windows-qualification.md) in [PR #2](https://github.com/KatheJin/enterprise-knowledge-search/pull/2). Task 001B passed architecture and security review for trusted local development. Task 001C was accepted in [PR #4](https://github.com/KatheJin/enterprise-knowledge-search/pull/4). Mark a gate complete only with a reproducible command, a reviewed result and a linked change.

## Phase 0 — Architecture & Feasibility

- Reproduce the [audit](docs/reports/dataset-audit.md) from [pinned inputs](docs/dataset-manifest.json). Reject broken archives, invalid records and unresolved SciFact references. Verify coverage with four synthetic cases.
- Explain data rights, split hygiene, identity, tenant boundaries, build recovery and resource limits. Keep public reports free of source text and private paths.
- Architecture approved on 2026-12-13 at [PR #1](https://github.com/KatheJin/enterprise-knowledge-search/pull/1) after [successful synthetic CI](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49106784327). The [decision register](docs/adr/README.md) records the reviewed revision.

## Phase 1 — Static Retrieval MVP

1. **Task 001A — engineering foundation.** [Setup and acceptance](docs/development.md) cover locked packages, loopback health, structured request logs, role isolation, guarded migrations and CI. [Windows verification](docs/reports/windows-qualification.md) includes recovery after interrupted first startup. Keep clean runner tests independent of workstation data. A worker process waits for an actual background job.
2. **Task 001B — canonical persistence.** The [physical model](docs/architecture/data-model.md) and internal services implement tenant-scoped identity, corpus membership, immutable versions, idempotent observations and live authorization. See [ADR 0005](docs/adr/0005-canonical-persistence.md), forced RLS, the local management boundary and [qualification results](docs/reports/canonical-persistence.md).
3. **Task 001C — static ingestion, accepted.** [Two bounded adapters](docs/static-ingestion.md) submit canonical events to the same writer. Inspect [Windows evidence](docs/reports/static-ingestion.md) for file integrity, interrupted import recovery, replay counts, authorized reads and measured costs. Evaluation questions and labels remain outside the corpus.
4. **Task 001D — PostgreSQL FTS, accepted in [PR #5](https://github.com/KatheJin/enterprise-knowledge-search/pull/5).** The [local search service](docs/architecture/lexical-retrieval.md) provides generation-scoped document retrieval with live permissions and signed pagination. Review the [quality baseline](docs/reports/scifact-fts.md) and [observed plans and costs](docs/reports/lexical-performance.md). The [GIN investigation](docs/reports/gin-plans.md) records the security and cost constraints. The same engine powers subsequent interfaces.

The Phase 1 exit criteria include end-to-end tests for both formats, repeatable ranking and ties, corpus switching, missing scope, cross-tenant denial, post-commit revocation and failed build isolation. CI migrates fresh databases and uses synthetic fixtures.

**Task 001E.** [Corpus selection and local management](docs/corpora.md) add live coverage, isolated workspaces and stable logical source keys.

**Task 001F.** [Operator qualification](docs/architecture/index-lifecycle.md#task-001f-operator-qualification) covers stale snapshot rejection, interruption review, publication and rollback.

**Task 001G.** The [authenticated local API](docs/local-api.md) reuses the reader assignments and live services. The default entry point remains health-only.

**Task 001H.** The [local React client](docs/web-client.md) serves authorized search and current document reads from one loopback origin.

**Task 001I.** [Windows MVP qualification](docs/reports/static-mvp.md) completed the static retrieval gate. The next phases require separate authorization.

## Phase 1.5 — Document Processing & Local Knowledge Base

Track original files, revisions, access policies, parser provenance, PDF page numbers and source positions. Require live access for each original-file read. Defer scanned-page OCR, complex table reconstruction and image semantics.

Benchmark Mode and Knowledge Base Mode share authorization, canonical storage, snapshots, indexing and retrieval. Separate corpora and access policies select data. The benchmark CLI handles two fixed sources with a 64 MiB limit per input. Introduce sharded manifests and streamed, bounded reads for larger releases. A logical source instance may span multiple physical files.

**Tasks 015A and 015B.** [Bounded file processing](docs/architecture/file-processing.md) supports text PDFs, DOCX, Markdown, HTML, TXT, CSV and XLSX. Use the common canonical pipeline for persistence.

**Tasks 015C and 015D.** [Private workspace ingestion and storage](docs/knowledge-base.md) use the common canonical, authorization and publication paths. Validate binary integrity and permission changes with PostgreSQL.

**Tasks 015E to 015G.** The [optional workspace companion](docs/local-api.md) accepts signed operator commands. The [qualification report](docs/reports/local-knowledge.md) records Chrome, PostgreSQL, original-file safety and the exact ranking comparison. Keep further retrieval changes behind the next review.

### Benchmark Regression Evaluation

Freeze benchmark inputs and digests, active generation, ranking configuration, access scope, query split, judgments, workload and measurement conditions. Test additions in independent corpora. Require unchanged baseline membership, recipe and exact ranked results on a fixed build. Compare latency and resource costs under controlled load. Report any drift separately. Preserve the full 511,962-document EnterpriseRAG-Bench retrieval, performance and RAG evaluation goal subject to rights, resource and coverage gates.

## Phase 2 — Retrieval Quality

**Task 020A accepted** in [PR #14](https://github.com/KatheJin/enterprise-knowledge-search/pull/14), merged as [0715682](https://github.com/KatheJin/enterprise-knowledge-search/commit/07156823e1912926ff632000e236a4ad2db86cd8). [BM25](docs/architecture/bm25.md) and default FTS use separate serving pointers, signed cursors, the same live reader checks and one local UI. [Windows measurements](docs/reports/scifact-bm25.md) cover both benchmark corpora, generated libraries, query plans, the frozen 807-query regression and the paired validation run. Architecture and the paired study passed review at `74e6552`. See the [cost study and regression references](docs/reports/bm25-qualification.md). Both main workflows passed. Preserve the frozen split, recipes and reports. [Vector feasibility](docs/reports/scifact-bm25.md#future-resource-planning) is planning only.

### Task 020B — Vector retrieval

1. **020B-1 and 020B-1A accepted** in [PR #15](https://github.com/KatheJin/enterprise-knowledge-search/pull/15). The owner approved the resource and input admission fixes at [5fc335b](https://github.com/KatheJin/enterprise-knowledge-search/commit/5fc335bd951a6dadd33939e1c39c9cbdb1b95445). Merge [74c8c5d](https://github.com/KatheJin/enterprise-knowledge-search/commit/74c8c5d332bb84d20dc011661c8eb214b0bd8beb) passed [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49797456977) and [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49797456932). Scope includes the [provider and BGE ONNX CPU adapter](docs/architecture/embedding.md), manifest and dependency checks, NumPy exact reference, Windows guard, [synthetic measurements and local aggregate recording and recomputation](docs/reports/embedding-cpu.md). The guarded smoke check passed. Direct cross-revision native vector comparison remains deferred after a resource stop. Synthetic rates do not predict SciFact performance. No model serves product search. Follow up at low priority on completeness, finiteness and cumulative extrema monotonicity across recorded resource fields.
2. **020B-2A · Accepted** in [PR #16](https://github.com/KatheJin/enterprise-knowledge-search/pull/16). See the [component and resource assessment](docs/reports/pgvector-feasibility.md) and [synthetic lab protocol](docs/architecture/pgvector-lab.md).
3. **020B-2B · Windows Stage A passed, run stopped.** The [100-document trial](docs/reports/pgvector-exact.md) stopped at the resource gate before Stage B. The owner authorized synthetic tenants only in the verified `eks_vector_lab`. The application provisioner remains restricted to `eks_test`. Preserve the stopped lab, volume, credentials and partial records. Keep application credentials, production data, models and benchmarks outside the lab.
4. **020B-2C · Windows Hardware Qualification PENDING.** [Admission was deferred](docs/reports/pgvector-resume.md). A separately authorized Windows run still requires stable headroom and both stages on the verified retained instance. Linux exercised the live reader/publisher barrier and competing publishers. Windows measurements remain independent and do not block [PR #17](https://github.com/KatheJin/enterprise-knowledge-search/pull/17).
5. **020B-2D.2.1 · Offline fixes accepted.** Shared prefix audit, live preparation gate and Engine version checks were reviewed at [105f735](https://github.com/KatheJin/enterprise-knowledge-search/commit/105f7358466271c08d84177c65a18dda9014edad).
6. **020B-2D.3B · Hosted preflight accepted.** [Reviewed preflight evidence](docs/reports/pgvector-preflight.md) covers the isolated client and math setup, input digests, resource window and final authorization. Preserve the original preflight label and its consumed authorization.
7. **020B-2D.4 · Linux Functional Qualification PASS.** The [accepted report](docs/reports/pgvector-functional.md) records the 2026-12-19 [run](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50496522878) at [95a66c2](https://github.com/KatheJin/enterprise-knowledge-search/commit/95a66c2f6bd29bb05ed63cfa4742b306884dc0de). Both synthetic stages passed on one fresh lab. Both [one-time authorizations](docs/architecture/pgvector-linux-ci.md#functional-authorization) are spent.
8. **020B-3 · Proposed SciFact baseline.** One document, one vector. Requires a separately reviewed data boundary and resource approval.
9. **020B-4 · Proposed long-document experiments.** Compare chunking strategies and document-level aggregation under the frozen evaluation rules.
10. **020B-5 · Proposed product integration.** Integrate through the formal Authorization Service, Search Service, REST API and web client after review.

Establish the English query to English document baseline first. Implement separate BM25 and vector experiments, then hybrid fusion and reranking. Compare each with the frozen FTS baseline using [the same evaluation contract](docs/architecture/overview.md). Group identical train texts, exclude test collisions, freeze validation and document every parameter. Exit with reproducible document-level metrics, latency and resource measurements, error analysis and a recorded adopt/defer decision for each approach. Reserve test for a predeclared final comparison.

### Task 022 · Private passage search and grounded answers

The [workbench preview](docs/architecture/vector-answers.md) adds a bounded in-memory projection, optional local embeddings, BM25 fusion, extractive quotes and single-turn RAG. Keep the default lexical profiles and all benchmark gates independent. Verify database visibility, browser behavior, real provider compatibility, resource cost, answer quality and offline deployment separately. Phase 5 and MCP acceptance remain open.

### Task 023 · Integrated workbench review

The [generated demonstration and evidence](docs/reports/vector-workbench.md) join the Task 021 operator and Task 022 passage interface. Review the forward guard function, signed command changes, multi-page evidence and hosted test results together. Keep the bounded PostgreSQL prototype isolated. Real models, semantic quality, retained database upgrades, hardware qualification and production vector storage remain independent gates.

### Tasks 024 and 025 · Comparison, verification and saved passages

The [review build](docs/reports/retrieval-workbench.md) adds paired rankings, checked citations, generated-only replay and a grouped evaluation. The [saved passage preview](docs/architecture/saved-passages.md) uses forward revision `0011_saved`, signed batches and current eligible exact search. Its operator switch defaults off. Require independent review of the migration, storage cost and deployment before enabling it on retained data. Synthetic quality and file timings cannot establish provider quality or large-database capacity. The original benchmark, hardware and model gates remain independent.

## Phase 2B — Multilingual & Cross-lingual Retrieval

Follow the [language-agnostic architecture](docs/architecture/overview.md#language-agnostic-architecture). This is future retrieval work. The core model must preserve original Unicode and allow unknown language from its first implementation.

1. Freeze the English baseline, including corpus snapshot, judgments, access scope, workload and hardware. Predeclare acceptable English quality, latency and resource changes before comparing models.
2. Compare English-specific and multilingual embedding models and rerankers on the same English queries. Vary one component at a time. Record the language coverage, revision and settings of each analyzer, tokenizer, embedding model and reranker.
3. Evaluate Chinese and Japanese queries against the same English corpus. Use reviewed, equivalent intents with verified relevance labels. Group all language variants of an intent in the same split. Report English, Chinese and Japanese results separately, alongside failure cases for unknown and mixed languages.

Exit with a reproducible comparison of Recall@10, MRR@10, nDCG@10, p50/p95 latency, index size, peak RAM and VRAM by language pair. Verify unchanged document IDs, corpus membership, authorization decisions, evidence spans and API compatibility. Retain the English configuration if any regression exceeds its agreed budget. Record the adoption decision and rollback path.

## Phase 3 — Data Lifecycle

Add a dynamic GitHub connector with scoped read access, durable cursors, retry limits, reconciliation, versioning and tombstones. Exit after simulating replay, out-of-order events, interrupted imports, concurrent activation and rollback. The resulting live document set must match a clean rebuild. Failed or partial scans must never imply deletion.

## Phase 4 — Enterprise Security

Extend basic tenant and corpus grants to RBAC, group membership and document ACLs. Exercise real database roles, RLS, pooled connections, cached candidates and historical reads with the [denial matrix](docs/security/threat-model.md). Exit with no observed unauthorized output after a committed revocation across supported surfaces and documented in-flight limits.

## Phase 5 — RAG & MCP

Compose answers only from authorized evidence. Verify each citation against its version and span. Test abstention, deleted evidence, prompt injection and mid-stream revocation. Exit with protocol tests using a real MCP client and server, covering initialization, tool discovery, invocation, input validation, cancellation and denied access. Verify parity with the API on the same fixtures.

## Phase 6 — Scale & Production Engineering

Follow the [resource ladder](docs/resource-budget.md). Record ingest throughput, build cost, tail latency, quality and recovery on the same release and machine profile. Add monitoring, backup/restore drills and failure runbooks. Exit with a reproducible capacity envelope, including the first limiting resource and any unattempted tiers. A 500,000-document run is a target subject to earlier gates.

## Task 026 review checkpoint

The [workbench verification notes](docs/reports/workbench-026.md) separate synthetic evidence quality, file costs, temporary database acceptance and pending integrations. The reader now has three interface languages, separate [file history permissions](docs/architecture/file-history.md), explicit saved task recovery and an opt-in [local tool protocol](docs/architecture/mcp-reader.md). Closed-page delegation remains isolated. Keep real-model quality, hardware approval and third-party interoperability independent of this engineering review.
