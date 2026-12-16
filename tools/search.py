"""Interactive loopback-only search with an existing local benchmark reader."""

import argparse
import json
import sys
from dataclasses import asdict
from subprocess import SubprocessError
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from eks.authorization import AccessDenied, AuthorizationService
from eks.benchmark import LOCAL_TENANT, READERS, Benchmark
from eks.database import build_engine, check_ready
from eks.local_library import BINDINGS, private_reader
from eks.search import FTS, PROFILES, InvalidPage, Request, SearchService
from eks.settings import ROOT, Settings
from tools.dataset_audit import MANIFEST, SCIFACT, SLICE, read_manifest
from tools.ingest_resources import ReserveReached, WindowsBudget

CORPORA = {"confluence": SLICE, "scifact": SCIFACT}


def local():
    settings = Settings()
    if settings.environment != "development":
        raise ValueError("Local benchmark requires development")
    bench = Benchmark(LOCAL_TENANT, ROOT / ".eks-bindings")
    return settings, bench


def resolve_corpus(name, bench):
    if name in CORPORA:
        return next(
            s.corpus for s in bench.sources(read_manifest(MANIFEST)) if s.archive == CORPORA[name]
        )
    return UUID(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", help="confluence, scifact or a private workspace UUID")
    parser.add_argument("--profile", choices=PROFILES, default=FTS)
    parser.add_argument("query", nargs="?")
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--cursor")
    parser.add_argument("--language")
    args = parser.parse_intermixed_args()
    try:
        settings, bench = local()
        corpus = resolve_corpus(args.corpus, bench)
        if args.query is None:
            print(f"Checking local database and resources for {args.profile}...", file=sys.stderr)
        budget = WindowsBudget({}, settings.db_port)
        if args.corpus in CORPORA:
            reader = bench.actor(READERS[CORPORA[args.corpus]])
        else:
            reader = private_reader(BINDINGS, corpus).actor
        engine = build_engine(settings)
        try:
            check_ready(engine, settings)
            query = args.query
            if query is None:
                print("Search terms: ", end="", flush=True, file=sys.stderr)
                query = input()
            search = SearchService(AuthorizationService(engine, settings))
            budget()
            page = search.search(
                reader,
                Request(corpus, query, args.top_k, args.language, profile=args.profile),
                args.cursor,
            )
            # Escape controls even for malicious source text. Only explicit local searches
            # return content. The measurement command never calls this display path.
            print(json.dumps(asdict(page), default=str, ensure_ascii=False, indent=2))
        finally:
            engine.dispose()
        return 0
    except InvalidPage:
        error = (
            "Invalid parameters or expired page. Restart without the cursor using the same profile."
        )
    except AccessDenied:
        error = "Check reader access and the selected profile's published index. Refresh stale BM25 indexes."
    except (ReserveReached, SubprocessError):
        error = "Check local Docker, PostgreSQL health, port and memory or disk reserves."
    except (SQLAlchemyError, RuntimeError):
        error = "Database unavailable. Check project identity and migration status with python -m eks --status."
    except EOFError:
        error = "Enter a query on stdin or pass it as an argument."
    except (ValueError, OSError, StopIteration):
        error = "Check the corpus alias or UUID, project settings and local reader enrollment."
    print(error, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
