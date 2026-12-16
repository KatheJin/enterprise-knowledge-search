"""Opt-in Chrome qualification with synthetic files and a private local receipt."""

import argparse
import base64
import json
import subprocess
from uuid import UUID

from eks.file_input import LocalFile
from eks.settings import ROOT, Settings
from eks.web import LOGIN
from tools.ingest_resources import WindowsBudget
from tools.sample_docs import examples
from tools.web_check import server
from tools.workbench import BINDINGS, companion, operator_key


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["create", "resume", "inspect", "replay"])
    parser.add_argument(
        "--bm25", action="store_true", help="Inspect an already published BM25 index"
    )
    args = parser.parse_args()
    mode = args.mode
    if args.bm25 and mode != "inspect":
        parser.error("--bm25 requires inspect")
    receipt = ROOT / "artifacts" / "ui" / "synthetic-corpus"
    try:
        settings = Settings()
        budget = WindowsBudget({}, settings.db_port)
        if mode == "create" and receipt.exists():
            raise ValueError()
        corpus = None if mode == "create" else str(UUID(receipt.read_text("ascii")))
        files = {}
        for name, raw in examples().items():
            budget()
            parsed = LocalFile(name, raw).parse()
            files[name] = dict(
                body=parsed.body, title=parsed.title, data=base64.b64encode(raw).decode()
            )
        with companion(settings) as relay, server(settings, relay):
            budget()
            data = json.dumps(
                dict(
                    mode=mode,
                    bm25=args.bm25,
                    files=files,
                    corpus=corpus,
                    password=LOGIN.read_text("ascii"),
                    operator=operator_key(BINDINGS).decode(),
                    port=settings.api_port,
                )
            )
            result = subprocess.run(
                ["node", "verify-kb.mjs"], input=data, text=True, cwd=ROOT / "web", timeout=780
            )
            budget.sample()
            print("Budget samples", budget.output)
            return result.returncode
    except Exception as exc:
        print("Knowledge qualification unavailable", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
