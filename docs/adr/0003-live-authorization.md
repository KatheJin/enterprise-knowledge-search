# ADR 0003 — Live authorization for every disclosure

**Status** Accepted on 2026-12-13 in the [Phase 0 architecture review](README.md).

## Context

Background indexing lags permission edits. A stale grant can leak a title, result count, old version, answer context or tool response even when the source is already inaccessible.

## Decision

Use a shared Authorization Service from Phase 1 with tenant and corpus grants. Verify current access and live document state on the authoritative primary for every new request, including cache hits. Add restricted roles, transaction-local identity and RLS as a second boundary. Extend to RBAC and document ACLs before serving sources that need them.

## Consequences

A committed local revocation governs every later admission. A policy outage sacrifices availability. Batch checks and prefilters reduce cost. In-flight and externally delivered content have explicit [limits](../security/threat-model.md). A serving rollback has no power to restore a grant.

## Alternatives and review trigger

Indexed ACL snapshots, expiration-only caches and asynchronous invalidation all permit stale disclosure. Consider another authority only if it passes the same post-commit, failover and pool-reuse tests and measurements justify moving the check.
