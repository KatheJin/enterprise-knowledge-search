# Task 020A · Windows retrieval comparison

Measured on 2026-12-16 on a shared Windows workstation. Draft [PR #14](https://github.com/KatheJin/enterprise-knowledge-search/pull/14) adds one BM25 profile. **FTS remains the default.** On this split BM25 returned more judged relevant documents and placed the first relevant result higher on average. Validation Recall@10 increased by 0.163110, MRR@10 by 0.164678 and nDCG@10 by 0.167505.

## Experimental controls

- [Core and protocol](https://github.com/KatheJin/enterprise-knowledge-search/commit/08d7fb4a93a9541d63020620ba48686a7cc06fbf) preceded the first build and all judged calls. [Executable comparison](https://github.com/KatheJin/enterprise-knowledge-search/commit/48da0ca2f7c016e7638cd3be7f9a0993ec13b6e2) ran on a clean branch. Both use the same scorer and [frozen design](../architecture/bm25.md).
- The three [manifest inputs](../dataset-manifest.json) passed verification. Both benchmark snapshot digests recomputed from the archives matched their active publications. SciFact has 5,183 documents and logical digest `6b15067a3fc5075584f6fdc40ec38923c99393efe158a088c72bb313a6dabe7a`. Each profile served its first generation at epoch 1. Private identifiers stay local.
- [Frozen split](scifact-fts.md) SHA-256 `29ab4a0fd10ad7d636ec880b87240f78cd80de82107aa3ca267999b075d20e70`. Only train judgments were scored. Exclude two exact-text train collisions. Keep 300 Test IDs sealed. Queries and qrels were outside the document index. No parameter search or Validation tuning.
- The [runner](../../tools/bm25_evaluation.py) used one Python process, one reader and SearchService. FTS ran first, then BM25. Each method ran three unscored service probes and three plan probes, then one serial pass over Development followed by Validation at K=10. No optional filters, reranking, cache flush or plan overrides. The generation was checked on every successful page and both publications were rechecked after each pass.
- FTS used `en-or-v1` with PostgreSQL English analysis, stemming, weighted title/body and normalized `ts_rank`. BM25 used `bm25-en-v1`, `unicode-words-en-v1`, k1 = 1.2, b = 0.75, positive IDF, exact term counts, a separate stop list, equal title/body contribution, no stemming and one contribution per distinct query term. The differences include tokenization, term statistics, field treatment and the scoring rule. This experiment cannot isolate the effect of the formula.
- Python 3.12.2, PostgreSQL 16.16, Docker Engine 29.9.2, Ryzen 7 5800H, Windows 11 with 13.86 GiB visible RAM. The database used one CPU, 512 MiB, 64 MiB shared buffers and 24 maximum connections. No extra runtime dependencies. No vector extension or model was used.

## Quality measured on SciFact

| Group | Profile | IDs | Recall@5 | Recall@10 | Precision@5 | Precision@10 | MRR@10 | nDCG@10 | Empty | Failed |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | FTS | 643 | 0.453992 | 0.556895 | 0.101089 | 0.063297 | 0.393742 | 0.426904 | 0 | 0 |
| Development | BM25 | 643 | 0.732633 | 0.804821 | 0.162364 | 0.090513 | 0.643379 | 0.677579 | 0 | 0 |
| Validation | FTS | 164 | 0.523780 | 0.588313 | 0.115854 | 0.065244 | 0.436065 | 0.464984 | 0 | 0 |
| Validation | BM25 | 164 | 0.691768 | 0.751423 | 0.148780 | 0.082317 | 0.600743 | 0.632489 | 0 | 0 |

Metrics are per-query macro means with the same [code](../../tools/retrieval_metrics.py) and sparse judgments as the original study. All 807 ordered FTS Top-10 rows matched the original ledger by SHA-256 in memory. The Confluence slice only checks functionality and isolation. No full-corpus or general enterprise quality claim follows.

## Measured search cost

| Group | Profile | p50 ms | p95 ms | p99 ms | Queries/s |
| --- | --- | ---: | ---: | ---: | ---: |
| Development | FTS | 97.99 | 174.33 | 224.64 | 9.57 |
| Development | BM25 | 78.13 | 133.17 | 209.44 | 11.96 |
| Validation | FTS | 98.90 | 187.35 | 244.26 | 9.49 |
| Validation | BM25 | 79.28 | 124.42 | 207.83 | 11.78 |

The timing window for each request includes authorization, connection use, query analysis, retrieval and page construction. Throughput divides the number of requests by their summed service times. The wider pass timer includes label processing, guards, in-memory ranking records and metric aggregation.

| Profile | Pass seconds | Python CPU s | Container CPU s | Cluster WAL change |
| --- | ---: | ---: | ---: | ---: |
| FTS | 87.316 | 4.844 | 72.770 | 0 B |
| BM25 | 70.073 | 4.672 | 56.204 | 0 B |

The comparison process reached 77.45 MiB peak working set. Across 23 budget samples PostgreSQL cgroup memory reached 232.27 MiB, Linux MemAvailable stayed at or above 5,994.93 MiB and host checks saw at least 2,364.38 MiB available. The development database stayed at 67,943,447 bytes during the comparison. CPU times are cumulative process and cgroup differences. Container memory includes cache and is a sampled maximum. It differs from Docker CLI usage. Windows and Linux share physical RAM. Do not add the two readings.

BM25 had lower measured latency in this pass. Fixed order, shared cache, varying system load and a single pass limit that observation. The [historical FTS timing](lexical-performance.md) came from another run. Ranking equality is the regression gate. The study does not establish a general speedup.

## Index work and plans

| Publication | Documents | Elapsed s | Python CPU s | Container CPU s | BM25 growth MiB | WAL delta MiB | Python peak MiB | Cgroup sample max MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SciFact | 5,183 | 27.173 | 8.484 | 14.122 | 17.094 | 21.498 | 88.98 | 207.05 |
| Confluence | 189 | 5.237 | 1.828 | 2.814 | 3.930 | 4.714 | 76.00 | 219.37 |

The capture-to-activation interval includes term projection, validation and statistics refresh. Growth measures changes in total table storage including indexes and TOAST for the BM25 schema. WAL deltas are cluster-wide. The original FTS generations stayed in place. Their [first build measurements](lexical-performance.md) remain historical. After the two publications BM25 occupied 22,151,168 bytes. SciFact had 830,933 analyzed tokens, 35,894 distinct terms and mean document length 160.319. Neither source needed a new canonical copy.

Three controlled one-term EXPLAIN ANALYZE probes per method ran with scoped reader bindings under forced RLS. Only aggregate plan facts are public. FTS used sequential posting scans on all three, consistent with the [GIN investigation](gin-plans.md). BM25 used `term_pkey` index scans on all three. Each targeted one row with four shared buffer hits and no shared reads. Execution times ranged from 7.704 to 28.555 ms for BM25 and 21.820 to 41.235 ms for FTS. These plans cover the inner ranking statements. Live admission and BM25's full current-membership check also contribute to service latency.

The synthetic PostgreSQL probe checks a three-document corpus and a single matching term row. Other fixtures exercise ties, long repeated terms, failed builds, revocation, rollback, stale versions, tombstones and competing publications. At larger sizes the full coverage join and high-frequency posting expansion may dominate. Measure bounded blocks, sharding or partition pruning before considering a larger engine. The current builder caps a generation at 10,000 documents, 200,000 terms and 2,000,000 postings. It cannot handle 511,962 documents directly.

## Access and recovery boundaries

The local operator uses short transactions to construct independent BM25 generations from a current FTS snapshot. All five BM25 tables force tenant RLS. Only the protected search function is granted to runtime. The application selects a reader from an existing assignment and checks live authorization. The serving query rejects stale corpus statistics. A changed corpus requires an explicit new BM25 publication after the canonical and FTS updates. A failed candidate never replaces a ready generation. Rollback checks current membership and epoch and retains history.

Cursor signatures bind tenant, principal, corpus, query, page size, filters, profile and recipe. Their payload binds generation, serving epoch and policy revision. Both directions of cross-method cursor reuse fail. A revocation committed before a new admission takes effect on the new operation. In-flight work and already disclosed pages retain the [existing limits](../security/threat-model.md).

Corpus-wide term frequencies and lengths assume a common readable set. With future document ACLs, scores, ordering, counts and timing could reveal hidden content even after filtering hits. Define and test authorized statistics or explicitly assessed disclosure boundaries before enabling finer-grained use. A future backend must share the same scope, identity and version rules and publish its own recipe and generation. No cross-profile probability calibration or fusion is implemented.

## Windows qualification

- Docker Desktop used the local Linux named pipe. The original PostgreSQL 16 container, Compose identity, pinned image, volume, network, data layout, port and available resources were checked before starting the same container. PostgreSQL skipped initialization, replayed WAL after interruption and reached healthy status on loopback port 5433. No volume replacement, credential reset, import or FTS rebuild took place. Recovery logs do not identify the cause of the earlier exit.
- Both `eks_test` and `eks_dev` advanced from `0007_originals` to `0008_bm25`. A repeated upgrade and revision checks through runtime and operator connections agreed. A tenant-scoped SHA-256 over sorted row digests for 13 canonical, grant and FTS tables matched before and after. Each of documents, versions, memberships and observations had 5,372 rows. The active FTS counts stayed at 189 and 5,183, both at epoch 1. All 16 generated original versions matched their stored digests, source revisions and import observations.
- After the paired measurement, both existing generated libraries published BM25 independently and returned seven hits each. After each publication, the SciFact BM25 fingerprint across five tables and three complete probe pages including scores were identical. The separate `tools.regression` run again matched all 807 ordered rankings. It waited 300 seconds at safe boundaries for the 2 GiB Windows reserve. Its times are excluded from the paired study. The study itself sampled at least 256.59 GiB free on the project drive and 941.87 GiB free on the database filesystem. Virtual filesystem space does not guarantee equivalent physical free space.
- [Product checks](https://github.com/KatheJin/enterprise-knowledge-search/commit/c29a0fd46305e8a144d73123a52c9b6d4de19b17) exercised both methods over loopback on both benchmarks. The HTTP checks covered profile discovery, distinct pages, detail/version consistency, CLI parity and denial of tampered or cross-method cursors. Chrome exercised sign-in, search, method changes, pagination, mobile layout, origin checks and logout. The generated-library inspection also verified Unicode, PDF positions, original bytes and operator relocking. The [screenshot](../screenshots/orchard-bm25.png) contains only generated sample files. No benchmark result text is published.
- Final Windows run at the product revision passed 218 tests and 7 subtests in 117.06 seconds, including real PostgreSQL. The 22 standard-library audit tests also passed separately. Dependency checks, Ruff, format checks and the locked web build passed. HTTP liveness returned 200 in both modes. Readiness returned 503 with an unavailable target and 200 online. The final storage check reported 67,976,215 bytes for development and 22,175,744 bytes for all four BM25 publications combined. All four were current at epoch 1.

## Reproduce on Windows

Use the [existing qualified project](../development.md), locked Python environment, local bindings, synthetic library receipt and verified external archives. Use the [resource budget](../resource-budget.md) before each group. Keep a single heavy task active. Retain 2 GiB on Windows, 1 GiB available in Linux and 31 GiB free on each checked filesystem. Confirm the local Docker context and identity before any database operation. On an already migrated workstation check revision only. For the original upgrade we ran `python -m alembic upgrade 0008_bm25`, `python -m alembic upgrade head` and `python -m alembic current` separately on the verified test and development targets. Never downgrade to replay.

The following commands show the qualification steps grouped by purpose. Run each separately and stop on error. The Windows pytest run also checked [WindowsBudget](../../tools/ingest_resources.py) between cases via a pytest setup hook. The two standalone CI workflows use synthetic inputs. CI does not run the private comparison or the local browser checks.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pip check
& $python -m ruff check .
& $python -m ruff format --check .
& $python -m unittest discover -s tests -v
$env:EKS_ENVIRONMENT = 'test'
& $python -m alembic current
& $python -m pytest -q --tb=short
$env:EKS_ENVIRONMENT = 'development'
& $python -m alembic current
& $python -m tools.bm25 scifact status
& $python -m tools.bm25 confluence status
# First publication only, after verifying there is no existing publication
# & $python -m tools.bm25 scifact build
# & $python -m tools.bm25 confluence build
```

Use the measured comparator revision above for exact protocol provenance. A later clean revision records its own commit. The paired command reads the existing publications. Keep the split fixed and report any repeat separately. Use the second command alone for a routine FTS regression.

```powershell
& $python -m tools.bm25_evaluation
& $python -m tools.regression
```

For product checks, use the integrated revision or later, installed Chrome, a free configured loopback port and the existing generated library. For an additional generated library use the same status and first-publication commands with its verified local UUID. Inspect mode requires the original synthetic receipt. Keep the benchmark output private.

```powershell
npm.cmd --prefix web ci --ignore-scripts --no-fund --no-audit --prefer-offline
npm.cmd --prefix web run build
& $python -m eks --status --library
& $python -m tools.smoke --offline
& $python -m tools.smoke
& $python -m tools.web_check --both
& $python -m tools.browser_check --both
& $python -m tools.knowledge_check inspect --bm25
git diff --check
git diff --cached --check
git status --short
```

## Future resource planning

These are design estimates for a separate approval. The current server did not list the vector extension. No model, GPU runtime, PyTorch, Sentence Transformers or pgvector was installed for this work.

1. Keep the current PostgreSQL image and volume intact. Test a trusted, digest-pinned PG16 build with [pgvector](https://github.com/pgvector/pgvector) on a separate local project, port, network and new volume. Verify extension and server versions, synthetic restore, schema ownership, forced RLS and denial of runtime DDL. Require a verified backup, restore rehearsal and reviewed forward migration under a separate operator before considering real data. Preserve the original instance as a fallback. Start with exact nearest neighbors. Compare HNSW or IVFFlat against authorized exact results under selective filters, measuring recall, build storage and live visibility.
2. [MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) is a 384-dimensional English candidate. Its [safetensors weights](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/main) alone are 90.9 MB. Compare truncating documents with indexing bounded chunks, pinning tokenizer, overlap and pooling rules. Aggregate chunk results to unique documents before scoring document qrels. Chunk-level evidence would need separate judgments.
3. Float32 values alone take 7.59 MiB for one vector per SciFact document or 30.37 MiB for four. For 511,962 documents that becomes 749.94 MiB or 2.93 GiB. [Vector storage](https://github.com/pgvector/pgvector#vector-type) adds eight bytes per vector before row, mapping, index, WAL, backup and retained generation costs. Two generations of four 768-dimensional vectors per document would already require about 11.72 GiB in values.
4. The workstation has an RTX 3060 Laptop with 6 GiB VRAM and driver 581.80. Python 3.12 falls within the [PyTorch Windows range](https://pytorch.org/get-started/locally/). The driver exceeds the [CUDA 12.x family floor](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html). Verify the exact wheel, GPU architecture and [Sentence Transformers requirements](https://www.sbert.net/docs/installation.html) together in isolation. No CUDA compatibility test has run. Provisionally allow 5 GiB of downloads for dependencies and 15 GiB of disk space for the environment and cache above the reserve. Resolve hashes, licenses and actual transfer sizes first. Start with CPU correctness, then one GPU worker and at most eight short inputs per batch. Measure peak RAM and VRAM, retain at least 1 GiB spare VRAM and all existing resource reserves. Defer on a busy host.
