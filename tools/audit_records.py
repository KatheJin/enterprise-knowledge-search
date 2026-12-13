"""Dataset-specific readers. Raw IDs and text never enter the public report."""

import hashlib
import json
import math
import re
from collections import Counter

DOC_ID = re.compile(r"dsid_[0-9a-f]{32}")
SCIFACT_ID = re.compile(r"[0-9]+")
QUESTION_ID = re.compile(r"qst_[0-9]{4}")
QUESTION_TYPES = {
    "basic", "semantic", "intra_document_reasoning", "project_related",
    "constrained", "conflicting_info", "completeness", "miscellaneous",
    "info_not_found", "high_level",
}
SOURCES = {
    "confluence", "jira", "slack", "github", "google_drive", "linear",
    "gmail", "hubspot", "fireflies",
}


def distribution(lengths):
    if not lengths:
        return None
    values = sorted(lengths)
    return {
        "min": values[0],
        "mean": round(sum(values) / len(values), 2),
        "p50": values[math.ceil(len(values) * 0.50) - 1],
        "p95": values[math.ceil(len(values) * 0.95) - 1],
        "max": values[-1],
    }


class Records:
    """Track duplicates without retaining the bodies."""

    def __init__(self, pattern):
        self.pattern = pattern
        self.errors = Counter()
        self.ids = {}
        self.digests = Counter()
        self.lengths = []

    def add(self, identifier, text):
        if not isinstance(identifier, str) or not self.pattern.fullmatch(identifier):
            self.errors["invalid_id"] += 1
            return False
        if not isinstance(text, str):
            self.errors["invalid_text"] += 1
            return False
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        if identifier in self.ids:
            self.errors["duplicate_id"] += 1
        self.ids.setdefault(identifier, digest)
        if not text.strip():
            self.errors["empty_text"] += 1
        self.digests[digest] += 1
        self.lengths.append(len(text))
        return True

    def summary(self):
        errors = self.errors.copy()
        if not self.lengths:
            errors["no_records"] = 1
        return {
            "records": len(self.lengths),
            "unique_ids": len(self.ids),
            "invalid_ids": self.errors["invalid_id"],
            "duplicate_ids": self.errors["duplicate_id"],
            "empty_texts": self.errors["empty_text"],
            "duplicate_texts": len(self.lengths) - len(self.digests),
            "characters": distribution(self.lengths),
            "errors": errors,
        }


def reject_constant(_):
    raise ValueError()


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError()
    return obj


def json_lines(stream, errors):
    for line in stream:
        try:
            obj = json.loads(line.decode("utf-8"), parse_constant=reject_constant,
                             object_pairs_hook=unique_keys)
            if not isinstance(obj, dict):
                raise ValueError()
            # Reject unpaired surrogate escapes, even inside nested metadata.
            json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except UnicodeError:
            errors["invalid_utf8"] += 1
        except (ValueError, RecursionError):
            errors["invalid_jsonl"] += 1
        else:
            yield obj


def string_list(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


class Enterprise:
    def __init__(self):
        self.documents = Records(DOC_ID)
        self.questions = Records(QUESTION_ID)
        self.types = Counter()
        self.sources = Counter()
        self.coverage = Counter(full=0, partial=0, none=0, unlabeled=0)
        self.labels = set()
        self.raw_references = 0
        self.references = 0
        self.hits = 0

    def document(self, name, stream):
        match = re.fullmatch(r"confluence/([^/]+?)__[^/]+\.txt", name)
        if not match:
            self.documents.errors["invalid_filename"] += 1
            return
        try:
            text = stream.read().decode("utf-8")
        except UnicodeDecodeError:
            self.documents.errors["invalid_utf8"] += 1
            return
        self.documents.add(match[1], text)

    def question_file(self, name, stream):
        errors = self.questions.errors
        for row in json_lines(stream, errors):
            category = row.get("question_type")
            sources = row.get("source_types")
            labels = row.get("expected_doc_ids")
            if not (isinstance(category, str) and string_list(sources)
                    and string_list(labels) and isinstance(row.get("gold_answer"), str)
                    and string_list(row.get("answer_facts"))):
                errors["invalid_schema"] += 1
                continue
            if not all(DOC_ID.fullmatch(label) for label in labels):
                errors["invalid_expected_id"] += 1
                continue
            if not self.questions.add(row.get("question_id"), row.get("question")):
                continue
            # Only publish known labels, even on a failed manifest comparison.
            self.types[category if category in QUESTION_TYPES else "other"] += 1
            for source in set(sources):
                self.sources[source if source in SOURCES else "other"] += 1
            expected = set(labels)
            # Repeated labels are observable, but cannot add a new relevant document.
            self.raw_references += len(labels)
            found = expected.intersection(self.documents.ids)
            self.references += len(expected)
            self.hits += len(found)
            self.labels.update(expected)
            if not expected:
                group = "unlabeled"
            elif found == expected:
                group = "full"
            elif found:
                group = "partial"
            else:
                group = "none"
            self.coverage[group] += 1

    def summary(self):
        return {
            "documents": self.documents.summary(),
            "questions": self.questions.summary(),
            "question_types": self.types,
            "source_types": self.sources,
            "coverage": self.coverage,
            "raw_references": self.raw_references,
            "repeated_references": self.raw_references - self.references,
            "expected_references": self.references,
            "matched_references": self.hits,
            "distinct_expected_ids": len(self.labels),
            "distinct_matched_ids": len(self.labels.intersection(self.documents.ids)),
        }


class Qrels:
    def __init__(self):
        self.errors = Counter()
        self.pairs = set()
        self.rows = 0
        self.queries = set()
        self.documents = set()

    def read(self, stream):
        try:
            header = stream.readline().decode("utf-8").rstrip("\r\n")
        except UnicodeDecodeError:
            self.errors["invalid_utf8"] += 1
            return
        if header != "query-id\tcorpus-id\tscore":
            self.errors["invalid_header"] += 1
            return
        for line in stream:
            try:
                query, doc, score = line.decode("utf-8").rstrip("\r\n").split("\t")
            except UnicodeDecodeError:
                self.errors["invalid_utf8"] += 1
                continue
            except ValueError:
                self.errors["invalid_columns"] += 1
                continue
            if not (SCIFACT_ID.fullmatch(query) and SCIFACT_ID.fullmatch(doc)):
                self.errors["invalid_id"] += 1
                continue
            if not re.fullmatch(r"[0-9]+", score):
                self.errors["invalid_score"] += 1
                continue
            if (query, doc) in self.pairs:
                self.errors["duplicate_pair"] += 1
            self.pairs.add((query, doc))
            self.rows += 1
            self.queries.add(query)
            self.documents.add(doc)

    def summary(self, queries, documents):
        missing_queries = len(self.queries.difference(queries))
        missing_docs = len(self.documents.difference(documents))
        errors = self.errors.copy()
        if not self.rows:
            errors["no_records"] = 1
        if missing_queries:
            errors["missing_query_ids"] = missing_queries
        if missing_docs:
            errors["missing_document_ids"] = missing_docs
        return {
            "rows": self.rows,
            "unique_queries": len(self.queries),
            "unique_documents": len(self.documents),
            "missing_query_ids": missing_queries,
            "missing_document_ids": missing_docs,
            "errors": errors,
        }


class SciFact:
    def __init__(self):
        self.documents = Records(SCIFACT_ID)
        self.queries = Records(SCIFACT_ID)
        self.train = Qrels()
        self.test = Qrels()
        self.errors = Counter()
        self.tables = {
            "scifact/corpus.jsonl": self.documents,
            "scifact/queries.jsonl": self.queries,
            "scifact/qrels/train.tsv": self.train,
            "scifact/qrels/test.tsv": self.test,
        }
        self.seen = set()

    def member(self, name, stream):
        table = self.tables.get(name)
        if table is None:
            self.errors["unexpected_member"] += 1
            return
        self.seen.add(name)
        if isinstance(table, Qrels):
            table.read(stream)
            return
        for row in json_lines(stream, table.errors):
            if table is self.documents and not isinstance(row.get("title"), str):
                table.errors["invalid_title"] += 1
            table.add(row.get("_id"), row.get("text"))

    def summary(self):
        errors = self.errors.copy()
        if missing := len(self.tables.keys() - self.seen):
            errors["missing_members"] = missing
        queries, docs = self.queries.ids, self.documents.ids
        train, test = self.train.queries, self.test.queries
        if overlap := len(train & test):
            errors["overlapping_query_ids"] = overlap
        train_texts = Counter(queries[q] for q in train if q in queries)
        test_texts = Counter(queries[q] for q in test if q in queries)
        shared = train_texts.keys() & test_texts.keys()
        return {
            "documents": self.documents.summary(),
            "queries": self.queries.summary(),
            "train": self.train.summary(queries, docs),
            "test": self.test.summary(queries, docs),
            "overlap_query_ids": overlap,
            "overlap_unique_texts": len(shared),
            "train_ids_with_shared_text": sum(train_texts[t] for t in shared),
            "test_ids_with_shared_text": sum(test_texts[t] for t in shared),
            "unjudged_queries": len(queries.keys() - train - test),
            "unjudged_documents": len(docs.keys() - self.train.documents - self.test.documents),
            "errors": errors,
        }
