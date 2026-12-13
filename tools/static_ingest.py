"""Trusted Windows operator CLI. Only aggregate measurements leave the process."""

import argparse
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from sqlalchemy import text

from eks.authorization import AuthorizationService
from eks.benchmark import LOCAL_TENANT, Benchmark, counts, initialize
from eks.database import build_engine, check_ready, verify_target
from eks.ingestion import ingest, prepare, verify
from eks.services import CanonicalWriteService
from eks.settings import ROOT, Settings
from eks.static_sources import verified_inputs
from tools.dataset_audit import MANIFEST, read_manifest
from tools.ingest_resources import WindowsBudget


def snapshot(engine, settings):
    with engine.connect() as connection:
        verify_target(connection, settings)
        size, wal = connection.execute(
            text("""
            SELECT pg_database_size(current_database()),
                   pg_wal_lsn_diff(pg_current_wal_insert_lsn(),'0/0')
        """)
        ).one()
    return dict(database_bytes=size, cluster_wal_position=int(wal))


def execute(action, root, report):
    settings = Settings()
    if settings.environment != "development":
        raise ValueError("Benchmark CLI requires the verified development database")
    budget = WindowsBudget(report["resources"], settings.db_port)
    bench = Benchmark(LOCAL_TENANT, ROOT / ".eks-bindings")
    engine = build_engine(settings)
    try:
        check_ready(engine, settings)
        report["before"] = snapshot(engine, settings)
        if action == "status":
            report["counts"] = counts(settings, bench)
            return
        start = perf_counter()
        manifest = read_manifest(MANIFEST)
        sources = bench.sources(manifest)
        inputs = verified_inputs(root, manifest)
        report["validation_s"] = perf_counter() - start
        metrics = report["sources"]
        prepare(sources, inputs, metrics, budget)
        budget()
        auth = AuthorizationService(engine, settings)
        if action == "init":
            report["catalog"] = initialize(settings, bench, sources, manifest)
        elif action == "import":
            ingest(sources, inputs, bench, CanonicalWriteService(auth), metrics, budget)
        elif action == "verify":
            verify(sources, inputs, bench, auth, metrics, budget)
            report["counts"] = counts(settings, bench)
        budget.sample()
        report["after"] = snapshot(engine, settings)
        report["database_growth"] = (
            report["after"]["database_bytes"] - report["before"]["database_bytes"]
        )
        report["wal_bytes"] = (
            report["after"]["cluster_wal_position"] - report["before"]["cluster_wal_position"]
        )
    finally:
        engine.dispose()


def run(action, root):
    report = dict(action=action, status="started", sources={}, resources={})
    directory = ROOT / "artifacts" / "ingestion"
    directory.mkdir(exist_ok=True, parents=True)
    with (directory / f"{uuid4().hex}.jsonl").open("x", encoding="utf-8") as log:
        print(json.dumps(report), file=log, flush=True)
        started = perf_counter()
        try:
            execute(action, root, report)
        except (Exception, KeyboardInterrupt) as exc:
            # Never print IDs, SQL diagnostics, credentials, filenames or source text.
            report["error"] = type(exc).__name__
            report["status"] = (
                "partial"
                if any(row.get("committed", 0) for row in report["sources"].values())
                else "failed"
            )
        else:
            report["status"] = "complete"
        report["total_s"] = perf_counter() - started
        if action == "import":
            report["documents_per_second"] = (
                sum(row.get("committed", 0) for row in report["sources"].values())
                / report["total_s"]
            )
        output = json.dumps(report, sort_keys=True)
        print(output, file=log, flush=True)
        print(output, flush=True)
    return 0 if report["status"] == "complete" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "import", "verify", "status"))
    parser.add_argument(
        "--data-dir", type=Path, default=ROOT.parent / "enterprise-knowledge-search-data"
    )
    args = parser.parse_args()
    try:
        return run(args.action, args.data_dir)
    except OSError:
        print('{"status":"failed","error":"LocalReportUnavailable"}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
