"""Interactive loopback-only search with an existing local benchmark reader."""

import argparse
import json
from dataclasses import asdict

from eks.authorization import AuthorizationService
from eks.benchmark import LOCAL_TENANT, READERS, Benchmark
from eks.database import build_engine, check_ready
from eks.search import Request, SearchService
from eks.settings import ROOT, Settings
from tools.dataset_audit import MANIFEST, SCIFACT, SLICE, read_manifest
from tools.ingest_resources import WindowsBudget

CORPORA = {"confluence": SLICE, "scifact": SCIFACT}


def local():
    settings = Settings()
    if settings.environment != "development":
        raise ValueError("Local benchmark requires development")
    bench = Benchmark(LOCAL_TENANT, ROOT / ".eks-bindings")
    return settings, bench


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", choices=CORPORA)
    parser.add_argument("query", nargs="?")
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--cursor")
    parser.add_argument("--language")
    args = parser.parse_args()
    try:
        query = input("Search terms: ") if args.query is None else args.query
        settings, bench = local()
        budget = WindowsBudget({}, settings.db_port)
        src = next(
            s for s in bench.sources(read_manifest(MANIFEST)) if s.archive == CORPORA[args.corpus]
        )
        reader = bench.actor(READERS[src.archive])
        engine = build_engine(settings)
        try:
            check_ready(engine, settings)
            search = SearchService(AuthorizationService(engine, settings))
            budget()
            page = search.search(
                reader, Request(src.corpus, query, args.top_k, args.language), args.cursor
            )
            # Escape controls even for malicious source text. Only explicit local searches
            # return content. The measurement command never calls this display path.
            print(json.dumps(asdict(page), default=str, ensure_ascii=False, indent=2))
        finally:
            engine.dispose()
    except Exception:
        print("Search unavailable or invalid page. Check local access and restart the query.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
