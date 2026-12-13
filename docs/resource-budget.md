# Resource budget and scale experiments

This plan uses the [file audit](reports/dataset-audit.md) for payload estimates. See the separate Windows measurements for [static ingestion](reports/static-ingestion.md) and [PostgreSQL retrieval](reports/lexical-performance.md). GPU experiments and larger scale trials remain planned. Hardware capacities below were supplied for planning and must be checked again before a run.

## Shared workstation

Windows 11, Ryzen 7 5800H (8 cores, 16 threads), 13.86 GiB visible RAM, RTX 3060 Laptop with 6 GiB VRAM and approximately 260 GiB free disk. Docker Linux sees 16 logical CPUs and about 6.70 GiB RAM. This ceiling is shared with existing workloads. Never add it to host RAM. Existing services own host ports 5432, 8000, 3000 and 9090. Leave their processes, networks, databases, volumes, settings and ports untouched.

The [Task 001A Windows preflight](../scripts/start-db.ps1) checks both ports and reserves the entire 512 MiB database cap in addition to 2 GiB on Windows and 1 GiB in Docker. Subtracting reported container usage from the Docker memory limit gives only a rough estimate. It omits VM and daemon overhead and cannot establish how much memory Linux actually has available. Keep host and guest readings separate in [qualification reports](reports/windows-qualification.md). Recheck actual availability before tests and while the API is running. The limits below guide later experiments.

- Measure idle and peak background load first. Start with one import worker, one build at a time, at most two CPU-heavy threads and a small database pool. Stream records in batches of 32–128 documents with a byte cap. Bound queues to two batches and checkpoint at batch boundaries.
- For a future isolated stack, start below 2.5 GiB combined container memory for this project (1.5 database, 0.5 API, 0.5 worker). Account for page cache, connections, sort memory and maintenance before increasing any limit. Keep at least 1 GiB spare inside Docker and 2 GiB available on the host. Reduce load or defer if background services leave less.
- For later embeddings, prefer a single GPU worker with a small pinned model, capped sequence length and token-budgeted batches. Begin with eight chunks, measure peak allocated and reserved memory, and halve on pressure. Target at least 1 GiB VRAM spare. Fall back to smaller batches or CPU. Never load the full embedding matrix onto the GPU.
- Measure actual free space on the host and inside the database storage location. Budget for the source, canonical payloads, versions, FTS, vectors, ANN structures, active and candidate generations, WAL, staging, checkpoints and recovery. Keep at least 30 GiB host disk free after projected peak use. No existing workload may be interrupted to make room.

## Payload estimates

For illustration only, assume 8 KiB of body per document, four chunks per document and one float32 vector per chunk. Raw vectors consume `documents × chunks × dimensions × 4 bytes`. Numbers below are MiB (2²⁰ bytes), rounded. The last column assumes two separate generations at 768 dimensions. No row includes database, ANN, tokenizer, model or filesystem overhead. These are payload sizes, not RAM requirements.

| Documents | Body | 384 dims | 768 dims | Two × 768 | Experiment and gate to advance |
| ---: | ---: | ---: | ---: | ---: | --- |
| 100 | 0.78 | 0.59 | 1.17 | 2.34 | Confirm mappings, permissions, replay and fixed query results. |
| 1,000 | 7.81 | 5.86 | 11.72 | 23.44 | Measure per-row storage, FTS build time and warm/cold latency. |
| 5,000 | 39.06 | 29.30 | 58.59 | 117.19 | Calibrate chunks and bytes on real text. Use the full 5,183-document SciFact corpus separately for judged runs. |
| 10,000 | 78.13 | 58.59 | 117.19 | 234.38 | Compare exact vector and lexical throughput. Interrupt and resume a batch. |
| 50,000 | 390.63 | 292.97 | 585.94 | 1,171.88 | Compare ANN recall to exact search on a fixed sample. Measure concurrent reads during rebuild. |
| 100,000 | 781.25 | 585.94 | 1,171.88 | 2,343.75 | Rehearse a two-generation switch, failure recovery, rollback and tombstone filtering under load. |
| 500,000 | 3,906.25 | 2,929.69 | 5,859.38 | 11,718.75 | Attempt only after projecting measured peak disk and memory. Benchmark bounded working sets and report the capacity limit if blocked. |

The audited slice averages about 10,255 code points per body and SciFact about 1,401. Neither establishes the byte or chunk mix of a 500,000-document corpus. Recompute the table with actual byte and token histograms, indexed rows per document and measured amplification at each tier. Doubling chunk count doubles raw vector storage.

## Run protocol and stop rules

1. Pin code, input selection and seed, hardware, background load, database settings, index recipe, query mix, warm-up count and test duration. Use deterministic synthetic or separately approved inputs for larger tiers. Report synthetic load results separately from relevance results. Never infer quality from an incomplete qrels subset.
2. First test a single reader and worker. Repeat at fixed concurrency 1, 2 and 4 only with headroom. Run at least three trials per setting, separating cold startup from warm measurements without flushing shared caches. Record document and chunk throughput, time to first searchable result, build and restore time, p50/p95/p99, failures and quality.
3. Log host available memory, per-process and container peak memory, swap, CPU, VRAM, disk growth, WAL and free space. Include both generations during a rebuild. Estimate next-tier peak from measured costs per document and fixed overhead, with an initial 30% contingency.
4. Stop on access-control failure, mismatched counts, unrecoverable checkpoints, sustained swapping, memory or disk reserve violations, resource exhaustion or degradation of neighboring services. Preserve the last good checkpoint. Record the bottleneck and revise batching or the target tier before retrying.
