# Index lifecycle and recovery

A **dataset release** identifies input artifacts. A **document version** identifies a content and metadata revision. An **index generation** binds a corpus snapshot to an indexing recipe and build attempt. Re-embedding the same snapshot produces another generation. A release can also change judgments without changing any searchable version.

## Task 001D implementation

[The trusted operator](../../eks/indexing.py) builds one corpus at a time. The [physical schema](../../migrations/sql/0004_store.sql) stores five private tables. Each stage has its own transaction.

1. `capture` opens a REPEATABLE READ transaction. Resolve active membership, current versions, live documents, both hashes and exact-revision release provenance from one consistent view. Prefer an observation through the requested corpus, then order by manifest digest and release ID. A shared document may have received a revision through another link. Reject an empty corpus or missing provenance. Insert the snapshot, entries and a building generation bound to the observed slot epoch.
2. `build` locks that generation and derives one weighted `tsvector` per entry. A partial GIN index covers the new UUID. Validate the index, row count, canonical hashes, recomputed vectors, release fingerprints and logical digest before committing ready state. A failed transaction discards its projection writes and separately marks the generation failed. A process crash may leave a non-serving building record for operator review.
3. `switch(generation, expected_epoch)` revalidates artifacts. A conditional slot update requires the current epoch and build predecessor to match. Advance the epoch and retain the previous ID in the same commit. Concurrent publishers with the same predecessor cannot both win. Only the slot confers active status. Building, failed and unpublished ready rows have no runtime read path.
4. For an explicit rollback call `switch(previous, current_epoch, rollback=True)` on the same scoped operator. This only permits the retained predecessor, revalidates it and advances the epoch again. A rollback may reduce coverage. Every result still requires live authorization and an exact current document revision. No policy, lifecycle or membership data changes.

### Logical corpus identity

The snapshot row stores internal tenant and corpus IDs, plus a unique snapshot ID. Its digest describes logical inputs across installations. Compute the tie key as SHA-256 of the UTF-8 PostgreSQL JSONB text of the array containing source name and exact external ID. Concatenate its 32 bytes, content hash, metadata fingerprint and release manifest digest in that order. Sort the resulting 128-byte rows lexicographically and hash their concatenation prefixed with ASCII `lex-input-v1` and one zero byte. The benchmark tool independently reconstructs these values from the pinned archives before publication and measurement. Local UUIDs, ingestion clocks and physical revision counters stay outside the logical digest.

Benchmark source names are stable and distinct. New sources with ambiguous names need a durable logical namespace before comparing snapshots across installations. Tenant, corpus, generation and recipe remain distinct inputs to the experiment even when logical digests match.

The following state machine describes the longer-term design. Durable jobs, incremental checkpoints, publication history beyond the slot, cleanup, leases, explicit coverage thresholds and administrative rollback workflows remain planned.

## Task 001F operator qualification

Use [the corpus list](../corpora.md) to obtain a local scope. Replace placeholders and run one command at a time on the verified development stack. The two benchmark generations are already published. Use only status for normal checks.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m tools.indexes <corpus> status
& $python -m tools.indexes <corpus> capture
& $python -m tools.indexes <corpus> build <generation>
& $python -m tools.indexes <corpus> activate <generation> --epoch <observed-epoch>
& $python -m tools.indexes <corpus> rollback <previous> --epoch <observed-epoch>
& $python -m tools.indexes <corpus> interrupt <generation>
```

The trusted local deployment role operates only within an assigned corpus. Normal activation compares both directions of the entry set against current live input inside the slot update statement. Changed revision, provenance, logical identity, membership or hashes require a fresh build. Concurrent edits after that statement snapshot can still reduce coverage. The read path rechecks the current revision and grant every time. An explicit rollback to the last retained generation may restore incomplete coverage. Check the current covered count with `tools.corpora show`. A rollback increments the epoch even when returning to an earlier generation.

Status marks building records older than one hour as overdue. This is a review threshold. It cannot prove a worker died. Confirm the attempt was abandoned before interrupting it. The operator skips locked generation rows and refuses recent or completed attempts. Successful interruption records a failed state and retains the snapshot. Start a new capture for retry. There is no automatic retirement or cleanup.

`0006_lifecycle` adds a forced-RLS operator journal, keyed by tenant and corpus, with generation, event time, database login, transition and applicable epoch. State changes and journal entries commit together. Existing generations have no retroactive events. Status includes the latest action. The shared deployment login does not identify individual operators.

Windows verified both existing generations ready, fresh and active at epoch 1. The PostgreSQL suite exercised changed inputs, locked and interrupted builders, failed validation, concurrent publication, retained rollback, stale cursors and live denials. `python -m pytest -q` passed 153 tests and 7 subtests. No development pointer changed. The following language support and general state machine describe future extensions.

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
