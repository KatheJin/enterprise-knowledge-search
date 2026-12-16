"""One frozen, serial FTS/BM25 comparison. Only aggregates leave this process."""

import io
import json
import platform
import subprocess
from time import perf_counter, process_time

from sqlalchemy import text

from eks import bm25
from eks.authorization import AuthorizationService
from eks.benchmark import READERS
from eks.bm25_index import BM25Index
from eks.database import build_engine, check_ready
from eks.indexing import RECIPE, IndexOperator
from eks.search import FTS, Request, SearchService
from eks.settings import ROOT
from eks.static_sources import verified_inputs
from tools import regression
from tools.bm25 import container_cpu, probe, size
from tools.dataset_audit import MANIFEST, SCIFACT, read_manifest
from tools.ingest_resources import WindowsBudget
from tools.lexical_baseline import (
    PROBES,
    active,
    evaluate,
    expected_digest,
    load_labels,
    plan_summary,
    require,
)
from tools.retrieval_metrics import split
from tools.search import local
from tools.static_ingest import snapshot


def pinned_groups(queries, train, test):
    groups, digest = split(queries, train, test)
    require(digest == regression.SPLIT and len(test) == 300 and len(train) == 809)
    require(len(groups.get("collision", [])) == 2)
    for name, expected in regression.EXPECTED.items():
        require(len(groups[name]) == expected[0])
        require(not set(groups[name]).intersection(test))


def serving(index):
    rows = [r for r in index.status() if r["active"]]
    require(len(rows) == 1)
    row = rows[0]
    require(row["state"] == "ready" and row["fresh"])
    require(row["documents"] == 5183 and row["digest"] == regression.SNAPSHOT)
    return row


def compare():
    settings, bench = local()
    resources = {}
    guard = WindowsBudget(resources, settings.db_port)
    require(not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT))
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    manifest = read_manifest(MANIFEST)
    src = next(s for s in bench.sources(manifest) if s.archive == SCIFACT)
    reader = bench.actor(READERS[SCIFACT])
    payload = verified_inputs(ROOT.parent / "enterprise-knowledge-search-data", manifest)[SCIFACT]
    expected = (5183, bytes.fromhex(regression.SNAPSHOT))
    require(expected_digest(src, payload, manifest) == expected)
    pinned_groups(*load_labels(payload))
    guard()
    fts = IndexOperator(settings, src.tenant, src.corpus)
    index = BM25Index(settings, src.tenant, src.corpus)
    stamp = active(fts)
    require(tuple(stamp[1:3]) == expected)
    published = serving(index)
    report = dict(
        commit=commit,
        python=platform.python_version(),
        resources=resources,
        analyzer=bm25.ANALYZER,
        k1=bm25.K1,
        b=bm25.B,
        tokens=published["tokens"],
        vocabulary=published["vocabulary"],
        avgdl=published["avgdl"],
        bm25_schema_bytes=size(index),
    )
    engine = build_engine(settings)
    try:
        check_ready(engine, settings)
        with engine.connect() as conn:
            report["postgres"] = conn.scalar(text("SHOW server_version"))
        search = SearchService(AuthorizationService(engine, settings))
        for profile, generation, epoch in (
            (FTS, stamp[0], stamp.epoch),
            (bm25.PROFILE, published["generation_id"], published["epoch"]),
        ):
            guard.sample()
            plans = []
            for word in PROBES[SCIFACT]:
                guard()
                page = search.search(reader, Request(src.corpus, word, profile=profile))
                require(page.hits and page.generation == generation)
                plans.append(
                    plan_summary(fts, reader, word)
                    if profile == FTS
                    else probe(index, reader, word)
                )
            result = dict(
                recipe=RECIPE if profile == FTS else bm25.PROFILE,
                digest=regression.SNAPSHOT,
                documents=5183,
                epoch=epoch,
                plans=plans,
            )
            before = snapshot(engine, settings)
            db_cpu = container_cpu(guard)
            start = perf_counter()
            cpu = process_time()
            with io.StringIO() as ledger:
                result["quality"] = evaluate(
                    search, src, reader, payload, generation, guard, ledger, profile=profile
                )
                result["seconds"] = perf_counter() - start
                result["python_cpu_seconds"] = process_time() - cpu
                result["container_cpu_seconds"] = container_cpu(guard) - db_cpu
                if profile == FTS:
                    regression.verify(result, ledger.getvalue())
            after = snapshot(engine, settings)
            result["wal_delta"] = after["cluster_wal_position"] - before["cluster_wal_position"]
            result["database_bytes"] = after["database_bytes"]
            report[profile] = result
            require(active(fts) == stamp and serving(index) == published)
            guard.sample()
        return report
    finally:
        engine.dispose()


def main():
    try:
        report = compare()
        failed = sum(
            report[method]["quality"][name]["failed"]
            for method in (FTS, bm25.PROFILE)
            for name in regression.EXPECTED
        )
        print(json.dumps(dict(status="failed" if failed else "complete", **report)))
        return int(bool(failed))
    except Exception as exc:
        print(
            "Comparison stopped. Check Git status, resources and both published profiles.",
            type(exc).__name__,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
