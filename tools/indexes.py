"""Explicit, scoped Windows index operations. No automatic cleanup."""

import argparse
import json
from uuid import UUID

from eks.indexing import IndexOperator
from eks.local_library import profile
from eks.settings import Settings
from tools.ingest_resources import WindowsBudget


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=UUID)
    subs = parser.add_subparsers(dest="action", required=True)
    for name in ("status", "capture", "build", "activate", "rollback", "interrupt"):
        command = subs.add_parser(name)
        if name not in ("status", "capture"):
            command.add_argument("generation", type=UUID)
        if name in ("activate", "rollback"):
            command.add_argument("--epoch", type=int, required=True)
    args = parser.parse_args()
    try:
        settings = Settings()
        a = next(a for a in profile(settings) if a.corpus == args.corpus)
        budget = WindowsBudget({}, settings.db_port)
        op = IndexOperator(settings, a.actor.tenant_id, a.corpus)
        budget()
        if args.action == "capture":
            print(op.capture().generation)
        elif args.action == "build":
            op.build(args.generation)
        elif args.action == "interrupt":
            op.interrupt(args.generation)
        elif args.action in ("activate", "rollback"):
            op.switch(args.generation, args.epoch, rollback=args.action == "rollback")
        else:
            print(json.dumps(op.status(), default=str, indent=2))
        return 0
    except Exception:
        print("Index operation unavailable. Check scope, generation, freshness and epoch.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
