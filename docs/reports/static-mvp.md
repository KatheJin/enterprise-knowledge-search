# Static Retrieval MVP qualification

Windows qualification on 2026-12-14 covers the trusted local workstation. The implemented scope ends at document retrieval. The [README](../../README.md) includes startup, an architecture diagram and reviewed screenshots. The [original quality report](scifact-fts.md) and [original performance report](lexical-performance.md) remain frozen.

## Reviewed gates before final qualification

Each row links the development head and both workflow runs before and after merge. Each next branch started from the verified main commit.

| Task | PR | Head | PR checks | Merge | Main checks |
| --- | --- | --- | --- | --- | --- |
| 001D | [#5](https://github.com/KatheJin/enterprise-knowledge-search/pull/5) | [f068410e](https://github.com/KatheJin/enterprise-knowledge-search/commit/f068410e95f2864c4a79d6b3343328c3c19a7490) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49147398621) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49147398612) | [5019062e](https://github.com/KatheJin/enterprise-knowledge-search/commit/5019062e61b85d9346df9453743803e84e1543f0) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49147531310) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49147531268) |
| 001E | [#6](https://github.com/KatheJin/enterprise-knowledge-search/pull/6) | [107339d1](https://github.com/KatheJin/enterprise-knowledge-search/commit/107339d1840936bd1a11e82f7fd7199696099d69) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49148109351) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49148109345) | [93a08346](https://github.com/KatheJin/enterprise-knowledge-search/commit/93a0834621e77a42fbc1703106771d4a785f0d54) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49148202565) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49148202567) |
| 001F | [#7](https://github.com/KatheJin/enterprise-knowledge-search/pull/7) | [696e2aa7](https://github.com/KatheJin/enterprise-knowledge-search/commit/696e2aa740595a5404fec0943bbd90ab4410a542) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49148672758) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49148672744) | [a1c406bd](https://github.com/KatheJin/enterprise-knowledge-search/commit/a1c406bdf1bf28db985e2dbe15a96e251d298140) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49148796326) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49148796360) |
| 001G | [#8](https://github.com/KatheJin/enterprise-knowledge-search/pull/8) | [8db771a8](https://github.com/KatheJin/enterprise-knowledge-search/commit/8db771a8c871f5657bdd15aeab20a8f4d289283f) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49149478303) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49149478577) | [e1987953](https://github.com/KatheJin/enterprise-knowledge-search/commit/e1987953ccbf5c6812ee040f9ddb0a6ca8bb9a36) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49149570623) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49149570692) |
| 001H | [#9](https://github.com/KatheJin/enterprise-knowledge-search/pull/9) | [d2822035](https://github.com/KatheJin/enterprise-knowledge-search/commit/d2822035246af6d1006b664896493f96c5aae17e) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49150457634) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49150457494) | [0cd41064](https://github.com/KatheJin/enterprise-knowledge-search/commit/0cd41064bb10e194b4fd53bb5d9ca8085e24e39b) | [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49150610507) · [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49150610756) |

- **001D** retained PostgreSQL ranking and forced RLS after the [controlled GIN investigation](gin-plans.md). The original configuration was frozen at `d00b18dca6d47f040012bd8607a28304277119d1` and the reviewed head was `2aeea87d60de490ece6301d3cf8b191e95c34f3c`.
- **001E** verified assignment-based selection, live counts and distinct private workspaces in [the local catalog](../corpora.md).
- **001F** verified [publication and recovery](../architecture/index-lifecycle.md#task-001f-operator-qualification) on synthetic tenants. A locked build could not be interrupted. Stale inputs failed publication. Concurrent activations had one winner. Rollback changed the epoch and preserved current denials.
- **001G** verified [local authentication](../local-api.md), separate credentials, session expiry, denied foreign scopes, current reads and immediate denial of new requests after a committed revocation. In-flight statements retain the documented [snapshot limitation](../security/threat-model.md#lexical-search-disclosure).
- **001H** built the npm lock with TypeScript 5.9.3, React 19.3.1 and esbuild 0.28.2. Chrome 159.0.8154.58 used both real corpora on the same local origin. [Browser checks](../web-client.md) covered sign-in failure and success, selection, real hits, details, paging in both directions, empty results, refresh, narrow layout and sign-out. Published screens show no third-party text, entered queries, locators or keys.

## Task 001I evidence

The development and test databases reached `0006_lifecycle` using forward migrations. Kept the original PostgreSQL 16.16 volume, network, bindings and existing generations. Input hashes and sizes matched all three manifest pins. Windows verification took 61.98 seconds for all 5,372 records, including bounded parsing and authorized reads. It compared external IDs, event keys, current revision 1, exact Unicode payloads, hashes, metadata, source locators, raw digests, releases and membership. The four canonical counts each remained 5,372. Eight denial probes passed. The real benchmark was never reimported.

| Corpus | Verified | Covered | Active epoch | Live snapshot comparison |
| --- | ---: | ---: | ---: | --- |
| Enterprise Confluence Sample | 189 | 189 | 1 | Exact |
| BEIR SciFact | 5,183 | 5,183 | 1 | Exact |

The real HTTP checks verified 401 before login and after logout, authorized index status, two pages with six distinct hits per corpus, current document details and 422 for a changed cursor. CLI results matched the API's returned fields and signed cursor on each first page. The CLI used the same preassigned corpus readers. Offline health returned 200/503 and online health returned 200/200.

### Frozen regression

[The comparator](../../tools/regression.py) checks the logical snapshot, recipe, split fingerprint, counts, failures, rounded metrics and the ordered ranking ledger. The reference SHA-256 was computed from the Task 001D private JSONL with LF endings, including the final LF. The new ledger remained in memory. All 807 query IDs and ordered top-ten document lists matched. No Test query was retrieved or scored. The two overlapping Train IDs stayed excluded.

| Group | Requests | Empty / failed | Recall@5 | Recall@10 | Precision@5 | Precision@10 | MRR@10 | nDCG@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | 643 | 0 / 0 | 0.453992 | 0.556895 | 0.101089 | 0.063297 | 0.393742 | 0.426904 |
| Validation | 164 | 0 / 0 | 0.523780 | 0.588313 | 0.115854 | 0.065244 | 0.436065 | 0.464984 |

The serial rerun observed Development P50/P95/P99 of 48.33/73.00/104.76 ms and Validation 48.78/73.02/107.49 ms. These service timings vary with shared workstation load. They do not establish capacity or performance improvements. Only one of 500 Enterprise questions has full coverage, so there is no Enterprise quality score.

| Guarded run | Python peak MiB | Container highest sample MiB | Windows minimum GiB | Guest minimum GiB |
| --- | ---: | ---: | ---: | ---: |
| Document verification | 83.02 | 250.83 | 3.242 | 5.283 |
| SciFact regression | 78.20 | 258.33 | 3.351 | 5.300 |

Container samples include cache and can miss short spikes. The guest measure uses Linux MemAvailable. No other workloads were stopped. All six neighboring containers retained their identities and showed zero restarts. The API and database health checks of that stack remained healthy at inspection. The qualification servers released port 8001.

### Reproduction

Use the existing [qualified environment](../development.md). Run one operation at a time after checking the host, guest, project, port and disk reserves. Stop at the first failure. Build the [web client](../web-client.md) first and leave the API port free for the harnesses. The workstation used a resource check between pytest cases. The private runs require the local manifest inputs, active generations and existing credentials.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pip check
& $python -m ruff check .
& $python -m ruff format --check .
& $python -S -m unittest discover -s tests
& $python -m pytest -q
& $python -m tools.static_ingest verify
& $python -m tools.regression
& $python -m tools.web_check
& $python -m tools.browser_check
& $python -m tools.smoke --offline
& $python -m tools.smoke
```

Windows passed 159 tests and 7 subtests. The independent standard-library suite passed all 22 audit tests, which are also included in full discovery. Dependency consistency, npm audit, linting and formatting passed. CI uses fresh databases and synthetic records, with a separate audit workflow. Private rankings and real data stay off CI.

Remaining gates include production identity and credential management, protected index access at larger scale and the planned document-processing and multilingual phases. The [roadmap](../../PLANS.md) retains the 511,962-document goal.
