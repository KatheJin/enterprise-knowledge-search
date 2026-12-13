# Task 001B qualification

Base [48085dd](https://github.com/KatheJin/enterprise-knowledge-search/commit/48085dd1347805cdeb8c01c5243dd2258aa99def) · [PR #3](https://github.com/KatheJin/enterprise-knowledge-search/pull/3) · [Accepted local decision](../adr/0005-canonical-persistence.md)

## Independent CI

[Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49119111631) at [9dac571](https://github.com/KatheJin/enterprise-knowledge-search/commit/9dac57158e06634808b43940e1460401540480e5) passed the locked clean install, Ruff, 34 offline application tests, clean migrations and the full suite on a fresh PostgreSQL 16 server. The 94 tests comprise 22 audit tests, 34 offline application tests and 38 PostgreSQL tests. Pytest also reported 7 passing subtests. [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49119111646) passed all 22 standard-library tests independently. CI uses synthetic inputs only.

The CI HTTP probes returned live 200 throughout, ready 503 for an unreachable database and ready 200 on both upgraded databases. See the PR checks for the latest documentation revision.

## Windows workstation

The project used its existing Python 3.12.2 environment, local Docker Desktop Linux engine and healthy PostgreSQL 16.16 container on `127.0.0.1:5433`. The network stayed on `10.246.210.0/28`. No initialization, credential changes, volume replacement, startup recovery, global configuration changes or service restarts were required.

Both databases initially reported `0001_foundation`. A transaction on the verified test target exercised the new relations and synthetic operations, then rolled back. The normal test upgrade and a repeat both completed at `0002_canonical`. The first local targeted run exposed an ORM key ordering mismatch after eight passing cases. Ordering the mixin column first aligned the mappings with the physical keys. The regression test compares all eleven keys against PostgreSQL.

**Windows qualification passed after resource recovery.** The first preflight had 2.862 GiB available on Windows. The targeted run started at 2.520 GiB. Availability then fell below the 2 GiB reserve. The guard blocked further local attempts until the host recovered. No threshold was reduced and no other workload was stopped. The successful full suite began with 2.035 GiB available and ended at 2.043 GiB. A separate sample during API operation showed 2.130 GiB available on Windows and 5.308 GiB in Linux.

| Check | Windows result |
| --- | --- |
| `eks_test` | `0002_canonical` after repeat upgrade. Only this database received synthetic tenants. |
| `eks_dev` | Verified `0001_foundation` with zero application tables immediately before upgrade. Two upgrades and `alembic current` confirmed `0002_canonical`. A read-only count with full visibility returned zero tenants, documents, versions and observations. |
| Both catalogs | Eleven tables with ENABLE and FORCE RLS, 11 primary keys, 15 foreign keys, two additional unique constraints and 12 checks. Eleven owner policies with USING and WITH CHECK plus three runtime SELECT policies. Runtime has SELECT on three business tables, zero direct write grants and EXECUTE on four of five functions. `set_grant` is excluded. |
| Tests | Dependency check and both Ruff checks passed. Full pytest passed 94 tests and 7 subtests in 15.26 s. The offline subset passed 56 tests with 38 PostgreSQL cases deselected. Independent standard-library discovery passed 22. Counts overlap. |
| HTTP on `127.0.0.1:8001` | Unavailable database returned live 200 and ready 503 (`not_ready`). Development and test each returned live 200 and ready 200. Each response included a generated request ID. Probe processes exited after use. |
| Resources after qualification | Database sample 67.02 MiB of 512 MiB, 0.97% CPU, healthy with zero restarts. Host 2.279 GiB available, guest `MemAvailable` 5.313 GiB, project drive 250.80 GiB free and database filesystem 942 GiB free. These are point samples. Guest availability comes from `/proc/meminfo`. Subtracting container usage from Docker capacity gives only an estimate. |
| Neighboring services | All six original Status Monitor containers running with the same IDs and zero restarts. API and database health checks healthy. No application-level traffic sent. |
| Integrity | The read-only audit reproduced both aggregate reports. All three input lengths and SHA-256 hashes matched the pinned manifest. Staged privacy checks included local credential values, identifiers, private paths and 14,708 distinct source text prefixes with no match. |

### Transactions and denial tests

Three simultaneous submissions of one event produced one observation and two replays. Three equal documents under distinct events produced one version and three observations. Different payloads under distinct keys advanced one document to revision three. Three competing payloads under one key yielded one success and two conflicts. Version, membership, deferred pointer, observation and application failures rolled back. Tests exercised separate revocation commits during an open reader transaction and reused one physical connection across both successful and aborted requests. All six concurrency, revocation and pool cases passed in three additional runs.

### Review closure on 2026-12-14

[ADR 0005](../adr/0005-canonical-persistence.md) is accepted for trusted local development. The evidence above records the original review baseline. [Application CI](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49121710736) and Windows passed 101 tests plus 7 subtests at `a86d8ca`. Seven new cases check post-lock authorization, including actual blocked database sessions, independent revocation commits, a disabled manager and stale transaction isolation. The [independent audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49121710674) also passed.

Both existing databases advanced to `0003_reauthorize` and repeated the upgrade. After the host reserve recovered, the catalogs again confirmed eleven forced tables, fourteen policies, three runtime SELECT grants and zero direct domain write grants. Development was empty before Task 001C. Loopback live returned 200 throughout. Ready returned 503 offline and 200 against both databases. Windows availability ranged from 2.452 to 2.490 GiB at the smoke checks, guest availability from 5.357 to 5.362 GiB.

## Reproducing on the existing Windows project

Use a verified local context with no Docker host override. Confirm that the existing healthy container, volume, network, credentials, reserved ports and disk meet the [workstation budget](../resource-budget.md). Skip initialization. The following checks apply to a server already running. First startup follows the higher reserves in [the development guide](../development.md). Keep other services running. Stop on an unexpected resource, migration state or failed command. Use a fresh PowerShell terminal at the repository root.

```powershell
$ErrorActionPreference = 'Stop'
$python = '.\.venv\Scripts\python.exe'
function Assert-CurrentBudget {
    if ($env:DOCKER_HOST -or $env:DOCKER_TLS_VERIFY) { throw 'Unexpected Docker override' }
    $endpoint = docker context inspect (docker context show) --format '{{.Endpoints.docker.Host}}'
    if ($LASTEXITCODE -ne 0 -or $endpoint -notin 'npipe:////./pipe/dockerDesktopLinuxEngine','npipe:////./pipe/docker_engine') { throw 'Check local Docker context' }
    $container = docker inspect eks-foundation-postgres-1 --format '{{.State.Health.Status}}'
    if ($LASTEXITCODE -ne 0 -or $container -ne 'healthy') { throw 'Check project container' }
    if ((Get-PSDrive (Get-Location).Drive.Name).Free -lt 31GB) { throw 'Disk reserve' }
    if ((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory * 1KB -lt 2GB) { throw 'Host reserve' }
    $available = docker compose -p eks-foundation -f compose.yaml exec -T postgres grep '^MemAvailable:' /proc/meminfo
    if ($LASTEXITCODE -ne 0 -or $available -notmatch '^MemAvailable:\s+(\d+) kB' -or [long]$Matches[1] * 1KB -lt 1GB) { throw 'Guest reserve' }
}
function Invoke-ProjectPython {
    Assert-CurrentBudget
    & $python -m @args
    if ($LASTEXITCODE -ne 0) { throw 'Project command failed' }
    Assert-CurrentBudget
}
Invoke-ProjectPython pip check
Invoke-ProjectPython ruff check .
Invoke-ProjectPython ruff format --check .
Invoke-ProjectPython pytest -q -m 'not postgres'
$env:EKS_ENVIRONMENT = 'test'
Invoke-ProjectPython alembic current
Invoke-ProjectPython pytest -q --tb=short
foreach ($trial in 1..3) {
    Invoke-ProjectPython pytest -q tests/application/test_canonical.py::test_concurrent_writers tests/application/test_authorization.py::test_live_revoke_then_membership_disable tests/application/test_authorization.py::test_one_connection_commit_and_exception_cleanup
}
Invoke-ProjectPython tools.smoke
$env:EKS_ENVIRONMENT = 'development'
Invoke-ProjectPython alembic current
# Confirm the existing verified project is at 0001_foundation, 0002_canonical or 0003_reauthorize.
Invoke-ProjectPython alembic upgrade head
Invoke-ProjectPython alembic upgrade head
Invoke-ProjectPython alembic current
Invoke-ProjectPython tools.smoke --offline
Invoke-ProjectPython tools.smoke
Assert-CurrentBudget
& $python -S -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw 'Standard-library audit tests failed' }
# Only with the three pinned inputs present outside the repository.
Invoke-ProjectPython tools.dataset_audit --data-dir ../enterprise-knowledge-search-data --output-dir artifacts/audit
```

Check the deployed [role matrix](../security/threat-model.md#current-enforcement) and verify that the development database has no synthetic tenants. All synthetic provisioning belongs in `eks_test`. Evaluate the latest PR checks separately from Windows measurements.
