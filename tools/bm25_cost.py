"""Read-only Windows qualification of current_members, ranking and the live service."""

import json
from collections import defaultdict
from math import ceil
from time import perf_counter
from uuid import UUID

from sqlalchemy import text

from eks import bm25
from eks.authorization import AuthorizationService, bind_identity
from eks.bm25_index import BM25Index
from eks.database import build_engine, check_ready
from eks.local_library import profile
from eks.search import Request, SearchService
from eks.settings import ROOT
from tools.ingest_resources import WindowsBudget
from tools.lexical_baseline import PROBES, require
from tools.search import CORPORA, local, resolve_corpus

# EXPLAIN cannot expand the SET search_path SQL function. Verify this static
# diagnostic copy against the installed body. Never execute text from pg_proc.
BODY = """
    SELECT count(*)=:n AND count(p.ordinal)=:n
    FROM eks.corpus_membership m JOIN eks.document d USING(tenant_id,document_id)
    LEFT JOIN bm25.member p ON (p.tenant_id,p.corpus_id,p.generation_id,p.document_id,p.revision)
        =(:t,:c,:g,m.document_id,d.current_revision)
    WHERE m.tenant_id=:t AND m.corpus_id=:c AND m.active AND d.tombstoned_at IS NULL
"""
EXPLAIN = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "
CURRENT = "SELECT bm25.current_members(:t,:c,:g,CAST(:n AS integer))"
ROUNDS = 7


def verify_body(db):
    source = db.scalar(
        text("""SELECT prosrc FROM pg_proc
        WHERE oid='bm25.current_members(uuid,uuid,uuid,integer)'::regprocedure""")
    )
    require(source and source.split() == BODY.replace(":", "").split())


def percentiles(values):
    ordered = sorted(values)
    return {f"p{p}": round(ordered[ceil(len(ordered) * p / 100) - 1], 3) for p in (50, 95)}


def scans(node):
    if "Scan" in node["Node Type"]:
        key = (node["Node Type"], node.get("Relation Name", "-"), node.get("Index Name", "-"))
        yield (
            key,
            (
                node["Actual Rows"] * node["Actual Loops"],
                node["Actual Loops"],
                node.get("Rows Removed by Filter", 0) * node["Actual Loops"],
            ),
        )
    for child in node.get("Plans", ()):
        yield from scans(child)


def aggregate(plans):
    roots = [p["Plan"] for p in plans]
    observed = defaultdict(list)
    for root in roots:
        totals = defaultdict(lambda: [0, 0, 0])
        for key, counts in scans(root):
            for i, value in enumerate(counts):
                totals[key][i] += value
        for key, values in totals.items():
            observed[key].append(values)
    return dict(
        execution_ms=percentiles([p["Execution Time"] for p in plans]),
        planning_ms=percentiles([p["Planning Time"] for p in plans]),
        buffers={
            key: percentiles([n[key] for n in roots])
            for key in (
                "Shared Hit Blocks",
                "Shared Read Blocks",
                "Temp Read Blocks",
                "Temp Written Blocks",
            )
        },
        scans=[
            dict(
                node=k[0],
                relation=k[1],
                index=k[2],
                samples=len(v),
                rows=percentiles([i[0] for i in v]),
                loops=percentiles([i[1] for i in v]),
                filtered=percentiles([i[2] for i in v]),
            )
            for k, v in sorted(observed.items())
        ],
    )


def measure_one(index, actor, publication, words):
    params = dict(
        **index.scope,
        g=publication["generation_id"],
        n=publication["documents"],
        epoch=publication["epoch"],
        q=sorted(set(bm25.tokens(words))),
    )
    require(actor.tenant_id == params["t"] and len(params["q"]) == 1)
    with index.session() as db:
        bind_identity(db, actor, params["c"])
        require(
            db.scalar(
                text("""SELECT eks.allowed(:c,'read') AND
            row_security_active('bm25.member') AND row_security_active('bm25.term') AND
            row_security_active('eks.corpus_membership') AND row_security_active('eks.document')
            AND EXISTS (SELECT FROM bm25.slot s JOIN bm25.generation g
                ON (s.tenant_id,s.corpus_id,s.active)=(g.tenant_id,g.corpus_id,g.generation_id)
                WHERE s.tenant_id=:t AND s.corpus_id=:c AND s.active=:g AND s.epoch=:epoch
                AND g.documents=:n AND g.state='ready' AND g.recipe='bm25-en-v1')"""),
                params,
            )
        )
        verify_body(db)
        require(db.scalar(text(CURRENT), params))
        function = db.scalar(text(EXPLAIN + CURRENT), params)[0]
        body = db.scalar(text(EXPLAIN + BODY), params)[0]
        # The existing operator-only probe repeats live authorization and coverage.
        rank = db.scalar(text("SELECT bm25.probe(:c,CAST(:q AS text[]))"), params)[0]
    return dict(function=function, body=body, rank=rank)


def publication(index):
    (active,) = (row for row in index.status() if row["active"])
    require(active["state"] == "ready" and active["fresh"])
    return active


def measure(search, index, actor, probes, expected, guard):
    corpus = index.scope["c"]
    guard()
    first = publication(index)
    require(first["documents"] == expected)
    service = []
    series = defaultdict(list)
    for turn in range(ROUNDS + 1):
        for word in probes:
            req = Request(corpus, word, 10, profile=bm25.PROFILE)
            guard()
            start = perf_counter()
            page = search.search(actor, req)
            elapsed = (perf_counter() - start) * 1000
            require(page.generation == first["generation_id"] and page.hits)
            guard()
            plans = measure_one(index, actor, first, word)
            if turn:
                service.append(elapsed)
                for k, p in plans.items():
                    series[k].append(p)
    guard()
    require(publication(index) == first)
    return dict(
        documents=expected,
        samples=len(service),
        service_ms=percentiles(service),
        **{k: aggregate(v) for k, v in series.items()},
    )


def main():
    try:
        settings, bench = local()
        guard = WindowsBudget({}, settings.db_port)
        engine = build_engine(settings)
        try:
            check_ready(engine, settings)
            search = SearchService(AuthorizationService(engine, settings))
            receipt = ROOT / "artifacts" / "ui" / "synthetic-corpus"
            require(not receipt.is_symlink() and receipt.stat().st_size <= 40)
            sample = UUID(receipt.read_text("ascii").strip())
            assigned = profile(settings)
            report = {}
            for label, n in (("synthetic", 7), ("confluence", 189), ("scifact", 5183)):
                synthetic = label == "synthetic"
                corpus = sample if synthetic else resolve_corpus(label, bench)
                (a,) = (a for a in assigned if a.corpus == corpus)
                require(a.kind == ("knowledge_base" if synthetic else "benchmark"))
                index = BM25Index(settings, a.actor.tenant_id, corpus)
                words = ("orchard", "spring", "planting") if synthetic else PROBES[CORPORA[label]]
                report[label] = measure(search, index, a.actor, words, n, guard)
            guard.sample()
            print(json.dumps(dict(measurements=report, resources=guard.output)))
        finally:
            engine.dispose()
    except Exception as exc:
        print(json.dumps(dict(status="stopped", reason=type(exc).__name__)))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
