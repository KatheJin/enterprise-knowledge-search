# Repository working agreements

## Scope

- Read [PLANS.md](PLANS.md) and the relevant [decisions](docs/adr/README.md) before changing a boundary. Phase 0 covers the offline audit and design. Keep application scaffolding for Task 001A.
- Use a focused branch from a verified base. Inspect the working tree first and preserve unrelated edits. Keep changes reviewable, include the exact commands run and wait for review before merging. Never force-push.
- Update public documentation in English. Separate implemented behavior, proposed designs, estimates and measured outcomes. Record unknown versions or rights explicitly.

## Data and isolation

- Treat source inputs as read-only, external to the repository. Preserve exact external IDs and missing metadata. Keep documents, excerpts, questions, answers, judgments, raw identifiers, models, secrets, database files, logs and personal paths out of commits, test output and CI artifacts.
- Use small synthetic inputs in temporary directories. Do not download full corpora or large models, invoke paid APIs, provision cloud resources or install system tools as part of the audit.
- Use project-local environments. Do not alter global Git, Docker Desktop, WSL, OS security settings or neighboring services. Reserve host ports 5432, 8000, 3000 and 9090 for existing workloads. No database container is needed for Phase 0.
- Follow the [dataset policy](docs/datasets.md). Keep labels outside search. Never tune on test or count partially covered questions as full-corpus retrieval trials.

## Architecture invariants

- Encapsulate native formats in connectors. Keep source identity, body hash, document version, corpus selection and serving generation separate.
- Require tenant context, current authorization and live visibility for each disclosure. Fail closed. An index switch cannot restore a grant or deleted document. Exercise negative and replay cases with changes to these boundaries.

## Verification from the repository root

Use Python 3.12 and the standard library for the audit.

```powershell
python -m unittest discover -s tests -v
python -m tools.dataset_audit --data-dir ../enterprise-knowledge-search-data --output-dir artifacts/audit
git diff --check
git diff --cached --check
git status --short
```

The audit command requires the pinned external inputs. When unavailable, run the synthetic suite and explicitly report the missing real-data check. Compare both reports with the [reproduction steps](docs/datasets.md) before publishing. Inspect all staged paths and the complete staged diff for sensitive data. CI checks synthetic cases and consistency of the reviewed public summaries. It has no access to external inputs.
