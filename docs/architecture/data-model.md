# Canonical document model

Task 001B implements eleven tables in `eks` at `0002_canonical`. The Alembic version stays in `eks_meta`. See the [DDL](../../migrations/sql/0002_tables.sql), [SQLAlchemy mappings](../../eks/models.py) and [security contract](../security/threat-model.md). Task 001C uses this model for two [static sources](../static-ingestion.md) in the local benchmark tenant. The current write functions require `0003_reauthorize`.

## Identity and relationships

All primary, unique and foreign keys start with `tenant_id`. All local identifiers are UUIDs unless specified. A principal represents a tenant-local identity. The membership row can become inactive independently of that identity. A release describes a manifest and may span several source namespaces. An observation links its release to a version and a specific corpus association. That version resolves to one source through its document.

```mermaid
erDiagram
    tenant ||--o{ principal : defines
    principal ||--o| tenant_membership : participates
    tenant_membership ||--o{ corpus_grant : receives
    tenant ||--o{ corpus : owns
    corpus ||--o{ corpus_grant : governs
    tenant ||--o{ source_instance : configures
    source_instance ||--o{ document : identifies
    document ||--|{ document_version : records
    document o|--|| document_version : current
    corpus ||--o{ corpus_membership : contains
    document ||--o{ corpus_membership : joins
    tenant ||--o{ dataset_release : records
    dataset_release ||--o{ import_observation : supplies
    corpus_membership ||--o{ import_observation : observed_in
    document_version ||--o{ import_observation : observed_as
```

| Table | Primary key after `tenant_id` | Other fields and constraints |
| --- | --- | --- |
| `tenant` | None | `name` and `policy_revision`, a bigint initialized to zero. Grant edits and detach operations increment it. Authorization checks read live state. |
| `principal` | `principal_id` | `binding_digest` is the 32-byte SHA-256 of a trusted opaque binding. |
| `tenant_membership` | `principal_id` | FK to principal. `active` and `can_manage` default to false. |
| `source_instance` | `source_id` | `name` describes the configured namespace. Changing a label cannot move a document. |
| `dataset_release` | `release_id` | `manifest_digest` is 32 bytes. `upstream_version` is nullable. |
| `corpus` | `corpus_id` | `name` labels a collection. |
| `corpus_grant` | `principal_id, corpus_id` | FKs to membership and corpus. `can_read` and `can_import` default to false. Both false revokes the grant. |
| `document` | `document_id` | Generated opaque UUID. Unique `(tenant_id, source_id, external_id)`, source FK, nonempty exact text under C collation, positive `current_revision` and nullable `tombstoned_at`. |
| `document_version` | `document_id, revision` | Document FK, positive bigint revision, generated `version_id` unique within tenant. Payload fields below. |
| `corpus_membership` | `corpus_id, document_id` | FKs to corpus and document, explicit `active` flag. Secondary index on tenant and document supports the reverse lookup. |
| `import_observation` | `event_key` | Nonempty exact text under C collation. `release_id`, `corpus_id, document_id` and `document_id, revision` reference release, association and version respectively. Nullable `raw_payload_digest` and server `observed_at`. |

The deferred `current_version_fk` maps `(tenant_id, document_id, current_revision)` to the full version key. A first document and revision can be created together. At commit each current pointer must resolve within that document and tenant. Corpus membership holds no payload. Detaching one link preserves other links and earlier observations.

### Version rules

[CanonicalInput](../../eks/canonical.py) defines format 1. Encode two objects separately with Python 3.12 `json.dumps` using `ensure_ascii=False`, `allow_nan=False`, `sort_keys=True` and `separators=(",", ":")`. Encode the result directly as UTF-8. Include the integer `v=1` and explicit JSON nulls. Nested keys sort recursively. Preserve array order. Convert aware timestamps to UTC ISO 8601 with six fractional digits and `+00:00`. Reject naive timestamps. Keep JSON number types and Python's serialization semantics pinned. A change to this contract requires a format and migration review.

| Stored field | SHA-256 input | Change behavior |
| --- | --- | --- |
| `content_hash` | v1 object containing nullable `title` and required `body` | A different title or body creates a revision. Null and empty title differ. |
| `metadata_fingerprint` | v1 object containing optional `source_metadata` (JSON object), `language`, `language_source`, `source_locator`, `source_revision`, `source_created_at`, `source_updated_at` and required nonempty `parser_revision` | A field change creates a revision even if content is unchanged. Keep runtime controls and analysis settings outside source metadata. |
| `raw_payload_digest` | Original bytes, computed before decoding if available, stored on the observation | Missing input yields SQL NULL. A different envelope on a new event may reuse a version. |

PostgreSQL hashes the two canonical UTF-8 strings supplied by the trusted serializer, stores 32-byte digests and extracts the version fields. The serialization version is constrained to 1. Store `ingested_at` on a new version only. All time fields use `timestamptz`. Release, event key, raw digest, corpus, policy, processing time and cursor are excluded from version hashes. Keep missing source facts null. Never manufacture a title, time or authority from a filename. Do not trim, case fold, parse or normalize external IDs.

### Write and replay transaction

1. `CanonicalWriteService.ingest` admits a single trusted import action. Begin READ COMMITTED, verify the database and bind identity and corpus. [The database function](../../migrations/sql/0003_reauthorize.sql) checks import authority again.
2. Take transaction advisory locks in order on the tenant event key, then tenant/source/external identity. Lock the existing document and its associations, then lock the actor, membership and affected grants for share. Recheck the current target and all linked permissions in a fresh statement after the waits. Require import permission for every associated corpus, including inactive links. Reject tombstones.
3. A replay must match the document, corpus, release, both version digests and nullable raw digest. Return the original revision without rewinding the current pointer or reactivating a detached link. On conflict roll back with `EK001` and emit a redacted warning.
4. For a new event compare both digests with the current revision. Reuse it on equality. Otherwise append revision 1 or current + 1 and point to it. A reversion appends history. Distinct identities may share hashes.
5. Attach or reactivate the requested association, insert one observation and commit. Any error, including a deferred FK failure, rolls back the entire unit. Independent writers serialize in database lock order. A caller can retry the same event after a transient failure.

The runtime can read only the current live version. A tombstone hides all revisions and blocks ordinary reimport. Historical rows remain intact. Authoritative deletion, ID reuse, reconciliation, retention, erasure and historical disclosure need separate policies and operations. No deletion workflow ships in this increment.

### Language and Unicode

Store the original decoded Unicode title and body with each version, preserving case, punctuation, combining characters and script. Compute the canonical content hash before any analyzer-specific transformation. Keep normalized forms, tokens and embeddings in derived projections. A projection that changes text length must map its matches back to code-point offsets in the original version so citations remain verifiable.

Source language metadata may be absent or explicitly unknown. Keep missing values null and preserve any supplied language value with its provenance. Never infer English from a missing value. If detection is introduced, keep its prediction, confidence and detector revision separate from source metadata. A changed prediction or retrieval configuration alone cannot create a new canonical version.

Neither language nor script participates in document identity, corpus selection, permissions or the public API contract. Test round trips for English, Chinese, Japanese, mixed scripts and combining characters, including a case with no language label.

## Static mappings and projections

[Task 001D](index-lifecycle.md) adds the private `lex` schema in `0004_lexical`. Each `snapshot` fixes a corpus, capture time, count and logical digest. An `entry` binds a document revision, content and metadata hashes, release and logical tie key. Each `generation` fixes a snapshot, recipe, build state and expected slot epoch. A `posting` binds the same generation, snapshot and revision to its document vector. A `slot` holds active and previous generation IDs and a monotonic epoch. Composite keys include tenant and corpus. See the [physical constraints](../../migrations/sql/0004_store.sql). Sync runs, watermarks and chunks remain planned. A chunk will reference a version, chunker revision, ordinal and half-open code-point span. Live authorization continues across generation switches.

### Implemented static mappings

| Input | Identity | Canonical payload | Kept outside the corpus |
| --- | --- | --- | --- |
| Confluence slice | Configured source plus exact `dsid_…` prefix before the filename delimiter | UTF-8 body, absent title unless explicitly supplied, original locator recorded privately | Question text, expected IDs, answers and facts |
| BEIR SciFact | Configured source plus exact corpus `_id` | Supplied `title`, `text` and optional source metadata | Queries, qrels and split membership |

Corpus switching selects another authorized collection and invalidates old paging state. It does not rewrite identities. A [generation switch](index-lifecycle.md) can change an analyzer while leaving every version intact.

### Retrieval and evidence

A chunk hit points to its document version. Document ranking collapses repeated hits while retaining the best supporting passages. A citation binds tenant, corpus, document, version, span and evidence digest. Resolve offsets against that version only and verify authorization again. Never repair a stale citation by redirecting it to today's body. Historical access requires a distinct permission and a live, currently readable document.
