# Linux CI functional qualification boundary

**020B-2D.4 · Functional implementation under review.** Linux Functional Qualification is **PENDING**. Windows Hardware Qualification is **PENDING**. The [first hosted preflight](../reports/pgvector-preflight.md) passed. Only offline tests cover the functional entry. No acquisition or database experiment has been authorized. The [retained Windows lab](pgvector-lab.md) and its [partial evidence](../reports/pgvector-exact.md) stay separate.

## Functional authorization

The [functional workflow](../../.github/workflows/pgvector-functional.yml) runs only the [fixed entry](../../experiments/pgvector/functional.py) with no arguments. Its one standard Ubuntu 24.04 job has read-only contents access, a dedicated concurrency group, pinned checkout and Python actions, no persisted checkout credentials, project secrets, cache, service or upload. The program deadline is 33 minutes. The step allows 37 minutes and the job 40 minutes for cleanup.

1. Review the exact new Head on open same-repository Draft PR 17, the approved main Base, workflow bytes, entry, dependency binding and lifetime checks. Confirm the functional workflow's first run number remains unused across all visible runs. The owner must separately authorize the first database run. Keep the preflight label in place.
2. Only after that approval may the owner manually add `qf-1-<full reviewed lowercase Head>`. The [identity checks](../../experiments/pgvector/preflight_identity.py) bind the newly added event label and its immutable ID, actor, triggering actor, sender, owner and repository IDs, PR, live references, merge, workflow, entry, run number 1 and attempt 1. Existing labels grant no new authority. Both workflows receive labeled events. A skipped preflight run may appear. Verify that it executed no steps. A consumed number, rerun, ambiguous event or mismatched identity requires review. Never automatically renumber or retry.
3. Recheck the original approval before setup, pull, creation, start, provisioning, Stage B and release of the audited result. Use fixed public GitHub HTTPS reads without credentials. Missing evidence, drift, rate limits or timeouts stop further work. Network reads occur outside the sampling lock and SQL transactions. After stability the sampler continues in the ready state through owner and stopped-instance checks. Only then take M0. After checkpoint I/O and reauthorization, recompute the Stage B gate at the first write. No check can make a remote revocation atomic with a later action. Authorization loss does not cancel ownership-checked cleanup. These gates are independent of product ACLs.

## Functional execution contract

The [hosted driver](../../experiments/pgvector/linux_ci.py) receives the verified job and a fixed recheck function from the entry. Never accept commands, interpreters, credentials, monitors or preparation code from event input. The runner checks establish consistency with the hosted workflow. Environment variables alone cannot attest to machine ownership.

1. Use a fresh standard GitHub-hosted Ubuntu 24.04 x64 job with a clean checkout of the approved PR Head and a clean Python 3.12 client environment. The pre-install path uses only the standard library. Bind one randomly named private directory under the fixed runner temp root. Exclusive creation, owner checks, 0700 directories, 0600 files, link checks and in-memory fingerprints bind each role, proof and marker to that run. The two publisher paths propagate separate copies of the immutable context. No database connection inherits ambient PostgreSQL settings.
2. Start a single [monitor](../../experiments/pgvector/linux_resources.py) before the preparation call. Preparation must install only the existing hash-locked wheels in the isolated client and math environments, verify both environments and acquire only the frozen platform image through the verified local Engine. Keep all subprocess output private. The math environment must be a fresh Python 3.12 venv with copied executables and no system packages under the run directory. Never make project credentials or runner tokens available to a worker.
3. Check the supervised worker with `--digest`. The same worker path later sends the full frame for the common trial. Both use isolated Python, one thread per math library, a one-way pipe, 30 seconds and a 3 MiB cap. The parent checks the frame, checksum, scores and three independent fingerprints. A cross-platform difference stops the run. Preserve the frozen digests.
4. The [Engine boundary](../../experiments/pgvector/linux_engine.py) requires a local root-owned Unix socket, API 1.47 within the server range, cgroup v2, the reviewed Docker data root and a vacant lab endpoint. Render the reviewed Compose input in memory with run-specific names and a separate relative bootstrap path. Validate the resolved service before create, with no build, pull or recreation. Check container ID, labels, exact image and platform, effective limits, mounts, network, volume, process and the single loopback mapping. Reject existing containers and conflicting routes. Use only the [pinned image](../reports/pgvector-feasibility.md), PostgreSQL 16.16, vector 1.0.0 in `vext`, schema `lab_0001` and `eks_vector_lab` on `127.0.0.1:5434`.
5. After stability, repeat identity and stopped-state checks, take M0 and issue one start. Require HTTP 204 and one attributable start event with a fresh timestamp and stable PID. HTTP 304, ambiguous responses, timeouts and conflicting evidence cannot confer ownership. Verify health and the data volume device before provisioning. Run the shared provisioning, schema, authority and version checks on the new instance. There is no retained-cluster fallback or recovery command here.
6. Run both stages in the same process and job. After an interruption or completion, stop only the same confirmed process after identity rechecks. Require a clean exit and inspect both Docker log streams privately. No retry of an uncertain mutation. Leave residual isolated resources to VM teardown. Hard cancellation may prevent cleanup and can never authorize a replacement success.

### Preparation and Engine admission

Run the parent with `-I -B -S`. A single guard establishes the baseline before installation. Installation, the pinned pull and Compose creation check it between bounded child waits. Only the invocation's own unreaped child process group may be terminated. The [Client binding](../../experiments/pgvector/linux_client.py) verifies the private copied interpreter, Python release, isolation settings and package directory. It adds only that run's Client package directory to this one-shot parent without processing site hooks. Check package metadata, actual module versions and origins, binary driver selection and absence of NumPy. Import the database path before acquisition. The separate math interpreter remains the only NumPy consumer.

Pull only the [reviewed Linux AMD64 manifest](../reports/pgvector-feasibility.md) using the fixed local socket. Require the expected repository digest, [image config ID](../reports/pgvector-exact.md#acquisition-and-isolation), platform and PostgreSQL release. Recheck the socket, Engine and resource bindings. Compose cannot build, pull again or recreate. Check the read-only secret mount, in-container readability and successful authenticated bootstrap. Refuse any permission mismatch without changing file modes or passing plaintext. Check the database identity, revision, extension and roles before the common trial.

The [independent audit](../../experiments/pgvector/linux_audit.py) starts a new `-I -B -S` process after cleanup and context release. It uses the [shared standard-library schema digest](../../experiments/pgvector/lab_schema.py), without either venv. Reconcile each size's page samples, full-domain comparisons and eligible distance counts with the two checkpoints and validated aggregate. Compare diagnostics and readbacks with the fixed protocol. Require exact stdout bytes for the verified context, seal and counters, empty stderr and exit zero. Only the five checked counters, qualification name and PASS may be released after final authorization. Rejection and cancellation exit nonzero and disclose at most a fixed stage. No candidate, per-request measurements or database output leave the runner.

The [standard-library probe](../../experiments/pgvector/linux_docker.py) reads the Docker **Server** release before preparation, after preparation and again before creation. Require matching versions, numeric release components and a stable Engine of at least 28.0.0. Accept only three unsigned ASCII decimal components with no leading zeros other than zero itself. Reject missing or malformed versions, prereleases, vendor suffixes and build metadata. Apply the same rule when constructing and independently auditing Format 3, even if both identities agree. Keep the local socket, platform, cgroup, data root and API checks independent.

Docker documents [a localhost publication risk before 28.0.0](https://docs.docker.com/engine/network/port-publishing/) on the same layer-2 network. The [Engine API table](https://docs.docker.com/reference/api/engine/) shows why the API check alone is insufficient. Engine 27.5 supports API 1.47. A newer Engine must still include 1.47 in its supported range.

## Linux policy v1

The preflight exercised the host thresholds once. The database and Stage B limits still await a hosted run. All Windows admission, guest, storage and dynamic rules remain in force for Windows.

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

Compute an estimate before writing the first checkpoint. Re-sample under the lock after all checkpoint I/O and recompute the decision at the first Stage B transaction boundary. Refusal leaves that transaction unopened. Only the stage window resets. The Linux guard checks that the sampler exists, is alive and has no stop request before and after each foreground sample and again under the same lock immediately before Stage B switches windows. A failed gate latches before the first transaction. The initial sample, final observation after joining and read-only snapshot after exit remain valid. Sampling cannot reserve host memory, detect every short spike or make Docker inspection and stopping atomic.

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

## Preflight only

The [workflow](../../.github/workflows/pgvector-preflight.yml) has one standard Ubuntu 24.04 job with read-only contents permission. The only [event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request) is a newly added label on a PR targeting main. The job checks the open Draft PR, source branch, Base, repository, owner, sender, actor, triggering actor, run number and attempt before allocation. Checkout targets the complete event Head and disables credential persistence. The actions use the reviewed full revisions from Application. There are no project secrets, OIDC permissions, caches, artifacts or service containers.

### Independent review and one authorization

1. Review the final PR Head including the YAML, [entry point](../../experiments/pgvector/preflight.py) and [identity checks](../../experiments/pgvector/preflight_identity.py). The approved Base is `795599578fd152b77b772eef75972b510184e46d`. Keep PR 17 open and Draft on `codex/pgvector-exact-qualification`. No experiment label is authorized by this change.
2. The owner used the separately approved 020B-2D.3B single-use label `pf-1-<full reviewed lowercase Head>`. Only the newly added label counts. The workflow pins its first [run number and attempt](https://docs.github.com/en/actions/reference/workflows-and-actions/variables). Another label event may consume the number even if its job skips. Reapplying a label gets another number and a rerun changes the attempt. Stop for review if number 1 is unavailable, the workflow identity changes or the evidence is ambiguous. No automatic renumbering. Concurrency only limits overlap. This does not prohibit a separately reviewed future authorization for the same Head.
3. [GitHub expression comparisons ignore case](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions). Python checks exact types, names, IDs, branch, event, runner, clean checkout and label. It compares the workflow at its actual Workflow SHA with the reviewed checkout and checks the entry at Head. It records the temporary PR merge revision separately. Only Head or that merge revision may supply the workflow. Both branch refs, the [current PR](https://docs.github.com/en/rest/pulls/pulls), live label ID and name, and [workflow run](https://docs.github.com/en/rest/actions/workflow-runs) must match the original approval before setup, before the stability window and after all 31 samples and the final capacity check. Public HTTPS reads use fixed GitHub endpoints without an authentication token. Redirects, missing evidence, API limits or drift fail closed.
4. The final check repeats local identity and live authorization outside the sampling lock, with a guard check on each side. The sampler stays active until this check passes or the run fails. A short interval remains between the last GitHub read and the result. Revocation and output are not atomic. The owner label authorizes only this preflight. Resource admission is independent, and neither grants merge permission or access through the retrieval product's ACLs. The checks rely on GitHub's event attribution and the owner's independent review. They cannot distinguish the owner clicking the UI from a client acting as that account or establish trust in maliciously replaced workflow code.

### Preflight measurements

The command has no arguments or qualification selector. Its initial imports use the standard library and repository code. The application secret reader is imported only inside the separate database tool's main function. No connection, migration, database start, image pull or scoring path is called. The optional files used to check Compose are random placeholders in exclusive, private runner storage.

- Begin the disk ledger and live sampler before dependency installation. Verify the local socket, stable server version, API range, platform, data root, cgroup v2 and Compose before and after setup. Reject socket or version drift. Require 4,352 MiB effective RAM and 1,536 MiB Docker headroom at the pre-install gate.
- Create separate client and math Python 3.12 environments with copied executables. Install only binary wheels from the two hash locks, with no dependency expansion, upgrades or pip cache. Check each environment with pip. Recheck the guard between steps and every bounded child wait. On failure terminate only an unreaped process group created by this invocation. The 480-second program deadline leaves cleanup time within the ten-minute step and twelve-minute job.
- Compare the frozen three worker fingerprints using the existing isolated `--digest` path. Check port availability, network conflicts, empty container inventory and normalized Compose configuration in memory. The Docker command allowlist permits only metadata, statistics and Compose configuration reads.
- Take 31 stability samples and a final read-only capacity check under the original ledger. Report validated revisions, run and environment versions, resource minima, combined disk growth and check names only after the final approval check and clean guard exit. Failures return nonzero status and a fixed code. A rejected step includes its allowlisted stage, such as `PREFLIGHT_REJECTED FINAL_APPROVAL`, without exception text. The preflight ledger cannot issue M0, Stage A, a Format 3 receipt or a qualification verdict.

The configured image reference can be checked without obtaining the image. Image identity, in-container bootstrap readability, the actual volume device, database cgroup, lifecycle, ACLs, publication, rollback and numerical qualification remain unmeasured. Keep all of them behind separate review. No preflight data can be reused to satisfy a later admission.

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

The POSIX ownership, interpreter and link tests run on Linux. The functional entry tests use simulated authorization, Engine, dependencies, database activity and scoring with a real isolated audit child. The independent audit subprocess uses generated temporary records without GitHub identity variables. No command in this section invokes the experimental engine.
