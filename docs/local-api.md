# Workstation search API

The default `python -m eks` serves health probes. To enable the versioned API, use a verified development checkout with [active corpora](corpora.md), the current database revision and the existing bindings. Verify the API port is unused. Keep the process in the foreground, with exactly one worker. Stop it with Ctrl+C.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m tools.pair
& $python -m eks --library
```

The pairing command creates a separate 256-bit random web password in `.eks-bindings/web_login` once. Subsequent calls verify and reuse the local file. Keep it under private filesystem ACLs. Enter it only at the exact loopback address served by your own process. Never put the value in a URL, terminal command, log, screenshot or Git. Restart after an assignment change. Guard the entire checkout against untrusted local users.

## Contract

Use `http://127.0.0.1:8001` or the configured loopback port. Send JSON POST bodies with a known length up to 32 KiB. Responses have `Cache-Control: no-store`. The API rejects foreign hosts, origins, cross-site browser fetches and proxy-derived identities. There is no CORS allowlist or remote listener.

| Method and path | Inputs and result |
| --- | --- |
| POST `/api/v1/session` | A JSON `password` string returns an opaque bearer token and lifetime in seconds. Ten failed logins in a minute temporarily limit new logins. |
| DELETE `/api/v1/session` | Revoke the presented bearer token. |
| GET `/api/v1/corpora` | List the profile's currently readable scopes. A denied or unavailable scope is omitted. |
| GET `/api/v1/corpora/{id}` and `/api/v1/corpora/{id}/index-status` | Return ID, label, kind, live count, coverage, epoch, state and searchability. |
| GET `/api/v1/corpora/{id}/profiles` | Return available method names for this reader. FTS uses live coverage. A current index and a zero-term BM25 call through SearchService check BM25 availability. No posting lists, statistics or operator privileges are exposed. |
| GET `/api/v1/corpora/{id}/passages` | Private library only. Return the configured semantic retrieval and answer generation flags without contacting any model. |
| POST `/api/v1/vector/search`, `/api/v1/extract`, `/api/v1/ask` | [Private passage retrieval and RAG](architecture/vector-answers.md). Require a corpus UUID and a nonblank question in `query` up to 512 characters. Optionally select `profile`, `hybrid` and `top_k`. |
| POST `/api/v1/search` | Require `corpus` UUID and `query` up to 2,048 characters. Optional `top_k` from 1 to 50 defaults to 10. Optional exact `language`, `source` UUID and signed `cursor`. Choose `profile` from `fts-en-or-v1` (default) and `bm25-en-v1`. Return the selected profile, eligible hits and the next cursor. |
| GET `/api/v1/documents/{id}?corpus={id}` | Return the authorized current revision with body, language, title and locator. Compare the returned version with the hit before displaying. |

Discovery is advisory. Every search rechecks live authorization. A missing or stale BM25 publication fails closed with 403. Unknown profile names and cross-profile cursors return 422. Never retry a failed BM25 page as FTS automatically. Start a fresh request after changing the method, corpus, filters or page size.

Except for login, send `Authorization: Bearer <session>`. Hold the token in memory only. Sessions expire in 30 minutes, on logout, process exit or eviction beyond 16 active sessions. A 401 requires a new login. A 403 indicates unavailable access or scope. Invalid requests return 400 or 422. Restart pagination on cursor rejection. Error responses omit rejected values. No database credentials or internal binding travel to the browser.

The password represents one trusted workstation reader profile with access to the configured assignments. It cannot manage scopes. Each operation resolves only those assignments, then uses the ordinary authorization, search and document services. A revoked database grant remains decisive with a valid web token. New sessions cannot undo a revocation. This deployment assumes a trusted OS account and local network stack. Production authentication, multi-user policy administration, credential rotation and TLS remain out of scope.

## Optional operator and current originals

The [local workbench](knowledge-base.md) is an explicit alternative startup mode. Web sessions remain read-only. Login also returns an instance and session challenge. Only this mode installs `POST /api/v1/workspace`. Require the exact loopback Origin, a live bearer session, known JSON length, no content encoding and a single proof header. Allow one pending command, up to 6 MiB for this route alone. Each upload contains one basename and base64 payload. The picker bounds each selection to 32 files and 32 MiB. Each server request independently enforces 4 MiB decoded.

The browser imports the independent operator key into Web Crypto as a nonextractable signing key. It sends an HMAC-SHA256 over the challenge, a dot and the exact UTF-8 JSON bytes, including a UUID nonce and millisecond issue time. The web process forwards the session hash, proof and bytes through a private pipe. The spawned companion recomputes the signature with its random instance challenge. It refuses replay, commands older than 60 seconds, clock skew above five seconds into the future, extra fields and unknown actions. The pipe transports bounded bytes in both directions. It never accepts pickled client objects or connects to an external host.

The companion can verify a key, create a workspace, import a file or publish a private snapshot. It checks private receipts and live permissions. Only its local provisioning and index operations use the operator database path. The importer runs under the runtime login. The API opens only runtime connections. Resource checks can pause or stop work between transactions. A signed and admitted operation can finish after a browser disconnect. No operator key or migration password is submitted over HTTP.

File details include the format and extracted source positions. Use `GET /api/v1/documents/{id}/original?corpus={id}&version={id}` with the same bearer header. Only the authorized current version can return an octet-stream attachment. A missing, stale, corrupt or unauthorized payload produces the same generic denial. There is no filesystem URL.

## Workbench protocol (0010_review)

The signed `publish` action still builds FTS. A separate `publish_bm25` action requires the reviewed `fts_epoch` and `bm_epoch` in the signed envelope. The companion captures the current FTS snapshot, builds within the BM25 limits and checks both grants and the captured snapshot again before switching the independent serving epoch. A command can fail while the previously published generation is still usable.

Reader summaries include FTS coverage, exact snapshot freshness, BM25 availability and its independent epoch. `can_build_bm25` checks freshness and document count. Vocabulary and posting limits apply during construction. The two read-only POST routes below require a private assignment and a live reader session. Neither accepts a tenant or actor.

| Route under `/api/v1/corpora/{id}` | Request and response |
| --- | --- |
| `/files` | Optional literal basename filter `name`, `limit` from 1 to 50 and signed `cursor`. Returns current visible files in document UUID order, including unindexed files. The cursor binds scope, filter, size, policy, versions and serving epochs. Refresh from page one after changes. |
| `/review` | Up to 32 selected basenames. Returns the scope guard and an ordered array of current root version and revision in selection order, or null. Duplicate normalized names are rejected. |

Signed uploads and removals require the `guard` returned by the latest review or inventory. The guard binds the tenant, corpus, reader and policy revision. A detach advances that revision even when the same version is relinked. After a detach or policy change, refresh and reselect pending files. Signed uploads include the reviewed version as `expected` for updates. Without a version, an existing live file only permits an identical replay. A changed predecessor rejects the write. Reimporting an identical detached original can restore its link after verifying the stored bytes, observation and grants. The signed `remove` action requires the corpus, document, expected version and explicit `confirm` value `unlink`. It detaches only the current association. The original, observations, versions and indexes remain intact. A lost response requires a fresh inventory or status check.

## Task 001G verification

With the API port free, run `python -m tools.web_check`. This command binds a private loopback socket before sending credentials, tests each real benchmark and releases its own server. Windows verified anonymous denial, login, coverage, two distinct pages, current detail, cursor rejection, CLI parity and logout. `python -m pytest -q` passed 157 tests and 7 subtests. The [synthetic API cases](../tests/application/test_web.py) include independent revocation, foreign scopes, origin checks, limits, expiry and redaction.

## Comparison and saved passages (0011_saved)

Authenticated `POST /api/v1/compare` takes a private corpus, question in `query`, distinct `left` and `right` methods, and an optional `top_k` (1–10, default 8). Methods are `fts`, `bm25`, `tfidf`, `hybrid`, `dense` and `dense_hybrid`. Each window reports status, elapsed milliseconds and ranked document versions. The caller may compare ranks only when both windows are ready. An authorization or version conflict invalidates both. Passage responses identify components checked for this result, never a permanent health guarantee.

With the [saved index preview](architecture/saved-passages.md) enabled, authenticated `GET /api/v1/corpora/{corpus}/saved` returns reviewed state. `POST /api/v1/saved/search` accepts only a private corpus, query and bounded top K. Results include the actual profile, epoch, staleness, coverage and current evidence. A missing or invalid generation rejects search. Partial coverage is explicit.

Use the existing signed workspace endpoint for action `saved`. Include the corpus, operation, reviewed epoch, serial, stamp and target. Creation has a null target. Advance claims at most eight files. Pause invalidates an outstanding worker. Cancel and publish repeat the candidate ID in the confirmation field `confirm`. Rollback repeats the previous ID there. Every request needs a fresh signed nonce and timestamp. The reader API has no mutation endpoint without the companion.
