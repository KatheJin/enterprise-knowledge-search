"""Explicit operator actions. Never rebuild FTS or issue a benchmark import."""

import argparse
import json
import sys
from subprocess import SubprocessError
from time import perf_counter, process_time
from uuid import UUID

from sqlalchemy import text

from eks.authorization import AuthorizationService, bind_identity
from eks.bm25 import tokens
from eks.bm25_index import BM25Index
from eks.database import build_engine, check_ready
from eks.indexing import InvalidBuild
from eks.local_library import profile
from tools.ingest_resources import ReserveReached, WindowsBudget
from tools.search import local, resolve_corpus
from tools.static_ingest import snapshot


def size(op):
    with op.session() as db:
        return db.scalar(
            text("""SELECT sum(pg_total_relation_size(oid))::bigint FROM pg_class
               WHERE relnamespace='bm25'::regnamespace AND relkind='r'""")
        )


def container_cpu(guard):
    stats = guard.local("exec", guard.container, "cat", "/sys/fs/cgroup/cpu.stat")
    return int(dict(line.split() for line in stats.splitlines())["usage_usec"]) / 1e6


def probe(op, reader, words):
    with op.session() as db:
        bind_identity(db, reader, op.scope["c"])
        plan = db.scalar(
            text("SELECT bm25.probe(:c,CAST(:q AS text[]))"),
            dict(c=op.scope["c"], q=sorted(set(tokens(words)))),
        )[0]

    def walks(node):
        if node.get("Relation Name") == "term":
            yield {
                key: node.get(key)
                for key in (
                    "Node Type",
                    "Index Name",
                    "Plan Rows",
                    "Actual Rows",
                    "Shared Hit Blocks",
                    "Shared Read Blocks",
                )
            }
        for child in node.get("Plans", []):
            yield from walks(child)

    return dict(scans=list(walks(plan["Plan"])), ms=plan["Execution Time"])


def run(args, settings, guard, engine):
    a = next(a for a in profile(settings) if a.corpus == args.corpus)
    auth = AuthorizationService(engine, settings)
    with auth.authorized(a.actor, a.corpus, "read"):
        pass
    op = BM25Index(settings, a.actor.tenant_id, a.corpus)
    guard()
    if args.action == "status":
        return op.status()
    if args.action == "probe":
        return probe(op, a.actor, input("Private probe terms: "))
    if args.action == "rollback":
        op.switch(args.generation, args.epoch, rollback=True)
        return dict(status="rolled back")
    if args.action == "interrupt":
        op.fail(args.generation, interrupted=True)
        return dict(status="interrupted")
    if any(x["active"] for x in op.status()) and not args.new_generation:
        raise ValueError("Active index already present")
    before = snapshot(engine, settings)
    old = size(op)
    db_cpu = container_cpu(guard)
    start = perf_counter()
    cpu = process_time()
    b = op.capture()
    guard()
    op.build(b.generation, guard)
    guard()
    op.switch(b.generation, b.epoch)
    result = dict(
        seconds=perf_counter() - start,
        python_cpu_seconds=process_time() - cpu,
        container_cpu_seconds=container_cpu(guard) - db_cpu,
        documents=b.documents,
        digest=b.digest,
        epoch=b.epoch + 1,
    )
    result.update(
        bm25_relation_growth=size(op) - old, before=before, after=snapshot(engine, settings)
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", help="confluence, scifact or a private workspace UUID")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("status")
    commands.add_parser("probe")
    commands.add_parser("build").add_argument("--new-generation", action="store_true")
    for name in ("interrupt", "rollback"):
        cmd = commands.add_parser(name)
        cmd.add_argument("generation", type=UUID)
        if name == "rollback":
            cmd.add_argument("--epoch", required=True, type=int)
    args = parser.parse_args()
    try:
        settings, bench = local()
        args.corpus = resolve_corpus(args.corpus, bench)
        print(
            f"Checking local database and resource reserves before BM25 {args.action}...",
            file=sys.stderr,
        )
        resources = {}
        guard = WindowsBudget(resources, settings.db_port)
        engine = build_engine(settings)
        try:
            check_ready(engine, settings)
            print(f"Database ready. Running BM25 {args.action}.", file=sys.stderr)
            result = run(args, settings, guard, engine)
            guard.sample()
            print(json.dumps(dict(result=result, resources=resources), default=str))
        finally:
            engine.dispose()
        return 0
    except (ReserveReached, SubprocessError):
        error = "Check Docker, container health, the loopback port and resource reserves."
    except InvalidBuild:
        error = (
            "Check the current FTS snapshot, BM25 build limits and serving epoch before retrying."
        )
    except (ValueError, StopIteration):
        error = (
            "Check the local corpus and reader. Inspect status before requesting a new generation."
        )
    except Exception as exc:
        error = (
            f"Check access and migration status with python -m eks --status ({type(exc).__name__})."
        )
    print("BM25 command stopped.", error, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
