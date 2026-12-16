# BGE CPU qualification on Windows

Task 020B-1 · 2026-12-16 · [PR #15](https://github.com/KatheJin/enterprise-knowledge-search/pull/15) · base `0715682` · [recipe](../architecture/embedding.md) · [reproduction](../development.md#isolated-embedding-experiment)

## Scope and integrity

Generated inputs only. No SciFact scoring, benchmark files, databases, application keys, GPU, downloads during inference or changes to lexical search. This exercise tests engineering compatibility with mixed Unicode and truncation. Multilingual relevance and real document latency remain unknown.

* Python 3.12.2 Windows x64 with [ONNX Runtime CPU](https://pypi.org/project/onnxruntime/1.32.0/) 1.32.0, [Tokenizers](https://pypi.org/project/tokenizers/0.22.2/) 0.22.2 and [NumPy](https://pypi.org/project/numpy/2.5.5/) 2.5.5. Verified the 18-wheel dependency closure against Windows environment markers, wheel metadata, PyPI digests and hash-checked offline installation. Both environments passed `pip check`. The original application environment received no packages.
* The [official BAAI files](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a) declare MIT. Pinned model SHA-256 is `828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35`. Verified the LFS size and digest. Verified small files against Git blob IDs at that revision and recorded SHA-256 for each runtime file in the [manifest](../../eks/bge_assets.py). The tokenizer **data** belongs to that model release. The [Tokenizers library](https://github.com/huggingface/tokenizers/blob/main/LICENSE) declares Apache-2.0. The CPU runtime declares MIT and NumPy uses BSD-3-Clause with bundled third-party notices. Reviewed distribution license metadata and included notices. See the [wheel lock](../../requirements-embedding-win.lock) for transitive declarations. Keep upstream notices with any redistributed package. No model or binary dependencies are distributed here.
* Read-only inspection of the ONNX graph found 197 FP32 initializers. The file and the live CPU session agreed on three rank-two int64 inputs (`input_ids`, `attention_mask`, `token_type_ids`) and one FP32 `last_hidden_state` with dynamic batch and sequence axes and width 384. Only the CLS row is pooled.

### Download and local disk accounting

| Item | Bytes | MiB |
| --- | ---: | ---: |
| Windows wheel archives | 34,639,751 | 33.04 |
| Model, tokenizer, configuration and model card | 133,901,145 | 127.70 |
| Metadata and partial response reads | 20,370,088 | 19.43 |
| Total HTTP body accounting | 188,910,984 | 180.16 |
| ONNX file alone, included above | 133,093,490 | 126.93 |
| Seven runtime files, included above | 133,806,362 | 127.61 |
| Installed site-packages | 109,579,609 | 104.50 |
| Full isolated environment including site-packages | 111,115,086 | 105.97 |

The acquisition plan covered 168,540,896 payload bytes plus metadata against a 500 MiB cap. The total counts response bytes consumed, including the two partial metadata reads. It excludes TLS and transport overhead, remote documentation lookups and the ordinary Git/CI workflow. This is not a network packet measurement. Model directory, wheel cache and installed environment together used 266.70 MiB by file length at setup, excluding metadata scratch files, filesystem allocation overhead and the shared Python installation. Including local metadata scratch files and transfer counts, the experiment directory plus environment measured 282.33 MiB by file length after the run. No vectors were saved.

## Protocol

One Windows machine with 13.86 GiB visible RAM, eight cores and 16 logical processors. One inference worker with two intra-op threads. No competing high-load job was started. A second thread samples resource counters only. The driver checks free space on the project drive (31 GiB minimum) and reserves 2,048 MiB of host memory throughout.

| Stage | Additional available memory required | Basis |
| --- | ---: | --- |
| Bounded transfer or verification | 64 MiB | Streaming hashes and small metadata |
| Environment setup / unit checks | 192 / 128 MiB | Binary wheels only / synthetic arrays |
| Fresh model process | 448 MiB | Roughly three times model bytes plus runtime headroom |
| Short batch with model loaded | 64 MiB | At most 16 rows of 32 tokens in the timed workload |
| Longer batch with model loaded | 128 MiB | Up to 16 × 128 or one × 512 for the truncation probe |

These are admission estimates, separate from measured usage. The driver checks at batch boundaries and samples roughly every 50 ms where scheduling permits. A missed cushion triggers a wait at 30-second intervals for up to ten minutes. A sampled reserve breach ends the run at the next safe boundary. Release the experiment process on failure. Never reclaim another project's resources.

Measure process-cold Python imports separately from verified model loading, which includes file hashing, dependency checks, native imports and session setup. No shared caches are cleared. Time the first query separately. Warm measurements use `perf_counter`, three passes per shape and a fixed order. Measure tokenization through validation, excluding text generation, admission waits, printing and post-call bookkeeping. Count both special tokens and the query prefix, excluding padding. The two synthetic words alternate across document rows. Each timed query trial alternates two generated 12-token queries for 100 calls, 50 per query. The first query is outside those trials. Results are workload-specific.

Each percentile uses nearest rank over individual timed **calls**. One document call covers a batch including any smaller final batch. CPU equivalents are process CPU seconds divided by timed wall seconds. Short series are sensitive to Windows CPU accounting granularity. Peak working set is a process lifetime counter. Private bytes and available memory are sampled extrema and can miss transients.

## Local measurements

The earlier pilot was excluded. It reached the 10-record step before the reserve guard held further work. A separate host reading was 1,985 MiB. The pilot also exposed coarse short-call timing on Python 3.12 for Windows. The measured series below uses the high-resolution clock and restarted with the same memory thresholds after natural recovery.

The formal run admitted the worker at 2,523 MiB available. Host CPU sampled at 12% before admission. One fresh process took **376.195 ms** for provider imports and **12,142.903 ms** for verified model load. The first query took **8.565 ms**. These are individual observations. They do not estimate a cold-start distribution.

The real provider passed repeated query encoding, prefix equivalence, single versus mixed-length padded batches at 1, 4, 8 and 16 rows, Unicode inputs, rejection of blank queries, unit norm within 1e-6 and truncation from 602 to 512 tokens with the same result as the retained prefix. Maximum absolute component difference was zero on those comparisons, against a 2e-5 tolerance. Do not assume bitwise equality on other machines.

Each table cell is the median of three trial summaries, except the last column which shows the full throughput range. The query row has 100 calls **per trial**. Each document trial has the stated number of rows. Time percentiles are per call in milliseconds, not pooled percentiles or inferred per-document latency. For a partial final batch, its timing has equal weight. Small call counts make tail estimates weak, especially when a percentile is just the observed maximum.

| Rows | Tokens per row | Batch cap | Calls | Rows/s | Tokens/s | P50 ms | P95 ms | P99 ms | CPU cores | Rows/s range |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| query | 12 | 1 | 100 | 149.03 | 1788.41 | 6.473 | 7.703 | 8.205 | 1.746 | 147.45–157.29 |
| 10 | 32 | 1 | 10 | 77.67 | 2485.33 | 12.558 | 15.042 | 15.042 | 1.82 | 70.67–78.94 |
| 10 | 32 | 4 | 3 | 97.52 | 3120.65 | 39.856 | 41.256 | 41.256 | 1.829 | 94.34–97.87 |
| 10 | 32 | 8 | 2 | 94.03 | 3009.05 | 21.884 | 84.462 | 84.462 | 1.91 | 92.09–98.3 |
| 10 | 32 | 16 | 1 | 101.35 | 3243.08 | 98.672 | 98.672 | 98.672 | 1.761 | 96.27–102.45 |
| 100 | 32 | 1 | 100 | 74.87 | 2395.85 | 13.155 | 15.558 | 17.681 | 1.76 | 71.8–76.12 |
| 100 | 32 | 4 | 25 | 83.8 | 2681.73 | 45.346 | 64.47 | 80.207 | 1.702 | 76.93–85.1 |
| 100 | 32 | 8 | 13 | 96.4 | 3084.85 | 82.643 | 89.684 | 89.684 | 1.883 | 84.26–96.42 |
| 100 | 32 | 16 | 7 | 92.41 | 2957 | 170.072 | 183.392 | 183.392 | 1.907 | 82.45–98.7 |
| 100 | 128 | 1 | 100 | 20.73 | 2653.71 | 45.387 | 60.507 | 62.382 | 1.836 | 18.35–21.88 |
| 100 | 128 | 4 | 25 | 22.5 | 2880.11 | 172.867 | 219.06 | 233.42 | 1.891 | 17.42–23.14 |
| 100 | 128 | 8 | 13 | 22.88 | 2928.06 | 352.682 | 372.839 | 372.839 | 1.902 | 16.44–23.21 |
| 100 | 128 | 16 | 7 | 19.21 | 2458.9 | 776.186 | 905.727 | 905.727 | 1.906 | 19.13–22.29 |
| 1000 | 32 | 1 | 1000 | 75.4 | 2412.9 | 12.78 | 16.066 | 21.208 | 1.76 | 74.41–75.91 |
| 1000 | 32 | 4 | 250 | 92.86 | 2971.47 | 41.663 | 52.718 | 63.016 | 1.805 | 85.3–94.2 |
| 1000 | 32 | 8 | 125 | 95.6 | 3059.28 | 81.992 | 95.492 | 117.286 | 1.888 | 86.15–97.41 |
| 1000 | 32 | 16 | 63 | 94.85 | 3035.13 | 165.683 | 181.094 | 234.92 | 1.897 | 91.99–99.04 |

All 48 document trial summaries and three query summaries were present. The 5,232 document calls covered 14,520 generated rows across repetitions, totaling 579,840 retained tokens. Document calls consumed 211.46 seconds of timed wall time. The process exited successfully with a final `complete` event.

* Peak process working set was **254.77 MiB**. Maximum sampled private bytes were **227.12 MiB**. Minimum sampled available host memory during the formal run was **2,246.29 MiB**. A separate reading after the process exited fell to 1,853 MiB. Host headroom is variable even without the model.
* At 1,000 short rows, batch 8 reached 95.60 rows/s compared with 92.86 for batch 4. The trial ranges overlap. At 128 tokens, batch 4 reached 22.50 rows/s with a 172.87 ms median call compared with 22.88 rows/s and 352.68 ms at batch 8. Keep four as the initial compromise for responsiveness. Consider eight for short, homogeneous offline work only after a fresh resource check. Batch 16 did not consistently improve throughput.
* At 32 tokens and 1,000 rows the process used around 1.76–1.90 logical CPU equivalents during timed calls, approximately 11–12% of the 16 logical processor capacity. This includes process overhead. It is separate from the whole-machine CPU sample.
* The 19 synthetic unit tests passed locally in the experiment environment. The application environment and experiment lock checks and both Ruff checks passed. [Application CI](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49718340757) on the implementation commit passed 254 tests and 7 subtests, including real PostgreSQL on an ephemeral runner. [Dataset audit CI](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49718340787) passed its 22 tests separately. Those tests overlap with the full suite. CI did not load BGE. No workstation database test was needed for this isolated change.

## Review correction and future records

Task 020B-1A corrects the query workload description above from the original driver at `69ac50c`. All measurements remain those of the original run. No historical trial file has been reconstructed. The original worker sampled again for its admission message without enforcing that reading and did not recheck the full cushion after import. Its reported minimum does not establish that the new admission checks would have passed.

Future runs check the full 2,496 MiB before import and again before load. The separate import and load timers exclude any intervening wait. The load timer now includes tokenizing the fixed instruction once. Timed calls still encode each input once and now validate retained content. Compare future timings as measurements of a revised implementation, with the same generated workload. Keep runs separate. See the [sampling limits](../architecture/embedding.md#input-admission-and-resource-checks-after-review).

### Optional local reproduction

Use the [isolated environment](../development.md#isolated-embedding-experiment) with verified local assets and the same reserves. Choose one command at a time. Smoke mode exercises real inference, body validation and truncation without the timed series. Only `smoke_complete` and exit zero indicate a successful smoke check.

```powershell
$ep = '.\.venv-embedding\Scripts\python.exe'
& $ep -m tools.embedding_check --smoke
```

For a future **full** measurement on a clean checkout, use the following commands. Supply the generated filename printed after successful recording, without a directory.

```powershell
& $ep -m tools.embedding_check --record
if ($LASTEXITCODE -ne 0) { throw 'Qualification stopped' }
$file = Read-Host 'Recorded JSONL filename'
& $ep -m tools.embedding_record $file
```

The recorder writes UTF-8 JSON Lines under ignored `artifacts/embedding-020b1/runs/`. It retains the commit, profile, model revision, input policy, CPU and workload settings, resource observations and per-trial aggregates. It stores no input text, token IDs, individual model outputs or vectors. A handled worker failure emits `stopped`. A hard interruption can leave no terminal event. Both leave a private `.partial` file. Publication as `.jsonl` requires a zero qualification status, a closed stream and successful validation.

The checker requires the matching configuration, admission, loading, first query, ordered trials, parity and a final `complete` with no trailing events. It checks call, record and token counts, recalculates rates and CPU equivalents from unrounded seconds and returns totals, medians and throughput ranges. Expect three query trials with 300 calls and 3,600 tokens plus the 48 document trials and document totals above. Percentile medians use each trial's stored percentiles. Individual latency samples are unavailable for recomputing within-trial percentiles. This is a consistency check on a trusted local record, without an authenticity guarantee.

## Next budgets for review only

Keep **4.25 GiB available on Windows** before a first full CPU vector experiment. The small model process measured here does not establish the total cost of a database plus generation, client, WAL and operating system caches. The earlier reserve event is a reason to keep the gate. A planning split is 2 GiB untouched, 0.5 GiB for one encoder, 1 GiB for incremental database and VM pressure and 0.75 GiB for the client, transfers and contingency. These are incremental planning allowances, not container settings. Check guest memory independently. Retain 1 GiB available in Linux after projected use, all existing project checks and at least 31 GiB free before work with 30 GiB left after growth. Wait for a quieter window if either host or guest cannot qualify. Never use the sum of VM and host capacity.

| Documents | One vector each, MiB | Four per document, MiB | Four each, two generations, MiB |
| ---: | ---: | ---: | ---: |
| 5,183 | 7.59 | 30.37 | 60.74 |
| 10,000 | 14.65 | 58.59 | 117.19 |
| 50,000 | 73.24 | 292.97 | 585.94 |
| 100,000 | 146.48 | 585.94 | 1,171.88 |
| 511,962 | 749.94 | 2,999.78 | 5,999.55 |

Raw FP32 only at 1,536 bytes per vector. Four chunks is an illustration. Rows, keys, page overhead, indexes, WAL, staging and historical retention add disk usage. This table cannot predict resident memory. No pgvector or WAL costs were measured.

* **020B-2** would first qualify an isolated, synthetic exact-distance database after review. Begin with 100 then 1,000 generated rows. Measure incremental VM memory, database size and WAL per committed batch, compare tie handling and FP32 tolerance with NumPy and exercise stale authorization before any data handoff. Do not assume that the current cluster has headroom.
* **020B-3** would require separate approval of every projection and evaluation input. Hold the 4.25 GiB minimum and raise it if 2 GiB plus 1.3 times the measured incremental combined peak is higher. Recheck Linux headroom, chunk counts, two generations, WAL and disk capacity at every tier. Stream bounded batches and keep exact reference matrices small. No inference rate here predicts end-to-end indexing or 511,962-document retrieval performance.
