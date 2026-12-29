# Application foundation

Use Python 3.12 on Windows AMD64 or Linux x86-64. Run commands from the repository root. The offline dataset audit remains independent. Application tests need no source datasets.

## Isolated embedding experiment

Skip this section for normal application setup. The [CPU experiment](architecture/embedding.md) uses Python 3.12 x64 on Windows, generated inputs and a separate environment. It needs no application credentials, database, web client or source data. The CI job installs only the small [math lock](../requirements-embedding-math.lock) in addition to the application lock. With no NumPy installed, the application environment skips the provider test module. The resource and timing tests remain runnable.

Use an approved offline wheel directory. The [Windows lock](../requirements-embedding-win.lock) includes the math lock. For a new machine, review download scope, licenses, sizes and hashes before acquiring only those 18 binary wheels from PyPI. Use the [pinned BAAI tree](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a) and the [manifest](../eks/bge_assets.py) for the seven runtime files. Preserve their paths under `artifacts/embedding-020b1/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/`. Keep all artifacts local. Never clone the whole model repository. The application and qualification command have no download fallback.

Create the experiment environment once, only when absent. Run from the repository root with an existing Python 3.12 application environment and its pip. Retain the project disk reserve and 2 GiB Windows reserve, allowing an extra 192 MiB for setup or 128 MiB for synthetic tests. Check background load before qualification.

```powershell
$py = '.\.venv\Scripts\python.exe'
$ep = '.\.venv-embedding\Scripts\python.exe'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONNOUSERSITE = '1'
if (-not (Test-Path .venv-embedding)) { & $py -m venv --without-pip .venv-embedding }
& $py -m pip --isolated --python $ep install --only-binary=:all: --no-index --find-links artifacts/embedding-020b1/wheels --no-cache-dir --require-hashes --no-compile --disable-pip-version-check -r requirements-embedding-win.lock
& $py -m pip --isolated --python $ep check
& $ep -m unittest discover -s tests/application -p 'test_embedding*.py' -v
& $ep -c "from eks.bge_assets import BGE, MODEL_DIR; BGE.verify(MODEL_DIR)"
& $ep -m tools.embedding_check
```

Stop on any failed step. The last two commands require local files. The driver uses the [stage budgets](reports/embedding-cpu.md), reports aggregate JSON lines and exits nonzero if interrupted by the guard or a failed check. Accept only an exit code of zero with a final `complete` event. Preserve earlier observations as partial and retry after resources recover. No model, vector, per-input result or private path belongs in a commit.

## Install and verify the lock

Use the existing project environment if available. On a clean checkout create one with `py -3.12 -m venv .venv`. Linux CI uses the selected Python 3.12 interpreter directly.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --require-hashes --only-binary=:all: -r requirements.lock
& $python -m pip check
& $python -m ruff check .
& $python -m ruff format --check .
& $python -m pytest -q -m "not postgres"
& $python -S -m unittest discover -s tests -v
```

[Direct constraints](../requirements.in) select FastAPI, Uvicorn, Pydantic Settings, SQLAlchemy 2.0, Psycopg 3 binary wheels, Alembic, pytest, HTTPX2 for Starlette's test client and Ruff. Synchronous SQLAlchemy keeps the transaction boundary explicit. FastAPI executes the blocking readiness handler in a thread. Binary Psycopg avoids a host compiler and global libpq changes.

The [lock](../requirements.lock) pins direct and transitive versions and approved SHA-256 wheel hashes. [pip hash checking](https://pip.pypa.io/en/stable/topics/secure-installs/) verifies each install. No global dependency manager is needed. To intentionally refresh, review the constraints, run the following on Windows AMD64, inspect the lock diff and rerun both platforms from clean environments.

```powershell
New-Item -ItemType Directory -Force artifacts | Out-Null
& $python -m pip --isolated install --dry-run --ignore-installed --only-binary=:all: --index-url https://pypi.org/simple -r requirements.in --report artifacts/resolution.json
& $python -m tools.lock_dependencies
```

The helper retains the Windows hashes and reads corresponding manylinux wheel hashes from PyPI. Check platform markers when dependencies change. CI independently verifies the Linux installation.

## First local startup

1. Check that this checkout has no existing project volume or credentials before initialization. Keep the Docker context local. Leave unrelated projects and host ports 5432, 8000, 3000 and 9090 untouched.
2. Run `python -m tools.init_local` using the project interpreter as shown below. It copies `.env.example` only if `.env` is absent. It creates six random local files in `.eks-secrets` once. Protect the checkout with host file permissions. Keep credentials paired with the volume. Never commit or print them.
3. Review `.env` and adjust the two distinct loopback ports if needed. `EKS_ENVIRONMENT` accepts `development` or `test`. Process variables override the root dotenv file. Missing fields, reserved ports, invalid values and an attempted production configuration fail validation. Production requires a separate identity, secret delivery, network and TLS design. Do not supply a DSN, `PGSERVICE`, `PGHOSTADDR` or `PGOPTIONS`.
4. Compose assigns the project bridge a private IPv4 subnet, defaulting to `10.246.210.0/28`. To override it, set `EKS_DB_SUBNET` to an unused, aligned private /28 in the project's `.env`. Existing configurations can omit this setting. The Windows guard checks the rendered Compose subnet against Docker networks, Windows routes and the main IPv4 routing tables of running WSL distributions. It ignores default routes. Recheck if VPN or network configuration changes.
5. Use the Windows preflight below. It requires a local Docker Desktop named pipe and checks credentials, listeners, live containers, memory, disk and resource names. The minimum is 2.5 GiB on Windows, 1.5 GiB estimated Docker headroom and 31 GiB free on the project drive. The [resource budget](resource-budget.md) explains the limits of the Docker estimate. On failure leave other applications running. By default the script refuses any existing project volume, container or network.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m tools.init_local
& .\scripts\start-db.ps1
```

The [Compose file](../compose.yaml) pins the [official PostgreSQL image](https://hub.docker.com/_/postgres) to 16.16-bookworm by digest. One server uses project `eks-foundation`, network `eks-foundation_database` and volume `eks-foundation_pgdata`. It binds only `127.0.0.1:5433` by default and caps memory at 512 MiB and CPU at one core. PostgreSQL has 64 MiB shared buffers and at most 24 connections. No vector extension is installed.

The official entrypoint runs [bootstrap SQL](../infra/postgres/01-bootstrap.sql) only on empty data storage. If bootstrap fails, stop and investigate. A restart does not replay initialization. Never reset a volume to fix authentication. On subsequent runs verify ownership, budget and port availability before starting a stopped project container with `docker compose -p eks-foundation -f compose.yaml start postgres`. Skip startup if it is already healthy.

### Interrupted first creation

If Compose created **only** the named volume before network creation failed, keep the original credentials. Correct any subnet conflict at the project level. Avoid concurrent Compose operations. Run the explicit recovery mode from the same checkout.

```powershell
& .\scripts\start-db.ps1 -ResumeEmptyVolume
```

The same resource checks apply. The guard rejects an existing project container or network and verifies the exact volume name, local driver, scope, absence of driver options, Compose project and volume labels. It checks all containers for references before and after inspection and compares the volume creation time. A temporary network-disabled helper uses the cached pinned PostgreSQL image with a read-only mount and copying disabled. It checks for any entry, including hidden files, without starting PostgreSQL or listing names. Missing permissions, missing tools, an unexpected owner, a nonempty directory or a failed check stop startup. Never use this mode to repair a database with existing files.

## Migrate, test and exercise real HTTP

Use only the verified project databases. On an existing healthy foundation server keep the container, network, volume, credentials and `.env`. Skip initialization. Check local Docker context, project identity, ports and [resource reserves](resource-budget.md) before running. Confirm `development` for `eks_dev`. Run `alembic current` before changing either database. Expect a fresh project, `0001_foundation`, `0002_canonical`, `0003_reauthorize`, `0004_lexical`, `0005_library`, `0006_lifecycle`, `0007_originals`, `0008_bm25`, `0009_workbench`, `0010_review` or `0011_saved`. Stop on unexpected state.

`0002_canonical` adds the [domain schema](architecture/data-model.md), forced RLS and guarded operations. No tenants are seeded by migration. Only the explicit [benchmark initializer](static-ingestion.md) creates the local development tenant. `0003_reauthorize` rechecks authorization after acquiring write locks. Readiness requires `0011_saved`, following `0010_review`, `0009_workbench` and `0008_bm25` for [BM25](architecture/bm25.md). Earlier revisions introduced original bytes (`0007_originals`) and [index operations](architecture/index-lifecycle.md) (`0006_lifecycle`). `0005_library` introduced [corpus management](corpora.md). `0004_lexical` adds the private [lexical index schema](architecture/lexical-retrieval.md). Existing imports and credentials stay in place. Upgrade retained databases only after independent deployment approval. Running the previous application against an upgraded database will report not ready. Keep code and schema aligned. The pytest fixtures switch explicitly to `eks_test`. Each test uses fresh random tenant identities where needed. Synthetic rows remain there between runs. Never clean a shared environment to run tests.

```powershell
& $python -m alembic current
& $python -m alembic upgrade head
& $python -m alembic upgrade head
& $python -m alembic current
& $python -m pytest -q
& $python -m tools.smoke --offline
& $python -m tools.smoke
docker compose -p eks-foundation -f compose.yaml ps
docker stats --no-stream eks-foundation-postgres-1
docker ps --filter name=statusmonitor --format '{{.Names}} {{.Status}}'
```

### Startup feedback

Use `python -m eks --status --library` with the local environment for a one-shot check. It opens no listener and makes no claim about port availability. It checks the bundle files, project identity, schema and reader profile. Windows development also verifies the local Docker connection, container health, loopback mapping and resource budget. A failed prerequisite stops the check. Correct the reported condition before retrying.

Use `python -m eks --library` for read-only search or `python -m tools.workbench serve` for the paired workbench. On Windows, low available memory pauses startup between checks. The guard reports available and required memory, elapsed time and the next retry on stderr every 30 seconds for up to 600 seconds. JSON commands keep stdout separate. On timeout defer the run until at least 2 GiB is available. Keep the Linux and disk reserves. Check the existing container before retrying. Do not reset a database or replace credentials.

The process reserves a loopback socket and reports a busy port without stopping its owner. Wait for **Ready at** after the actual HTTP readiness check returns 200 with the expected response. A failed startup probe closes a library listener. Health-only mode can remain live for diagnosis with readiness 503. This is a startup observation. Check the health endpoints again if conditions change.

Stop on a failed command. The smoke check starts a short-lived Uvicorn child, sends loopback HTTP requests and terminates only that child. The `--offline` variant points that process at a bound, non-listening loopback port and expects 503 from readiness without affecting PostgreSQL. To keep the API running, use `python -m eks` with the same interpreter. Default address is `127.0.0.1:8001`. Check from another terminal with `Invoke-RestMethod http://127.0.0.1:8001/health/live` and `Invoke-RestMethod http://127.0.0.1:8001/health/ready`. Stop it with Ctrl+C.

| Endpoint | Success | Failure |
| --- | --- | --- |
| `GET /health/live` | HTTP 200, `{"status":"live"}` | A stopped process has no listener. |
| `GET /health/ready` | HTTP 200, `{"status":"ready"}` | HTTP 503, `{"status":"not_ready"}` for an unavailable database, rejected identity or missing/wrong revision. |

Logs contain a generated request ID, route template, status and duration. The response carries `X-Request-ID` and disables caching. URLs, query strings, inbound request IDs, passwords and exception messages stay out of the application request log. [Business routes](local-api.md) require explicit startup. Interactive documentation remains disabled.

## Database boundaries

| Principal | Responsibilities |
| --- | --- |
| `eks_bootstrap` | Container initialization only. Owns the two new databases and sets a random cluster marker. The application never loads its password. |
| `eks_{dev,test}_owner` | NOLOGIN schema owner. Can create schemas only in its assigned database. Owns `eks_meta` and the migrated `eks` and `lex` schemas. |
| `eks_{dev,test}_migrator` | Non-inheriting deployment login with explicit [role switching](https://www.postgresql.org/docs/16/role-membership.html) on a nonpooled connection. The trusted local grant path can call `set_grant` without switching roles and requires a manager binding. |
| `eks_{dev,test}_runtime` | Non-owner with no RLS bypass or migration membership. CONNECT only to the assigned database. Schema USAGE, revision SELECT, RLS-filtered corpus, document and version SELECT, and EXECUTE on `allowed`, `visible_document`, `ingest`, `detach` `lex.search` and `library.summary`. No direct domain or index writes. |

`eks/settings.py` derives database and role names from the environment. The runtime opens only its role credential and the cluster identity file. Local operators with filesystem access to all secret files remain trusted. Compose mounts each secret into the database container. Production will need separate secret delivery per process.

`eks/database.py` caps each runtime pool at three connections with no overflow, two-second checkout and connect timeouts, pre-ping and bounded SQL statement and lock waits. Each unit of work closes the session after commit or rollback. Shutdown disposes the pool. A future worker will use a separate bounded engine when its first job exists.

Alembic has no configurable target URL. Before any DDL it checks the server major, exact database, project marker, schema ownership, login and role attributes. Offline DDL and destructive downgrade are disabled. The initial revision creates an empty schema and read grants for the revision probe. Keep `EXPECTED_REVISION` synchronized with future migrations. The database comment helps catch accidental targeting. Authentication still requires a role-specific password.

## Workbench upgrade

The current revision is `0011_saved`. It adds empty [saved index storage](architecture/saved-passages.md) for the opt-in workbench preview. Its predecessor `0010_review` adds one guarded reader function to [the workbench protocol](local-api.md#workbench-protocol-0010_review) without rewriting originals, versions or serving slots. Review and authorize upgrades of retained databases separately. The workbench needs matching server, schema and client versions.

## CI and evidence

Both workflows run on PRs into main and pushes to main. The audit job uses the standard library alone. The application workflow installs the hash-locked wheels on an ephemeral runner and creates a dedicated fresh PostgreSQL server. It migrates and probes development, runs real transaction and denial tests in test, then probes test over TCP. The runner is discarded after the job. This evidence is separate from local Windows startup and capacity checks.
