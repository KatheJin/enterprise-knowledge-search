# Task 001A Windows qualification

**Passed on 2026-12-13.** This report records the Windows checks for [PR #2](https://github.com/KatheJin/enterprise-knowledge-search/pull/2), including the recovery changes after the [initially reviewed revision](https://github.com/KatheJin/enterprise-knowledge-search/commit/71bd3c1b86d1f50a53c091468969f9dfd62bd354). The [PR checks](https://github.com/KatheJin/enterprise-knowledge-search/pull/2/checks) cover clean Linux runners separately.

## Local checks

| Check | Observation |
| --- | --- |
| Runtime | Windows, existing Python 3.12.2 environment and original project credentials |
| Docker target | Local Docker Desktop Linux engine, `desktop-linux` context over a local named pipe. No remote Docker host selected. |
| First preflight | 3.12 GiB Windows memory available at the guard. About 260.6 GiB disk free. Ports 5433 and 8001 were free. No project container, network or volume existed. |
| Docker estimate | 6.70 GiB daemon limit less reported container usage gave 6.16 GiB. This arithmetic omits Linux VM and daemon overhead and is **not a measurement of Linux available memory**. |
| Offline HTTP | Real loopback Uvicorn process. `GET /health/live` returned 200 and `live`. `GET /health/ready` returned 503 and `not_ready` with the database connection refused. |
| Initial tests | Before the recovery change, `python -m pytest -q -m "not postgres"` passed 35 tests with six deselected. The independent `python -S -m unittest discover -s tests` passed all 22 audit tests, included in the 35. Ruff and `pip check` passed. |
| Source integrity | All three input SHA-256 values matched the [manifest](../dataset-manifest.json). Both regenerated audit reports matched the reviewed copies. |

## First startup attempt

The unmodified [Windows guard](../../scripts/start-db.ps1) passed its resource and port checks. Compose pulled the pinned PostgreSQL 16.16 image and created `eks-foundation_pgdata`. Docker could not allocate a subnet for `eks-foundation_database` because its automatic address pools were exhausted. No project network or container was created. Docker reported zero links and 0 B for the volume. The existing-volume guard prevents an ordinary first-start retry.

The volume was retained. No other project's resources or daemon settings were changed.

## Guarded recovery

The revised [first-start procedure](../development.md#interrupted-first-creation) uses a project-scoped /28. It passed conflict checks against Docker, Windows and the active WSL routing table. The stopped WSL distribution remained stopped. A separate Linux `MemAvailable` sample in the Docker Desktop WSL distribution measured approximately 5.39 GiB. This point-in-time guest reading is distinct from the Docker arithmetic estimate.

The first recovery pass verified both Compose ownership labels and the local driver, found no container references before or after inspection, and found an empty directory on a read-only mount. Windows memory was initially 2.52 GiB but fell below 2.5 GiB at the final check. The guard stopped before Compose.

After memory recovered, `& .\scripts\start-db.ps1 -ResumeEmptyVolume` repeated all checks. The guard measured 2.57 GiB on Windows, estimated 6.12 GiB Docker headroom and confirmed 2.541 GiB on Windows immediately before Compose. It retained the original volume and creation time. The dedicated bridge used `10.246.210.0/28`. The host, Docker and disk thresholds remained unchanged.

## Windows acceptance results

| Check | Observed result |
| --- | --- |
| PostgreSQL | `eks-foundation-postgres-1` ran 16.16 on `127.0.0.1:5433`. Container health was healthy and `pg_isready` accepted connections. |
| Migration | `python -m alembic upgrade head` on development and the isolated test fixture upgrade both reached `0001_foundation (head)`. No domain tables were present. |
| Privileges | Both schema owners were NOLOGIN. All four runtime and migrator logins lacked superuser, RLS bypass, role creation, database creation, replication, direct schema CREATE and CONNECT to the opposite database. |
| Tests | `python -m pytest -q` passed 61 tests and 7 subtests in 6.53 seconds. The 61 include 22 audit tests, 20 preflight regressions, 13 application tests and 6 real PostgreSQL tests. |
| Resource sample | After the HTTP checks, PostgreSQL used 57.52 MiB of 512 MiB and 0.04% CPU. During the migration, tests and HTTP checks, host samples stayed above 2 GiB and guest `MemAvailable` samples above 5.3 GiB. These are snapshots, not peak measurements. |
| Isolation | The six Status Monitor container IDs remained unchanged with zero restarts. Its API and database reported healthy. The original credentials and volume were preserved. No global cleanup or Docker configuration changes were made. |

The smoke helper started a separate Uvicorn child for each row, verified the response body and request ID over `127.0.0.1:8001` and closed that child. The offline case used a refused connection without stopping the database.

| Command and environment | GET /health/live | GET /health/ready |
| --- | --- | --- |
| `python -m tools.smoke --offline` | 200 live | 503 not_ready |
| `python -m tools.smoke` in development | 200 live | 200 ready |
| `python -m tools.smoke` in test | 200 live | 200 ready |
