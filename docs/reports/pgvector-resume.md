# Retained pgvector qualification review

**020B-2C · 2026-12-17 · Deferred before database startup.** No database requests, new lab sessions, publication or timing samples were produced in this review. The [accepted 020B-2B Stage A](pgvector-exact.md) remains a separate stopped attempt. The database never entered Stage B. The [protocol](../architecture/pgvector-lab.md) still requires a single new, complete 100 then 1,000 document run on one clean commit.

## Evidence

The [qualification candidate](https://github.com/KatheJin/enterprise-knowledge-search/commit/ec08a3a9c543bb0bfb371fd4c226ce17ee5985e2) passed [Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50048930921) and [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50048931101). Its first admission exited before a database start because Docker Desktop's Linux guest was inactive. The isolated zero-request checkpoint remains stopped. Desktop status initially disagreed with the normal start command. Once the existing engine and guest were both active, only read-only checks and one bounded stability observation followed. There was no second qualification attempt.

| Observation | Result |
| --- | --- |
| Verified retained target | Correct container, instance labels, image digest, volume, network and stopped exit code. The existing 1 CPU and 512 MiB limits matched. |
| Network preflight | 45 Docker networks, 80 combined routes, one running WSL guest. No conflicting 5434 listener, exclusion or alternative route. |
| Host stability | After 45 seconds of settling, 31 samples at one-second intervals. First 2,698 MiB, last 3,379 MiB, minimum 2,633 MiB, maximum 3,449 MiB. All below 4,352 MiB. |
| Final independent preflight | Windows 3,309 MiB, guest 6,140 MiB, Docker headroom estimate 6,858 MiB. Physical and virtual free space 258.28 GiB and 941.79 GiB respectively. |
| Decision | Even the best host observation in the window missed the threshold by 903 MiB. The final reading also missed the former 3,328 MiB lab startup gate. No threshold adjustment or repeated database starts. |

A stopped check verifies credential file shape, distinctness, local marker and Docker bindings. It cannot authenticate server logins or read an in-database marker. Those checks remain mandatory after any authorized startup. The existing schema source, credential files, retained identity records and previous experiment records matched the pre-task local inventory. No material from that inventory is published.

## Offline verification

- The history auditor independently reconciled the accepted stopped Stage A at [a62cf08](https://github.com/KatheJin/enterprise-knowledge-search/commit/a62cf080b5562df651332ca45776cdf63cc2bceb). The 5,400 ordered and set matches, 39,900 eligible distances, maximum absolute error 3.3216881467623693e-8 and projected 1,938 MiB remaining are historical. No old stage can contribute to a new success receipt.
- The simulated 4,200 → 3,100 → 2,400 MiB regression recomputed 2,340 MiB of expected pressure, leaving 1,860 MiB before the additional growth allowance. No Stage B transaction opened. This tests the transition in isolation. A real run must first pass the higher host startup gate.
- The numerical worker produced the fixed 1,000-document and 100-query matrices and the separate 184-row basis fixture through its bounded one-way pipe. The parent validated the input fingerprints, payload checksum and successful child exit. No inference imports or database connections were required. Offline mocks cover stalled reads, sampler failure, launch and exit faults, malformed frames and cleanup.
- Synthetic receipt tests in temporary storage exercise the success and rejection paths. The reader and publisher event protocol was tested against simulated complete pages and faults including premature visibility, mixed rows, stale pages, changed epochs and restored permissions. These tests do not establish real PostgreSQL concurrency or measured Stage B performance.
- No new measurements exist for SQL or end-to-end percentiles by K, rounds or scope, insertion, publication, rollback, WAL, relation growth, CPU, swap or container peaks. There is no measured tenfold scaling comparison. Existing retained fixtures would contribute to absolute database size. The next accepted run must report before/after changes separately.

## Operator checks

The following checks use the existing project environments. The first one is read-only and can return a resource rejection. The audit reads private numbered checkpoints without modifying them.

```powershell
.venv\Scripts\python.exe -m experiments.pgvector.cli check-resume
.venv\Scripts\python.exe -m experiments.pgvector.audit
.venv\Scripts\python.exe -m pytest -q tests/application/test_pgvector_lab.py tests/application/test_pgvector_resume.py
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe -m pip --python .venv-embedding\Scripts\python.exe check
```

After independent review, a new authorization and stable admission would allow the unchanged synthetic protocol on the retained instance. The full target remains 10,800 primary requests, 1,200 complete primary domain checks and 439,800 pairwise comparisons, with separate fault counters. Require numeric checkpoint order, both receipts and independent audit before claiming completion. The SHA-256 checks provide integrity comparisons without publisher authentication. Keep real data, model inference, application integration and scaling claims out of this gate.
