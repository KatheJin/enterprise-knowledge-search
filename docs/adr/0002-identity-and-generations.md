# ADR 0002 — Durable identity and replaceable indexes

**Status** Accepted on 2026-12-13 in the [Phase 0 architecture review](README.md).

## Context

A content edit must preserve document identity. Identical documents may have different owners. A parser or ranking change can require reindexing unchanged content.

## Decision

Resolve each exact external ID within one tenant and source to a stable document. Track immutable versions, independent release observations and version-bound evidence. Build generations from pinned corpus snapshots. Publish with one guarded pointer change and preserve live visibility checks on every switch.

## Consequences

Duplicate bodies can share computation only across appropriate access boundaries. They retain distinct policy and ranking identities. Parallel generations cost additional disk. Rollback can temporarily reduce coverage when old versions no longer match current ones. Rebuild on a fresh snapshot if coverage is inadequate.

## Alternatives and review trigger

Content-addressed document identity would conflate access boundaries. In-place rebuilds can expose partial results. Revisit physical storage or incremental segments if [measured rebuild overhead](../resource-budget.md) exceeds capacity, while preserving [publication invariants](../architecture/index-lifecycle.md).
