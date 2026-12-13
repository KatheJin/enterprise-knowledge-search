# Threat model and authorization contract

**Accepted for trusted local development.** Task 001B enforces the following internal operations on PostgreSQL 16. The HTTP surface remains health-only. Authentication, delegated administration, worker identities and retrieval surfaces are future work. See [role boundaries](../development.md) and [ADR 0005](../adr/0005-canonical-persistence.md).

## Current enforcement

The trusted test provisioner assigns each tenant principal a separate random 256-bit binding. Store only the SHA-256 digest on the principal. The secret is a bearer credential. Protect it from logging, reuse and disclosure. UUIDs and custom PostgreSQL settings are caller-writable. Possessing another principal's identifiers alone fails the digest check. A future authentication adapter must validate the authenticated subject, tenant membership and selected scope, then obtain a server-side binding with rotation and expiry. Never deserialize an `Identity` from an HTTP request.

`AuthorizationService` verifies the project, login and role. Parameterized `set_config(..., true)` binds `eks.tenant_id`, `eks.principal_id`, `eks.binding` and `eks.corpus_id` inside one transaction. `eks.allowed` checks the digest, active tenant membership and specific action. The service rejects unsupported actions, missing context and database failures. Every new call uses a fresh transaction. Successful checks are never cached. A detached object is a snapshot already disclosed to that caller. Never reuse one for a later request.

| Operation | Enforcement on the primary |
| --- | --- |
| Read corpus and current document | Runtime SELECT policies `readable_corpus`, `live_document` and `live_version` verify the requested scope, live read grant and, for documents, active corpus link, current revision and no tombstone. No historical read grant exists. |
| Import or unlink | Runtime can execute `ingest` and `detach`. Each checks `can_import`. Import also checks all associated corpora to prevent a writer from taking over an inaccessible document. Detach affects only the bound corpus. Import grants convey no SELECT rights by themselves. |
| Change a grant | `LocalGrantManager` uses a separate verified, nonpooled migrator connection and `set_grant` checks active `can_manage` membership. No role switch occurs here. A grant and revision increment commit together. Runtime cannot execute this function or write any table. |
| Provision or migrate | Only trusted local operators have migration credentials. Explicit owner selection is restricted to migrations, trusted catalog and index operations, and scoped synthetic provisioning in `eks_test`. Owners remain subject to a tenant-qualified `scoped_owner` policy with both USING and WITH CHECK on all eleven tables. |

All eleven canonical tables enable and force RLS. The other eight tables have no runtime SELECT policy or table privileges. The owner is a non-login, non-bypass role. All five canonical definer functions use `pg_catalog, pg_temp` and qualified application names with PUBLIC execution revoked. The migrator can still assume the owner role for deployment. Keep it and the bootstrap login out of application pools. The test provisioner is trusted. A compromised database operator, leaked bearer proof or arbitrary SQL in a bound transaction exceeds this boundary. Canonical formatting relies on trusted import code. An authorized importer can supply payloads, and may infer key collisions from write outcomes. Expose no raw database diagnostics to clients.

[Real role tests](../../tests/application/test_authorization.py) cover direct SQL, spoofing, membership loss, grant revocation on a separate committed connection, tombstones, authority outage and single-backend reuse. [Persistence tests](../../tests/application/test_canonical.py) cover tenant FKs, detached links, replay, concurrency and rollback. The broader surface matrix below remains a release gate as those features arrive.

## Local benchmark ingestion

The trusted operator creates two sources and corpora, an import-only actor for both and a read-only actor for each. Each binding has a separate random file under the ignored `.eks-bindings` directory. Restrict the checkout with local filesystem ACLs. Anyone with access to the checkout and all credentials is trusted. Refuse missing or changed bindings and grant drift on reuse. The initialization path uses the scoped owner for catalog provisioning. The operator also uses it in read-only transactions to count rows and compare provenance. All payload writes and payload verification reads use the restricted runtime and existing services. See [the ingestion boundary](../static-ingestion.md).

## Lexical search disclosure

The [lexical schema](../../migrations/sql/0004_store.sql) forces RLS on snapshot, entry, generation, posting and slot. Each has one owner policy requiring the transaction tenant for both visibility and writes. The trusted deployment login verifies the database and assumes the non-login owner for local index operations. It has cross-corpus maintenance authority inside the selected tenant. Keep it separate from the reader.

Runtime receives schema USAGE and EXECUTE on [`lex.search`](../../migrations/sql/0004_search.sql) only. No index table or view is directly readable. Revoke PUBLIC execution for all helpers. The fixed `pg_catalog, pg_temp` definer checks the bound tenant, reader, proof, active membership, read grant, corpus, isolation level and request bounds. The dynamic query text is constant. User values enter as typed parameters. Explanations require the trusted operator and a valid reader. Never publish raw query plans or hit lists.

The service admits the reader before calling the backend. The final stable search statement checks the grant again on the primary and restricts matches to the active generation, current membership, untombstoned document and exact live revision before exposing IDs, scores, titles, excerpts or locators. No unfiltered total is returned. A new page reauthorizes. Scope signatures and pointer and policy revisions prevent reuse across readers, queries, filters and switches. A signed cursor is readable by its holder and must remain private. The [local web profile](../local-api.md) requires its own high-entropy password. Only explicitly assigned readers are available to that profile. Bearer tokens stay in memory. Client-submitted tenant or principal IDs never confer authority.

A revocation committed between admission and the search statement is visible to that statement. An in-flight statement may finish using its earlier snapshot. No promise is made to retract prior disclosures or to mask timing differences. [Integration tests](../../tests/application/test_lexical.py) exercise both the service and direct SQL, authority outage, changes during admission and rollback. Protect local CLI output and ignored ranking artifacts as sensitive.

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

### Waiting writers

Revision `0003_reauthorize` requires READ COMMITTED for import, detach and grant changes. Keep the initial admission check. After acquiring the operation's locks, the [volatile database functions](https://www.postgresql.org/docs/16/xfunc-volatility.html) run a fresh authorization statement before mutation. A revocation committed while awaiting the event, document or association must be visible at that check. Import checks the target even for a new identity or a new link, plus every prior link. Share locks on the relevant principal, membership and grants last through commit. Grant management serializes policy edits on the tenant row and checks the manager again.

If a writer already holds the conflicting policy lock, a revocation can wait for that writer to finish. There is no guarantee that a revocation request cancels a transaction already in progress. The new-request guarantee begins at the revocation commit. The [regression tests](../../tests/application/test_lock_revocation.py) observe [actual blocking PIDs](https://www.postgresql.org/docs/16/functions-info.html) before committing revocation on another connection. Only permission denial passes. Lock timeouts and partial writes fail the tests.

## PostgreSQL defense in depth

- Separate a non-login schema owner, a restricted migration identity, API and worker roles, and a constrained policy writer. Runtime roles must be non-owner, non-superuser, without `BYPASSRLS`, ownership membership or DDL. Grant only necessary table and operation privileges. Keep maintenance authority out of application pools.
- Enable and force [row-level security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) for tenant-bearing tables. Define `USING` for visible rows and `WITH CHECK` for writes. Test the default deny behavior with no applicable policy. Account for permissive policies combining with OR. Keep tenant predicates mandatory. Owners normally bypass RLS and superusers or bypass roles can still bypass forced policies. Foreign-key and uniqueness checks can leak existence through errors, so scope keys and sanitize responses.
- On checkout require an idle, clean connection. Begin a transaction, then bind verified IDs using parameterized [`set_config`](https://www.postgresql.org/docs/current/functions-admin.html#FUNCTIONS-ADMIN-SET) with local scope. Policy predicates should treat missing or empty `current_setting('app.tenant_id', true)` as no scope. Fail closed on invalid settings. Bind the principal similarly. [Transaction-local settings](https://www.postgresql.org/docs/current/sql-set.html) expire at commit or rollback and an earlier savepoint rollback may clear them. Never set session-wide fallback identities.
- Commit or roll back on every exit including cancellation. Reset on return and discard any connection with uncertain state. Test reuse with a pool of one. Custom settings are writable by the application role, so this design assumes trusted parameterized application SQL. RLS reduces accidental cross-tenant access. It cannot secure arbitrary SQL execution under that role.
- Keep live authorization checks in the service and use database policies as a second boundary. Revisit complex policy joins for concurrency races under real transactions. Integration tests must run as actual runtime roles.

## Local documents and workstation trust

The [companion](../local-api.md) splits the HTTP runtime and privileged operations into different processes. Only a signed, bounded, same-origin command can cross the operator pipe. The operator can act on any enrolled private workspace on this workstation. The processes and checkout share a trusted OS user. This separation does not protect against local code execution, a malicious extension, replacement of the client bundle or theft of private files. Keep the browser profile and checkout private. Use only the exact loopback address of your own foreground server.

Parse selected bytes out of process with bounded memory and time. Reject untrusted paths, active Office packages and external object relationships. The format checks do not establish that originals are safe to open. Deliver them only as attachments after live grant, current-version and digest checks. A local user with database or backup access can inspect originals. Plan protected backups and host access separately. See the [storage contract](../knowledge-base.md#storage-and-access).

## Required denial matrix

Run every applicable surface above with two tenants sharing external IDs, an allowed user, a revoked user and a missing identity. Exercise explicit deny, unauthorized writes, removed membership, deleted document and archived version. Verify no restricted text, IDs, counts, cache entries or evidence escape.

Use a transaction barrier to commit revocation between two requests while index and caches remain stale. Request two must deny, including after rollback to a previous generation. Repeat after a worker retry, on pooled connections after cancellation and on primary outage. Separately pause an active stream across revocation and verify subsequent guarded segments stop. Record the last delivered boundary without recording content.
