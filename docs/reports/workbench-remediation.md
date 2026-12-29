# Task 023.1 independent review remediation

## Reproducible scope

The starting point was `f496289`. Seven red checks reproduced decimal truncation, two unsupported numeric claims, the missing-property error in both answer modes, acceptance of missing capability metadata and the short fault window. The [original report](vector-workbench.md) and all 36 original judgments are unchanged.

The comparison harness at `4ad756f` precedes the production fixes at `c1c24c9`. Both versions use the same generated sources, separate labels, TF-IDF retrieval and scoring. The [second release](../../experiments/workbench/field_labels.py) has 24 unique questions per language in English, Chinese and Japanese. Each language has 16 answerable and eight negative questions. Its 27 documents include three two-page post-parser fixtures. Seven-format parsing and real PDF page navigation are tested separately. Labels, expected values and filenames never guide evidence selection.

The generator substitute proposes the first sentence of up to three candidate passages regardless of the question. It has no access to judgments. This tests acceptance of irrelevant but correctly quoted text. Retrieval counts refer to answerable cases only. A fact set passes when every required literal occurs in both answer and quotation for the expected document and page. Each citation is checked against the original Unicode span and version. A wrong answer is a non-refusal on a negative question or a response missing a required fact. This metric does not detect every additional or misleading statement. It does not measure a real language model.

## Paired Windows measurements

Each cell shows the original implementation followed by the corrected implementation. Recall@5 and MRR@10 were unchanged in both modes.

| Release | Mode | Recall@5 | MRR@10 | Fact sets | Correct refusals | False refusals | Wrong answers | Verified spans |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original 36 | Extract | 28/29 | 0.96552 | 28 → 27 of 29 | 4 → 7 of 7 | 1 → 2 | 3 → 0 | 38/38 → 28/28 |
| Original 36 | First sentence | 28/29 | 0.96552 | 16 → 16 of 29 | 6 → 7 of 7 | 1 → 13 | 13 → 0 | 35/35 → 17/17 |
| Additional 72 | Extract | 48/48 | 1.00000 | 30 → 47 of 48 | 8 → 24 of 24 | 1 → 1 | 33 → 0 | 71/71 → 50/50 |
| Additional 72 | First sentence | 48/48 | 1.00000 | 27 → 29 of 48 | 13 → 24 of 24 | 5 → 19 | 27 → 0 | 62/62 → 32/32 |

The stricter checks trade some answer coverage for fewer incorrect answers. Most visibly, the first-sentence substitute now abstains on 32 of 77 positives. The two generated releases measure regression behavior. General accuracy remains unmeasured. The [evidence rules](../architecture/vector-answers.md#evidence-sufficiency) remain language heuristics. They can miss an unfamiliar instruction, synonym, relation or negation.

A separate Windows in-memory TF-IDF run over the original 36 questions measured a 2.498 ms first search, 0.475 ms warm search median, 1.197 ms extraction median and 176 KiB peak traced Python allocations. This excludes PostgreSQL, real inference and native process memory.

## Resource observation

A simulated 609 ms initial delay left only 1,828 ms of fault exposure before the old workload finished. Work now waits for a successful internal sample. The observer still measures startup from process launch, checks the two-second heartbeat and 2,048 MiB floor, and observes worker exit. A failed, late or low-memory initial sample cannot admit work. The synthetic slow sampler stalls until cleanup. No process outside the generated fixture was controlled.

| Windows worker | Trials | First sample since observer start | Internal gap | Peak external gap | Minimum available memory | Clean sampler-gap refusals |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| New process | 10 | 438–469 ms | 2,016–2,063 ms | 78 ms | 5,682 MiB | 10 |
| New process with memory reader primed | 10 | 438–484 ms | 2,015–2,063 ms | 78 ms | 5,763 MiB | 10 |

Priming runs inside the child and counts against startup time. These timings do not characterize native model loading.

## Rollback and model admission

The disposable PostgreSQL prototype captures a scoped manifest digest of the ordered document and version pairs at creation. It binds the build, writer, model and recipe profile, snapshot, size and base epoch. Publication and rollback lock the slot, candidate and per-fixture derived tables. A bounded stream checks every member, sequence, vector shape and checksum, including members no longer visible. Rollback checks the previous slot and expected epoch. Current eligibility still comes from live authorization, membership and version checks at query time. The derived-table locks suit this isolated single-worker prototype. A privileged writer able to replace both data and integrity metadata is outside this corruption model.

The hosted regression introduces 17 independent faults or invalid requests and checks the active and previous references, serving epoch and query results after each refusal. Existing positive rollback, update, removal and grant-revocation tests remain in place. Only the existing disposable PostgreSQL job can run the database fixture.

The synthetic model service exercises positive and negative embedding and completion metadata. Missing, malformed, remote or inconsistent identities are refused. Real service compatibility and offline isolation still require an independent check before model use.

## Commands

Run from each revision with the project Python 3.12 environment. The comparison command is identical on both revisions. No model flags, retained databases or external datasets are required.

```powershell
python -B -m experiments.workbench.review_quality
python -B -m experiments.workbench.quality
python -B -c "from experiments.workbench.pulse import compare; import json; exec('for warm in (False,True):\n for attempt in range(10):\n  r=compare(\'slow\',prewarm=warm)\n  print(warm,attempt+1,json.dumps(r),flush=True)\n  assert not r[\'accepted\'] and r[\'clean\'] and r[\'reason\']==\'sampler_gap\' and r[\'internal\']==1 and r[\'progress\']>1 and r[\'max_gap_ms\'][1]>=2000')"
python -B -m pip check
python -B -m ruff check .
python -B -m ruff format --check .
python -B -m unittest discover -s tests -q
python -B -m pytest -q -m "not postgres" tests/application --tb=short
npm.cmd --prefix web run build
node --check web/workbench-check.mjs
git diff --check
git diff --cached --check
git status --short --branch
python -B -m pytest -q -rs -m "not postgres" tests/application --tb=short
```

Two Windows offline runs each passed 739 tests, skipped eight POSIX checks and one isolated math dependency check, and deselected 146 PostgreSQL tests. The synthetic dataset suite passed 22 tests. Dependency, formatting, static, client build and script syntax checks passed.

The paired comparison is the only command needed at the earlier harness revision. The remaining checks apply to the revised implementation. Use the existing Application job for full PostgreSQL and browser verification. Its synthetic fixtures must never be redirected to a retained database.
