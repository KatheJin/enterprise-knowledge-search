# Threat model and authorization contract

**Accepted design for implementation and testing.** Task 001A implements separate database roles, protected migration targets and health-only endpoints. See [role boundaries](../development.md). No domain tables, tenant policies, authentication or production authorization exist yet. The first domain read must carry an authenticated tenant, principal and action. Deny by default when identity, membership, policy, visibility or freshness cannot be established.

## Assets and boundaries

Protect source credentials, document text and metadata, embeddings, snippets, query history, judgments, permissions and audit trails. Treat clients, corpus selectors, connector payloads, document instructions, tool arguments and cached results as untrusted. A tenant administrator has authority only within that tenant. The application and primary authorization store are trusted enforcement components. A compromised superuser, host or authorized recipient requires separate operational controls.

| Risk | Control and failure behavior |
| --- | --- |
| Guessed document ID, tampered tenant or cursor | Resolve tenant from authenticated membership, bind signed cursors to scope, validate tenant-qualified keys and use indistinguishable inaccessible/missing responses. |
| Cross-tenant join, connection reuse or worker confusion | Use composite foreign keys, narrow database roles and row-level policies. Rebind identity inside every transaction. Scope jobs and artifacts to a tenant and corpus. |
| Stale index, grant cache, token or replica | Treat each as a candidate hint. Check live policy and deletion state on the authoritative primary before disclosure. Deny on timeout or uncertain failover state. |
| Counts, facets, suggestions, errors or logs reveal hidden content | Compute only from authorized records. Bound refill work. Avoid raw query, document, embedding, token and connection-string logs. Use protected pseudonymous decision IDs. Test timing leakage separately. |
| Malicious document or model-induced tool call | Treat passages as data. Keep tool permissions server-side, validate arguments, apply least privilege and restrict external transfer. Prompt text cannot grant access. |
| Hostile archive or lost connector credentials | Enforce input bounds and isolation. Use read-only source credentials, keep secrets outside Git and logs, rotate them and stop imports on lost authority. |

## Single decision path

The Authorization Service evaluates `(principal, tenant, action, corpus, document, version)`. Check current tenant and group membership, live corpus access, current document membership, tombstone and version status. Phase 1 permits only explicitly assigned corpus access for static data. A source requiring document restrictions must remain disabled until those restrictions can be represented. Phase 4 adds roles, group grants and document ACLs with explicit deny precedence. Missing or ambiguous scope always denies.

| Surface | Enforcement point |
| --- | --- |
| Search, filters and pagination | Restrict candidates early, recheck in a batch before text fetch, reranking, highlights, metadata, counts and emission. Exclude stale ordinary versions. |
| Direct download or read | Bind the requested object to the scoped corpus and current grant. Avoid long-lived preauthorized download URLs. |
| Historical version or citation | Require current live-document access plus the specific version permission. Enforce deletion, retention and redaction rules. Resolve the precise span only after authorization. |
| RAG | Check evidence before context construction and any external transfer. Revalidate all supporting documents before returning claims, citations and subsequent stream segments. Abort affected output on denial. |
| MCP | Authenticate the caller per invocation. Authorize tool discovery, calls and resource reads. Bind delegated scope to that principal. Never trust tool-supplied tenant or role claims. |
| Jobs, exports and evaluation | Separate service principals with explicit tenant grants. Recheck at execution and before artifact delivery. Apply the same rules to retries and cached results. |

## Revocation consistency

Let T be the successful primary commit that removes a grant or membership, applies a deny, or tombstones a document. A **new request admitted after T** must use that state or a later committed state, including any subsequent deliberate regrant. This guarantee starts at the local commit. An upstream edit still awaiting synchronization is outside it.

1. Commit the policy change and increment the scoped policy revision together. Invalidate derived caches asynchronously for efficiency. Correctness cannot depend on that notification arriving.
2. Start a fresh primary transaction after admission. Use [READ COMMITTED](https://www.postgresql.org/docs/current/transaction-iso.html#XACT-READ-COMMITTED) with a single coherent decision query joining membership, version, lifecycle and policy. A fresh statement sees commits made before it begins. Never inherit an earlier request's snapshot or accept a cached positive decision as final.
3. Batch the final authorization with the protected read where possible. Handle each new page, tool call and retry as a new admission. If a result cache exists, cache candidate IDs under scoped keys and reauthorize before use. Avoid shared response caches and positive decisions in tokens.
4. Recheck at sensitive boundaries for requests already in flight. A revocation can race the last check and a network write. Cancel remaining work when denial is observed. Previously delivered bytes, client copies, model context already sent and external logs cannot be recalled. Restrict such transfers in advance.

## PostgreSQL defense in depth

- Separate a non-login schema owner, a restricted migration identity, API and worker roles, and a constrained policy writer. Runtime roles must be non-owner, non-superuser, without `BYPASSRLS`, ownership membership or DDL. Grant only necessary table and operation privileges. Keep maintenance authority out of application pools.
- Enable and force [row-level security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) for tenant-bearing tables. Define `USING` for visible rows and `WITH CHECK` for writes. Test the default deny behavior with no applicable policy. Account for permissive policies combining with OR. Keep tenant predicates mandatory. Owners normally bypass RLS and superusers or bypass roles can still bypass forced policies. Foreign-key and uniqueness checks can leak existence through errors, so scope keys and sanitize responses.
- On checkout require an idle, clean connection. Begin a transaction, then bind verified IDs using parameterized [`set_config`](https://www.postgresql.org/docs/current/functions-admin.html#FUNCTIONS-ADMIN-SET) with local scope. Policy predicates should treat missing or empty `current_setting('app.tenant_id', true)` as no scope. Fail closed on invalid settings. Bind the principal similarly. [Transaction-local settings](https://www.postgresql.org/docs/current/sql-set.html) expire at commit or rollback and an earlier savepoint rollback may clear them. Never set session-wide fallback identities.
- Commit or roll back on every exit including cancellation. Reset on return and discard any connection with uncertain state. Test reuse with a pool of one. Custom settings are writable by the application role, so this design assumes trusted parameterized application SQL. RLS reduces accidental cross-tenant access. It cannot secure arbitrary SQL execution under that role.
- Keep live authorization checks in the service and use database policies as a second boundary. Revisit complex policy joins for concurrency races under real transactions. Integration tests must run as actual runtime roles.

## Required denial matrix

Run every applicable surface above with two tenants sharing external IDs, an allowed user, a revoked user and a missing identity. Exercise explicit deny, unauthorized writes, removed membership, deleted document and archived version. Verify no restricted text, IDs, counts, cache entries or evidence escape.

Use a transaction barrier to commit revocation between two requests while index and caches remain stale. Request two must deny, including after rollback to a previous generation. Repeat after a worker retry, on pooled connections after cancellation and on primary outage. Separately pause an active stream across revocation and verify subsequent guarded segments stop. Record the last delivered boundary without recording content.
