# Task 020A review follow-up

The [reviewed checkout](https://github.com/KatheJin/enterprise-knowledge-search/commit/74e6552e660546eef03130bc9f1fd468200856c4) fixes the scoring protocol, original [paired experiment](scifact-bm25.md) and SQL functions. This addendum concerns consistency costs, rank reproducibility and local startup. No scoring or migration changes were made.

## Independent BM25 reproduction

The first paired study kept aggregate BM25 results. It did **not** retain an ordered BM25 reference. A separate Windows process loaded the clean reviewed code at `74e6552` before follow-up edits, used the existing frozen evaluator for BM25 only and hashed the in-memory output. It checked the three manifest inputs, original SciFact digest, split, generation on every page and active publication before and after. The guard recorded 600 s of total waiting before completion. This was a reproducibility check. Its timing is excluded from the original study.

The independent SHA-256 reference is `8e4366a79073b303734791999278cdf964e8d1a454192d967fb799da776ebe33`. The [checker](../../tools/regression.py) shares the FTS serialization contract. Use Development followed by Validation, the frozen order within each group, one JSON array per query with split name, query key and ordered external IDs at K=10. Use Python's default JSON encoding, UTF-8 bytes and one LF per row including the last. The digest covers order and inclusion. It cannot detect score-only changes that retain order. No query, ID list or per-query hash leaves the process. Both the 643 and 164 query groups matched **all six** published means to six decimals with zero empty and failed pages. The two train collisions remain excluded. The 300 Test queries remain sealed.

## What each timer measures

[Scoped cost tool](../../tools/bm25_cost.py) · [fixed SQL definitions](../../migrations/sql/0008_bm25.sql)

- **Function** measures PostgreSQL execution of `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT bm25.current_members(...)` with the serving generation and its document count. This includes the SQL function call and its inner work. It excludes the operator connection, live admission and the outer statement's planning time. A separate boolean call must succeed.
- **Body** explains the coverage join on its own to expose the rows behind the function's opaque result node. Before execution the tool checks a static parameterized copy against the installed function body, ignoring whitespace. A separately planned statement can use a different plan than the SQL function. The body time is an additional diagnostic, never an extra component to add to the function time.
- **Rank** uses the existing guarded `bm25.probe` to explain the real parameterized ranking SQL with K=10. Its outer authorization and membership preconditions run before the SQL timer. The ranking SQL still checks access, membership and current versions. The two operator diagnostics use a verified local operator session and an existing bound reader with forced RLS. The runtime receives no new database privileges.
- **Service** measures the wall time of a normal synchronous `SearchService.search` call under the runtime role. It includes connection checkout, identity verification, live authorization, query processing, the database round trip, coverage, ranking and Python page construction. It excludes experiment guards, operator probes, HTTP and rendering. Each call must have hits from the expected generation. The run rejects an unavailable, stale or changed publication.

Each corpus gets one excluded warm-up cycle followed by seven measured cycles of three fixed single-term probes. They use the first page without filters. For each probe the service runs first, then the operator diagnostics. P50 and P95 are nearest ranks 11 and 20 of 21. The measurements describe repeated warm probes with a fixed order. Small samples, background load, plan instrumentation, cache effects and the mix of document frequencies limit generalization. Percentiles are **not additive**. Subtracting these distributions would not isolate the exact contribution of a step to a request.

The tool collects planning time separately and reports execution buffers at the root. Hits count block accesses, including repeated hits. Reads count shared-buffer misses, which can be satisfied by the OS cache. Temp blocks are separate. Scan figures group nodes by type, relation and index and multiply reported rows per loop by loops. PostgreSQL rounds per-loop counts, so totals are approximate. Counts refer to tuples emitted or filtered at that node, not distinct documents or physical disk operations. An absent scan has no sample. Do not sum parent and child buffers.

## Windows results on the existing publications

Measured on 2026-12-16 with [the instrument at 918809c](https://github.com/KatheJin/enterprise-knowledge-search/commit/918809cd4a1f8ce2aeb2fa648e12010b9348031b), PostgreSQL 16.16, Python 3.12.2, one database CPU and a 512 MiB container limit on the original Windows workstation. The cost process used only the existing reader assignments, the two benchmark publications and the seven-file generated library identified by the original synthetic receipt. No Test queries or benchmark labels were used for these probes.

Each cell below gives **P50 / P95 milliseconds** over 21 samples for that corpus. Function and rank columns are PostgreSQL execution times. The wall clock includes the ordinary request path but excludes the diagnostics.

| Corpus | Documents | Function | Standalone body | Rank execution | Full service |
| --- | ---: | ---: | ---: | ---: | ---: |
| Generated library | 7 | 2.371 / 3.445 | 0.285 / 0.354 | 2.690 / 4.104 | 32.722 / 56.829 |
| Confluence | 189 | 3.032 / 3.656 | 2.317 / 2.646 | 3.468 / 5.340 | 37.433 / 39.853 |
| SciFact | 5,183 | 11.204 / 39.922 | 13.608 / 17.436 | 19.458 / 35.209 | 60.255 / 90.563 |

A selective term lookup still has a planning cost. **Planning the dynamically executed ranking statement** consumed substantial time in this probe. The rows below keep planning separate from execution. Function planning refers to the outer SELECT and does not describe any planning internal to the function.

| Corpus | Function plan ms | Body plan ms | Rank plan ms | Function hits | Body hits | Rank hits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Generated | 0.030 / 0.058 | 0.456 / 0.653 | 12.324 / 20.096 | 125 / 125 | 45 / 45 | 146 / 175 |
| Confluence | 0.022 / 0.068 | 0.408 / 0.583 | 17.891 / 21.709 | 130 / 130 | 81 / 81 | 379 / 394 |
| SciFact | 0.029 / 0.048 | 0.449 / 0.667 | 23.797 / 35.838 | 262 / 262 | 211 / 211 | 10,953 / 16,432 |

All three explanations showed zero shared reads and zero temporary blocks read or written at both percentiles on every corpus. These are warm observations. Neither cold-cache nor concurrent behavior was tested.

### Observed access paths

- **Generated library.** The coverage body used the membership index once for seven rows. It probed the document and BM25 member indexes seven times each, with approximately 28 emitted tuples across loops per index. Ranking used `term_pkey` for one returned term and filtered 37 entries at the median. Posting expansion emitted 2 / 7 rows.
- **Confluence.** The body used a bitmap heap scan for 189 memberships, an index scan for 189 members and a sequential document scan returning **5,372** rows with 14 filtered. The small corpus shares a benchmark tenant with SciFact. A small result scope does not imply a correspondingly narrow physical scan. Ranking used `term_pkey` for one term, expanded 19 / 20 postings and scanned 175 / 189 member rows using `member_pkey`.
- **SciFact.** The body used one sequential scan each on membership, document and member. They emitted 5,183, 5,372 and 5,183 rows respectively, with 203, 14 and 203 filtered. Ranking used a one-row `term_pkey` index scan on each measured probe. The function scan expanding arrays emitted **773 / 1,164** postings. The member primary key, snapshot entry and live membership lookups each ran 773 / 1,164 loops. The document-version fetch for the final page returned eleven rows including the pagination lookahead.

The coverage join is material on SciFact even when the term dictionary is selective. The function and its separately planned body have different timing distributions. These measurements cannot establish an exclusive fraction of end-to-end time. Validate a stable parameterized rank plan against varying term selectivity and permission scopes before considering plan reuse.

The cost process recorded 240 seconds of waits for the Windows reserve. Budget checks ran outside timed operations. The minimum Windows sample including waits was 1,508 MiB. Linux MemAvailable was at least 5,981.75 MiB across five samples. The PostgreSQL cgroup sampled up to 243.59 MiB. Python peak working set was 72.35 MiB. These are separate views of shared physical memory.

## Controlled synthetic measurement

The [Linux CI run at 231de4a](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49696229019) exercised a separate three-document fixture on temporary PostgreSQL 16. It measured 21 samples in the integration suite. This measures the test runner and its synthetic database only.

| ms | Function | Body | Rank | Service |
| --- | ---: | ---: | ---: | ---: |
| P50 | 0.232 | 0.046 | 0.575 | 5.954 |
| P95 | 0.272 | 0.069 | 0.607 | 6.390 |

Function shared hits were 11/11 (P50/P95) and ranking hits 60/75. Both showed zero shared reads and temp blocks at both percentiles. The coverage body produced three membership rows via its primary key, used a bitmap heap scan on documents and a sequential member scan in three loops. The term scan returned one row and filtered seven at the median. Synthetic measurements are informational. The suite asserts authorization, redaction and the structure of the sample series, without timing gates.

## Scaling risks and design options

The current builder caps each generation at 10,000 documents, 200,000 terms and two million term-document pairs. Neither proposed scale is supported today. The following counts are **work estimates**, not latency predictions. Even a selective lookup currently validates all live members on each page. For a fully current corpus with one membership per document:

| Assumed corpus | Memberships to validate per page | Relative to 5,183 | At a hypothetical 10 requests/s |
| --- | ---: | ---: | ---: |
| 100,000 | 100,000 | 19.3× | 1,000,000/s |
| 511,962 | 511,962 | 98.8× | 5,119,620/s |

These figures omit index visits, repeated loops, excluded versions, concurrent readers, old generations and ranking. A join may scan every document in the tenant or table. Hash memory, spills, cache turnover, WAL during builds and contention can change sharply. The term primary key narrows dictionary lookup. Common terms can still expand large arrays into posting rows, aggregate candidates and sort scores before the top-K limit.

1. At 100,000, test a transactional corpus content revision. Advance it in the **same commit** for every attach, detach, revision, tombstone and restoration, including all memberships of a document shared by multiple corpora. Acquire affected locks in deterministic order and recheck write authorization. Bind the revision to the captured snapshot. Require a full comparison under publication locks for activation and rollback. Reject unknown or changed revisions. Keep the full read-time join until shadow comparisons and concurrent negative tests establish complete invalidation.
2. A fast path would compare the bound revision and active generation in the same authorized statement. Keep current-reader checks, forced RLS, live candidate filtering and cursor policy/epoch binding. Missing markers, untracked writers and mismatches must fail closed. A cache TTL cannot provide this guarantee. The existing in-flight request limits still apply.
3. Before 511,962, benchmark bounded posting blocks and partition pruning by tenant, corpus and generation under forced RLS. Bound build memory and validate counts and digests before atomic publication. Compare high- and low-frequency terms, retained generations and concurrent mutations. Track physical reads, temp blocks, peak memory and tail latency against exact ordered ranking and authorization checks. No partitioning, counters or approximate ranking are introduced here.

## Reproduction

Use a clean checkout, a verified local development database at `0008_bm25`, existing Windows bindings, the original generated-library receipt and pinned benchmark archives. Use the [project resource checks](../resource-budget.md) before each local workload. Run one command at a time. Keep both original FTS and BM25 generations. Never recreate the libraries, import a benchmark or re-pair keys for these checks.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m eks --status --library
& $python -m tools.bm25_cost
& $python -m tools.bm25_evaluation --bm25-regression
& $python -m tools.regression
```

The BM25-only regression verifies the independent digest. The FTS command verifies the original reference. For a deliberate independent candidate use `python -m tools.bm25_evaluation --reproduce-digest`. Its status is `reproduced_unverified` even if its metrics match. It cannot rewrite either reference. The default paired command verifies both. A dirty checkout, split change, missing publication or mismatched results stops the comparison.

For the final checks use `python -m pip check`, `python -m ruff check .`, `python -m ruff format --check .`, `npm.cmd --prefix web run build` and `python -m pytest -q --tb=short` with the test environment set only for pytest. The [original guide](scifact-bm25.md#reproduce-on-windows) covers the per-test Windows guard and isolated databases. Use `python -m tools.smoke --offline` and `python -m tools.smoke` for loopback health. Never simulate failure by stopping a shared database.

## Final verification

On a clean [231de4a checkout](https://github.com/KatheJin/enterprise-knowledge-search/commit/231de4ada4797b8226bb78db88d4d440cb19a3fd) the BM25-only command **recomputed and matched** the new reference with the same 807 eligible queries. The separate FTS regression matched its original 807 ordered Top-10 rows. The BM25 check used epoch 1 and reported zero WAL change during its measured pass. The Windows guard reported at least 2,072 MiB available during that verification and at least 2,167 MiB in the FTS regression. Neither repeat replaces the original formal experiment.

The [application workflow](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49696229019) at the verification revision passed 235 tests and seven subtests against a temporary PostgreSQL cluster. It also built the locked client and exercised offline and online HTTP readiness. The [separate dataset workflow](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49696228981) ran the standard-library suite. CLI tests use a deterministic clock to check recovery and the full 600-second timeout without a ten-minute sleep. Other tests reject a changed ranking despite unchanged aggregate scores, stale epochs, revoked grants, unauthorized probes, a busy port and premature readiness.

Windows passed 235 tests and seven subtests using the dedicated test database. Dependency, formatting and lint checks passed. The frontend built from the existing project dependencies. The first live launch exposed a CP932 encoding error in a punctuation character in the readiness announcement. The corrected message uses ASCII and has a CP932 regression assertion.

The Windows launch check exercised both the reader entry point and the workbench. An in-process harness let each real Uvicorn server finish startup, fetched the two health endpoints, home page, JavaScript and CSS over loopback (all 200), then requested graceful shutdown. The workbench reported one 30-second low-memory pause and resumed with 2,165 MiB available. A separate status check below the reserve returned immediately with exit code 1. No listener was started by status mode.

A deliberately occupied local socket was rejected. The offline database check used a bound non-listening test port. The revision and missing-build tests temporarily changed the expected marker and asset root **inside the verification process**. No actual schema or built asset was removed. All three faults produced actionable errors without a readiness announcement. Separate offline and online smoke tests returned liveness 200 in both cases, readiness 503 offline and 200 online.
