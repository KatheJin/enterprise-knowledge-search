# Static ingestion qualification on Windows

2026-12-14 · [Reproduction and contracts](../static-ingestion.md) · [Source integrity and rights](../datasets.md) · [Architecture decision](../adr/0005-canonical-persistence.md)

This run used the existing PostgreSQL 16.16 server on Windows with Docker Desktop and Python 3.12.2. Both project databases were already at `0003_reauthorize` from [PR #3](https://github.com/KatheJin/enterprise-knowledge-search/pull/3), merged as [45958d1](https://github.com/KatheJin/enterprise-knowledge-search/commit/45958d124f08b0038106a7ba16465819ce97eb93). Both main workflows passed on that base, [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49138720005) and [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49138718680). No schema change was required for Task 001C.

The owner accepted Task 001C at [87bbba8](https://github.com/KatheJin/enterprise-knowledge-search/commit/87bbba898934909c234873c12a48bd1ccefb7b48) in [PR #4](https://github.com/KatheJin/enterprise-knowledge-search/pull/4) on 2026-12-14. [Application CI](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49140415516) and [Dataset audit CI](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49140415493) passed on that revision.

## Measured outcomes

Two initialization calls returned `created` then `reused`. The second recorded zero database growth and zero change to the WAL insert position. The trusted local benchmark in `eks_dev` started with zero documents, versions, links and observations.

| Stage | Confluence | SciFact | Documents | Versions | Active links | Observations |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Initial catalog | 0 | 0 | 0 | 0 | 0 | 0 |
| Partial run | 189 | 1,354 | 1,543 | 1,543 | 1,543 | 1,543 |
| Completed after retry | 189 | 5,183 | 5,372 | 5,372 | 5,372 | 5,372 |
| Complete replay | 189 | 5,183 | 5,372 | 5,372 | 5,372 | 5,372 |
| Replay delta | 0 | 0 | 0 | 0 | 0 | 0 |

The original host check stopped between transactions when Windows availability reached 1.9985 GiB. The command reported `partial`. A separate count confirmed 1,543 rows in each table. The monitor now waits at the same threshold for up to ten minutes. After resource recovery the retry started from the beginning, replayed exactly 1,543 events and committed 3,829 new documents. No volume, credentials or data were reset. The next complete run replayed all 5,372 events. Both completed states had exactly one release per source and zero tombstones. Per-source counts came from the committed events and a separate joined database check after each complete run.

The verification command took 72.862 s. It read all 189 Confluence and 5,183 SciFact versions through `DocumentService` with the correct reader. All external IDs, original Unicode title and body fields, source metadata, relative locators, parser revisions, raw digests, content hashes, metadata fingerprints, event keys, releases and active links matched. Eight expected denials passed across the two corpora. Each denied the other reader, a forged tenant scope, importer reads and reader imports. Independent synthetic tenants cover cross-tenant attacks in the test database. No evaluation records were imported.

## Timing

Seconds measured by a monotonic clock. The validation column includes file verification, archive checks, the existing audit and the compressed snapshots. Each connector also ran a preflight pass over the full input before streaming the import. Parsing in the table measures the streaming pass. Write time includes SQLAlchemy, authorization, serialization, network, locking and transaction commit. Total command time includes initial checks, sampling and final probes. No concurrent integration tests were started in this project during the import.

| Command | Validation | Preflight Confluence / SciFact | Parse Confluence / SciFact | Write Confluence / SciFact | Total | Successful calls/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Interrupted | 0.457 | 0.061 / 0.683 | 0.063 / 0.333 | 2.830 / 20.278 | 26.246 | 58.79 |
| Recovery including replays | 0.309 | 0.045 / 0.503 | 0.058 / 1.076 | 2.679 / 68.903 | 76.211 | 70.49 |
| Full replay | 0.276 | 0.043 / 0.481 | 0.055 / 1.057 | 2.429 / 66.804 | 73.518 | 73.07 |

Initial population used 102.458 s of combined command time, including replay work and excluding the interval between commands. That yields 52.43 unique documents/s. Full replay took 28.940 s less than the combined initial commands and 2.693 s less than the recovery command. No uninterrupted empty-to-full duration was measured. Replayed calls still perform live authorization, hashing and database locking.

## Resource observations

| Command | Host minimum GiB | Linux minimum GiB | Python peak working set MiB | Container highest sample MiB | Container samples |
| --- | ---: | ---: | ---: | ---: | ---: |
| Interrupted | 1.9985 | 5.343 | 79.84 | 164.71 | 4 |
| Recovery | 3.208 | 5.334 | 80.03 | 181.34 | 11 |
| Full replay | 3.546 | 5.339 | 79.86 | 186.23 | 10 |

Host samples use Windows available physical memory. Linux reports `MemAvailable` from `/proc/meminfo`. Process figures use the Windows [peak working set counter](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters) observed during the run. Container samples read `memory.current`, including charged cache, at startup, roughly eight-second intervals and completion. They may miss short peaks. Separate `docker stats --no-stream` samples were 64.77 MiB before ingestion, 80.73 MiB after recovery and 80.48 MiB after replay against a 512 MiB cap. Docker and cgroup accounting differ. Project drive and database filesystem free space remained above 250 and 941 GiB respectively in the import samples.

The observed `pg_database_size` grew from 8,403,991 to 24,083,479 bytes across initial population, an increase of 14.95 MiB. A later replay started and ended at 24,165,399 bytes. The [cluster WAL insert position](https://www.postgresql.org/docs/16/functions-admin.html) advanced 22.22 MiB between the first start and recovery finish, including the intervening gap, and 2.42 MiB during full replay. This measures cluster activity across the observation windows. Background work may contribute and retained WAL disk usage can differ.

These observations apply to one bounded local workload and its particular interruption. They establish no capacity or latency guarantee for 500,000 documents.

## Regression checks

The pinned inputs retained all three sizes and SHA-256 hashes. The real audit reproduced both published reports. The independent standard-library suite passed 22 tests. The six original Status Monitor containers retained their IDs and start times with zero restarts. The API and database health indicators were healthy. The project retained its original container, network and volume. No neighboring application, port or database was used to run this workload.

The Windows suite passed 130 tests plus seven subtests. The original 101 cases remain. Synthetic inputs exercise unsafe archives, strict decoding, duplicate IDs, missing metadata, deterministic event keys, grant drift, binding loss, real PostgreSQL rollback, interrupted execution and replay. The independent standard-library audit and CI use no workstation inputs. Real-data measurements belong to Windows only.
