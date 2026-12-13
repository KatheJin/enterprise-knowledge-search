# Phase 1.5 qualification on Windows

Recorded on 2026-12-14. The starting point was the [Phase 1 merge](https://github.com/KatheJin/enterprise-knowledge-search/commit/2ab9fa671ffa5cfbb63406a2bed868b67329bcb0). This run used the existing database volume, benchmark readers and active generations. Both local databases reached `0007_originals`. The [parser change](https://github.com/KatheJin/enterprise-knowledge-search/pull/11) and [ingestion change](https://github.com/KatheJin/enterprise-knowledge-search/pull/12) passed both PR and main workflows. The application workflow uses a fresh PostgreSQL cluster and synthetic documents. Private regression and browser evidence below came from Windows.

## Tasks 015A and 015B

The [processing contract](../architecture/file-processing.md) covers the isolated parser, limits, dependency rationale, Unicode offsets and fallback behavior. A 27-test core run preceded CSV and XLSX work. Seven-format tests include malformed UTF-8, damaged, encrypted or textless PDFs, excessive pages, unsafe archive names, expansion and Office content constraints. No OCR or external document service ran.

## Tasks 015C and 015D

The CLI used an explicit ignored folder generated from [public examples](../../tools/sample_docs.py). A single TXT was saved, a mixed selection reported one bad PDF and one replay, then the TXT was edited and its earlier bytes restored. The complete folder added six documents and restored the TXT as revision three. Repeating the folder returned seven unchanged results. No missing path caused a delete.

| Private workspace | Documents | Versions | Observations | Original digests verified | Active epoch |
| --- | ---: | ---: | ---: | ---: | ---: |
| Orchard Lab, CLI | 7 | 9 | 9 | 9 | 1 |
| Orchard Atlas, browser | 7 | 7 | 7 | 7 | 1 |

The [storage tests](../../tests/application/test_knowledge.py) exercised current-version access, direct SQL denial, import-only isolation, tenant separation, grant revocation, inactive links, corrupt bytes, atomic failure, retry, concurrent duplicate events, link attacks and invalid selections. Windows exercised a real directory junction. Linux tests use a symlink. All seven current CLI originals matched the input bytes, and the importer was denied reads. The version and observation hashes matched all 16 retained originals.

### Local measurements

| Seven-file CLI operation | Parse and canonical conversion | Runtime writes including authorization |
| --- | ---: | ---: |
| Full selection after the TXT edit | 1,324.86 ms | 182.99 ms |
| Identical selection repeated | 1,455.29 ms | 181.50 ms |

Sums of per-file timers exclude CLI startup, walking and budget checks. The first selection includes a restored revision. Snapshot capture, build, checks and publication took 458.55 ms. Three successive service calls for the same synthetic word took 51.01, 14.84 and 12.64 ms and returned seven results each. This small workload does not estimate large-corpus or parallel performance.

## Task 015E

Chrome 159.0.8154.58 exercised [the actual React client](../web-client.md) and loopback FastAPI against PostgreSQL. The reader key failed at operator unlock. A separate operator key authorized a new workspace, seven uploads, a damaged PDF rejection and publication. Replay returned seven unchanged records and one rejection. Both workspaces still had exactly one generation. Chrome checked the extracted content, the PDF page switch, download byte equality, Chinese and Japanese text in DOCX, mobile layout, relock, sign-out and same-origin requests. No operator key was sent over HTTP. Desktop screenshots show only generated samples.

[Mixed import](../screenshots/import.png) · [Search](../screenshots/orchard.png) · [Page and original](../screenshots/page.png)

[Operator tests](../../tests/application/test_workbench.py) cover the absent route in reader mode, origin, session, proof tampering, replay, wrong session, stale and future commands, shared keys, malformed contracts, denied scopes, private-only startup and incomplete benchmark enrollment. A single trusted workstation account remains a prerequisite. The [security limits](../security/threat-model.md#local-documents-and-workstation-trust) apply.

## Task 015F

The three pinned input sizes and SHA-256 values matched. The read-only verification completed in 58.86 seconds, checking 189 Confluence and 5,183 SciFact documents, including external identity, body, version, hashes, provenance and authorization. Benchmark documents, versions, observations and memberships each remained at 5,372. The database size and WAL position showed zero change during this verification. Both active snapshots stayed current, with epoch 1 and recipe `en-or-v1`.

A before and after tenant-scoped integrity check hashed the ordered row digests of documents, versions, links, observations, sources, releases, corpora, grants, snapshots, slots, generations, entries and postings. The aggregate SHA-256 remained `9c959cec278bfc19a00861e7492d9b8e7d146afa67c5bc9c72b4217b3fe8d459`. No benchmark import, rebuild or publication ran.

[The unchanged comparator](../../tools/regression.py) matched the complete ordered Top-10 ledger for 643 development and 164 validation queries, the frozen split, snapshot digest and all rounded metrics. No failed or empty queries. Two collisions stayed excluded and the 300 Test queries remained reserved. Validation Recall@10 was 0.588313, MRR@10 was 0.436065 and nDCG@10 was 0.464984. Validation p50 and p95 were 48.73 and 79.53 ms in this run. See the [frozen baseline](scifact-fts.md). English FTS remains unchanged.

## Task 015G

Windows passed 204 tests plus seven subtests, including all Phase 1 cases. The dependency-free audit also passed 22 tests separately. Ruff, formatting, Python dependency checks, TypeScript, bundling and npm audit passed. Offline probes returned 200 live and 503 not ready. Online probes returned 200 for both. Both real benchmark corpora passed reader login, search, detail, pagination, empty results, logout and API to CLI checks.

Docker Desktop used the local named pipe. PostgreSQL remained healthy on loopback port 5433, with its original volume and 512 MiB limit. The temporary web server released port 8001. All six neighboring monitor containers retained their identities with zero restarts and healthy API and database. An early resource check paused at 1.879 GiB available on Windows and resumed at 3.312 GiB. No reserve was reduced. During ranking verification, seven samples showed minimum available memory of approximately 3.60 GiB on Windows and 5.30 GiB in Linux, with a maximum sampled cgroup charge of 264.95 MiB. The evaluator process recorded a 78.14 MiB peak working set. These measurements cover different scopes. Docker capacity minus usage cannot determine guest headroom.

### Reproduce on the qualified checkout

Use the [workstation guide](../knowledge-base.md). Run commands individually and stop on failure or limited resources. Check the original reserves before tests, builds and live operations. Do not run concurrent performance experiments.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pip check
& $python -m ruff check .
& $python -m ruff format --check .
npm.cmd --prefix web run build
& $python -m pytest -q
& $python -S -m unittest discover -s tests
& $python -m tools.smoke --offline
& $python -m tools.smoke
& $python -m tools.web_check
& $python -m tools.browser_check
& $python -m tools.knowledge_check inspect
& $python -m tools.static_ingest verify
& $python -m tools.regression
```

Benchmark verification requires the existing qualified inputs and generations. The synthetic Chrome harness uses an exclusive temporary loopback listener, existing paired keys and a private receipt under ignored artifacts. On a dedicated test workstation with no such receipt, `tools.knowledge_check create` explicitly adds a persistent synthetic workspace. Use `resume` only after interrupted creation with its receipt. Use `replay` to resend those synthetic examples without publishing. Use `inspect` for readback. Do not point this harness at a personal library. Manually check every screenshot before publishing. Keep future BM25, multilingual retrieval, synchronization and model experiments behind separate review.
