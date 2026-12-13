"""Human-readable view of aggregate checks."""


def counts(values):
    return ", ".join(f"{key} × {value}" for key, value in sorted(values.items())) or "none"


def markdown(report):
    bench = report["enterprise"]
    sci = report["scifact"]
    out = [
        "# Dataset audit",
        "",
        f"**{report['status'].upper()}** · `{report['manifest_id']}` · {report['encoding']}",
        "",
        "Only valid datasets support conclusions. Counts on failure are partial diagnostics.",
        "Passing integrity checks does not establish suitability for evaluation.",
        "See the repository's `docs/datasets.md` for methods and use limits.",
        "",
        "## File integrity",
        "",
        "| File | Exists | Bytes | SHA-256 | Errors |",
        "| --- | --- | ---: | --- | --- |",
    ]
    for name, item in report["files"].items():
        out.append(f"| `{name}` | {item['exists']} | {item.get('bytes', '—')} | "
                   f"`{item.get('sha256', '—')}` | {counts(item['errors'])} |")
    out += [
        "",
        "| Archive | Entries incl. directories | Expanded bytes | Largest member (bytes) | "
        "Max ratio | Path and resource checks | CRC |",
        "| --- | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for name, item in report["files"].items():
        if z := item.get("zip"):
            out.append(f"| `{name}` | {z.get('entries', '—')} | {z.get('expanded_bytes', '—')} | "
                       f"{z.get('largest_member_bytes', '—')} | {z.get('max_ratio', '—')} | "
                       f"{z['preflight']} | {z['crc']} |")

    sets = {
        "Confluence documents": bench["documents"],
        "Enterprise questions": bench["questions"],
        "SciFact documents": sci["documents"],
        "SciFact queries": sci["queries"],
    }
    out += [
        "",
        "## Records and text quality",
        "",
        "| Input | Records | Unique IDs | Invalid IDs | Duplicate IDs | Empty | Duplicate text | "
        "Errors incl. encoding and parsing |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for name, s in sets.items():
        out.append(f"| {name} | {s['records']} | {s['unique_ids']} | {s['invalid_ids']} | "
                   f"{s['duplicate_ids']} | {s['empty_texts']} | {s['duplicate_texts']} | {counts(s['errors'])} |")
    out += [
        "",
        "Lengths in Unicode code points. Duplicate counts exclude the first occurrence.",
        "",
        "| Input | Min | Mean | P50 | P95 | Max |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, s in sets.items():
        if d := s["characters"]:
            out.append(f"| {name} | {d['min']} | {d['mean']} | {d['p50']} | {d['p95']} | {d['max']} |")
    out += ["", "## EnterpriseRAG-Bench", ""]
    if c := bench["coverage"]:
        out += [
            "| Full | Partial | None | Unlabeled |",
            "| ---: | ---: | ---: | ---: |",
            f"| {c['full']} | {c['partial']} | {c['none']} | {c['unlabeled']} |",
            "",
            f"Raw labels total {bench['raw_references']}. Within-question repeats total {bench['repeated_references']}.",
            f"Matched {bench['matched_references']} of {bench['expected_references']} question–document pairs "
            f"and {bench['distinct_matched_ids']} of {bench['distinct_expected_ids']} distinct expected IDs.",
        ]
    else:
        out.append("Coverage unavailable because input validation failed.")
    out += [
        "",
        "Use this slice for diagnostics only. Exclude partial, missing and unlabeled cases from positive retrieval scoring.",
        "",
        "| Question type | Questions |",
        "| --- | ---: |",
    ]
    for key, value in sorted(bench["question_types"].items()):
        out.append(f"| {key} | {value} |")
    out += ["", "| Source (multi-label) | Questions |", "| --- | ---: |"]
    for key, value in sorted(bench["source_types"].items()):
        out.append(f"| {key} | {value} |")
    out += [
        "",
        "## BEIR SciFact",
        "",
        "| Split | Qrels | Query IDs | Document IDs | Missing query IDs | Missing document IDs | Errors |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for split in ("train", "test"):
        q = sci[split]
        out.append(f"| {split} | {q['rows']} | {q['unique_queries']} | {q['unique_documents']} | "
                   f"{q['missing_query_ids']} | {q['missing_document_ids']} | {counts(q['errors'])} |")
    out += [
        "",
        f"Train/test share **{sci['overlap_query_ids']} query IDs** and "
        f"**{sci['overlap_unique_texts']} distinct exact query texts**.",
        f"These texts occur under {sci['train_ids_with_shared_text']} train IDs and "
        f"{sci['test_ids_with_shared_text']} test IDs.",
        f"Unjudged records include {sci['unjudged_queries']} queries and {sci['unjudged_documents']} documents.",
        f"Archive schema and split errors — {counts(sci['errors'])}.",
        "",
        "Reserve test for frozen runs. Quarantine overlapping train texts before model selection.",
    ]
    return "\n".join(out) + "\n"
