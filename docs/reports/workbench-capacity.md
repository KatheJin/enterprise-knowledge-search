# Task 021H · Generated workbench input costs

## Measured scope

Windows, Python 3.12.2, one process, one producer, no browser or database workload during measurement. Each variant ran in a fresh interpreter in ascending order, with three passes per size, no warmup or cache flush. Generate small fixed multilingual rows, serialize UTF-8 JSON lines, compute an input digest, decode and verify every row, then count terms and posting pairs using the frozen analyzer. Each block holds at most 64 rows and 64 KiB. No real documents, server writes, browser uploads or models participate.

```powershell
.\.venv\Scripts\python.exe -B -m experiments.workbench.capacity --per-row
.\.venv\Scripts\python.exe -B -m experiments.workbench.capacity
```

| Rows | Blocks | Bytes | Terms | Posting pairs | Row decode median ms | Block decode ms, three passes | Block median ms |
| ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| 100 | 2 | 25,760 | 211 | 1,063 | 4.271 | 3.846, 3.390, 3.332 | 3.390 |
| 1,000 | 16 | 262,637 | 2,011 | 10,963 | 48.910 | 39.965, 32.802, 33.386 | 33.386 |
| 5,000 | 79 | 1,335,385 | 10,011 | 54,963 | 187.119 | 189.608, 160.567, 168.174 | 168.174 |

All 18 passes completed with zero failures. Input digests, term counts and posting counts matched across both variants. A separate instrumented 5,000-row pass attributed 259 of 398 ms cumulatively to frequency counting and 50 ms to JSON decoding. Preserve the analyzer. Decoding one bounded block at a time lowered the 5,000-row median by 10.1% in this small comparison. Sequential runs, scheduling and observed variation limit the inference to this fixture. No production ranking or ingestion changes follow from it.

| Rows | Block mode cumulative process peak MiB | Sampled host minimum MiB | Minimum free project drive GiB | Net drive change MiB |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 59.61 | 5,413 | 251.91 | 0.00 |
| 1,000 | 59.88 | 5,413 | 251.91 | 0.00 |
| 5,000 | 60.84 | 5,422 | 251.91 | 0.00 |

Host values are batch-boundary observations. The disk reading covers the drive, with no persistent fixture file. Peak CPU, swap and container use were not measured. Process CPU time has coarse timer resolution at these sizes. Keep the [resource reserves](../resource-budget.md) in force.

## Pending database validation

The local server was not running. Database import, FTS and BM25 publication, first-request and warm latency percentiles, database and WAL growth, and concurrent reader behavior at these sizes remain **unmeasured**. The ordinary regression suite does not run this ladder.

Only after separate approval on an already running, verified, current test database, use `python -m experiments.workbench.capacity --test-postgres --readers 1`. It checks the existing Windows and Docker reserves and test target, creates new synthetic workspaces with temporary bindings and leaves the synthetic rows in place. It never migrates the database. Plan for 18,300 persisted originals per reader setting, their versions, WAL and both generations. Review storage and the prior setting before considering 2 or 4 readers. Stop on reserve loss, sustained paging or disturbance to neighboring workloads. Do not retry a stopped ladder automatically.

The optional fixture times canonical writes of pre-parsed text, separate publications and 100 warm SearchService requests per method per trial. The first request per new reader pool is separate. It checks the expected hit and re-reads the authorized current version outside the search timer. Database size deltas can include unrelated test activity. No browser parsing, client rendering, relevance or large-corpus performance claim follows. The optional 10,000 tier remains deferred.
