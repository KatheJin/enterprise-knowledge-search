# Isolated pgvector exact search on Windows

**2026-12-17 · Stage A passed. Stage B deferred. Overall status stopped.** The [reviewed experiment](../architecture/pgvector-lab.md) ran at [a62cf08](https://github.com/KatheJin/enterprise-knowledge-search/commit/a62cf080b5562df651332ca45776cdf63cc2bceb) on the Windows 11 Ryzen 7 5800H workstation. The 100-document stage passed 5,400 primary comparisons and the fault matrix. The projected Windows reserve was 110 MiB short. No 1,000-document database load, scoring, timing or qualification followed. No inference, user content, benchmark data or relevance evaluation. These timings cannot establish SciFact or large-corpus performance.

## Acquisition and isolation

- Rechecked the [upstream source](https://github.com/pgvector/pgvector/blob/v1.0.0/src/vector.c#L605-L633), [published advisories](https://github.com/pgvector/pgvector/security/advisories), [PG16 security information](https://www.postgresql.org/support/security/16/) and [registry tag](https://hub.docker.com/v2/repositories/pgvector/pgvector/tags/1.0.0-pg16-bookworm). The pgvector repository reported zero published advisories at inspection. The release commit verification response was unsigned. The OCI index included extra unknown-platform descriptors. No independently verified publisher signature or complete base-package vulnerability assessment. Digest verification establishes content identity only.
- Both approved digests in the [component report](pgvector-feasibility.md#upstream-evidence) matched. Registry config `sha256:51bb91e83b774e6013490fca347232b89fbc0a90034c12be9508d3a8ac275482` identified Linux AMD64 and PG 16.16 Bookworm. Compressed layers totalled 162,557,514 bytes (155.03 MiB), below the 200 MiB transfer allowance. Docker reported 647,104,268 bytes (617.13 MiB) for the local image. Neither value measures actual network traffic or incremental physical storage.
- Started the existing Desktop configuration after owner confirmation. No other project was started. Verified the local Linux pipe, Windows routes including connected networks, running WSL routes, Docker IPAM, port exclusions, listeners and pre-existing names. The first successful acquisition check saw 80 combined routes, 44 Docker networks, one running WSL distribution, 4,372 MiB Windows available, 6,111 MiB Linux available and 258.39 GiB on the drive hosting both repository and Docker data. Only the pinned image was acquired.
- The [dedicated Compose configuration](../../experiments/pgvector/compose.yaml) binds 127.0.0.1 port 5434. Verified PostgreSQL 160016, extension `vector` 1.0.0 in `vext`, revision `lab_0001`, 16 tenant tables with enabled and forced RLS, identity and role separation. Confirmed one CPU, 512 MiB memory limit, 64 MiB shared buffers, 2 MiB work memory, 32 MiB maintenance memory, 12 connections, zero parallel workers, single pooled reader and zero overflow. Statements have a 5 s limit and lock waits 2 s. The cancellation probe temporarily used a shorter timeout.

## Workload and measurements

[Input fingerprints](../../experiments/pgvector/fixtures.py) cover big-endian uint32 row and column counts followed by little-endian contiguous FP32 bytes. NumPy 2.5.5 drew 1,000 rows then 100 queries from PCG64 seed 20261216. Stage A used the first 100 rows. The database received nine-significant-digit bound values. Binary readback checked network-order vector headers and every FP32 bit. Input generation and FP64 reference computation were outside the timing window. The synthetic profile digest was `838509cbc7fed7dc309faf1490985499d6d5a1ce4346530bc4363b738155e07e`.

Each epoch scored 100 queries at K = 1, 10, 50, two scopes and three serial rounds, each request in a new READ COMMITTED transaction. G2 reversed the insert order. Rollback republished G1 at epoch 3. The selective reader could see 33 documents, so K = 50 returned 33. Database time brackets the authorized search inside a materialized SQL statement using server clocks. Client time spans pool checkout, local proof binding, query, materialization and transaction completion. It excludes oracle comparisons. No HTTP endpoint was involved. Statistics use nearest ranks, with no latency outlier removal.

| Scope | Eligible | Requests | Database P50 / P95 / P99 ms | End-to-end P50 / P95 / P99 ms |
| --- | ---: | ---: | ---: | ---: |
| Corpus read | 100 | 2,700 | 2.599 / 4.442 / 6.192 | 8.189 / 13.260 / 20.513 |
| Allow-list | 33 | 2,700 | 1.838 / 3.042 / 3.696 | 7.016 / 11.026 / 14.654 |

Minima and maxima of the three round percentiles follow. Each round includes 300 pages. Scope order was fixed, with corpus read first. Background load, first checkout, caches and earlier fixtures can affect this comparison.

| Epoch | Scope | Database P50 / P95 / P99 ranges in ms | End-to-end P50 / P95 / P99 ranges in ms |
| --- | --- | --- | --- |
| G1 | Corpus read | 3.358–3.384 / 5.377–5.931 / 6.243–7.095 | 8.200–8.491 / 11.810–15.147 / 13.821–20.986 |
| G2 | Corpus read | 2.250–2.322 / 3.489–3.684 / 4.024–4.160 | 7.361–7.797 / 10.392–11.572 / 11.274–13.286 |
| ROLLBACK | Corpus read | 1.814–1.986 / 3.433–3.615 / 4.389–4.873 | 7.819–9.084 / 14.352–17.355 / 21.212–41.924 |
| G1 | Allow-list | 1.786–1.825 / 2.454–2.846 / 2.970–3.743 | 6.563–6.780 / 8.470–10.605 / 9.911–12.971 |
| G2 | Allow-list | 1.760–1.914 / 2.719–2.964 / 3.164–3.450 | 6.643–7.223 / 9.563–11.057 / 11.088–12.605 |
| ROLLBACK | Allow-list | 1.730–2.049 / 2.951–3.481 / 3.593–5.136 | 6.484–8.726 / 10.573–13.267 / 14.551–19.083 |

### Correctness

600 complete domain comparisons checked 39,900 eligible distances, once per query, scope and epoch. The independently computed sets of documents and versions matched exactly. All 5,400 Top-K sets and all 5,400 ordered pages matched. Zero near-tie-only page differences. G1, G2 and rollback produced identical complete orders and distances. The per-scope error distributions were identical across epochs.

| Scope | Comparisons | Absolute P50 | P95 | P99 | Maximum |
| --- | ---: | ---: | ---: | ---: | ---: |
| Corpus read | 30000 | 4.47617e-9 | 1.40673e-8 | 1.96451e-8 | 3.32169e-8 |
| Allow-list | 9900 | 4.51201e-9 | 1.40698e-8 | 2.01424e-8 | 3.32169e-8 |

The absolute limit stayed at 1e-5, relative tolerance zero. The pairwise inversion threshold stayed at 2e-5. No tolerance applies to scope, version or page cardinality.

Additional probes used 184 basis and near-tie rows per fixture, separate from the measured corpus. This explains the larger diagnostic and storage totals. Including primary work there were 624 full diagnostics and 2,406 row round trips. The matrix added 72 checked pages, separate from direct SQL, denied requests and other control probes.

| Exercised condition | Observation |
| --- | --- |
| Identity, opposite and orthogonal vectors, duplicates and six near/separated K cuts | Basis distances 0, 2 and 1. Deterministic duplicate order. Sparse and empty scopes matched. Sixty hidden nearest rows did not displace sixty permitted neighbors. |
| Direct runtime access and forged context | Eleven privilege probes denied, six incorrect scopes or profiles denied, unbound request and excessive limit denied. Distinct actors and tenants shared a single backend without inherited scope. |
| ACL lifecycle | Missing grant, invalid mode, inactive reader and invalid membership target rejected. Empty allow-list returned zero rows. Revoking the final permission on an independent connection changed the next statement in the held transaction. Retries, reused backend, reconnect, publication and rollback stayed empty. |
| Bad input and atomicity | Ten invalid queries and ten corresponding two-row batches rejected with a typed error. No partial row. Cases included both dimension errors, zero, non-unit, NaN, signed infinities, null, malformed text and a synthetic canary. |
| Generation and policy isolation | Wrong profile at stage, load, query and rollback denied. Identical replay accepted. Conflicting replay, incomplete and corrupt builds rejected. Exactly one competing publisher succeeded. Failed transitions did not advance the journal. |
| Live content | A version edit invalidated two corpora. Five checked rebuilds covered replacement, deletion, restoration, detach and attach. Stale rollback and stale snapshots denied. |
| Unavailable authority and cancellation | A failed connection factory raised an availability error without returning a page. A cancelled statement rolled back and left empty local context. This tests the synthetic boundary only. |

### Build and storage

Load includes client formatting and committed bounded batches. Build also includes snapshot and checksum preparation. Binary verification and publication are separate. Times are milliseconds. Other columns after switch are bytes. Vector bytes cover the current synthetic corpus. Relation and projection totals include prior retained attempts and fixtures across the lab. Delta is relative to the pre-build reading. WAL is the cluster insert position difference across each build and switch, including any concurrent background activity.

| Phase | Rows/s | Load | Build | Switch | Vector bytes | All lab relations | Relation delta | Projection relation | WAL delta |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| G1 | 1155.53 | 86.540 | 105.296 | 13.535 | 154400 | 8716288 | 245760 | 6463488 | 296752 |
| G2 | 1459.46 | 68.519 | 85.557 | 11.433 | 308800 | 8986624 | 237568 | 6676480 | 247560 |
| ROLLBACK | — | — | — | 12.170 | 308800 | 8986624 | 0 | 6676480 | 680 |

The active and retained generations occupied 154,400 then 308,800 vector bytes. Rollback retained both. Database size was 17,464,343 then 17,767,447 bytes. WAL retained was 33,554,432 bytes at all three readings. Retained WAL differs from WAL generated. No backup, additional cluster, volume or recovery drill.

### Resource stop

The clean attempt started with 4,038 MiB Windows and 6,077 MiB guest available. Docker limit less reported container use was 6,858 MiB. Physical free space was 258.33 GiB and Docker virtual free space 941.80 GiB. The 47 samples including the extra matrix showed minima of 2,423 MiB Windows and 6,027 MiB Linux, maximum container charge 50.91 MiB, maximum observed host disk decrease 9.77 MiB and zero samples with Linux swap activity. The last cgroup cumulative CPU counter was 29.275 s. These are sampled observations. Transient peaks, host CPU attribution and the cause of host memory variation were not established.

The expansion gate used the full observed Windows change, including other workloads. It projected `ceil(1.30 × (4038 − 2423)) = 2100 MiB`, leaving 1,938 MiB against the 2,048 MiB reserve. Projected incremental disk was 185.81 MiB and projected container charge 73 MiB, based on observed growth, twenty times the G2 relation increment for two larger generations, separate disk contingency and 30% headroom. These estimates exclude acquisition. They do not demonstrate capacity. The host gate stopped expansion even though the runtime reserve held. No retry to override this stop. A future review should require fresh measurements, at least 4,148 MiB host headroom for the same observed swing, and every independent guest, disk and Docker gate.

## Attempts, privacy and retained state

1. Initial low headroom deferred acquisition. A Python TLS certificate verification error prevented one registry metadata request. The Windows PowerShell native HTTPS client subsequently verified registry metadata using default certificate validation. No trust settings were changed.
2. Initial schema deployment rejected two implicit foreign-key targets with SQLSTATE 42830. The transaction rolled back. An explicit recovery verified the same bootstrap marker, pending failed source hash and empty lab namespace, installed the corrected composite targets, then checked schema and roles twice. No volume was reset. The recovery entry point rejects the completed state.
3. [7073731](https://github.com/KatheJin/enterprise-knowledge-search/commit/707373175a69f5c71764e968434ec650efd92c68) reached 5,400 primary pages but stopped during additional publication checks. A separate probe reproduced SQLSTATE 57014 at the bilateral coverage check and confirmed statement timeout. Disabling JIT and discouraging nested loops locally for publication passed the isolated matrix with unchanged limits. The relative contribution of each planner setting is unknown. The superseded attempt is excluded from reported measurements.
4. The clean rerun at a62cf08 used fresh synthetic tenants and stopped at the Stage B estimate. Its partial records remain private under ignored `artifacts/pgvector/`. No completion marker was issued. The lab exited with code zero and no OOM indication. The volume, credentials and image remain. Other containers had no recorded starts or stops during the task. No foundation database connection, application migration, model invocation or benchmark access was needed.

Parameter binding, fixed role names, SCRAM verifiers, file-based bootstrap secrets, disabled statement and parameter logging, sanitized vector errors and restricted diagnostics limit exposure. The combined Docker log scan passed for both output streams. The synthetic tests also reject log canaries and full vector patterns and check Python failure serialization. In a62cf08 the application log scan followed successful completion, so the resource stop skipped that in-memory check. The follow-up moves it to the exit path and tests a stopped run with an injected driver warning. This does not retroactively verify the discarded buffer. No raw database exception text or private results are published.

## Reproduction boundaries

Run from the repository root in Windows PowerShell 5.1. For the retained stopped run, only the aggregate audit is needed. It verifies counts, summary ordering, error maxima, throughputs, storage, epochs and the reserve calculation. It cannot reconstruct individual observations or convert a stopped attempt into a complete one.

```powershell
.venv\Scripts\python.exe -m experiments.pgvector.audit
```

The operator sequence below documents the distinct actions. First-use commands are for a separately authorized empty environment only. Never replay them against an existing lab. The one-time `finish-pending` action was specific to the recorded failure. The independent `probe` is diagnostic and writes generated fixtures. A new trial needs review after the resource stop. Normal CI needs none of these services.

```powershell
.venv\Scripts\python.exe -m experiments.pgvector.cli check
.venv\Scripts\python.exe -m experiments.pgvector.cli acquire
.venv\Scripts\python.exe -m experiments.pgvector.cli prepare
.venv\Scripts\python.exe -m experiments.pgvector.cli initialize
.venv\Scripts\python.exe -m experiments.pgvector.cli probe
.venv\Scripts\python.exe -m experiments.pgvector.cli qualify
```

The guard samples at batch and query group boundaries plus a background observer. It cannot reserve OS memory atomically. A failure stops subsequent work at a safe boundary. Startup and shutdown are separate from the sampled scoring window. The retained volume and old failed runs must be included in future preflight and storage analysis.
