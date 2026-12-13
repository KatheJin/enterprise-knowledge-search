# Dataset audit

**PASSED** · `phase0-confluence-0002-scifact` · UTF-8 (strict)

Only valid datasets support conclusions. Counts on failure are partial diagnostics.
Passing integrity checks does not establish suitability for evaluation.
See the repository's `docs/datasets.md` for methods and use limits.

## File integrity

| File | Exists | Bytes | SHA-256 | Errors |
| --- | --- | ---: | --- | --- |
| `confluence_slice_0002.zip` | True | 883322 | `ecb4e395f710f0eef8332b1e27182c00223da847945a010c10078b3e0c693024` | none |
| `questions.jsonl` | True | 764927 | `f9524b9157cd43aae36b99333a124738804306ea6d07f332d49faa6d3d147905` | none |
| `scifact.zip` | True | 2816079 | `536e14446a0ba56ed1398ab1055f39fe852686ecad24a6306c80c490fa8e0165` | none |

| Archive | Entries incl. directories | Expanded bytes | Largest member (bytes) | Max ratio | Path and resource checks | CRC |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| `confluence_slice_0002.zip` | 189 | 1942400 | 18934 | 3.16 | passed | passed |
| `scifact.zip` | 6 | 8336188 | 8106566 | 4.26 | passed | passed |

## Records and text quality

| Input | Records | Unique IDs | Invalid IDs | Duplicate IDs | Empty | Duplicate text | Errors incl. encoding and parsing |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Confluence documents | 189 | 189 | 0 | 0 | 0 | 0 | none |
| Enterprise questions | 500 | 500 | 0 | 0 | 0 | 0 | none |
| SciFact documents | 5183 | 5183 | 0 | 0 | 0 | 0 | none |
| SciFact queries | 1109 | 1109 | 0 | 0 | 0 | 4 | none |

Lengths in Unicode code points. Duplicate counts exclude the first occurrence.

| Input | Min | Mean | P50 | P95 | Max |
| --- | ---: | ---: | ---: | ---: | ---: |
| Confluence documents | 1556 | 10255.24 | 9794 | 15559 | 18912 |
| Enterprise questions | 46 | 195.44 | 184 | 320 | 457 |
| SciFact documents | 174 | 1401.08 | 1330 | 2323 | 10000 |
| SciFact queries | 26 | 89.06 | 82 | 154 | 249 |

## EnterpriseRAG-Bench

| Full | Partial | None | Unlabeled |
| ---: | ---: | ---: | ---: |
| 1 | 2 | 467 | 30 |

Raw labels total 742. Within-question repeats total 1.
Matched 3 of 741 question–document pairs and 3 of 722 distinct expected IDs.

Use this slice for diagnostics only. Exclude partial, missing and unlabeled cases from positive retrieval scoring.

| Question type | Questions |
| --- | ---: |
| basic | 175 |
| completeness | 20 |
| conflicting_info | 20 |
| constrained | 30 |
| high_level | 10 |
| info_not_found | 20 |
| intra_document_reasoning | 40 |
| miscellaneous | 20 |
| project_related | 40 |
| semantic | 125 |

| Source (multi-label) | Questions |
| --- | ---: |
| confluence | 114 |
| fireflies | 25 |
| github | 60 |
| gmail | 55 |
| google_drive | 60 |
| hubspot | 34 |
| jira | 100 |
| linear | 58 |
| slack | 79 |

## BEIR SciFact

| Split | Qrels | Query IDs | Document IDs | Missing query IDs | Missing document IDs | Errors |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| train | 919 | 809 | 565 | 0 | 0 | none |
| test | 339 | 300 | 283 | 0 | 0 | none |

Train/test share **0 query IDs** and **2 distinct exact query texts**.
These texts occur under 2 train IDs and 2 test IDs.
Unjudged records include 0 queries and 4516 documents.
Archive schema and split errors — none.

Reserve test for frozen runs. Quarantine overlapping train texts before model selection.
