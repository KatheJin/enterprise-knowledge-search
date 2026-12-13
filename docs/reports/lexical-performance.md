# Windows index and query measurements

Task 001D, 2026-12-14. Both corpora served authorized document results. Both partial GIN indexes were ready and valid. **None of the inspected execution plans selected GIN.** These measurements establish a local baseline for the present query path. They give no estimate of performance at 511,962 documents.

## Conditions

Measured commit `d00b18dca6d47f040012bd8607a28304277119d1` used Python 3.12.2 and PostgreSQL 16.16 on the [existing local stack](../development.md). The shared Windows workstation has a Ryzen 7 5800H with 16 logical processors. The PostgreSQL container has one CPU and a 512 MiB memory cap, listening on `127.0.0.1:5433`. The Windows operator verified the local Docker Desktop named pipe and project before the run. No parallel load test, restart, shared cache flush or planner override was used.

Upgraded the existing test and development databases from `0003_reauthorize` to `0004_lexical` and verified repeated upgrades. Reused the original credentials, network, volume and 5,372 already imported documents. After publication the benchmark still had 5,372 versions, 5,372 active memberships, 5,372 observations and zero tombstones. All three input sizes and SHA-256 values matched the pinned manifest. See [reproduction steps](../architecture/lexical-retrieval.md) and [the runner](../../tools/lexical_baseline.py).

## First publication

| Corpus | Documents | Posting rows | Snapshot s | Build s | Activate s | GIN bytes | Database growth MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Confluence | 189 | 189 | 0.0772 | 0.8993 | 0.4842 | 1,236,992 | 3.1875 |
| SciFact | 5,183 | 5,183 | 0.5455 | 3.6681 | 1.5471 | 4,571,136 | 16.7500 |

Both slots reached epoch 1 with [en-or-v1](../architecture/lexical-retrieval.md#frozen-recipe-en-or-v1). The independent archive digests agreed with the snapshots.

| Corpus | Logical SHA-256 |
| --- | --- |
| Confluence | `bc718e6003bdb41778f365fc7b08a5b824b601328ee317b73a0b4f0cbe6091ad` |
| SciFact | `6b15067a3fc5075584f6fdc40ec38923c99393efe158a088c72bb313a6dabe7a` |

Elapsed times include opening and committing each operator transaction. Build includes vectorization, index creation, statistics and validation. Activation includes revalidation. Separate resource probes and input verification are outside these timings. GIN size uses `pg_relation_size`. Whole database sizes before either build, after Confluence and after SciFact were 24,443,927, 27,786,263 and 45,349,911 bytes. Growth includes snapshots, projections, other indexes and catalog allocations. WAL and transient build space are outside this measure. Rebuilds retain older generations.

## Short keyword probes

For each corpus, discard the runtime connection pool after readiness and time one full request. The first request includes a new connection and leaves PostgreSQL and OS caches as found. A fully cold server was not measured. Prime each of the three fixed synthetic keywords once, then perform ten serial cycles of three Top-10 requests. Priming returned 10, 10 and 5 hits for Confluence and 10 each for SciFact.

| Corpus | First request ms | Warm n | Warm P50 ms | Warm P95 ms | Warm P99 ms | Warm requests/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Confluence | 77.75 | 30 | 21.29 | 25.63 | 26.11 | 46.48 |
| SciFact | 66.17 | 30 | 36.23 | 43.75 | 43.79 | 27.04 |

`perf_counter` measures the local SearchService call including identity checks, database work, results and cursor creation. Resource checks, CLI interaction, metric computation and disk logging are excluded. Throughput is request count divided by summed call duration at concurrency one. Use nearest-rank percentiles. With 30 calls P99 is the maximum. This is one qualification run, with limited tail precision. The [807 judged SciFact requests](scifact-fts.md#timings-for-these-queries) have a different query mix and separate timings.

## What the planner did

The trusted diagnostic function executed `EXPLAIN (ANALYZE, FORMAT JSON)` on the same parameterized statement, acting as the search function owner with the reader binding and forced RLS. It used the same three keywords, limit ten, no filters or cursor. Plan execution times exclude client work and include instrumentation.

| Corpus | Posting access, three probes | Execution ms in probe order | GIN plans |
| --- | --- | --- | ---: |
| Confluence | Ordinary Index Scan | 3.783, 6.002, 3.068 | 0/3 |
| SciFact | Sequential Scan | 30.330, 60.887, 13.356 | 0/3 |

Four additional synthetic probes per corpus also left `@@` as a filter with no GIN access. For a term absent from the index vocabulary, the Confluence path filtered 189 rows and the SciFact path examined the shared 5,372-row posting relation. Sequential and bitmap scans were enabled. Both GIN indexes passed `indisvalid` and `indisready` checks.

Corpus size, selectivity and the [row security evaluation order](https://www.postgresql.org/docs/16/ddl-rowsecurity.html) can affect available plans. The observed `tsvector @@ tsquery` implementation was not marked `LEAKPROOF`. PostgreSQL documents [restrictions on index paths under security barriers](https://www.postgresql.org/docs/16/rules-privileges.html). The observations do not isolate one cause. Before scaling, compare protected query plans and candidate costs with the same live access checks. Preserve forced RLS and normal planner settings.

## Resource observations

| Operation | Samples | Python peak MiB | PostgreSQL container max sampled MiB | Min Windows available GiB | Min Linux available GiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Build Confluence | 4 | 74.79 | 190.51 | 3.622 | 5.345 |
| Build SciFact | 4 | 79.22 | 240.91 | 3.552 | 5.318 |
| Measure Confluence | 2 | 74.67 | 243.15 | 3.684 | 5.318 |
| Measure SciFact | 7 | 78.23 | 250.09 | 3.634 | 5.309 |

Python uses the Windows process peak working set through the final sample. Container samples read cgroup `memory.current` including cache. Short spikes may be missed. The sample count refers to full resource checks. Windows physical availability is checked more often between requests. Linux `MemAvailable` comes from the guest and differs from both the container limit and a subtraction of Docker usage from its memory ceiling. Host and guest memory overlap. The [budget checks](../../tools/ingest_resources.py) retained the 2 GiB host, 1 GiB guest and 31 GiB disk guards throughout.

## Regression evidence

The Windows suite passed 145 tests and 7 subtests, including 130 existing tests. [PostgreSQL cases](../../tests/application/test_lexical.py) exercise failed publications, concurrent activation, rollback, independent corpora, current versions, deletion, pagination, reader isolation, direct SQL denial and revocation between admission and disclosure. Both local CLI checks verified result shape privately. Loopback liveness and readiness returned 200 and 503 with the dependency unavailable, then 200 and 200 against each online target. The six existing neighboring containers stayed running with zero reported restarts and healthy API and database checks.
