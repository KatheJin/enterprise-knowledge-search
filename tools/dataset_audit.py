"""Run with python -m tools.dataset_audit --help."""

import argparse
import json
import re
import tempfile
from pathlib import Path

from .audit_io import inspect_file
from .audit_records import Enterprise, SciFact
from .audit_report import markdown

MANIFEST = Path(__file__).resolve().parents[1] / "docs" / "dataset-manifest.json"
SLICE = "confluence_slice_0002.zip"
QUESTIONS = "questions.jsonl"
SCIFACT = "scifact.zip"


def read_manifest(path: Path) -> dict:
    """Allow new pins for the same three layouts, never custom input paths."""
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest["schema_version"] != 1 or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", manifest["id"]):
        raise ValueError()
    files = manifest["files"]
    if set(files) != {SLICE, QUESTIONS, SCIFACT}:
        raise ValueError()
    for pin in files.values():
        if type(pin["bytes"]) is not int or pin["bytes"] < 0:
            raise ValueError()
        if not re.fullmatch(r"[0-9a-f]{64}", pin["sha256"]):
            raise ValueError()
        if "published_md5" in pin and not re.fullmatch(r"[0-9a-f]{32}", pin["published_md5"]):
            raise ValueError()
    return manifest


def audit(root: Path, manifest: dict) -> dict:
    enterprise, scifact = Enterprise(), SciFact()
    files = {}
    # Establish the slice ID set before evaluating question coverage.
    for name, reader in [
        (SLICE, enterprise.document),
        (QUESTIONS, enterprise.question_file),
        (SCIFACT, scifact.member),
    ]:
        files[name] = inspect_file(root / name, manifest["files"][name], reader)

    bench = enterprise.summary()
    sci = scifact.summary()
    bench["valid"] = not any((
        files[SLICE]["errors"], files[QUESTIONS]["errors"],
        bench["documents"]["errors"], bench["questions"]["errors"],
    ))
    sci["valid"] = not any((
        files[SCIFACT]["errors"], sci["errors"], sci["documents"]["errors"],
        sci["queries"]["errors"], sci["train"]["errors"], sci["test"]["errors"],
    ))
    if not bench["valid"]:
        for key in ("coverage", "matched_references", "distinct_matched_ids"):
            bench[key] = None
    return {
        "schema_version": 1,
        "manifest_id": manifest["id"],
        "status": "passed" if bench["valid"] and sci["valid"] else "failed",
        "encoding": "UTF-8 (strict)",
        "files": files,
        "enterprise": bench,
        "scifact": sci,
    }


def write_reports(output: Path, result: dict):
    output.mkdir(parents=True, exist_ok=True)
    reports = {
        "dataset-audit.json": json.dumps(result, indent=2, sort_keys=True) + "\n",
        "dataset-audit.md": markdown(result),
    }
    for name, content in reports.items():
        # Replace each directory entry instead of truncating a symlink/hardlink target.
        with tempfile.NamedTemporaryFile(
            dir=output, mode="w", encoding="utf-8", newline="\n", delete=False
        ) as stream:
            temp = Path(stream.name)
            stream.write(content)
        try:
            temp.replace(output / name)
        finally:
            temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Verify the Phase 0 manifest without extracting data.")
    parser.add_argument("--data-dir", type=Path, required=True, help="Read-only directory of three inputs")
    parser.add_argument("--output-dir", type=Path, required=True, help="Separate report directory")
    parser.add_argument("--manifest", type=Path, default=MANIFEST, help="Reviewed version 1 input pins")
    args = parser.parse_args(argv)
    root, output = args.data_dir.resolve(), args.output_dir.resolve()
    if output.is_relative_to(root):
        parser.error("Keep the report directory outside the input tree.")
    try:
        manifest = read_manifest(args.manifest)
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        parser.error("Cannot read a valid version 1 dataset manifest.")
    inputs = {(root / name).resolve() for name in manifest["files"]}
    inputs.add(args.manifest.resolve())
    if any((output / name).resolve() in inputs for name in ("dataset-audit.md", "dataset-audit.json")):
        parser.error("A report would overwrite an input file.")
    result = audit(root, manifest)
    write_reports(output, result)
    print("Dataset audit", result["status"])
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
