# Architecture overview

**[Accepted architecture](../adr/README.md).** Today the offline audit and [application foundation](../development.md) run independently. The HTTP process exposes health routes by default and an opt-in [workstation API](../local-api.md). The [local search CLI](lexical-retrieval.md) ranks readable documents. Answer generation depends on retrieval quality, stable evidence and authorization.

## Deployment and module boundaries

The Python package separates FastAPI and settings from the internal [canonical store](data-model.md). `eks.canonical` defines the domain inputs and v1 serialization. `eks.models` maps PostgreSQL 16 relations. `eks.services` coordinates document, corpus and import actions through `eks.authorization` and `eks.repository`. Database sessions and target checks live in `eks.database`. Alembic owns DDL, policy definitions and atomic write functions. A future worker will use its own role and pool. The diagram shows the target design, including the planned worker and the implemented [React/TypeScript client](../web-client.md).

```mermaid
flowchart TD
  A[Static files or remote sources] --> B[Connector]
  B --> C[Worker and canonical writer]
  C --> D[(Canonical versions and corpus membership)]
  D --> E[Generation builder]
  E --> F[(Search projections)]
  UI[Web UI] --> REST[REST adapter]
  REST --> S[Search and read services]
  MCP[MCP adapter] --> S
  G[RAG orchestrator] --> S
  S --> P[Authorization service]
  P --> L[(Current grants and live state)]
  S --> R[Retrieval adapters]
  R --> F
  S --> D
  V[Offline evaluator] --> S
  J[Judgments and split registry] --> V
```

Arrows indicate dependencies or data flow. The authorization service also gates worker actions and evidence reads. A search projection may identify candidates. Only the application services can release results.

| Boundary | Stable contract | What can change independently |
| --- | --- | --- |
| Source | A connector streams typed upserts or explicit deletes with a source instance, external ID, provenance and cursor. It owns authentication to the upstream source, parsing and retry semantics. | Static export, BEIR JSONL, later remote APIs |
| Dataset | A release pins inputs and optional judgments. Import maps source records into the [canonical model](data-model.md). Evaluation resolves external IDs separately. | Release, corpus composition, train and test labels |
| Storage engine | Repository, generation writer and retriever interfaces carry scoped identifiers, filters, version references and result scores. Transactions and backend capabilities are explicit. | PostgreSQL FTS and [BM25](bm25.md), potentially pgvector later |

The [static operator CLI](../static-ingestion.md) verifies pinned inputs, streams canonical events through the same transaction path for both formats and checks each live read. The current connectors offer upserts only. They have no database handles. The synchronous loop keeps committed events on failure and retries from the beginning. The search service runs synchronously. A background queue remains planned.

Neither REST, MCP, the web UI, search nor RAG parses a dataset filename or qrels row. A new connector must pass common identity, replay and deletion tests. A new retrieval backend must pass the same scope, version and denial tests or remain disabled. Keep the queue in PostgreSQL initially. Revisit independent services or infrastructure only after measuring a bottleneck.

## Phase 1.5 — Document Processing & Local Knowledge Base

Benchmark and knowledge base modes share canonical storage, authorization, indexing and retrieval. The [file adapter](file-processing.md) preserves versioned provenance and Unicode source spans. A [local operator](../knowledge-base.md) provisions one private workspace per tenant, accepts signed browser operations or an explicit CLI selection and publishes through the existing lifecycle. PostgreSQL commits originals and versions together. DocumentService rechecks each download against the live reader scope, current revision and digest. Scanned-document OCR, complex tables and image semantics remain open.

The static CLI has two fixed adapters and a 64 MiB per-input limit. Future shards need individual checksums, bounded streaming and an ordered release manifest. Sharding must preserve the logical source instance. Keep the 511,962-document EnterpriseRAG-Bench retrieval, performance and RAG goal behind the [resource ladder](../resource-budget.md). Apply [Benchmark Regression Evaluation](../../PLANS.md#benchmark-regression-evaluation) when adding connectors or user corpora. Freeze baseline corpora, experiment inputs and serving recipes independently of deployment growth.

## Language Agnostic Architecture

Language is a retrieval configuration choice. The [canonical model](data-model.md#language-and-unicode) accepts original Unicode text and optional language metadata. Query language and document language can differ. Neither selects a tenant, grants access, changes a document identity or changes corpus membership. A Chinese query and a Japanese query can target the same authorized English documents through the same search API.

Keep language support and component versions in retrieval configuration outside business logic. The configuration must describe each component independently.

| Component | Record for each experiment |
| --- | --- |
| Analyzer | Supported languages, normalization and stemming rules, dictionaries and revisions |
| Tokenizer | Segmentation or vocabulary revision, supported scripts and token limits |
| Embedding model | Query and document language coverage, encoder revision, preprocessing, vector dimensions and distance |
| Reranker | Supported query–document language pairs, model revision, input format and truncation policy |

Use an explicit, recorded fallback for unknown or mixed-language input. Keep original query text available to the retrieval pipeline. A fallback must preserve the authorized candidate scope and the request and response schema. Apply the same current authorization checks to every retrieval path, including retries. Tie derived artifacts to the [generation recipe](index-lifecycle.md#language-dependent-artifacts).

The first experiments use English queries and documents. [Phase 2B](../../PLANS.md#phase-2b--multilingual--cross-lingual-retrieval) will compare English-specific and multilingual models, then evaluate Chinese and Japanese queries over English documents. No retrieval model or language routing is deployed in Task 001A.

## Search contract

1. Resolve authenticated principal and tenant, check corpus access and validate the query, filters and bounded page size. Pin a serving generation per request. Bind cursors to tenant, corpus, principal, query fingerprint and generation. Reject stale cursors on switch.
2. Each retriever takes the same authorized scope and returns ranked candidates with document, version, optional chunk ID, method and score. Apply safe filters before selection where possible. Recheck current grants, membership, deletion and serving version in a batched primary read before fetching any text.
3. Aggregate passage hits per document and version, retaining evidence offsets. For a first chunk experiment use maximum chunk score per method. Keep the first FTS baseline at document level. For FTS break ties by the [logical identity hash](index-lifecycle.md#logical-corpus-identity) and finally by document UUID. Fuse ranked document lists only after deduplication.
4. Rerank a bounded authorized set if enabled. Recheck before response assembly, including snippets and counts. Refill within a fixed work budget after filtering or return a shorter page. Never expose rejected counts or unfiltered metadata. Subsequent pages repeat current authorization.
5. A direct read, a citation resolution and a tool call enter the same policy path. Evidence carries exact version and span. If evidence becomes unavailable, drop the affected claim or abstain. See [revocation limits](../security/threat-model.md).

## Retrieval experiments

| Stage | Contract and comparison |
| --- | --- |
| Keyword | Deterministic exact-term or phrase matching for diagnostics. Record tokenizer, language, case and field rules. |
| PostgreSQL FTS | Version the text search configuration, title/body weighting, `tsvector` generation, query parser and ranking function. [PostgreSQL ranking](https://www.postgresql.org/docs/current/textsearch-controls.html#TEXTSEARCH-RANKING) offers `ts_rank` and cover-density `ts_rank_cd`. Neither implements BM25. |
| BM25 | The [fixed scorer](bm25.md) pins the analyzer, document frequency statistics, average length, IDF variant, k1 and b per corpus generation. Manual calculations, live authorization and comparisons are covered by [Task 020A](../reports/scifact-bm25.md). |
| Vector | Pin embedding model revision, tokenizer, chunking, dimensions, normalization and distance. Establish exact search before measuring approximate-index recall and costs. |
| Hybrid | Start with reciprocal rank fusion over document ranks. Record candidate depths, rank constant and weights. Raw scores from different methods have different scales. |
| Reranking | Score authorized query–passage pairs within a bounded top set. Compare document quality, evidence quality and tail latency with the same candidate pool. |

## Evaluation contract

Keep query text and judgments outside ingestion. Resolve a judgment by release, source and external ID to one document. Reject ambiguous mappings or report ineligible questions under the [dataset rules](../datasets.md). Use an explicitly authorized evaluation principal and a fixed corpus. Measure permission-filtered scenarios separately, recording the eligible denominator.

For each run record the Git revision, runtime, hardware, release hashes, split and eligibility policy, corpus membership digest, generation, analyzer, chunker, models, parameters, seed, query count and tie rule. Preserve exact ranked IDs privately for replay. Publish reviewed aggregates.

Report macro Recall@10, MRR@10 and nDCG@10 at document level for queries with positive judgments. Recall counts distinct judged positives recovered over all positives. Reciprocal rank uses the first positive, zero if missing. Use logarithmic discount and exponential gain for nDCG relative to the ideal ranking. Record how unjudged results are treated, exclusions, per-method failures and p50/p95 latency. Failed queries stay in the denominator with zero credit. Document judgments cannot prove span support. Measure citation correctness against separate evidence labels or a reviewed sample.
