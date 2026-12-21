# Linux pgvector exact search qualification

**Linux Functional Qualification PASS · 2026-12-19. Windows Hardware Qualification PENDING.**

[Run 50496522878](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50496522878) completed on its first attempt. The single [functional job](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50496522878/job/155810351055) checked out [95a66c2](https://github.com/KatheJin/enterprise-knowledge-search/commit/95a66c2f6bd29bb05ed63cfa4742b306884dc0de) for [PR #17](https://github.com/KatheJin/enterprise-knowledge-search/pull/17). The earlier [preflight](pgvector-preflight.md) had its own authorization. The [preflight job for the new label](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50496522802) skipped all steps.

## Execution evidence

| Property | Value |
| --- | --- |
| Workflow | Linux pgvector Functional Qualification, run 1, attempt 1 |
| Base | 795599578fd152b77b772eef75972b510184e46d |
| Tested Head | 95a66c2f6bd29bb05ed63cfa4742b306884dc0de |
| Temporary merge at qualification | 491853aa2066c151f3ede9278fd89b704df6894f |
| Shared Git tree | 5f440e79d6a061a37df523c8732260e8dc5be6db |
| Workflow blob | 666f0a25ce4aaf50ed27ce6e6639a6eacfbdba48 |
| Entry blob | 2cdac97918bb1bfdc777d995ca68c6e60b27dd5a |
| Hosted environment | Ubuntu 24.04.5 x64, image 20261129.29.1, CPython 3.12.16 |
| Job duration | 158 seconds |
| Functional step duration | 154 seconds, including setup, admission, database work and audit |
| Uploaded artifacts | 0 |

The functional step produced a single validated result with qualification `linux-ci-functional` and result `PASS`. Both the job and the run succeeded. The [application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50490507903) and [dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50490507897) checks used the temporary merge with the same tree.

## Public results

| Counter | Required | Reported |
| --- | ---: | ---: |
| Primary search requests | 10,800 | 10,800 |
| Full eligible-set comparisons | 1,200 | 1,200 |
| Eligible distance comparisons | 439,800 | 439,800 |
| Diagnostic comparisons, including the full eligible-set checks | 1,224 | 1,224 |
| Vector rows verified by binary readback | 4,412 | 4,412 |

The stage counts below are derived from the [trial](https://github.com/KatheJin/enterprise-knowledge-search/blob/95a66c2f6bd29bb05ed63cfa4742b306884dc0de/experiments/pgvector/trial.py) and the [audit](https://github.com/KatheJin/enterprise-knowledge-search/blob/95a66c2f6bd29bb05ed63cfa4742b306884dc0de/experiments/pgvector/linux_audit.py). The job published only the aggregate counts.

- The two stages used 100 and 1,000 synthetic documents. Each reused the same 100 synthetic queries across three publication states, two permission scopes, three values of K (1, 10 and 50) and three repetitions. This yields 5,400 primary search requests per stage.
- Each stage checked 600 full eligible sets. Full and selective access yielded 100 and 33 eligible documents in Stage A, then 1,000 and 333 in Stage B. This accounts for 39,900 and 399,900 distance comparisons.
- The diagnostic count includes the 1,200 main comparisons and 24 additional probes. The binary readback total includes 2,200 rows from the main builds and 2,212 from the additional fixtures. A single readback query can verify several rows.

## What the result establishes

The [lab protocol](../architecture/pgvector-lab.md) checks PostgreSQL 16.16 and pgvector 1.0.0 with 384-dimensional FP32 vectors. It compares exact cosine search with a NumPy FP64 reference on the same stored inputs. The checks require exact eligible document versions, absolute distance error at most 1e-5 and no ranking inversion across a reference gap greater than 2e-5. Near ties within the permitted gap can change the order. A pass does not imply that every ranking matched exactly.

The lab exercised tenant isolation, forced row-level security, restricted roles, revocation committed by an independent writer, pooled connection reuse, stale content rejection, concurrent readers and publishers, competing publishers, and rollback under current permissions. The unavailable-authority case injected a connection failure. The real product Authorization Service and its API consumers remain outside this experiment.

The [hosted execution contract](../architecture/pgvector-linux-ci.md) required both stages on one fresh lab, resource admission, verified container shutdown, a separate Format 3 audit process and final authorization before releasing the result. These statements follow from the reviewed success path. The raw checkpoints and resource ledger stayed on the runner.

## Limits

The published counts do not disclose maximum observed error, exact ranking match rates, near-tie frequency, per-query latency, throughput, WAL growth, storage costs or peak memory. The step duration includes the entire experiment. It cannot establish search throughput. The [partial Windows run](pgvector-exact.md) remains stopped before Stage B. Windows Hardware Qualification is separate and does not block PR #17. SciFact quality, production integration and large-scale performance require their own evaluations.
