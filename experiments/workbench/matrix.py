"""Aggregate-only generated evaluation. Model mode requires a separate foreground gate."""

import argparse
import json
import os
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import CancelledError
from dataclasses import asdict
from hashlib import sha256
from shutil import disk_usage

from eks.grounded import GroundedSearch
from eks.local_models import Models, local_headroom
from eks.passages import DENSE, SPARSE, ModelTimeout, terms
from eks.web import PassageQuery
from experiments.workbench.intent_cases import INTENTS
from experiments.workbench.intent_source import IntentSource
from experiments.workbench.quality import check_quotes, facts_present, pinned_models
from experiments.workbench.review_quality import CASES, FIELD, FieldSource, FirstSentence, Orchard

# By ordinal, fixed before scoring. Han-only excerpts use their source language.
ORIGINAL_LANG = (
    ("en",) * 6
    + ("ja", "en", "en", "zh", "en", "ja")
    + ("zh",) * 3
    + ("ja",) * 3
    + ("en",) * 7
    + ("zh", "ja", "en", "en", "en", "en", "zh", "ja", "en", "en", "en")
)
FIELD_LANG = ("en",) * 24 + ("zh",) * 24 + ("ja",) * 24
EXTRA = tuple(c for _, _, c in INTENTS)
SUITES = {
    "orchard": (Orchard, CASES, ORIGINAL_LANG),
    "field": (FieldSource, FIELD, FIELD_LANG),
    "additional": (IntentSource, EXTRA, tuple(language for _, language, _ in INTENTS)),
}


def fingerprint(source, cases, languages):
    rows = [[d.name, d.body, d.pages] for d in source.docs]
    data = [rows, list(languages), [asdict(c) for c in cases]]
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Fixture(FirstSentence):
    embedding = "fixture-v1"
    chat = "generated-v1"

    def __init__(self, behavior="verbatim"):
        self.behavior = behavior
        self.calls = Counter()

    def identity(self, model, deadline):
        self.calls["identity"] += 1
        return model, sha256(model.encode()).hexdigest()

    def embed(self, batch, deadline):
        self.calls["embedding"] += 1
        self.calls["max_batch"] = max(self.calls["max_batch"], len(batch))
        out = []
        for item in batch:
            row = [0.0] * 256
            for term in terms(item):
                row[sha256(term.encode()).digest()[0]] += 1
            if not any(row):
                row[0] = 1
            out.append(row)
        return out

    def generate(self, question, excerpts, deadline):
        self.calls["generation"] += 1
        if self.behavior == "first":
            return super().generate(question, excerpts, deadline)
        if self.behavior == "abstain":
            return {"claims": []}
        if self.behavior == "invalid":
            return {"claims": [dict(answer="unverified", quote="unsourced", source=999)]}
        if self.behavior != "verbatim":
            raise ValueError()
        # Use proposal text only. No judgments or product evidence parser.
        claims = []
        wanted = set(terms(question))
        for i, body in enumerate(excerpts, 1):
            for text in re.split(r"(?<=[.!?])\s+|(?<=[。！？])|\n\n", body):
                quote = text.strip()
                if (
                    4 <= len(quote) <= 400
                    and body.count(quote) == 1
                    and wanted.intersection(terms(quote))
                    and not any(c["quote"] == quote for c in claims)
                ):
                    claims.append(dict(source=i, answer=quote, quote=quote))
                    if len(claims) == 3:
                        return dict(claims=claims)
        return dict(claims=claims)


def checked_release(name):
    cls, cases, languages = SUITES[name]
    src = cls()
    if (
        len(cases) != len(languages)
        or len(set(c.query for c in cases)) != len(cases)
        or fingerprint(src, cases, languages) != FROZEN[name]
    ):
        raise ValueError("Unexpected release")
    return src, cases, languages


def summarize(c):
    counts = {
        k: c[k]
        for k in (
            "n",
            "positive",
            "negative",
            "hits",
            "facts",
            "exact",
            "claims",
            "wrong",
            "correct",
            "missed",
            "extra",
            "timeout",
            "cancel",
            "invalid",
        )
    }
    for key, num, den in (
        ("mrr10", "rr", "positive"),
        ("recall5", "hits", "positive"),
        ("coverage", "facts", "positive"),
        ("span_rate", "exact", "claims"),
    ):
        counts[key] = round(c[num] / c[den], 6) if c[den] else None
    return counts


def measure(method, mode, models, *, extra=False, verify=lambda: None):
    totals = Counter()
    groups = defaultdict(Counter)

    def result(complete):
        return dict(
            status="COMPLETE" if complete else "INCOMPLETE",
            method=method,
            mode=mode,
            total=summarize(totals),
            groups={k: summarize(v) for k, v in groups.items()},
        )

    try:
        if method not in ("tfidf", "synthetic_dense", "approved_dense") or mode not in (
            "search",
            "extract",
            "verbatim",
            "first",
            "abstain",
            "invalid",
            "generate",
        ):
            raise ValueError()
        verify()
        for name in ["additional"] if extra else ["orchard", "field"]:
            source, cases, languages = checked_release(name)
            stamp = source.stamp()
            docs = {d.document: d for d in source.docs}
            engine = GroundedSearch(models)
            for pos, (case, language) in enumerate(zip(cases, languages, strict=True)):
                keys = [name, name + "/" + language, "all/" + language]
                if extra:
                    keys.append("intent/" + INTENTS[pos][0])
                req = PassageQuery(
                    corpus=source.scope[2],
                    query=case.query,
                    top_k=10,
                    profile=SPARSE if method == "tfidf" else DENSE,
                )
                verify()
                if stamp != source.stamp():
                    raise ValueError()
                response = engine.run(source, req, mode="search", verify_session=verify)
                ranking = [docs[h["document_id"]].name for h in response["hits"]]
                row = Counter(n=1, positive=int(bool(case.target)), negative=int(bool(case.reason)))
                if case.target:
                    row.update(
                        hits=int(case.target in ranking[:5]),
                        rr=1 / (ranking.index(case.target) + 1)
                        if case.target in ranking[:10]
                        else 0,
                    )
                if mode != "search":
                    r = engine.run(
                        source,
                        req,
                        mode="extract" if mode == "extract" else "ask",
                        verify_session=verify,
                    )
                    verified = check_quotes(r, docs)
                    refused = r["status"] == "insufficient"
                    if refused == bool(verified):
                        raise ValueError()
                    facts = bool(case.target) and facts_present(case, verified)
                    row.update(
                        claims=len(r["claims"]),
                        exact=len(verified),
                        facts=int(facts),
                        correct=int(refused and bool(case.reason)),
                        missed=int(refused and bool(case.target)),
                        wrong=int(not refused and not facts),
                    )
                    # Flag statements without a labeled witness separately. They may still be true.
                    required = ((case.fact, case.page), *case.additional)
                    row["extra"] = sum(
                        not any(
                            doc == case.target and p == page and fact in quote and fact in answer
                            for fact, p in required
                        )
                        for doc, page, quote, answer in verified
                    )
                verify()
                totals.update(row)
                for key in keys:
                    groups[key].update(row)
            if stamp != source.stamp() or fingerprint(source, cases, languages) != FROZEN[name]:
                raise ValueError()
        verify()
        if not extra and (totals["n"], totals["positive"], totals["negative"]) != (108, 77, 31):
            raise ValueError()
        if mode == "search":
            report = result(True)
            for summary in [report["total"], *report["groups"].values()]:
                summary["coverage"] = None
            return report
        return result(True)
    except (CancelledError, KeyboardInterrupt):
        totals["cancel"] += 1
    except (ModelTimeout, TimeoutError):
        totals["timeout"] += 1
    except Exception:
        totals["invalid"] += 1
    return result(False)


def operator_gate(expected):
    # External attestation by an approved launcher for a short-lived isolated session.
    # These declarations cannot establish the isolation themselves.
    if (
        os.name != "nt"
        or os.getenv("EKS_RUN_APPROVAL") != "synthetic-108"
        or os.getenv("EKS_VERIFIED_ISOLATION") != "externally-blocked"
        or not 0 < float(os.environ.get("EKS_APPROVAL_EXPIRES", "0")) - time.time() <= 3600
        or len(expected) != 2
        or any(not k or not re.fullmatch("[0-9a-f]{64}", v) for k, v in expected.items())
        or disk_usage(".").free < 31 * 2**30
    ):
        raise ValueError("No approved session")
    local_headroom()


def accepted(models, expected, check):
    def guard():
        check(expected)

    guard()
    pinned = pinned_models(models, expected, guard)
    report = measure("approved_dense", "generate", pinned, verify=guard)
    if report["status"] == "COMPLETE":
        pinned.verify()
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--approved-isolated-models", action="store_true")
    args = parser.parse_args()
    if args.approved_isolated_models:
        try:
            models = Models.configured()
            expected = {
                models.embedding: os.environ["EKS_EMBED_SHA256"],
                models.chat: os.environ["EKS_CHAT_SHA256"],
            }
            result = accepted(models, expected, operator_gate)
        except Exception:
            raise SystemExit("INCOMPLETE: approved model session unavailable") from None
        print(json.dumps(result))
        if result["status"] != "COMPLETE":
            raise SystemExit(1)
        return
    for extra in (False, True):
        for method in ("tfidf", "synthetic_dense"):
            for mode in ("search", "extract", "first", "verbatim", "abstain"):
                models = Fixture(mode)
                result = measure(method, mode, models, extra=extra)
                print(
                    json.dumps(dict(result, additional=extra, calls=dict(models.calls))), flush=True
                )
                if result["status"] != "COMPLETE":
                    raise SystemExit(1)


FROZEN = {
    "orchard": "a5ebc361c187beb5658434ec23e42575c6cd291d0a372d3e9e35677cc5b987d0",
    "field": "9579fbeb1d6a8fd6417d68128df2fb1959e9e050e7f643751afdb09a9067c888",
    "additional": "e95b0876ffe9dc386154d55f8d78bedce9d7eb3891388fcc73ecc2883eccbaf8",
}

if __name__ == "__main__":
    main()
