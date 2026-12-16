"""Aggregate-only Windows qualification. Query text and ranked IDs stay private."""

import argparse
import hashlib
import io
import json
import os
import zipfile
from collections import defaultdict
from time import perf_counter
from uuid import uuid4

from sqlalchemy import text

from eks.authorization import AccessDenied, AuthorizationService, bind_identity
from eks.benchmark import NAMESPACES, READERS, release_digest
from eks.database import build_engine, check_ready
from eks.indexing import RECIPE, IndexOperator, logical_digest
from eks.search import FTS, InvalidPage, Request, SearchService
from eks.settings import ROOT
from eks.static_sources import records, verified_inputs
from tools.dataset_audit import MANIFEST, SCIFACT, SLICE, read_manifest
from tools.ingest_resources import WindowsBudget
from tools.retrieval_metrics import SEED, aggregate, split, timing
from tools.search import CORPORA, local
from tools.static_ingest import snapshot

PROBES = {
    SLICE: ("project", "documentation", "database"),
    SCIFACT: ("protein", "cancer", "metabolism"),
}


def require(value):
    if not value:
        raise RuntimeError("Baseline integrity check failed")


def expected_digest(src, payload, manifest):
    release = release_digest(manifest, src.archive)

    def rows():
        for item in records(src, payload):
            identity = json.dumps([NAMESPACES[src.archive], item.external_id], ensure_ascii=False)
            yield (
                hashlib.sha256(identity.encode()).hexdigest(),
                hashlib.sha256(item.content_json().encode()).digest(),
                hashlib.sha256(item.metadata_json().encode()).digest(),
                release,
            )

    return logical_digest(rows())


def active(op):
    with op.session() as db:
        return db.execute(
            text("""
            SELECT g.generation_id,x.documents,x.digest,s.epoch FROM lex.slot s
            JOIN lex.generation g ON (s.tenant_id,s.corpus_id,s.active)=(g.tenant_id,g.corpus_id,g.generation_id)
            JOIN lex.snapshot x ON (x.tenant_id,x.corpus_id,x.snapshot_id)=(g.tenant_id,g.corpus_id,g.snapshot_id)
            WHERE s.tenant_id=:t AND s.corpus_id=:c AND g.state='ready' AND g.recipe=:recipe
        """),
            dict(**op.scope, recipe=RECIPE),
        ).one()


def publish(op, engine, expected, budget):
    before = snapshot(engine, op.settings)
    start = perf_counter()
    build = op.capture()
    captured = perf_counter() - start
    require((build.documents, bytes.fromhex(build.digest)) == expected)
    budget.sample()
    start = perf_counter()
    size = op.build(build.generation)
    built = perf_counter() - start
    budget.sample()
    start = perf_counter()
    op.switch(build.generation, build.epoch)
    activated = perf_counter() - start
    after = snapshot(engine, op.settings)
    with op.session() as db:
        n = db.scalar(
            text("""
            SELECT count(*) FROM lex.posting WHERE tenant_id=:t AND corpus_id=:c AND generation_id=:g
        """),
            dict(**op.scope, g=build.generation),
        )
    require(n == build.documents)
    return dict(
        snapshot_s=captured,
        build_s=built,
        activate_s=activated,
        postings=n,
        gin_bytes=size,
        before_bytes=before["database_bytes"],
        after_bytes=after["database_bytes"],
        db_growth=after["database_bytes"] - before["database_bytes"],
    )


def plan_summary(op, reader, query):
    with op.session() as db:
        bind_identity(db, reader, op.scope["c"])
        data = db.scalar(text("SELECT lex.probe(:c,:words)"), dict(c=op.scope["c"], words=query))[0]

    def walk(node):
        yield node
        for child in node.get("Plans", []):
            yield from walk(child)

    nodes = list(walk(data["Plan"]))
    return dict(
        gin=any(n.get("Index Name", "").startswith("gin_") for n in nodes),
        posting_scans=[n["Node Type"] for n in nodes if n.get("Relation Name") == "posting"],
        execution_ms=data["Execution Time"],
    )


def measure(search, src, reader, op, generation, budget):
    # First full request after engine creation. PostgreSQL/OS caches remain untouched.
    def probe(word):
        budget()
        start = perf_counter()
        page = search.search(reader, Request(src.corpus, word))
        elapsed = perf_counter() - start
        require(page.generation == generation)
        return elapsed, len(page.hits)

    words = PROBES[src.archive]
    first = probe(words[0])
    sizes = [probe(word)[1] for word in words]
    require(any(sizes))
    samples = [probe(word)[0] for _ in range(10) for word in words]
    plans = [plan_summary(op, reader, word) for word in words]
    return dict(first_ms=first[0] * 1000, returned=sizes, warm=timing(samples), plans=plans)


def load_labels(payload):
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        with archive.open("scifact/queries.jsonl") as stream:
            queries = {q["_id"]: q["text"] for q in map(json.loads, stream)}

        def judgments(name):
            result = defaultdict(dict)
            with archive.open("scifact/qrels/" + name + ".tsv") as f:
                next(f)
                for line in f:
                    q, doc, relevance = line.decode().strip().split("\t")
                    result[q][doc] = int(relevance)
            return result

        return queries, judgments("train"), judgments("test")


def evaluate(search, src, reader, payload, generation, budget, private, *, profile=FTS):
    queries, train, test = load_labels(payload)
    groups, fingerprint = split(queries, train, test)
    require(len(train) == 809 and len(test) == 300 and len(groups.get("collision", [])) == 2)
    require(len(groups["development"]) + len(groups["validation"]) == 807)
    result = dict(
        seed=SEED,
        manifest=fingerprint,
        reserved=len(test),
        excluded=len(groups["collision"]),
        no_positive=len(groups.get("no_positive", [])),
    )
    for name in ("development", "validation"):
        samples = []
        for key in groups[name]:
            budget()
            start = perf_counter()
            try:
                page = search.search(reader, Request(src.corpus, queries[key], 10, profile=profile))
                elapsed = perf_counter() - start
                require(page.generation == generation)
                ranked = [hit.external_id for hit in page.hits]
            except (AccessDenied, InvalidPage):
                elapsed = perf_counter() - start
                ranked = None
            samples.append((elapsed, ranked, train[key]))
            print(json.dumps([name, key, ranked]), file=private)
        result[name] = aggregate(samples)
    return result


def run(action, name, private, report):
    settings, bench = local()
    budget = WindowsBudget(report["resources"], settings.db_port)
    manifest = read_manifest(MANIFEST)
    src = next(s for s in bench.sources(manifest) if s.archive == CORPORA[name])
    payload = verified_inputs(ROOT.parent / "enterprise-knowledge-search-data", manifest)[
        src.archive
    ]
    expected = expected_digest(src, payload, manifest)
    require(expected[0] == src.expected)
    report.update(recipe=RECIPE, documents=expected[0], digest=expected[1].hex())
    op = IndexOperator(settings, src.tenant, src.corpus)
    reader = bench.actor(READERS[src.archive])
    budget()
    engine = build_engine(settings)
    try:
        check_ready(engine, settings)
        if action == "build":
            report["index"] = publish(op, engine, expected, budget)
        generation, n, digest, epoch = active(op)
        require((n, digest) == expected)
        report["epoch"] = epoch
        if action == "measure":
            engine.dispose()
            search = SearchService(AuthorizationService(engine, settings))
            report["queries"] = measure(search, src, reader, op, generation, budget)
            if src.archive == SCIFACT:
                report["quality"] = evaluate(
                    search, src, reader, payload, generation, budget, private
                )
            require(active(op) == (generation, n, digest, epoch))
        budget.sample()
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "measure"])
    parser.add_argument("corpus", choices=CORPORA)
    args = parser.parse_args()
    report = dict(action=args.action, corpus=args.corpus, resources={}, status="failed")
    directory = ROOT / "artifacts" / "lexical"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    name = uuid4().hex
    try:
        fd = os.open(
            directory / (name + ".private.jsonl"), os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600
        )
        with os.fdopen(fd, "w", encoding="utf-8") as private:
            run(args.action, args.corpus, private, report)
        report["status"] = "complete"
    except (Exception, KeyboardInterrupt) as exc:
        report["error"] = type(exc).__name__
    output = json.dumps(report, sort_keys=True)
    with (directory / (name + ".json")).open("x", encoding="utf-8") as f:
        print(output, file=f)
    print(output)
    return 0 if report["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
