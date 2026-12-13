# Index lifecycle and recovery

A **dataset release** identifies input artifacts. A **document version** identifies a content and metadata revision. An **index generation** binds a corpus snapshot to an indexing recipe and build attempt. Re-embedding the same snapshot produces another generation. A release can also change judgments without changing any searchable version.

## Language-dependent artifacts

Pin the language policy and versions of the analyzer, tokenizer and document encoder in the build recipe. A change that affects stored terms, chunk boundaries or vectors requires a compatible new generation. Verify the query encoder against the document encoder and vector space before serving. Matching vector dimensions alone cannot establish compatibility.

Record query-only routing and reranker changes in the serving configuration and evaluation run. A change confined to reranking can reuse compatible index artifacts. Keep the previous English configuration and its generation available for rollback during [Phase 2B](../../PLANS.md#phase-2b--multilingual--cross-lingual-retrieval). Every switch preserves canonical identities and applies current authorization and deletion checks.

## State machine

| From | Event and checks | Outcome |
| --- | --- | --- |
| Planned | Capture immutable snapshot, version set, source watermarks and recipe | Building under a new generation ID |
| Building | Worker writes isolated batches and commits progress | Validating after every expected batch completes |
| Building or validating | Corruption, exhausted retry budget, incomplete inputs or inconsistent counts | Failed with a redacted error and checkpoint. Existing serving pointer stays intact. |
| Validating | Check tenant and corpus boundaries, ID coverage, version digests, index compatibility, smoke queries and denial tests | Ready, still invisible to traffic |
| Ready | Lock the serving pointer and compare expected predecessor and build watermark in one transaction | Active, previous generation retired, activation logged |
| Retired | Revalidate retained structures, live visibility and compatibility, then explicitly approve rollback | Ready for a guarded switch |
| Failed or retired | Verify retention, rollback window, in-flight leases, references and cleanup scope | Purged with a retained audit record |

A generation is immutable once ready. Publish lexical and vector artifacts together under one pointer when a profile needs both. A uniqueness constraint and a compare-and-swap guard prevent concurrent builders from both winning. A stale worker cannot activate over a newer watermark. Explicit rollback records its own intent and a new monotonic pointer revision. On a failed transaction the old pointer remains authoritative.

## From import to replay

1. Allocate a tenant-scoped job with source, cursor, lease expiry, fencing token and bounded retries. Persist a batch's canonical writes, observation IDs, next cursor and durable indexing work atomically. Acknowledge the source after commit. An expired lease cannot commit over its replacement.
2. Deduplicate deliveries by source event key. Use upstream revision order where it exists. Otherwise reconcile against a fresh source read before applying conflicting events. A confirmed delete immediately changes live visibility, independent of asynchronous index removal. Infer absence only after a complete validated scan.
3. Pin the snapshot at a high-water mark. Each batch uses generation and version keys for idempotent upserts. Resume only when snapshot and recipe hashes still match. Retry transient failures with backoff. Quarantine invalid records privately and block publication of incomplete builds.
4. Collect later changes durably. Before activation, reconcile to a declared cutoff or reject obsolete builds. Schedule follow-up work for changes after the cutoff. Record lag, failed batches and checkpoint age. A missing current version may cause a temporary miss pending reindexing.

## Serving and rollback

At request start pin one generation and acquire a bounded read lease. Validate candidates against the primary's **current** tenant, corpus membership, live document, current version and authorization state. Suppress stale versions during ordinary search. Historical reads follow a separate policy. Never restore grants, membership, canonical tables, deletion flags or cursors from a generation.

For rollback, verify artifact checksums, schema and analyzer/model availability, then estimate coverage against current versions. If the retained generation has inadequate coverage, rebuild the previous recipe on a fresh snapshot. Otherwise switch atomically under the same guard and record operator, reason and coverage gap. Invalidate old cursors. Release obsolete structures after leases drain and the retention window closes. Required erasure overrides rollback retention.

## Acceptance drills

| Scenario | Required observation |
| --- | --- |
| Crash after batch commit before acknowledgment | Replay leaves identities, versions and checkpoint correct |
| Crash before publication or conflicting activations | Readers see a complete old or complete new generation, never mixed artifacts |
| Document deleted, membership removed or grant revoked after build | Neither the active index nor a rollback can return it to a newly unauthorized request |
| Body replaced after an older generation was built | Old body stays out of search. Recovery rebuilds the current version. |
| Backend or authorization unavailable | No unverified fallback. Return a controlled failure with redacted diagnostics. |

See [current authorization](../security/threat-model.md) for the exact request boundary and streaming limits.
