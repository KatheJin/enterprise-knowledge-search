# Repository working agreements

## Scope

- Read [PLANS.md](PLANS.md) and the relevant [decisions](docs/adr/README.md) before changing a boundary. Phase 0 and the engineering foundation are accepted. The [canonical store](docs/architecture/data-model.md) and its permission model are accepted for trusted local development. Review changes to these boundaries before merge.
- Use a focused branch from a verified base. Inspect the working tree first and preserve unrelated edits. Keep changes reviewable, include the exact commands run and wait for review before merging. Never force-push.
- Update public documentation in English. Separate implemented behavior, proposed designs, estimates and measured outcomes. Record unknown versions or rights explicitly.

## Data and isolation

- Treat source inputs as read-only, external to the repository. Preserve exact external IDs and missing metadata. Keep documents, excerpts, questions, answers, judgments, raw identifiers, models, secrets, database files, logs and personal paths out of commits, test output and CI artifacts.
- Use small synthetic inputs in temporary directories. Do not download full corpora or large models, invoke paid APIs, provision cloud resources or install system tools as part of the audit.
- Use project-local environments. Do not alter global Git, Docker Desktop, WSL, OS security settings or neighboring services. Reserve host ports 5432, 8000, 3000 and 9090 for existing workloads. Use the [development guide](docs/development.md) for the dedicated Compose project. Check the resource budget before startup. If insufficient, defer the stack and leave other services alone.
- Never overwrite .env or .eks-secrets, point migrations at an arbitrary URL, clean an existing database, remove volumes or run global Docker cleanup. Keep passwords and DSNs out of commands, output and commits. The test suite must use the dedicated test role and database. Never substitute SQLite for PostgreSQL acceptance.
- Follow the [dataset policy](docs/datasets.md). Keep labels outside search. Never tune on test or count partially covered questions as full-corpus retrieval trials.

## Architecture invariants

- Keep [static ingestion](docs/static-ingestion.md) isolated. Only the local benchmark in verified `eks_dev` may receive the pinned corpus inputs. All tests and CI use synthetic fixtures. Preserve `.eks-bindings`, source files, database credentials and existing grants. Keep private CLI logs in ignored `artifacts/ingestion`. Record partial runs separately from completed imports. Never infer deletion from incomplete files.
- Encapsulate native formats in connectors. Keep source identity, content hash, document version, corpus selection and serving generation separate. Submit one canonical event per transaction through `CanonicalWriteService`. Preserve the v1 byte contract and test conflicting replays under concurrency.
- Keep `tenant_id` first in domain keys and foreign keys. Verify forced RLS, direct SQL denial, independent revocation commits and single-connection reuse against PostgreSQL. Bind a trusted principal only within a transaction. Never grant the runtime direct domain writes or expose management credentials through the API.
- Keep applied migrations and their numbered SQL files unchanged. Use a forward revision, update `EXPECTED_REVISION` and exercise clean and repeated upgrades. Provision synthetic tenants only on the verified `eks_test` target.
- Preserve original Unicode and unknown language metadata. Keep language-specific analysis and model versions in retrieval configuration. A language change cannot alter document identity, corpus membership, access rules or the API contract.
- Keep the client on the loopback API origin. Never pass internal bindings to the browser or publish filled login fields, private source locators or hits. See [the local web contract](docs/local-api.md). Use `npm --prefix web ci --ignore-scripts` and `npm --prefix web run build` for client checks. The [MVP protocol](docs/reports/static-mvp.md) separates synthetic CI from Windows Chrome and private ranking checks.
- Keep raw queries, CLI results, IDs, cursors, plans and per-query rankings private. Publish reviewed aggregates only. Never use the 300 frozen SciFact Test queries to tune retrieval. Keep exact-text groups together and exclude train collisions. See [the protocol](docs/reports/scifact-fts.md).
- Use [the lexical service](docs/architecture/lexical-retrieval.md) for search. Keep projections private, enforce live scope, test stale generation and cursor denial, and verify competing publications against actual PostgreSQL. Never rebuild or reimport a qualified corpus for an unrelated change.
- Require tenant context, current authorization and live visibility for each disclosure. Fail closed. An index switch cannot restore a grant or deleted document. Exercise negative and replay cases with changes to these boundaries.

- Use only generated samples for knowledge base qualification. Never scan a personal directory. Keep [file intake](docs/knowledge-base.md) bounded, respect the original attachment and version checks, and never grant readers write or operator access.

- Run the [workbench protocol](docs/reports/local-knowledge.md) only against generated samples. Keep reader-only startup separate, verify signature replay and never move operator work into the web process. Keep the private benchmark ledger in memory during regression.
- Preserve the [BM25 recipe](docs/architecture/bm25.md), the default FTS profile and independent serving epochs. Require a current snapshot before publishing BM25. Never substitute profiles on missing statistics or reuse cross-method cursors. Run [paired qualification](docs/reports/scifact-bm25.md) on a clean commit with the original reader and reserve checks. Only generated files may appear in screenshots.

## Verification from the repository root

Keep [embedding qualification](docs/development.md#isolated-embedding-experiment) separate from the application and database. Use generated text only, the pinned local files and a single guarded CPU worker. Keep models, caches and vectors in ignored local storage. CI uses only the NumPy reference and small substitutes. New model acquisition, a pgvector cluster or any handoff of benchmark data requires separate review.

Use Python 3.12 and the standard library for the audit.

```powershell
python -m unittest discover -s tests -v
python -m tools.dataset_audit --data-dir ../enterprise-knowledge-search-data --output-dir artifacts/audit
git diff --check
git diff --cached --check
git status --short
```

The audit command requires the pinned external inputs. When unavailable, run the synthetic suite and explicitly report the missing real-data check. Compare both reports with the [reproduction steps](docs/datasets.md) before publishing. Inspect all staged paths and the complete staged diff for sensitive data. Audit CI has no access to external inputs.

Install the application lock with hash checking. Run `python -m pip check`, `python -m ruff check .`, `python -m ruff format --check .` and `python -m pytest -q`. The full suite requires bootstrapped PostgreSQL. Report any offline-only run (`-m "not postgres"`) separately. Preserve standard-library audit discovery by keeping pytest modules under `tests/application/` without an `__init__.py`. Application CI exercises real migrations and loopback HTTP on temporary runner databases.
