# Task 001B qualification

Base [48085dd](https://github.com/KatheJin/enterprise-knowledge-search/commit/48085dd1347805cdeb8c01c5243dd2258aa99def) · [Draft PR #3](https://github.com/KatheJin/enterprise-knowledge-search/pull/3) · [Architecture and security decision under review](../adr/0005-canonical-persistence.md)

## Independent CI

[Application](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49119111631) at [9dac571](https://github.com/KatheJin/enterprise-knowledge-search/commit/9dac57158e06634808b43940e1460401540480e5) passed the locked clean install, Ruff, 34 offline application tests, clean migrations and the full suite on a fresh PostgreSQL 16 server. The 94 tests comprise 22 audit tests, 34 offline application tests and 38 PostgreSQL tests. Pytest also reported 7 passing subtests. [Dataset audit](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/49119111646) passed all 22 standard-library tests independently. CI uses synthetic inputs only.

The CI HTTP probes returned live 200 throughout, ready 503 for an unreachable database and ready 200 on both upgraded databases. See the PR checks for the latest documentation revision.

## Windows workstation

The project used its existing Python 3.12.2 environment, local Docker Desktop Linux engine and healthy PostgreSQL 16.16 container on `127.0.0.1:5433`. The network stayed on `10.246.210.0/28`. No initialization, credential changes, volume replacement, startup recovery, global configuration changes or service restarts were required.

Both databases initially reported `0001_foundation`. A transaction on the verified test target exercised the new relations and synthetic operations, then rolled back. The normal test upgrade and a repeat both completed at `0002_canonical`. The first local targeted run exposed an ORM key ordering mismatch after eight passing cases. Ordering the mixin column first aligned the mappings with the physical keys. The regression test compares all eleven keys against PostgreSQL.

**Local qualification pending.** The first preflight had 2.862 GiB available on Windows. The targeted run started at 2.520 GiB. After the key-order fix, Windows availability dropped below the 2 GiB reserve. The guard stopped subsequent attempts before the full suite and development upgrade. Thirteen samples across two observation windows ranged from 1.160 to 1.775 GiB. No threshold was reduced and no other workload was stopped. The CI success above establishes the fixed behavior on the Linux runner only.

| Check | Windows result |
| --- | --- |
| `eks_test` | `0002_canonical`, repeat upgrade successful. Local rerun of the corrected full suite pending. |
| `eks_dev` | `0001_foundation`, no development fixture writes. The new application will reject this revision for readiness until the protected upgrade completes. |
| HTTP | Local offline and both online probes pending. |
| Resources | Database sample 60.26 MiB of 512 MiB, 0.00% CPU. Guest `MemAvailable` 5.310 GiB, project drive 250.78 GiB free and database filesystem 942 GiB free. These are point samples. Guest availability comes from `/proc/meminfo`. Subtracting container usage from Docker capacity gives only an estimate. |
| Neighboring services | All six original Status Monitor containers running with the same IDs and zero restarts. API and database health checks healthy. No application-level traffic sent. |
| Integrity | All three input lengths and SHA-256 hashes matched the pinned manifest. Ruff checks passed. Staged privacy checks included local credential values, identifiers, private paths and 14,708 distinct source text prefixes with no match. |

Keep the PR in draft. Complete the outstanding Windows checks with the original reserves before accepting the change.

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
Invoke-ProjectPython pytest -q
Invoke-ProjectPython tools.smoke
$env:EKS_ENVIRONMENT = 'development'
Invoke-ProjectPython alembic current
# Confirm the existing verified project is at 0001_foundation or 0002_canonical.
Invoke-ProjectPython alembic upgrade head
Invoke-ProjectPython alembic upgrade head
Invoke-ProjectPython alembic current
Invoke-ProjectPython tools.smoke --offline
Invoke-ProjectPython tools.smoke
```

Check the deployed [role matrix](../security/threat-model.md#current-enforcement) and verify that the development database has no synthetic tenants. All synthetic provisioning belongs in `eks_test`. Evaluate the latest PR checks separately from Windows measurements.
