# ADR 0001 — Modular monolith and background worker

**Status** Accepted on 2026-12-13 in the [Phase 0 architecture review](README.md).

## Context

Two static formats must serve the same search experience. The development host has limited shared memory. Parsing, indexing and later embedding jobs can outlive an HTTP request.

## Decision

Run a single versioned Python application in API and worker modes. Share domain contracts and isolate credentials. Have connectors emit canonical changes, repositories manage storage and retrievers return scoped candidate references. Start with PostgreSQL for transactions, durable jobs and an FTS baseline. Keep BM25, vector scoring, fusion and reranking behind separate interfaces.

## Consequences

One migration history and a local transaction boundary simplify replay and testing. Ingestion competes with reads for database resources, so enforce worker and memory budgets. The first baseline cannot support claims about BM25 effectiveness. See the [retrieval contract](../architecture/overview.md).

## Alternatives and review trigger

Separate services, message brokers and a dedicated search cluster add deployment, consistency and recovery costs. Reopen when profiling demonstrates persistent read/write interference, a missing retrieval capability or an independent scaling need after bounded batching and indexing changes.
