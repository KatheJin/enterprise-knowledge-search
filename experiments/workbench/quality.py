"""Aggregate-only synthetic evaluation. Fixed judgments never enter the search API."""

import json
import math
import os
import statistics
import tracemalloc
from time import perf_counter

from eks import bm25
from eks.grounded import GroundedSearch
from eks.local_models import Models
from eks.passages import DENSE, SPARSE
from eks.search import FTS, Request, SearchService
from eks.web import PassageQuery
from experiments.workbench.orchard import Orchard
from experiments.workbench.orchard_labels import CASES


def check_quotes(answer, documents):
    verified = []
    for c in answer["claims"]:
        hit = answer["hits"][c["source"] - 1]
        d = documents[hit["document_id"]]
        if not (
            hit["version_id"] == d.version
            and 0 <= hit["start"] <= c["start"] < c["end"] <= hit["end"] <= len(d.body)
            and d.body[c["start"] : c["end"]] == c["quote"]
            and d.body[hit["start"] : hit["end"]] == hit["quote"]
        ):
            raise ValueError("Invalid synthetic span")
        if d.pages is not None and not any(
            page["number"] == hit["page"] and page["start"] <= c["start"] < c["end"] <= page["end"]
            for page in d.pages
        ):
            raise ValueError("Invalid synthetic page")
        verified.append((d.name, hit["page"], c["quote"], c["answer"]))
    return verified


def facts_present(case, verified):
    return all(
        any(
            name == case.target and number == page and fact in quote and fact in answer
            for name, number, quote, answer in verified
        )
        for fact, page in ((case.fact, case.page), *case.additional)
    )


def evaluate(source, method, models=None, *, generate=False, cases=CASES):
    """Run sequentially on a single unchanged scope. Abort on any missing observation."""
    stamp = source.stamp()
    documents = {d.document: d for d in source.load(stamp)}
    lexical = method in ("fts", "bm25")
    engine = GroundedSearch(models or Models())
    if (
        method not in ("fts", "bm25", "tfidf", "hybrid", "dense", "dense_hybrid")
        or lexical
        and generate
    ):
        raise ValueError
    if lexical:
        service = SearchService(source.auth)
    calls = []
    answers = []
    rr = []
    recalled = missed = rejects = exact = support = claims = 0
    for case in cases:
        if source.stamp() != stamp:
            raise ValueError("Scope changed")
        req = PassageQuery(
            corpus=source.scope[2],
            query=case.query,
            top_k=10,
            profile=DENSE if method.startswith("dense") else SPARSE,
            hybrid=method.endswith("hybrid"),
        )
        start = perf_counter()
        if lexical:
            page = service.search(
                source.actor,
                Request(
                    req.corpus,
                    req.query,
                    top_k=10,
                    profile=FTS if method == "fts" else bm25.PROFILE,
                ),
            )
            ranking = [documents[h.document_id].name for h in page.hits]
        else:
            result = engine.run(source, req, mode="search", verify_session=lambda: None)
            ranking = [documents[h["document_id"]].name for h in result["hits"]]
        calls.append(1000 * (perf_counter() - start))
        if case.target:
            recalled += int(case.target in ranking[:5])
            rr.append(1 / (ranking.index(case.target) + 1) if case.target in ranking[:10] else 0)
        if lexical:
            continue
        start = perf_counter()
        result = engine.run(
            source, req, mode="ask" if generate else "extract", verify_session=lambda: None
        )
        answers.append(1000 * (perf_counter() - start))
        verified = check_quotes(result, documents)
        claims += len(result["claims"])
        exact += len(verified)
        if case.reason:
            rejects += int(result["status"] == "insufficient")
        else:
            missed += int(result["status"] == "insufficient")
            support += int(facts_present(case, verified))
    if source.stamp() != stamp or len(calls) != len(cases):
        raise ValueError("Incomplete run")
    report = dict(
        method=method,
        n=len(calls),
        positive=len(rr),
        recall_hits=recalled,
        mrr10=round(math.fsum(rr) / len(rr), 5),
        cold_ms=round(calls[0], 3),
        warm_median_ms=round(statistics.median(calls[1:]), 3),
    )
    if not lexical:
        report.update(
            mode="generate" if generate else "extract",
            exact=exact,
            claims=claims,
            fact_sets=support,
            correct_refusals=rejects,
            negative=len(cases) - len(rr),
            false_refusals=missed,
            wrong_answers=len(cases) - rejects - missed - support,
            answer_median_ms=round(statistics.median(answers), 3),
        )
    return report


def measured(source, method, models=None, *, generate=False):
    if tracemalloc.is_tracing():
        return evaluate(source, method, models, generate=generate)
    tracemalloc.start()
    try:
        report = evaluate(source, method, models, generate=generate)
        report["python_peak_kib"] = math.ceil(tracemalloc.get_traced_memory()[1] / 1024)
        return report
    finally:
        tracemalloc.stop()


def pinned_models(models, expected, headroom):
    """For an independently approved isolated foreground session with pinned digests only."""
    from time import monotonic

    if not models.embedding or not models.chat:
        raise ValueError

    class Pinned:
        embedding = models.embedding
        chat = models.chat

        def identity(self, tag, deadline):
            headroom()
            actual = models.identity(tag, deadline)
            if actual != (tag, expected[tag]):
                raise ValueError
            return actual

        def embed(self, batch, deadline):
            headroom()
            return models.embed(batch, deadline)

        def generate(self, question, evidence, deadline):
            headroom()
            return models.generate(question, evidence, deadline)

        def verify(self):
            for tag in (self.embedding, self.chat):
                self.identity(tag, monotonic() + 30)

    pinned = Pinned()
    pinned.verify()
    return pinned


def model_run(models, expected, headroom):
    pinned = pinned_models(models, expected, headroom)
    report = measured(Orchard(), "dense", pinned, generate=True)
    pinned.verify()
    return report


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--approved-isolated-models", action="store_true")
    args = parser.parse_args()
    if not args.approved_isolated_models:
        print(json.dumps(measured(Orchard(), "tfidf")))
        return
    # The legacy single-release entry also requires the external operator gate.
    from shutil import disk_usage

    from eks.local_models import local_headroom
    from experiments.workbench.matrix import operator_gate

    try:
        models = Models.configured()
        expected = {
            models.embedding: os.environ["EKS_EMBED_SHA256"],
            models.chat: os.environ["EKS_CHAT_SHA256"],
        }

        def check():
            operator_gate(expected)
            if os.name != "nt" or disk_usage(".").free < 31 * 2**30:
                raise ValueError
            local_headroom()

        print(json.dumps(model_run(models, expected, check)))
    except Exception:
        raise SystemExit("Synthetic model check stopped without an accepted report") from None


if __name__ == "__main__":
    main()
