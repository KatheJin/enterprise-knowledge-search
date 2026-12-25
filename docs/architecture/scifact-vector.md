# SciFact single-document vector baseline

**Task 020B-3 · Engineering PASS. Real vector quality PENDING.** [PR #18](https://github.com/KatheJin/enterprise-knowledge-search/pull/18) delivers an isolated evaluator. Both real Windows attempts stopped before completion. Product development can proceed independently under the [delivery plan](../../PLANS.md#independent-delivery-and-evaluation).

## Engineering acceptance

| Scope | Status | Evidence |
| --- | --- | --- |
| 020B-3A implementation | PASS | [Input projection, exact retrieval, scoring and replay](https://github.com/KatheJin/enterprise-knowledge-search/commit/4cd0ba4d7d4d445daaf74e7768ce48581b06e4fe) |
| 020B-3A.1 review fixes | PASS | [Overlapping memory observations and record consistency](https://github.com/KatheJin/enterprise-knowledge-search/commit/427ee4cecb5f1a514ccbb514fed7769a2ea51bad) |
| 020B-3B.1 stop diagnostics | PASS | [Preserve the first guard failure and its context](https://github.com/KatheJin/enterprise-knowledge-search/commit/3323dda0ecc96574ab91a471970c158d6dbbab34) |
| 020B-3B.1.1 exit heartbeat fix | PASS | [Serialize the final freshness check with monitor updates](https://github.com/KatheJin/enterprise-knowledge-search/commit/65d4ed906150693367803bd666f10bc6e0e8699d) |
| Synthetic regression | PASS | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50811370879) and [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50811370948) at `65d4ed9` |

The [Linux pgvector functional qualification](../reports/pgvector-functional.md) passed on synthetic vectors. Windows pgvector Hardware Qualification remains **PENDING**. Neither database participates in this evaluation. Product vector integration is **NOT IMPLEMENTED**.

## Real evaluation

| Windows attempt | Status | Recorded observation |
| --- | --- | --- |
| First | STOPPED / INCOMPLETE | The specific reason for the stop is unknown. |
| Second | STOPPED / INCOMPLETE | The guard recorded `stale_heartbeat` during `model_load`. The detected gap was 8,954 ms against a 2,000 ms limit. The root cause is unknown. |

The gap measures heartbeat freshness. It does not establish model load time or memory exhaustion. Neither attempt produced an accepted ranking digest, token distribution, quality score, latency, throughput or resource peak. **Real vector quality and independent replay of a completed real run remain PENDING.** A comparison with FTS and BM25 requires a fresh, separately authorized run and independent verification under the frozen protocol below.

## Decision and scope

Measure one fixed English recipe against the [FTS](../reports/scifact-fts.md) and [BM25](../reports/scifact-bm25.md) document baselines. Keep the entire candidate set in one local process. No account binding, credentials, database, active generation, network service, GPU, chunks, ANN, reranking or user-supplied query. This static evaluation cannot establish live ACL correctness. Never serve its IDs, vectors or results through product interfaces. The [authorization](../adr/0003-live-authorization.md) and [evaluation](../adr/0004-evaluation-integrity.md) decisions still apply.

[The experiment](../../experiments/scifact_vector/) uses the isolated Windows embedding environment. The loader and replay need only the standard library and dependency-free project modules. Synthetic application tests cross-check the narrow byte projection against the original canonical objects, release, logical snapshot and split. This keeps database dependencies and the two broader input loaders outside the experiment.

## Frozen input contract

| Object | Required value |
| --- | --- |
| `scifact.zip` | 2,816,079 bytes, SHA-256 `536e14446a0ba56ed1398ab1055f39fe852686ecad24a6306c80c490fa8e0165` |
| Release | `fae8fd57fbef786911e5efd8e2a8d5f651a36a1e2882a39780b889c1e44692de` |
| `lex-input-v1` | 5,183 members, `6b15067a3fc5075584f6fdc40ec38923c99393efe158a088c72bb313a6dabe7a` |
| Split | `eks-scifact-fts-v1`, `29ab4a0fd10ad7d636ec880b87240f78cd80de82107aa3ca267999b075d20e70` |
| `scifact-document-vector-v1` | `55c73c706468d2e8b2b46f7bc257b2e84e02e8585e2900336b7f4edeabe659c3` |

All digests use SHA-256. The release hashes canonical v1 JSON containing the archive name, its [public pin and dataset description](../dataset-manifest.json). Only after separate approval, read that single archive from the fixed sibling data directory. Reject links, reparse points and file substitutions. Check bounded length and whole-archive hash before parsing those same bytes in memory. Check all central directory entries with [preflight](../../tools/audit_io.py) and require exactly four expected files plus optional known directories. Never extract files or call a whole-member audit.

1. Read `scifact/qrels/train.tsv` first. Require the exact header, 809 IDs, 919 distinct grade-one pairs, and valid references.
2. Read `scifact/corpus.jsonl` in physical order. Preserve UTF-8, string IDs including leading zeros, duplicates of text under distinct IDs, whitespace and unknown language. For each line, hash the canonical v1 title/body and metadata bytes separately. Include source metadata, one-based `scifact/corpus.jsonl#line=N`, parser `beir-scifact/v1` and the original null fields. The tie key is the lowercase hex hash of UTF-8 `json.dumps(["BEIR SciFact", external_id], ensure_ascii=False)` with the default space after the comma. Reject duplicate IDs or keys. Hash `lex-input-v1` plus NUL and the sorted concatenation of each member's four raw digests in tie, content, metadata, release order.
3. Read the **mixed** `scifact/queries.jsonl`. Only this [audited release](../reports/dataset-audit.md) has the required disjoint, exhaustive Train and Test coverage of 1,109 IDs. The complement of Train must contain 300 IDs. Parse non-Train text transiently for exact UTF-8 collision hashes and discard it. Keep only the temporary unsalted hash set for exclusion. Never open `scifact/qrels/test.tsv`, tokenize, search, score, log or persist any reserved example. Only the three opened streams undergo individual CRC checks to EOF. Enforce 1 MiB lines, strict UTF-8, unique JSON keys, finite numbers and known fields.
4. Preserve both colliding Train IDs and their labels in the split manifest only. Require zero rows without positives. Match [split](../../tools/retrieval_metrics.py) using SHA-256 of seed, NUL and exact text. Residue zero modulo five selects Validation among eligible IDs. Sort each group by seeded hash, ID and sorted judgments. Hash the compact sorted-key JSON manifest including exclusions. Require disjoint IDs and exact texts between Development (643 IDs, 641 texts) and Validation (164 IDs, 164 texts). Verify all identities before importing NumPy or loading the model.

## Frozen computation

[RECIPE](../../experiments/scifact_vector/protocol.py) is the complete digest input. Use sorted keys at every level, UTF-8, `ensure_ascii=False`, compact separators, finite values and no trailing newline. It binds the full [CPU profile](embedding.md), all seven [artifact descriptors](../../eks/bge_assets.py) in name order, packages, text and truncation rules, threading, batch and ranking. Bind code SHA and input identities separately in each run.

- Use `BAAI/bge-small-en-v1.5` revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, `bge-small-en-v1.5-onnx-cpu-v1`, ONNX Runtime 1.32.0 CPU, Tokenizers 0.22.2 and NumPy 2.5.5. The existing `BgeCpu.load` must verify files and versions. Use one session, intra-op 2, inter-op 1, numeric threads 1, tokenizer parallelism off. Warm once with a synthetic query and four synthetic documents outside all measured counts.
- Send `title + "\n" + text` for a nonempty title, otherwise `text`. Preserve whitespace. Reject inputs over 65,536 UTF-8 bytes. Use 1,296 physical-order batches of at most four (last three), at most 2,048 padded tokens. Call `encode_query` once per raw ID in frozen order, Development then Validation. No caching or tuning. The provider alone prepends `"Represent this sentence for searching relevant passages: "` including the final space. Right truncate to 512 retaining SEP, leaving 510 document or 502 query body tokens. Summarize original and used counts including special tokens and applicable instruction, excluding padding. Report P50/P95/P99, max, truncations and fraction per population.
- Require one valid CLS-pooled L2-normalized 384-vector per input, finite FP32 and absolute FP64 norm error at most `1e-5`. Fill one preallocated matrix. Call [exact_top_k](../../eks/embedding.py) on all rows for each query. Re-normalize in FP64 and compute `1 - clip(dot, -1, 1)`. Sort by unrounded distance then tie key, including ties at rank ten. Require ten distinct in-snapshot documents. No labels enter search. Check 807 requests, 8,070 positions and 4,182,681 comparisons from actual rows.
- Reconstruct IDs before scoring with the original `aggregate` and `score`. Macro-average per ID. Recall divides hits by positives and precision divides hits by K at 5 and 10. MRR@10 uses reciprocal first positive rank or zero. nDCG@10 divides discounted gain by ideal DCG with gain `2**grade - 1` and discount `1/log2(rank+1)`. Unjudged documents score zero. Empty and failed calls count separately in the original denominator. Reject any incomplete, failed or empty evaluation.
- Primary outcome is **Validation nDCG@10**. Interpret Recall@10 and MRR@10 alongside it. For each metric report only the absolute gap `abs(vector - published)` to each [six-decimal reference](../../tools/regression.py). Rounding can affect a gap by up to 0.0000005. No private lexical ledger, paired test, significance claim or required quality gain. Title composition, truncation and scoring also differ.
- Time cold adapter import, verified load including integrity checks, warm-up, document batches, single query encoding and exact search separately with `perf_counter_ns`. Use nearest ranks `ceil(p*n)`, documents divided by total batch seconds, and serial calls divided by summed call seconds. Combined latency uses each request's encoding plus search before computing percentiles. Exclude guards, scoring and record I/O. Offline algorithm latency cannot be compared directly with service requests or database job wall time.

## Windows estimates and protection

These are planning allowances. A previous [short-text trial](../reports/embedding-cpu.md) does not establish the worst case.

| Increment | MiB | Basis |
| --- | ---: | --- |
| Interpreter | 128 | Conservative process allowance |
| ZIP, decoded objects and projections | 160 | Bounded in-memory streams, text, labels and sorted digest material |
| Imports, model and runtime | 448 | Existing loading reserve |
| Native workspace | 640 | Four 512-token sequences. One 4 × 12 × 512 × 512 FP32 attention array alone is 48 MiB. Allow multiple intermediates and allocator overhead. |
| FP32 matrix | 8 | 7,961,088 bytes, about 7.59 MiB |
| FP64 search | 96 | About 15.18 MiB per same-shaped array, room for several temporaries and sorting |
| Statistics and output | 64 | Ordinals, timing, serialization and readback |

The 1,544 MiB estimate gives `2048 + ceil(1.30 × 1544) = 4056` MiB. Apply the higher **4,352 MiB** floor for 31 consecutive one-second samples plus a fresh confirmation. A dip resets the window. Count only available Windows physical memory. Never add standby cache or Linux memory. Wait at most 600 seconds cumulatively including admission. Require at least 31 GiB free on the fixed volume and 30 GiB after estimated growth. Reparse points including volume mounts are rejected.

Use the [Windows counters and offline controls](../../tools/embedding_check.py) before input and heavy imports. Recheck 2,048 MiB plus 130% of remaining allowances rounded up (minimum extra 128 MiB). Require 3,889 MiB before inputs, 3,681 before import and again before verified load, 3,099 before inference, 2,256 before a scan and 2,176 before record work. Check the 2,048 MiB floor after calls. Sample about every 50 ms, reject stale readings or heartbeats over two seconds, failed counters, low disk, cancellation, timeout, an absent observer or unconfirmed shutdown. Preserve cumulative extrema through the monitored interval. Recheck floors before the final rename.

Each foreground admission starts a new observation interval. While the foreground reads memory and disk without holding the lock, the observer can publish readings. Under the same lock used for publication, decide using the lower of the foreground reading and every overlapping observer reading. This applies to each scheduled sample, the final confirmation and every stage gate. A stale high reading cannot seed a new stability window after a dip. A stage shortfall above the runtime floor can recover on a fresh decision within the remaining wait budget. The cumulative minimum remains evidence. Waiting and inference take place outside the lock.

Sampling cannot reserve memory or guarantee immediate cancellation inside native code. Python audit hooks block selected socket operations. They cannot guarantee native network isolation. Preserve offline settings, telemetry disablement and the trusted local checkout. Path checks assume no hostile concurrent filesystem writer.

### Resource stop diagnostics

A guard stop still exits with code 1 and emits one JSON line with `stage=stopped` and `cause=resources`. Only this line can include a `diagnostic` object. The guard latches its first failure and the active context together under the publication lock. A later foreground check, recovery or cleanup cannot replace it. The context describes detection. It cannot establish when the problem began or which component caused it.

| Field | Allowed values or meaning |
| --- | --- |
| `phase` | `admission`, `input`, `output_setup`, `import`, `model_load`, `warmup`, `document_encoding`, `query_encoding`, `search`, `record`, `verify`, `monitor_exit`, `seal` |
| `point` | `before` for admission or a stage gate, `during` for active work, `after` for the return check |
| `source` | `foreground`, `background` or `closing` for the final sample after monitor shutdown |
| `reason` | `memory_floor`, `disk_floor`, `wait_exhausted`, `invalid_reading`, `counter_error`, `slow_sample`, `slow_decision`, `stale_heartbeat`, `monitor_unavailable`, `monitor_exit` or `unknown` |

Floor failures report the triggering `available_mib` rounded down and `limit_mib`. The time reasons report `elapsed_ms` rounded up and `limit_ms` for cumulative waiting, a sample, a decision or the last heartbeat gap, respectively. Active work does not consume the wait budget. Diagnostic rounding happens after the original checks. Other reasons omit numbers. The guard takes no extra sample and never substitutes a historical minimum.

The CLI formats the snapshot outside the lock. Invalid or unavailable diagnostics fall back to the original two-field resource stop. A native counter exception on the foreground path keeps its ordinary exception handling. A background counter exception can surface via the latched guard. Cancellation, reproducibility failures and other rejections retain their separate outputs. No diagnostic file, per-request progress, exception detail or partial score is emitted. The success and audit contracts are unchanged.

## Private records and replay

The only output root is Git-ignored `artifacts/scifact-vector-020b3/`. Use a fresh exclusive random directory per invocation of `run`. Never resume or splice runs. Keep vectors in memory. Private `observations.json` binds the identities, token counts, nanosecond durations, group and zero-based query ordinal, ten zero-based physical document positions per ID, counts and summary. It remains `complete=false`. Never share the ordinal ledger, inputs, labels, individual timings or paths.

Replay also compares the original and used token counts and the ordered ten document positions for every repetition of exactly the same query text. Case, whitespace and Unicode representation remain significant. Encode and search every ID independently and keep its own judgments, timing and score. A discrepancy stops publication with the fixed category `reproducibility`. The private incomplete record retains only the run identity, category and `complete=false`. Investigate determinism separately without retrying, altering rankings or inferring tampering.

At sealing and at independent audit, sum the validated integer nanoseconds for import, verified load, warm-up, all document batches and each query's encoding and scan once. This serial lower bound excludes waits, scoring and I/O. For `n` observer ticks after admission, require `D_ns <= (n + 1) × 2 × 1,000,000,000`. The extra interval covers the final partial gap. A short run can have zero new ticks. The bound uses the two-second freshness limit and allows for variation in the 50 ms sampling cadence. The comparison uses raw duration integers against a whole-second bound, without conversion from floating-point summaries or subtraction of timestamps from different clocks. Equality passes and one nanosecond over fails.

Recompute the ordered ranking digest in memory over default `json.dumps([name, key, ranked])` plus LF per query including the last. Rebuild both groups and all metrics from verified inputs and ordinals. Compare canonical bytes on readback. After successful monitor closure, validate the admission window, sample counts, monotone extrema and final evidence. Only an atomically renamed `complete.json` binding the observations hash, ranking digest and resource evidence is authoritative. A pending file has no standing. The independent `audit` path revalidates inputs, identities, order, ranges, denominators, summary, resource consistency and checksums without inference or search. Checksums detect inconsistency, cannot authenticate a fully rewritten record and cannot prove the original vector math. Synthetic reference tests cover that separate claim.

## Future 3B commands only

Require new explicit authorization for the exact reviewed clean commit, data boundary, model recipe and resource plan. From the repository root in Windows PowerShell 5.1, replace the placeholders with that full lowercase SHA and the new private directory name. Run the audit separately after successful completion. No other input or mode overrides are accepted.

```powershell
$reviewed = '<approved-40-hex-commit>'
.\.venv-embedding\Scripts\python.exe -I -B experiments\scifact_vector\cli.py run --commit $reviewed
$nonce = '<new-32-hex-directory-name>'
.\.venv-embedding\Scripts\python.exe -I -B experiments\scifact_vector\cli.py audit --commit $reviewed --run $nonce
```

For a stop or discrepancy, preserve the incomplete directory and request review. Publish only reviewed aggregates after independent replay. The two incomplete attempts remain separate.
