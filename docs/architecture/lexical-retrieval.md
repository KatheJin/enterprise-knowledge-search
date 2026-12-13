# Document-level PostgreSQL retrieval

Task 001D uses PostgreSQL 16 native full-text search. The service and index operator have no dependency on BEIR, Confluence or a particular source layout. Only the Windows harness selects benchmark identities, verifies archives and resolves evaluation data. The [workstation API](../local-api.md) now shares the same search service.

## Local use

Use the locked Python 3.12 environment, verified local Docker project and [existing benchmark identities](../static-ingestion.md). The project [development guide](../development.md) describes installation, resources and forward upgrades. Preserve the volume, original profile and bindings. The qualified machine already has two active generations. Search directly with the following commands.

```powershell
$python = '.\.venv\Scripts\python.exe'
$env:EKS_ENVIRONMENT = 'development'
& $python -m tools.search scifact --top-k 10
& $python -m tools.search confluence --top-k 5
```

Enter the query at the prompt to keep it out of shell history. The optional second positional argument supplies a query directly. Use `--language` for an exact stored language filter. Omit it to include unknown languages. For another page supply `--cursor` with the previous local token and repeat the same query, corpus, filters and size. Restart on a rejected cursor. Only the selected corpus reader is loaded. Treat the terminal and cursor as private. Results contain the actual nullable title, score, first 280 body characters, source locator, document and version IDs. An excerpt can omit the match. No generated text or invented title is used.

### First build or intentional rebuild

Only run builds when a generation is required. Every successful build creates a new retained generation, changes the pointer and invalidates old cursors. From an existing Task 001C installation check the resource budget, server identity, reserved ports and current revision before upgrading. Never reinitialize or reimport the already qualified corpus. Stop on any failed command.

```powershell
& $python -m alembic current
& $python -m alembic upgrade head
& $python -m alembic current
& $python -m tools.lexical_baseline build confluence
& $python -m tools.lexical_baseline build scifact
```

On a new installation follow the [ingestion procedure](../static-ingestion.md) before building. Keep the pinned files in the sibling directory `../enterprise-knowledge-search-data`. The CLI checks a local named pipe, the original project and port, the approved memory and disk reserves and the Alembic head. Execute one build or measurement at a time. No build job, retention daemon or external service runs in the background.

### Reproduce aggregate measurements

```powershell
& $python -m tools.lexical_baseline measure confluence
& $python -m tools.lexical_baseline measure scifact
```

The runner verifies the [manifest](../dataset-manifest.json) and archive safety, independently reconstructs the logical digest and requires the active count, digest and recipe to match. It checks the pinned generation during the run and the slot again at the end. Outputs under ignored `artifacts/lexical` include a private ranking file and an aggregate JSON report per invocation. Restrict filesystem access. Never attach per-query records to a PR. See the [SciFact protocol](../reports/scifact-fts.md) and [performance report](../reports/lexical-performance.md).

## Frozen recipe en-or-v1

- Use PostgreSQL `pg_catalog.english` for both field and query parsing. Its built-in dictionaries perform token-type selection, English stop-word removal and stemming. Pin PostgreSQL 16.16 for these measurements. Keep canonical Unicode, capitalization and unknown language metadata intact.
- [Build vectors](../../migrations/sql/0004_search.sql) with `setweight(to_tsvector(..., coalesce(title,'')), 'A')` concatenated with body weight D. Use [`ts_rank`](https://www.postgresql.org/docs/16/textsearch-controls.html#TEXTSEARCH-RANKING) with default D/C/B/A weights 0.1/0.2/0.4/1.0 and normalization 1, dividing by one plus the logarithm of document length. This recipe implements native lexical ranking. BM25 remains a separate future experiment.
- Parse at most 2,048 characters into a `tsvector`. Convert distinct analyzer-produced lexemes back to quoted single-token vectors and join the trusted representations with OR into a `tsquery`. This admits partial matches on long claims. Input never supplies a raw tsquery expression. Operators, phrases, negation and prefixes have no special syntax here. Ignore repeated query terms. Empty, punctuation-only and stop-word-only input yields an empty page after authorization. Reject NUL, invalid limits and oversized queries. No-match queries also return an empty page.
- A partial [GIN](https://www.postgresql.org/docs/16/textsearch-indexes.html) covers the posting vector for each generation. Match with `@@`. The planner can choose another path. The observed baseline did not demonstrate GIN acceleration. Keep the analyzer, field weights and parser together in a versioned recipe. Adding another language requires a compatible new recipe and serving path, independent of the canonical model.
- Sort by descending score, then ascending [logical tie key](index-lifecycle.md#logical-corpus-identity) under C collation, then document UUID for an exact key collision. One row per document per generation precedes the cut. Exact language and source UUID filters run before limiting. Unknown language is not inferred from the analyzer.

## Request and security contract

The [SearchService](../../eks/search.py) accepts a trusted identity, an explicit `Request(corpus, query, top_k, language, source)` and an optional cursor. It admits through `AuthorizationService` before calling the `RetrievalBackend` inside the same transaction. `PostgresFTS` binds typed parameters to the restricted database entry point. The current projection supplies candidates only. A final primary query rechecks live grants, membership, tombstones and the exact current revision before returning text or metadata. See [the disclosure boundary](../security/threat-model.md#lexical-search-disclosure).

Use a page size from 1 to 50. Request one extra eligible hit to determine whether a next page exists. A seek cursor binds the last score, tie key, document ID, generation, slot epoch and policy revision with an HMAC-SHA256 key derived from the reader's binding and exact tenant, principal, corpus, query, filters and limit. Signatures provide integrity only. A different reader, policy edit, detach, publication or rollback requires fresh admission or a new first page. Edits and tombstones may remove hits between pages. No cross-request read snapshot or stable total is promised. Authority failure yields no results and no stale fallback.

Run `python -m pytest -q tests/application/test_lexical.py tests/application/test_retrieval_metrics.py` after the standard resource checks for focused verification. See the [index lifecycle](index-lifecycle.md) for validation, concurrency and rollback.
