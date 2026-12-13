# Datasets and reproducible audit

The [manifest](dataset-manifest.json) binds a local selection to exact bytes. The [JSON](reports/dataset-audit.json) and [Markdown](reports/dataset-audit.md) reports contain aggregate observations. No source archive, question, answer, identifier list or document text belongs in Git.

## Reproduce

Use Python 3.12 from the repository root. Supply the files below in a separate, read-only data directory. Leave the archives intact. The command has no network or extraction step.

```text
../enterprise-knowledge-search-data/
    confluence_slice_0002.zip
    questions.jsonl
    scifact.zip
```

```powershell
python -m unittest discover -s tests -v
python -m tools.dataset_audit --data-dir ../enterprise-knowledge-search-data --output-dir artifacts/audit
if ($LASTEXITCODE -ne 0) { throw "Review audit diagnostics before using the inputs." }
foreach ($name in 'dataset-audit.json','dataset-audit.md') {
    $new = Get-Content -Raw -Encoding UTF8 "artifacts/audit/$name"
    $published = Get-Content -Raw -Encoding UTF8 "docs/reports/$name"
    if ($new.Replace("`r`n","`n") -cne $published.Replace("`r`n","`n")) { throw "Drift in $name" }
}
```

Reports replace the two fixed output filenames. Output inside the input tree is refused. Exit codes are 0 for passing checks, 1 for audit failure, 2 for invalid arguments. Inspect diagnostics even when a file is missing. A failed dataset's counts may be partial and must stay out of evaluation. Failed Enterprise validation suppresses coverage.

To check another snapshot with the same filenames and layouts, supply `--manifest path/to/manifest.json` using the version 1 schema. Set a distinct public ID and pin the exact sizes and lowercase SHA-256 values. The optional published MD5 is a separate comparison. To publish a new selection, verify upstream evidence, review new pins and format changes, regenerate both reports, then inspect the public diff. Never repin just to resolve a mismatch.

## Release and rights evidence

| Input | Provenance | Usage and redistribution |
| --- | --- | --- |
| Confluence slice and questions | Both sizes and SHA-256 values match the [Onyx v1.0.0 release](https://github.com/onyx-dot-app/EnterpriseRAG-Bench/releases/tag/v1.0.0) and its [asset metadata](https://api.github.com/repos/onyx-dot-app/EnterpriseRAG-Bench/releases/tags/v1.0.0). | The [dataset card](https://huggingface.co/datasets/onyx-dot-app/EnterpriseRAG-Bench) identifies MIT and warns against training contamination. The [license](https://github.com/onyx-dot-app/EnterpriseRAG-Bench/blob/main/LICENSE) requires copyright and permission notices with copies or substantial portions. Keep this benchmark out of training corpora. |
| SciFact | The [BEIR distribution table](https://github.com/beir-cellar/beir/wiki/Datasets-available) links the ZIP and publishes the matching MD5. MD5 serves only for correspondence. The SHA-256 pin was independently checked locally. Neither a numbered release nor an upstream SHA-256 for this ZIP was verified. | [AllenAI](https://github.com/allenai/scifact/blob/master/LICENSE.md) identifies [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) for claims and evidence annotations and [ODC-By 1.0](https://opendatacommons.org/licenses/by/1-0/) for abstracts. Preserve attribution, license links, applicable database notices and indications of changes. The [BEIR dataset card](https://huggingface.co/datasets/BeIR/scifact) lists [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) with share-alike terms for adaptations. A single license covering this exact ZIP remains unconfirmed. |

Do not redistribute either dataset in this project. The BEIR conversion and the original SciFact release have different formats. Keep the BEIR split names when reporting results. A code license alone cannot establish rights to all underlying content.

## What the checks mean

- The CLI streams file hashes. For these small inputs the parsing ceiling is 64 MiB per input. Before reading ZIP bodies it checks at most 4,096 entries, 16 MiB per member, 64 MiB expanded per archive and 100× expansion per member. Only stored or deflated, unencrypted members are supported. It rejects traversal, absolute and drive paths, backslashes, device names, links and case-folded collisions. Accepted members are read to EOF for CRC verification. These checks cover the pinned formats. Python loads the ZIP directory before these limits apply, so hostile uploads still require sandboxing.
- TXT, JSONL and TSV use strict UTF-8. Blank lines in JSONL fail. Require JSON objects, unique keys and finite numbers. Text lengths count decoded code points without trimming or normalization. P50 and P95 use nearest rank. Whitespace-only bodies are empty. Duplicate text counts occurrences after the first by SHA-256 of the exact UTF-8 body, question or query. SciFact uses `text` alone for body checks. A repeated text can have a distinct identity.
- Match `confluence/dsid_<32 lowercase hex>__<slug>.txt` to `expected_doc_ids` verbatim. Question IDs use `qst_` plus four digits in this release. SciFact IDs are decimal strings, including any leading zeroes. Never convert them to integers. Invalid or duplicate record IDs fail validation. Unknown category labels are reported only as `other`. Sources are counted once per distinct source per question, so their sum can exceed the number of questions.
- SciFact requires both JSONL files and both qrels TSVs with the three-column header, nonnegative integer scores and unique query–document pairs per split. Count distinct unresolved IDs per side. Unjudged corpus documents are possible distractors. They do not constitute broken references or proven negatives. Query ID overlap fails the split check. Duplicate text and repeated question labels are reported separately and leave original records intact.

## Evaluation eligibility

For each question let E be its set of expected IDs and D the slice IDs. Assign exactly one class in this order.

| Condition | Class | Observed | Permitted use |
| --- | --- | ---: | --- |
| E is empty | Unlabeled | 30 | Separate abstention or synthesis analysis |
| All of E in D | Full | 1 | Slice smoke check only |
| Some of E in D | Partial | 2 | Coverage diagnostics |
| None of E in D | None | 467 | Coverage diagnostics |

There are 742 raw references and 741 distinct question–document pairs after counting one repeat once. The slice contains three of the 722 distinct expected IDs. Never shrink judgments to the available subset to simulate full-corpus recall. Recompute eligibility after any change of corpus.

SciFact has 809 train and 300 test query IDs. Their intersection is empty, but two exact query texts occur in both. Use a deterministic hash-only overlap check to quarantine the two corresponding **train** query IDs from development. Preserve the original test split. Split the remaining 807 train queries by text digest with a recorded seed, so identical texts stay together. Use development validation for all parameter and model choices. Freeze code, data, metrics and configuration before a held-out run. Record each test use and disclose overlap. Never iterate on test results.
