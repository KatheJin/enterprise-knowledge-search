# Task 001D review follow-up

The [initial measurements](lexical-performance.md) remain frozen. The follow-up used PostgreSQL 16.16, the same reader bindings, slot epochs and `lex.probe` on the Windows development database. No production setting, table, recipe or index changed.

## Live evidence

The analyzed posting relation estimated 5,372 rows on 833 pages. Row security was active. With an absent term and the first keyword of each corpus in the existing probe set, `EXPLAIN ANALYZE` reported the following posting scans. Cost units are planner estimates.

| Corpus | Path | Estimated rows | Observed rows | Total estimated cost |
| --- | --- | --- | --- | ---: |
| Confluence | B-tree index scan | 1 / 1 | 0 / 31 | 19.52 |
| SciFact | Sequential scan | 25 / 1,345 | 0 / 1,445 | 940.45 |

## Isolating the causes

In one rolled-back transaction on verified `eks_test` as the non-login owner, create a new private synthetic control relation using this recipe. No real rows or grants participate.

```sql
CREATE TABLE eks_meta.gin_lab AS
SELECT 1 AS scope, (i <= 9000)::int AS gen,
       to_tsvector('simple', CASE WHEN i <= 10 THEN 'rare' ELSE 'common' END) AS terms
FROM generate_series(1,10000) i;
CREATE INDEX lab_partial_gin ON eks_meta.gin_lab USING gin(terms) WHERE gen=1;
ANALYZE eks_meta.gin_lab;
PREPARE control(int,tsquery) AS
 SELECT * FROM eks_meta.gin_lab WHERE scope=1 AND gen=$1 AND terms @@ $2;
SET LOCAL plan_cache_mode=force_custom_plan;
EXPLAIN (ANALYZE,FORMAT JSON) EXECUTE control(1,'rare');
```

Compare the common term, then `force_generic_plan` and a literal generation and query. Keep all scan methods enabled. Next enable and force RLS on this control table, set `SET LOCAL eks.lab='1'` and add a policy with `USING (scope=current_setting('eks.lab')::int)`. Repeat with a fresh prepared statement and again after adding a full GIN on terms. Roll back the entire lab transaction. No RLS policy was removed or relaxed.

| Synthetic case | Estimated / actual rare rows | Rare path and estimated cost | Common path |
| --- | --- | --- | --- |
| Partial, literal or custom | 9 / 10 | GIN bitmap heap, 41.67 | Sequential for custom, 8,990 matches |
| Partial, generic | 25 / 10 | Sequential, 303.00 | Sequential |
| Forced RLS, literal or custom | 9 / 10 | Sequential, 303.01 | Sequential for custom |
| Forced RLS, generic | 25 / 10 | Sequential, 303.01 | Sequential |
| Forced RLS with additional full GIN | 9 / 10 custom, 25 / 10 generic | Sequential, 303.01 | Sequential |

High match rates favor a scan even in the control. A generic generation parameter also prevents [proof of the partial predicate](https://www.postgresql.org/docs/16/indexes-partial.html). Neither explains the selective literal case under the active policy. The catalog marks `@@(tsvector,tsquery)` as non-leakproof. The [security barrier restrictions](https://www.postgresql.org/docs/16/rules-privileges.html) and isolated change in plan identify the security predicate as a material obstacle. The real service uses a dynamic parameterized statement and retains its live checks.

Accept the correct bounded scan for this milestone. A future scale experiment should profile tenant and generation pruning with unchanged forced policies, compare plans across corpus sizes and verify identical rankings and denial cases. Do not label operators leakproof, bypass policies or claim a speedup.
