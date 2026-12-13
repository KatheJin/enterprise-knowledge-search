# ADR 0005 — Canonical persistence and access

**Status** Accepted on 2026-12-14 for trusted local development in [PR #3](https://github.com/KatheJin/enterprise-knowledge-search/pull/3). Implements [identity](0002-identity-and-generations.md) and [live authorization](0003-live-authorization.md).

The owner approved the model and local trust boundaries after reviewing [08d22b8](https://github.com/KatheJin/enterprise-knowledge-search/commit/08d22b8c9b620c38833a903831865205b43fa65c). Forward revision `0003_reauthorize` closes the lock-wait review item. Recheck live authority after acquiring locks and before mutation. A writer already holding a conflicting grant lock can precede revocation. See the [in-flight limits](../security/threat-model.md#waiting-writers) and [qualification](../reports/canonical-persistence.md). External authorization, authentication, binding rotation and a dedicated policy writer remain open.

## Decision

Store the [eleven tenant-scoped relations](../architecture/data-model.md) on PostgreSQL 16. Each logical document has a UUID and a unique exact source key. Use an immutable revision sequence with a deferred composite current-version FK. A single global revision pointer per document makes a change visible across its active corpora. Require import permission across all its past and present links before allowing a writer to adopt or revise that identity. This conservative choice can block further edits until a trusted operator resolves a lost grant.

Use distinct content and metadata hashes computed from versioned canonical bytes. Keep raw provenance on the observation. The tenant event key identifies one effective input including its target corpus and release. A changed envelope under the same key conflicts, even if the canonical payload would be reused. The warning excludes source content and keys. A new event may observe an old payload again.

Take [transaction-scoped advisory locks](https://www.postgresql.org/docs/16/explicit-locking.html#ADVISORY-LOCKS) for the event and identity in a fixed order before looking up existing state. A row lock alone cannot lock an absent document. Hash collisions can increase contention. Unique keys, composite FKs and the transaction provide the final integrity checks. Keep one event per transaction and bound waits. No source ordering or automated retries are implied.

## Authority and alternatives

A shared runtime login and caller-supplied UUIDs alone cannot authenticate a principal. Bind an independent high-entropy proof locally and check its digest in the database. Use [transaction-local settings](https://www.postgresql.org/docs/16/functions-admin.html#FUNCTIONS-ADMIN-SET), [forced row security](https://www.postgresql.org/docs/16/ddl-rowsecurity.html) and [policies](https://www.postgresql.org/docs/16/sql-createpolicy.html). Restrict runtime reads to a live corpus, documents and current versions. Grant no direct domain writes. Small [definer functions](https://www.postgresql.org/docs/16/sql-createfunction.html#SQL-CREATEFUNCTION-SECURITY) keep the multi-table write path atomic and the authorization tables private. Pin the search path, qualify objects and revoke default function execution in the same migration.

Use a trusted local management process with the existing non-inheriting migration login and a separately bound active tenant manager. The grant operation runs without assuming the owner role. This avoids changing bootstrap credentials or reinitializing a cluster. The login can assume ownership during deployment, so it must remain restricted to trusted operators. The [threat model](../security/threat-model.md) describes the limits. Introduce a dedicated policy writer, real identity verification and rotation before delegated administration or external traffic.

## Review triggers

Review source ID reuse, shared-document write ownership, cross-corpus provenance sensitivity, canonical format revisions, revocation during long writes and binding custody before connecting real sources. Evaluate policy execution plans and lock contention before increasing data volume. Production deployment, historical reads and document-level restrictions require additional decisions.
