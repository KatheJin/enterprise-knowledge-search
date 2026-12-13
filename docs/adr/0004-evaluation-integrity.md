# ADR 0004 — Separate coverage, tuning and held-out evaluation

**Status** Accepted on 2026-12-13 in the [Phase 0 architecture review](README.md).

## Context

The [audit](../reports/dataset-audit.md) found one fully covered enterprise question, one repeated within-question label and two exact query texts shared across SciFact splits despite distinct IDs.

## Decision

Use the enterprise slice for ingestion and coverage diagnostics. Keep source annotations untouched and count unique target IDs per question. Develop retrieval on a grouped subdivision of SciFact train after excluding train text collisions with test. Preserve the held-out test split for a frozen comparison. Record exclusions, judgments, corpus digest and ranking configuration per run.

## Consequences

A small sample cannot establish enterprise retrieval quality. Hash comparisons catch exact overlap only. Semantic paraphrases remain a potential source of leakage. Test metrics must include these qualifications.

## Alternatives and review trigger

Removing absent targets would inflate recall. Repeated tuning on test would bias comparisons. Revisit eligibility when additional authorized releases or independent judgments become available, after rerunning the [same audit rules](../datasets.md).
