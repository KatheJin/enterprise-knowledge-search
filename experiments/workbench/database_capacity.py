"""Opt-in synthetic test target only. No DDL, bootstrap, cleanup or retained bindings."""

import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter

from sqlalchemy import text

from eks import bm25
from eks.authorization import AuthorizationService
from eks.database import build_engine, check_ready, transaction, verify_target
from eks.file_input import LocalFile, Parsed
from eks.knowledge import enable, publish
from eks.library import Library
from eks.local_library import manage, private_reader
from eks.search import FTS, Request, SearchService
from eks.services import CanonicalWriteService, DocumentService
from eks.settings import Settings
from experiments.workbench.capacity import TIERS, TRIALS, batches, decode, measure
from tools.ingest_resources import GIB, ReserveReached, WindowsBudget, windows_memory


def size(engine, settings):
    with transaction(engine) as db:
        verify_target(db.connection(), settings)
        return db.scalar(text("SELECT pg_database_size(current_database())"))


def queries(settings, assignment, n, profile, readers, guard):
    # Separate small reader pools. Only database I/O is parallelized.
    engines = [build_engine(settings) for _ in range(readers)]
    try:
        services = [SearchService(AuthorizationService(engine, settings)) for engine in engines]

        def one(index):
            i = index % n
            q = Request(assignment.corpus, f"marker{i}", profile=profile)
            start = perf_counter()
            page = services[index % readers].search(assignment.actor, q)
            elapsed = (perf_counter() - start) * 1000
            if len(page.hits) != 1 or page.hits[0].source_locator != f"file{i}.txt":
                raise ValueError("Incorrect scoped result")
            hit = page.hits[0]
            doc = DocumentService(services[index % readers].auth).read(
                assignment.actor, assignment.corpus, hit.document_id
            )
            if doc.version_id != hit.version_id:
                raise ValueError("Current version changed")
            return elapsed

        times = []
        with ThreadPoolExecutor(max_workers=readers) as pool:
            for i in range(0, 100 + readers, readers):
                guard()
                values = list(pool.map(one, range(i, i + readers)))
                if i == 0:
                    cold = values
                else:
                    times.extend(values)
        return dict(first_request_ms=cold, warm_count=len(times), warm_ms=measure(times))
    finally:
        for engine in engines:
            engine.dispose()


def trial(n, attempt, readers, previous_rate):
    settings = Settings(environment="test")
    if (
        settings.database != "eks_test"
        or n not in TIERS
        or readers not in (1, 2, 4)
        or not 1 <= attempt <= TRIALS
        or (n > 100 and not previous_rate)
    ):
        raise ReserveReached()
    output = {}
    guard = WindowsBudget(output, settings.db_port, wait=False)
    growth = max(GIB, 1.3 * n * (previous_rate or 0))

    def reserve():
        guard()
        if (
            windows_memory() < 2 * GIB + (512 + readers * 64) * 2**20
            or output["guest_min"] < GIB + readers * 64 * 2**20
            or min(output["disk_min"], output["data_disk_min"]) < 30 * GIB + growth
        ):
            raise ReserveReached()

    reserve()
    engine = build_engine(settings)
    try:
        check_ready(engine, settings)
        auth = AuthorizationService(engine, settings)
        initial = size(engine, settings)
        with tempfile.TemporaryDirectory(prefix="generated-workbench-") as temp:
            folder = Path(temp)
            c = manage(settings, folder, "Generated capacity trial")
            files = enable(settings, folder, c)
            reader = private_reader(folder, c)
            lib = Library(auth, (reader,))
            service = CanonicalWriteService(auth)
            start = perf_counter()
            for block in batches(n):
                reserve()
                for row in decode(block):
                    reserve()
                    i = row["ordinal"]
                    # Fixed pre-parsed fixture, deliberately excludes a parser child per file.
                    file = LocalFile(f"file{i}.txt", row["body"].encode())
                    parsed = Parsed(row["title"], row["body"], "synthetic-capacity-v1", [], "txt")
                    item = file.canonical(parsed, files.source, files.release, c)
                    result = service.ingest(
                        files.actor, c, item, original=True, reader=reader.actor
                    )
                    if result.replayed or result.revision != 1:
                        raise ValueError("Unexpected existing file")
            elapsed = (perf_counter() - start) * 1000
            measurements = {}
            for method in (FTS, bm25.PROFILE):
                reserve()
                built = publish(auth, folder, c, reserve, bm25=method == bm25.PROFILE)
                status = lib.describe(c)
                if (
                    built["documents"] != n
                    or status.covered != n
                    or not status.fresh
                    or (method == bm25.PROFILE and status.bm_state != "ready")
                ):
                    raise ValueError("Coverage mismatch")
                measurements[method] = dict(
                    publish_ms=built["index_ms"],
                    **queries(settings, reader, n, method, readers, reserve),
                )
            guard.sample()
            reserve()
            return dict(
                mode="test_postgres",
                trial=attempt,
                documents=n,
                readers=readers,
                fixture_import_ms=elapsed,
                measurements=measurements,
                resources=output,
                db_growth_bytes=size(engine, settings) - initial,
                failures=0,
            )
    finally:
        engine.dispose()
