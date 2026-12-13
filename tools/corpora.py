"""Local corpus operator. Creation and rename never run inside the API."""

import argparse
import json
from dataclasses import asdict
from uuid import UUID

from eks.authorization import AuthorizationService
from eks.database import build_engine, check_ready
from eks.library import Library
from eks.local_library import BINDINGS, manage, profile
from eks.settings import Settings
from tools.ingest_resources import WindowsBudget


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("list")
    subs.add_parser("show").add_argument("corpus", type=UUID)
    subs.add_parser("create").add_argument("name")
    rename = subs.add_parser("rename")
    rename.add_argument("corpus", type=UUID)
    rename.add_argument("name")
    args = parser.parse_args()
    try:
        settings = Settings()
        if settings.environment != "development":
            raise ValueError()
        budget = WindowsBudget({}, settings.db_port)
        engine = build_engine(settings)
        try:
            check_ready(engine, settings)
            budget()
            if args.action in ("create", "rename"):
                print(manage(settings, BINDINGS, args.name, getattr(args, "corpus", None)))
            else:
                library = Library(AuthorizationService(engine, settings), profile(settings))
                rows = library.list() if args.action == "list" else [library.describe(args.corpus)]
                print(json.dumps([asdict(row) for row in rows], default=str, indent=2))
        finally:
            engine.dispose()
        return 0
    except Exception:
        print("Local corpus operation unavailable")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
