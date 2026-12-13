# Architecture decision records

On 2026-12-13 the project owner approved ADRs 0001–0004, the canonical document model, index lifecycle, live authorization contract and evaluation rules at [reviewed commit d598f19](https://github.com/KatheJin/enterprise-knowledge-search/commit/d598f192a1d35fb597352c2ac7b04e31ad2f7990) in [PR #1](https://github.com/KatheJin/enterprise-knowledge-search/pull/1). Task 001A may proceed after merge. This approval covers the design. Implementation requires separate verification.

Preserve prior decisions by linking a superseding record if the design changes.

| Record | Review question |
| --- | --- |
| [0001 — Deployment and retrieval boundaries](0001-modular-monolith.md) | Can new sources and scorers share a small, testable runtime? |
| [0002 — Identity and index publication](0002-identity-and-generations.md) | Can we replay imports and roll back safely? |
| [0003 — Live authorization](0003-live-authorization.md) | What enforces a committed revocation when indexes are stale? |
| [0004 — Evaluation integrity](0004-evaluation-integrity.md) | What conclusions do the available data support? |
| [0005 — Canonical persistence and access](0005-canonical-persistence.md) (accepted for local development) | How do concurrent writes, identity binding and live authorization interact? |
