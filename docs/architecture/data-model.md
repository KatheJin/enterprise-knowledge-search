# Canonical document model

Task 001A creates an empty `eks` schema and stores the Alembic revision in `eks_meta`. The domain relations below are design contracts for Task 001B and later. All tenant-owned keys and foreign keys carry `tenant_id`, even when the local ID is a UUID. Derive tenant scope from verified membership before resolving a source or corpus.

## Identity and relationships

| Entity | Key or invariant | Purpose |
| --- | --- | --- |
| Tenant | Stable `tenant_id` | Isolation boundary for data, indexes, grants, jobs and audit events |
| Source instance | Unique `(tenant_id, source_id)` | One configured upstream namespace, including connector type and scope. Two installations of the same connector can reuse external IDs. |
| Dataset release | Immutable release ID plus manifest digest, optional upstream version and provenance | Describes input bytes and any benchmark assets. A local selection has its own identity even when its upstream version is unknown. |
| Document | Opaque `document_id` with unique `(tenant_id, source_id, external_id)` | Durable identity and current lifecycle state, including deletion. External IDs are exact strings. |
| Document version | Unique `(tenant_id, document_id, revision)` plus immutable `version_id` | Snapshot of title, body, source metadata, content hash, source revision if available, parser revision and ingestion time |
| Import observation | Release or sync run, source locator, version ID, observed time | Records repeated observations without duplicating a version. Several releases may observe one version. |
| Corpus | `(tenant_id, corpus_id)` | Named searchable collection. Current membership links documents to corpora within one tenant. A document may belong to several corpora. |
| Corpus snapshot | Immutable ordered set of document/version pairs plus digest and input watermark | Reproducible build input. Each document appears once. Live membership and visibility still constrain serving. |
| Chunk | Tenant, version ID, chunker revision and ordinal | Derived passage with start-inclusive, end-exclusive code-point offsets in the stored body. Capture chunking parameters and a passage hash. |
| Index generation | Tenant, corpus, generation ID, snapshot and recipe digest | Disposable search structures. One active pointer per corpus and retrieval profile. |
| Policy state | Principals, memberships, roles, resource grants, denies and revision | Current entitlement, independent of content revisions, snapshots and index generations |

```text
Tenant ──< Source ──< Document ──< DocumentVersion ──< Chunk
                          │                │
Corpus ──< Membership >───┘                └──< Observation >── Release or sync run
   └─────< Snapshot ──< SnapshotEntry >──────── DocumentVersion
              └───────< IndexGeneration
```

### Version rules

- Compute `content_hash` using SHA-256 over a versioned, unambiguous serialization of title and body. Use UTF-8, fixed field order and explicit nulls. Keep the raw payload digest and a separate fingerprint of version-relevant metadata. Exclude import timestamps and transient cursors from change detection.
- Two source IDs with identical content remain distinct identities and may have different grants. An edit changes the version under the original document ID. A source rename changes metadata when the external ID is stable. If a source reuses IDs, require an upstream incarnation identifier or an explicit reconciliation decision before reviving an identity.
- Compare with the current version inside the write transaction. Replaying the same event records at most one observation per idempotency key. A meaningful metadata change creates a version even when the body hash stays constant. A later reversion to an old body is a new revision. ACL changes update policy separately.
- Keep source metadata nullable. A filename slug may be a derived display label with provenance. Never use it to invent a title, author, URL, time, owner or permission. Store ingestion timestamps separately. An absent ACL supplies no grant. An explicit local benchmark corpus grant must come from an administrator.
- Tombstone a removed document immediately on confirmed deletion. Never silently reuse a tombstone for an unrelated upstream object. Retention and physical erasure can remove version payloads and derived data. A reference to erased evidence becomes unavailable.

### Language and Unicode

Store the original decoded Unicode title and body with each version, preserving case, punctuation, combining characters and script. Compute the canonical content hash before any analyzer-specific transformation. Keep normalized forms, tokens and embeddings in derived projections. A projection that changes text length must map its matches back to code-point offsets in the original version so citations remain verifiable.

Source language metadata may be absent or explicitly unknown. Keep missing values null and preserve any supplied language value with its provenance. Never infer English from a missing value. If detection is introduced, keep its prediction, confidence and detector revision separate from source metadata. A changed prediction or retrieval configuration alone cannot create a new canonical version.

Neither language nor script participates in document identity, corpus selection, permissions or the public API contract. Test round trips for English, Chinese, Japanese, mixed scripts and combining characters, including a case with no language label.

### Example mappings

| Input | Identity | Canonical payload | Kept outside the corpus |
| --- | --- | --- | --- |
| Confluence slice | Configured source plus exact `dsid_…` prefix before the filename delimiter | UTF-8 body, absent title unless explicitly supplied, original locator recorded privately | Question text, expected IDs, answers and facts |
| BEIR SciFact | Configured source plus exact corpus `_id` | Supplied `title`, `text` and optional source metadata | Queries, qrels and split membership |

Corpus switching selects another authorized collection and invalidates old paging state. It does not rewrite identities. A [generation switch](index-lifecycle.md) can change an analyzer while leaving every version intact.

### Retrieval and evidence

A chunk hit points to its document version. Document ranking collapses repeated hits while retaining the best supporting passages. A citation binds tenant, corpus, document, version, span and evidence digest. Resolve offsets against that version only and verify authorization again. Never repair a stale citation by redirecting it to today's body. Historical access requires a distinct permission and a live, currently readable document.
