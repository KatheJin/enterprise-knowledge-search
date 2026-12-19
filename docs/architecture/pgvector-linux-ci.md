# Linux CI functional qualification boundary

**020B-2D.2.1 · Offline review fixes.** Linux Functional Qualification is **PENDING**. Windows Hardware Qualification is **PENDING**. No experiment workflow, label, installer, image acquisition, database run or performance evidence is part of this delivery. The [retained Windows lab](pgvector-lab.md) and its [partial evidence](../reports/pgvector-exact.md) stay separate.

## Single-run contract

The [hosted library entry](../../experiments/pgvector/linux_ci.py) has no command-line mode. A future reviewed caller must supply the expected job fields independently from trusted event and approval data. It must also supply the reviewed preparation function in source. Never accept setup code, a shell command, an interpreter, a DSN, a secret path or a guard from event input. The runner checks are consistency checks. Environment variables cannot attest to who owns a machine.

1. Use a fresh standard GitHub-hosted Ubuntu 24.04 x64 job with a clean checkout of the approved PR Head and a clean Python 3.12 client environment. The pre-install path uses only the standard library. Bind one randomly named private directory under the fixed runner temp root. Exclusive creation, owner checks, 0700 directories, 0600 files, link checks and in-memory fingerprints bind each role, proof and marker to that run. The two publisher paths propagate separate copies of the immutable context. No database connection inherits ambient PostgreSQL settings.
2. Start a single [monitor](../../experiments/pgvector/linux_resources.py) before the preparation call. Future preparation must install only the existing hash-locked wheels in the isolated client and math environments, verify both environments and acquire only the frozen platform image through the verified local Engine. Keep all subprocess output private. The math environment must be a fresh Python 3.12 venv with copied executables and no system packages under the run directory. Never make project credentials or runner tokens available to a worker.
3. Check the supervised worker with `--digest`. The same worker path later sends the full frame for the common trial. Both use isolated Python, one thread per math library, a one-way pipe, 30 seconds and a 3 MiB cap. The parent checks the frame, checksum, scores and three independent fingerprints. A cross-platform difference stops the run. Preserve the frozen digests.
4. The [Engine boundary](../../experiments/pgvector/linux_engine.py) requires a local root-owned Unix socket, API 1.47 within the server range, cgroup v2, the reviewed Docker data root and a vacant lab endpoint. Render the reviewed Compose input in memory with run-specific names and a separate relative bootstrap path. Validate the resolved service before create, with no build, pull or recreation. Check container ID, labels, exact image and platform, effective limits, mounts, network, volume, process and the single loopback mapping. Reject existing containers and conflicting routes. Use only the [pinned image](../reports/pgvector-feasibility.md), PostgreSQL 16.16, vector 1.0.0 in `vext`, schema `lab_0001` and `eks_vector_lab` on `127.0.0.1:5434`.
5. After stability, repeat identity and stopped-state checks, take M0 and issue one start. Require HTTP 204 and one attributable start event with a fresh timestamp and stable PID. HTTP 304, ambiguous responses, timeouts and conflicting evidence cannot confer ownership. Verify health and the data volume device before provisioning. Run the shared provisioning, schema, authority and version checks on the new instance. There is no retained-cluster fallback or recovery command here.
6. Run both stages in the same process and job. After an interruption or completion, stop only the same confirmed process after identity rechecks. Require a clean exit and inspect both Docker log streams privately. No retry of an uncertain mutation. Leave residual isolated resources to VM teardown. Hard cancellation may prevent cleanup and can never authorize a replacement success.

### Preparation and Engine admission

The library creates the guard. Before invoking `prepare(root, check)`, it requires a live sampler, an unexpired sample and no latched failure. The callback receives the fixed private directory and a zero-argument check. Call it before and after each installation, verification and image acquisition step, and between bounded waits for any long-running subprocess. Propagate failure immediately and reap owned children. A better reading cannot clear the latch. The outer path checks again before proceeding to the worker, Compose creation and start. A confirmed start still requires ownership-checked cleanup after a resource failure. Sampling cannot reserve resources atomically with a native operation.

The [standard-library probe](../../experiments/pgvector/linux_docker.py) reads the Docker **Server** release before preparation, after preparation and again before creation. Require matching versions, numeric release components and a stable Engine of at least 28.0.0. Accept only three unsigned ASCII decimal components with no leading zeros other than zero itself. Reject missing or malformed versions, prereleases, vendor suffixes and build metadata. Apply the same rule when constructing and independently auditing Format 3, even if both identities agree. Keep the local socket, platform, cgroup, data root and API checks independent.

Docker documents [a localhost publication risk before 28.0.0](https://docs.docker.com/engine/network/port-publishing/) on the same layer-2 network. The [Engine API table](https://docs.docker.com/reference/api/engine/) shows why the API check alone is insufficient. Engine 27.5 supports API 1.47. A newer Engine must still include 1.47 in its supported range.

## Linux policy v1

These are planning limits pending runner measurements. All Windows admission, guest, storage and dynamic rules remain in force for Windows.

| Observation | Admission and runtime rule |
| --- | --- |
| Effective host RAM | Floor to MiB after taking the minimum of MemAvailable and every finite ancestor balance (memory.max less memory.current) in the runner's v2 hierarchy. Read current even for max. The hierarchy root has no local cap. Refuse inaccessible required counters or an inconsistent hierarchy. |
| Timing | 31 consecutive readings at roughly one second, each at least 4,352 MiB. M0 is a fresh full reading at the same floor just before start. Keep at least 2,048 MiB while running. Samples expire after 12 seconds. The monitor latches failures and serializes snapshots and transitions. |
| Docker | At admission, estimate and final expansion, require at least 1,536 MiB after subtracting the reported memory usage of all running containers from Engine MemTotal. Check the container inventory. Display rounding, cache accounting and host processes limit this estimate. Never add it to host RAM. |
| Database | Check both configuration and the running cgroup. Enforce 512 MiB, one CPU, 64 PIDs and zero extra swap. Reject container OOM events, swap use, host OOM kills, three consecutive increases in host paging, counter rollback or monitoring failure. Record memory.peak when readable. Only an absent peak file permits the explicitly marked sampled maximum. |
| Disk | Capture free bytes before any experiment installation or pull, deduplicated by filesystem device across workspace, temporary directory and Docker storage. Require the mounted volume to confirm the Docker device. Reject a new or changed device. Each device starts at 8 GiB or more and retains at least 4 GiB. Sum each device's greatest nonnegative decrease since baseline. The combined ceiling is 4 GiB even if different devices peak at different times. |

For Stage B use the following quantities in MiB. Calculate from integer bytes and round only at the stated steps. The 2,100 MiB floor is provisional and has no Linux calibration.

- G = max(8, 20 × Stage A G2 relation delta in bytes / 2²⁰).
- B = max(2,100, ceil(1.30 × (maximum effective RAM − minimum effective RAM))). The range starts at M0 and includes boot, initialization and all Stage A work.
- E = 32 + ceil(1.30 × G). Require both M0 − B and the final live reading to reach 2,048 + E. Require ceil(1.30 × (peak database charge in MiB + G)) ≤ 512.
- Additional projected disk = ceil(1.30 × (G + 128)) MiB, including the WAL allowance. Add only this increment to the sum of measured high-water growth. Check that total against 4 GiB and deduct the increment from current Docker free space to check the 4 GiB reserve.

Compute an estimate before writing the first checkpoint. Re-sample under the lock after all checkpoint I/O and recompute the decision at the first Stage B transaction boundary. Refusal leaves that transaction unopened. Only the stage window resets. Sampling cannot reserve host memory, detect every short spike or make Docker inspection and stopping atomic.

## Evidence and disclosure

Reuse the [same trial](../../experiments/pgvector/trial.py), SQL, roles, forced RLS, tenant isolation, revocation, negative matrix, live reader/publisher barrier, competing publishers, G1, reverse G2 and rollback. Use PCG64 20261216, NumPy 2.5.5, FP32 vectors of dimension 384, FP64 cosine reference, distance error 1e-5 and inversion bound 2e-5. Each size uses 100 queries, K of 1, 10 and 50, full and selective access and three rounds over three epochs. Preserve legitimate near ties.

| Documents | Primary requests | Full authorized sets | Distances |
| ---: | ---: | ---: | ---: |
| 100 | 5,400 | 600 | 39,900 |
| 1,000 | 5,400 | 600 | 399,900 |
| Total target | 10,800 | 1,200 | 439,800 |

The complete checks include 1,224 diagnostics and 4,412 row round trips. Every other [expected counter and mathematical invariant](../../experiments/pgvector/audit.py) applies. These numbers are acceptance targets.

The shared Format 2 and Format 3 audit requires `ordered@1 ≥ ordered@10 ≥ ordered@50` in each round, epoch, stage and access scope. Longer exact pages imply identical shorter prefixes for the same queries. Set matches can increase when a near-tied pair swaps the first two positions. For example, ordered counts `(99, 99, 99)` with set counts `(99, 100, 100)` can be valid. Numeric tolerances and the legacy stopped reconciliation are unchanged.

[Format 3](../../experiments/pgvector/linux_audit.py) binds the job, run nonce, first observation, instance fingerprint, volume device, platform, software, normalized lock and schema hashes, image, profile, inputs and policy. Two ordered stopped checkpoints and a candidate aggregate are sealed together. A separate isolated interpreter receives the expected context and receipt from the caller, compares the exact file set, checks exit evidence, reconstructs both budgets from raw observations and replays the common audit. SHA-256 compares integrity only. The parent requires the exact verdict, job digest, receipt and counts with a clean exit and silent stderr. A missing, stopped, stale or mixed run cannot pass. Windows Format 2 and legacy stopped paths retain their own audit. Never splice earlier Stage A data into either platform.

Keep records private in the temporary directory. Publish only the fixed functional verdict and validated aggregate counts. Reject unexpected client output or suspected parameter, canary, secret or vector leakage. No uploads, caches, raw diagnostics or artifact channels. A future Linux result could establish functional behavior on that job. Windows admission, guest headroom, latency, throughput and actual hardware costs still require a complete independent Windows run.

## Future trigger review and runner preflight

- Require separate approval before creating a workflow, defining labels, provisioning anything or running either mode. Keep Application and Dataset audit independent. Use a single free standard hosted job, read-only contents, no persisted checkout credentials, secrets, OIDC, paid infrastructure, self-hosted machines or external databases. Pin actions to reviewed full SHAs. Avoid untrusted interpolation. Never use `pull_request_target`.
- Plan separate preflight and qualification labels on `pull_request` labeled events. Check the exact newly added label, trusted maintainer, repository of origin, open Draft PR 17, branch, full approved Head, current main Base and workflow revision. Recheck immediately before expensive work. The event's temporary merge SHA can differ from the PR Head. Explicitly check out and verify the Head. Record Workflow SHA independently. A first attempt alone cannot prevent duplicate events. Require a reviewed single-use authorization keyed by mode and approved revision with duplicate rejection before enabling a trigger. Concurrency alone only serializes work.
- On a separately authorized preflight, verify Python and wheel availability, runner paths, permissions, filesystem devices, Linux cgroup counters, effective limits, Docker root, socket, API, Compose normalization, image identity and the idle port. Confirm bootstrap secret readability inside the container at the existing host permissions. Stop for review if it fails. Never relax the host mode. Check worker fingerprints, lifecycle attribution, safe logs, cancellation and a finite workflow timeout with cleanup time. Preflight cannot publish a qualification verdict.
- After review, require fresh authorization for a complete, uninterrupted job. No automatic retry, earlier checkpoint reuse, tolerance changes or fallback to another host.

## Offline reproduction

From the repository root in Windows PowerShell 5.1 with the existing isolated environments, the following checks use generated data and substitutes. The application venv excludes the separate NumPy module. The math environment runs that module's synthetic unit tests. Only the existing hosted application suite uses its own temporary ordinary PostgreSQL.

```powershell
.venv\Scripts\python.exe -m pytest -q tests/application -k pgvector -m "not postgres" --ignore=tests/application/test_embedding.py --tb=short
.venv\Scripts\python.exe -m pytest -q -m "not postgres" tests/application --ignore=tests/application/test_embedding.py
.venv\Scripts\python.exe -m unittest discover -s tests -q
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe -m pip --python .venv-embedding\Scripts\python.exe check
.venv-embedding\Scripts\python.exe -B -m unittest discover -s tests/application -p test_embedding.py -q
git diff --check
git diff --cached --check
git status --short --branch
```

The POSIX file mode and link test runs on Linux. The independent audit subprocess uses generated temporary records without GitHub identity variables. No command in this section invokes the experimental engine.
