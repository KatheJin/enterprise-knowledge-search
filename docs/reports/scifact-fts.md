# SciFact document retrieval baseline

On 2026-12-14 the local Windows run evaluated 807 eligible Train queries against all 5,183 authorized SciFact documents. Validation Recall@10 was **0.588313** and nDCG@10 was **0.464984**. All 300 Test queries remain reserved for a predeclared comparison. These results measure native PostgreSQL full-text retrieval.

## Predeclared inputs and recipe

- The executable was committed at `d00b18dca6d47f040012bd8607a28304277119d1` before collecting the first Development and Validation results. Both groups used the same settings, one serial pass and the same corpus reader. There was no adjustment between groups.
- The [pinned file manifest](../dataset-manifest.json) and bounded archive checks passed. The logical digest rebuilt from the archive matched the active corpus at epoch 1, `6b15067a3fc5075584f6fdc40ec38923c99393efe158a088c72bb313a6dabe7a`. No query or judgment row entered the postings. See [snapshot identity](../architecture/index-lifecycle.md#logical-corpus-identity).
- PostgreSQL 16.16, [en-or-v1](../architecture/lexical-retrieval.md#frozen-recipe-en-or-v1), English stemming and stop words, OR over unique analyzed query terms, title A and body D, `ts_rank` with normalization 1. Rank by descending score, logical tie key and document UUID. Take ten documents, with no optional metadata filters, reranker or query expansion. BM25 remains a separate experiment.
- Reproduce with the [measurement commands](../architecture/lexical-retrieval.md#reproduce-aggregate-measurements) on a matching active generation. The [runner](../../tools/lexical_baseline.py) checks the generation on each successful response and rechecks the slot at completion. Keep local rankings private.

## Split and exclusions

The [audit](dataset-audit.md) identified 809 Train query IDs and 919 Train judgments, all positive with grade 1. Verify disjoint query IDs and compare exact text with the 300 reserved Test entries only for split integrity. Exclude two Train IDs whose text appears in Test. Zero remaining IDs lacked positives. No Test request was sent to the retriever, scored or used to tune the recipe.

For each Train ID, compute SHA-256 over UTF-8 seed `eks-scifact-fts-v1`, one zero byte and the exact UTF-8 query text. Keep case, whitespace and Unicode unchanged. Interpret the digest as an unsigned big-endian integer. Among eligible IDs, remainder zero modulo five selects Validation and the rest select Development. Equal texts stay together. Evaluate each ID against its own unchanged judgments.

The [split implementation](../../tools/retrieval_metrics.py) sorts each group's tuples of lowercase digest hex, query ID and sorted document-grade pairs. Hash the UTF-8 encoding of `json.dumps(manifest, sort_keys=True, separators=(",", ":"))` including the collision group and omitting empty groups. The resulting SHA-256 was `29ab4a0fd10ad7d636ec880b87240f78cd80de82107aa3ca267999b075d20e70`.

A separate check of the private ledger confirmed 807 unique query IDs, 641 distinct Development texts and 164 distinct Validation texts. The groups shared no text with each other or with Test. Returned IDs belonged to the corpus and no top-ten list contained duplicates. Recomputing the six metrics from the saved rankings reproduced the aggregates below.

## Observed quality

| Group | IDs | Empty | Failed | Recall@5 | Recall@10 | Precision@5 | Precision@10 | MRR@10 | nDCG@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | 643 | 0 | 0 | 0.453992 | 0.556895 | 0.101089 | 0.063297 | 0.393742 | 0.426904 |
| Validation | 164 | 0 | 0 | 0.523780 | 0.588313 | 0.115854 | 0.065244 | 0.436065 | 0.464984 |

Deduplicate document identifiers at their first returned rank before truncating. Average per query ID with equal weight. Count positive grades as relevant. Unjudged results receive zero credit, although some may genuinely be relevant. Sparse labels limit conclusions from low precision. The two groups contain different questions, so their score difference cannot establish an improvement.

- Recall@k divides retrieved positives by all judged positives for that ID. Precision@k divides by k even for a short page.
- MRR@10 averages the reciprocal of the first positive rank up to ten, with zero for no hit.
- nDCG@10 sums `(2^grade - 1) / log2(rank + 1)` at ranks 1 through 10 and divides by the ideal sum for the same judgments.
- Successful empty responses and failed requests both receive zero for all six metrics and stay in the denominator. Count them separately. A resource stop, generation mismatch or other run-level integrity error prevents a completed report. [Hand-calculated fixture tests](../../tests/application/test_retrieval_metrics.py) cover scoring and grouping.

## Timings for these queries

| Group | P50 ms | P95 ms | P99 ms | Serial requests/s |
| --- | ---: | ---: | ---: | ---: |
| Development | 46.69 | 72.51 | 94.45 | 20.61 |
| Validation | 47.04 | 71.34 | 115.00 | 20.35 |

These requests followed the short probe workload. See [timing and execution plans](lexical-performance.md) for sampling boundaries and the observed lack of GIN use. Keep this split, reader, corpus, recipe and environment recorded for regression comparisons. Evaluate future alternatives on Development before a frozen Validation comparison.

The 189-document Confluence sample fully covers just one of 500 audited questions. Its CLI and probe results demonstrate functionality and coverage only. No EnterpriseRAG-Bench quality score is reported.
