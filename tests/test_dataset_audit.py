"""Synthetic fixtures only. No network, external data directory or database."""

import hashlib
import io
import json
import stat
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools import dataset_audit as cli
from tools.audit_records import distribution
from tools.audit_report import markdown

A, B, C = ("dsid_" + c * 32 for c in "abc")
NAME = f"confluence/{A}__synthetic.txt"
HEADER = "query-id\tcorpus-id\tscore\n"


def jsonl(*rows):
    return "".join(json.dumps(row) + "\n" for row in rows)


def question(number, ids):
    return {
        "question_id": f"qst_{number:04}",
        "question_type": "basic",
        "source_types": ["jira", "slack"],
        "question": f"Synthetic prompt {number}",
        "expected_doc_ids": ids,
        "gold_answer": "Synthetic answer",
        "answer_facts": ["Synthetic fact"],
    }


def archive(path, files, compression=zipfile.ZIP_STORED):
    with zipfile.ZipFile(path, "w", compression=compression) as z:
        for name, payload in files.items():
            z.writestr(name, payload)


class AuditTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.output = Path(work.name) / "reports"
        self.data = Path(work.name) / "inputs"
        self.data.mkdir()
        self.slice = self.data / cli.SLICE
        self.questions = self.data / cli.QUESTIONS
        self.scifact = self.data / cli.SCIFACT
        archive(self.slice, {NAME: "Synthetic body", f"confluence/{B}__b.txt": "Beta"})
        rows = [question(i, ids) for i, ids in enumerate(([A, B, B], [B, C], [C], []), 1)]
        self.questions.write_text(jsonl(*rows), encoding="utf-8")
        self.members = {
            "scifact/corpus.jsonl": jsonl({"_id": "01", "title": "One", "text": "Alpha"}),
            "scifact/queries.jsonl": jsonl({"_id": "0", "text": "Shared"},
                                          {"_id": "1", "text": "Shared"}),
            "scifact/qrels/train.tsv": HEADER + "0\t01\t1\n",
            "scifact/qrels/test.tsv": HEADER + "1\t01\t1\n",
        }
        archive(self.scifact, self.members)

    def manifest(self):
        files = {}
        for item in self.data.iterdir():
            data = item.read_bytes()
            files[item.name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        return {"id": "synthetic", "schema_version": 1, "files": files}

    def check(self, expected="failed"):
        result = cli.audit(self.data, self.manifest())
        self.assertEqual(result["status"], expected)
        return result

    def test_coverage_preserves_repeated_labels_and_multilabel_sources(self):
        bench = self.check("passed")["enterprise"]
        self.assertEqual(bench["coverage"], dict(full=1, partial=1, none=1, unlabeled=1))
        self.assertEqual(bench["source_types"], {"jira": 4, "slack": 4})
        self.assertEqual(bench["question_types"], {"basic": 4})
        self.assertEqual(bench["raw_references"], 6)
        self.assertEqual(bench["repeated_references"], 1)
        self.assertEqual(bench["expected_references"], 5)
        self.assertEqual(bench["matched_references"], 3)

    def test_missing_and_hash_mismatch(self):
        manifest = self.manifest()
        self.slice.unlink()
        self.questions.write_bytes(b"")
        report = cli.audit(self.data, manifest)
        self.assertFalse(report["files"][cli.SLICE]["exists"])
        self.assertIn("sha256_mismatch", report["files"][cli.QUESTIONS]["errors"])
        self.assertIsNone(report["enterprise"]["coverage"])
        self.assertTrue(report["scifact"]["valid"])

    def test_zip_damage(self):
        self.scifact.write_bytes(b"broken")
        item = self.check()["files"][cli.SCIFACT]
        self.assertIn("invalid_zip_or_crc", item["errors"])
        self.assertEqual(item["zip"]["crc"], "not_run")

    def test_bad_crc_with_intact_directory(self):
        self.slice.write_bytes(self.slice.read_bytes().replace(b"Synthetic body", b"Synthetic edit"))
        result = self.check()
        self.assertEqual(result["files"][cli.SLICE]["zip"]["crc"], "failed")
        self.assertIsNone(result["enterprise"]["coverage"])

    def test_reject_paths_and_symlinks_before_reading(self):
        link = zipfile.ZipInfo("link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for unsafe in ["../escape", "/root", "C:/x", r"..\x", "x/aux.txt", "x:y", link]:
            with self.subTest(unsafe=unsafe):
                archive(self.slice, {unsafe: "test"})
                item = self.check()["files"][cli.SLICE]
                self.assertIn("unsafe_path_or_type", item["errors"])
                self.assertEqual(item["zip"]["crc"], "not_run")

    def test_case_colliding_paths(self):
        archive(self.slice, {NAME: "one", NAME.upper(): "two"})
        self.assertIn("duplicate_path", self.check()["files"][cli.SLICE]["errors"])

    def test_resource_limits_precede_inflation(self):
        archive(self.slice, {NAME: "a" * 32000}, zipfile.ZIP_DEFLATED)
        item = self.check()["files"][cli.SLICE]
        self.assertIn("member_limit", item["errors"])
        self.assertEqual(item["zip"]["crc"], "not_run")
        with patch("tools.audit_io.MAX_TOTAL", 128):
            self.assertIn("archive_limit", self.check()["files"][cli.SLICE]["errors"])

    def test_duplicate_id_text_and_empty(self):
        archive(self.slice, {NAME: "copy", f"confluence/{A}__2.txt": "copy",
                             f"confluence/{B}__3.txt": " \n"})
        docs = self.check()["enterprise"]["documents"]
        self.assertEqual(docs["duplicate_ids"], 1)
        self.assertEqual(docs["duplicate_texts"], 1)
        self.assertEqual(docs["empty_texts"], 1)

    def test_invalid_id_and_utf8(self):
        archive(self.slice, {NAME: b"\xff", "confluence/bad__id.txt": "example"})
        errors = self.check()["enterprise"]["documents"]["errors"]
        self.assertEqual(errors["invalid_id"], 1)
        self.assertEqual(errors["invalid_utf8"], 1)

    def test_jsonl_failures_do_not_hide_valid_lines(self):
        with self.questions.open("ab") as stream:
            stream.write(b'bad\n[]\n{"k":NaN}\n{"k":0,"k":1}\n\xff\n{}\n')
        result = self.check()["enterprise"]
        self.assertIsNone(result["coverage"])
        self.assertEqual(result["questions"]["records"], 4)
        self.assertEqual(result["questions"]["errors"],
                         {"invalid_jsonl": 4, "invalid_utf8": 1, "invalid_schema": 1})

    def test_invalid_expected_id_is_not_unlabeled(self):
        self.questions.write_text(jsonl(question(1, ["invalid"])), encoding="utf-8")
        bench = self.check()["enterprise"]
        self.assertEqual(bench["questions"]["errors"]["invalid_expected_id"], 1)
        self.assertIsNone(bench["coverage"])

    def test_missing_refs_and_preserved_zeroes(self):
        self.members["scifact/qrels/train.tsv"] = HEADER + "3\t1\t1\n"
        archive(self.scifact, self.members)
        train = self.check()["scifact"]["train"]
        self.assertEqual(train["missing_query_ids"], 1)
        self.assertEqual(train["missing_document_ids"], 1)

    def test_distinguish_id_and_text_overlap(self):
        sci = self.check("passed")["scifact"]
        self.assertEqual(sci["overlap_query_ids"], 0)
        self.assertEqual(sci["overlap_unique_texts"], 1)
        self.assertEqual(sci["train_ids_with_shared_text"], 1)
        self.assertEqual(sci["test_ids_with_shared_text"], 1)
        self.assertEqual(sci["queries"]["duplicate_texts"], 1)
        self.members["scifact/qrels/test.tsv"] = HEADER + "0\t01\t1\n"
        archive(self.scifact, self.members)
        self.assertEqual(self.check()["scifact"]["overlap_query_ids"], 1)

    def test_invalid_tables(self):
        del self.members["scifact/queries.jsonl"]
        self.members["scifact/qrels/train.tsv"] += "0\t01\t1\n1\t01\tbad\nbad\n"
        self.members["scifact/qrels/test.tsv"] = "wrong header\n"
        archive(self.scifact, self.members)
        sci = self.check()["scifact"]
        self.assertEqual(sci["errors"]["missing_members"], 1)
        self.assertIn("invalid_header", sci["test"]["errors"])
        for code in ("duplicate_pair", "invalid_columns", "invalid_score"):
            self.assertIn(code, sci["train"]["errors"])

    def test_exact_length_distribution(self):
        self.assertIsNone(distribution([]))
        self.assertEqual(distribution(range(20, 0, -1)), dict(min=1, mean=10.5, p50=10, p95=19, max=20))

    def test_public_report_does_not_echo_raw_fields(self):
        row = question(1, [A])
        row.update(question_type="private label", source_types=["private channel"])
        self.questions.write_text(jsonl(row), encoding="utf-8")
        result = self.check("passed")
        public = json.dumps(result) + markdown(result)
        for private in [str(self.data), NAME, A, "private", "Synthetic", "Shared", row["question_id"]]:
            self.assertNotIn(private, public)

    def test_cli_deterministic_read_only_and_failure_exit(self):
        manifest_path = self.output.parent / "manifest.json"
        manifest_path.write_text(json.dumps(self.manifest()), encoding="utf-8")
        before = self.manifest()
        args = ["--data-dir", str(self.data), "--output-dir", str(self.output)]
        args.extend(["--manifest", str(manifest_path)])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(args), 0)
            saved = {path: path.read_bytes() for path in self.output.iterdir()}
            self.assertEqual(len(saved), 2)
            self.assertEqual(cli.main(args), 0)
            self.assertEqual(saved, {path: path.read_bytes() for path in self.output.iterdir()})
            self.assertEqual(self.manifest(), before)
            self.scifact.unlink()
            self.assertEqual(cli.main(args), 1)
            report = json.loads((self.output / "dataset-audit.json").read_bytes())
            self.assertEqual(report["status"], "failed")

    def test_cli_rejects_output_in_data(self):
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            cli.main(["--data-dir", str(self.data), "--output-dir", str(self.data / "out")])
        self.assertFalse((self.data / "out").exists())

    def test_cli_protects_manifest_and_rejects_arbitrary_input_names(self):
        self.output.mkdir()
        path = self.output / "dataset-audit.json"
        path.write_text(json.dumps(self.manifest()), encoding="utf-8")
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            cli.main(["--data-dir", str(self.data), "--output-dir", str(self.output),
                      "--manifest", str(path)])
        self.assertEqual(json.loads(path.read_bytes()), self.manifest())
        manifest = self.manifest()
        manifest["files"]["../unknown"] = manifest["files"].pop(cli.SLICE)
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaises(ValueError):
            cli.read_manifest(path)

    def test_invalid_utf8_in_qrels_header(self):
        self.members["scifact/qrels/test.tsv"] = b"\xff\n"
        archive(self.scifact, self.members)
        self.assertIn("invalid_utf8", self.check()["scifact"]["test"]["errors"])

    def test_hash_pins_are_independent(self):
        manifest = self.manifest()
        manifest["files"][cli.SCIFACT]["published_md5"] = "0" * 32
        result = cli.audit(self.data, manifest)
        self.assertFalse(result["scifact"]["valid"])
        self.assertEqual(result["files"][cli.SCIFACT]["errors"], {"md5_mismatch": 1})

    def test_published_summary_matches_pins_and_renderer(self):
        manifest = cli.read_manifest(cli.MANIFEST)
        reports = cli.MANIFEST.parent / "reports"
        result = json.loads((reports / "dataset-audit.json").read_bytes())
        self.assertEqual(result["manifest_id"], manifest["id"])
        self.assertEqual(result["status"], "passed")
        for name, pin in manifest["files"].items():
            for key in ("bytes", "sha256"):
                self.assertEqual(result["files"][name][key], pin[key])
            if "published_md5" in pin:
                self.assertEqual(result["files"][name]["md5"], pin["published_md5"])
        self.assertEqual(markdown(result), (reports / "dataset-audit.md").read_text(encoding="utf-8"))
