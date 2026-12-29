"""Replicate generated judgments from per-question observations. Never emit rows."""

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from itertools import product
from pathlib import Path
from time import perf_counter_ns

from eks.grounded import GroundedSearch
from eks.passages import DENSE, SPARSE, ModelTimeout
from eks.web import PassageQuery
from experiments.workbench.harbor import Harbor
from experiments.workbench.harbor_labels import CASES, LABELS, LANG, SEAL
from experiments.workbench.matrix import FROZEN, INTENTS, Fixture, checked_release, fingerprint
from experiments.workbench.quality import check_quotes, facts_present

SETS = ("original", "additional", "harbor")
METHODS = {"tfidf": SPARSE, "synthetic_dense": DENSE}
MODES = ("search", "extract", "first", "verbatim", "abstain")
GRID = tuple(product(SETS, METHODS, MODES))
SIZES = {"original": (108, 77), "additional": (12, 8), "harbor": (108, 60)}
PROTOCOL = "generated-evidence-v1"


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def ensure(ok):
    if not ok:
        raise ValueError("Incomplete evaluation")


def harbor():
    src = Harbor()
    ensure(digest([fingerprint(src, CASES, LANG), [r[:3] for r in LABELS]]) == SEAL)
    ensure(len(set(c.query for c in CASES)) == 108)
    ensure(Counter(LANG) == dict.fromkeys(("zh", "en", "ja"), 36))
    ensure(
        Counter(lang for c, lang in zip(CASES, LANG, strict=True) if c.target)
        == dict.fromkeys(("zh", "en", "ja"), 20)
    )
    for i in range(0, 108, 3):
        group = LABELS[i : i + 3]
        ensure(
            {r[0] for r in group} == {i // 3 + 1}
            and len({r[1] for r in group}) == 1
            and len({r[2] for r in group}) == 3
        )
    return src, CASES, LANG


def manifest(name):
    names = {"original": ["orchard", "field"], "additional": ["additional"], "harbor": ["harbor"]}[
        name
    ]
    for suite in names:
        source, cases, languages = harbor() if suite == "harbor" else checked_release(suite)
        for i, (case, lang) in enumerate(zip(cases, languages, strict=True)):
            intent = (
                LABELS[i][1]
                if suite == "harbor"
                else INTENTS[i][0]
                if suite == "additional"
                else case.reason or ("multiple" if case.additional else "single")
            )
            yield source, case, (suite, i, lang, intent, bool(case.target))


@dataclass(frozen=True)
class Observation:
    key: tuple
    profile: str
    identity: tuple
    rank: int
    verdict: str
    exact: int
    claims: int
    extra: int
    elapsed: int


def observe(key, fixture):
    name, method, mode = key
    previous = None
    for source, case, identity in manifest(name):
        if source is not previous:
            previous = source
            stamp = source.stamp()
            docs = {d.document: d for d in source.docs}
            engine = GroundedSearch(fixture)
        profile = METHODS[method]
        request = PassageQuery(corpus=source.scope[2], query=case.query, top_k=10, profile=profile)

        def verify(src=source, expected=stamp):
            ensure(src.stamp() == expected)

        t = perf_counter_ns()
        response = engine.run(source, request, mode="search", verify_session=verify)
        ensure(response["profile"] == profile and response["status"] == "search")
        ranking = [docs[h["document_id"]].name for h in response["hits"]]
        rank = ranking.index(case.target) + 1 if case.target in ranking else 0
        exact = claims = extra = 0
        verdict = "search"
        if mode != "search":
            t = perf_counter_ns()
            r = engine.run(
                source,
                request,
                mode="extract" if mode == "extract" else "ask",
                verify_session=verify,
            )
            elapsed = perf_counter_ns() - t
            verified = check_quotes(r, docs)
            exact = len(verified)
            claims = len(r["claims"])
            ensure(
                r["profile"] == profile
                and r["status"]
                == (("extracted" if mode == "extract" else "answered") if exact else "insufficient")
            )
            if not exact:
                verdict = "missed" if case.target else "correct"
            else:
                verdict = "facts" if case.target and facts_present(case, verified) else "wrong"
                required = ((case.fact, case.page), *case.additional)
                extra = sum(
                    not any(
                        d == case.target and p == page and fact in q and fact in a
                        for fact, page in required
                    )
                    for d, p, q, a in verified
                )
        else:
            elapsed = perf_counter_ns() - t
        verify()
        yield Observation(key, profile, identity, rank, verdict, exact, claims, extra, elapsed)


COUNTS = "n positive negative hits facts wrong missed correct exact claims extra attribution qualifier timeout invalid".split()
OWNER = {"similar", "numbered", "owners", "name", "shared name", "attributes"}
QUALIFIED = {
    "page-condition",
    "page-negation",
    "page-unit",
    "page-range",
    "unit",
    "condition",
    "expired",
    "missing unit",
    "range",
    "duration",
    "negation",
}


def audit(key, observations):
    ensure(key in GRID)
    name, method, mode = key
    rows = list(observations)
    expected = [fields for _, _, fields in manifest(name)]
    ensure([r.identity for r in rows] == expected and len(set(expected)) == len(expected))
    ensure((len(rows), sum(f[-1] for f in expected)) == SIZES[name])
    counts = defaultdict(Counter)
    for r in rows:
        _, _, language, intent, pos = r.identity
        ensure(r.profile == METHODS[method] and r.key == key and r.elapsed >= 0)
        ensure(0 <= r.rank <= 10 and (pos or not r.rank) and 0 <= r.extra <= r.exact == r.claims)
        if mode == "search":
            ensure(r.verdict == "search" and not r.claims)
        else:
            ensure(r.verdict in (("missed", "facts", "wrong") if pos else ("correct", "wrong")))
            ensure(bool(r.claims) == (r.verdict in ("facts", "wrong")))
        for group in ("all", "lang/" + language, "intent/" + intent, language + "/" + intent):
            tally = counts[group]
            tally["n"] += 1
            tally["positive" if pos else "negative"] += 1
            if r.rank:
                tally["rr"] += 1 / r.rank
                tally["hits"] += int(r.rank <= 5)
            tally[r.verdict] += 1
            if r.verdict == "wrong":
                tally["attribution"] += int(intent in OWNER)
                tally["qualifier"] += int(intent in QUALIFIED)
            tally.update(exact=r.exact, claims=r.claims, extra=r.extra, ns=r.elapsed)
    result = {}
    for group, total in counts.items():
        n = total["positive"]
        result[group] = {k: total[k] for k in COUNTS} | dict(
            mrr10=round(total["rr"] / n, 6) if n else None,
            mean_ms=round(total["ns"] / total["n"] / 1e6, 4),
        )
    # Cross-check the totals independently from the group accumulator.
    all_rows = result["all"]
    for v in ("facts", "wrong", "missed", "correct"):
        ensure(sum(r.verdict == v for r in rows) == all_rows[v])
    ensure(all_rows["hits"] == sum(0 < r.rank <= 5 for r in rows))
    ensure(sum(r.claims for r in rows) == all_rows["exact"])
    return result


def measure(key, provider=Fixture):
    try:
        rows = list(observe(key, provider(key[-1])))
        result = audit(key, rows)
        return dict(key=key, status="COMPLETE", groups=result)
    except (Exception, KeyboardInterrupt) as exc:
        return dict(
            key=key,
            status="INCOMPLETE",
            failure="timeout"
            if isinstance(exc, (ModelTimeout, TimeoutError))
            else "cancel"
            if isinstance(exc, KeyboardInterrupt)
            else "invalid",
        )


def campaign():
    results = []
    for key in GRID:
        row = measure(key)
        results.append(row)
        if row["status"] != "COMPLETE":
            break
    value = dict(
        protocol=PROTOCOL,
        seals=FROZEN | {"harbor": SEAL},
        results=results,
        status="COMPLETE"
        if len(results) == len(GRID) and all(r["status"] == "COMPLETE" for r in results)
        else "INCOMPLETE",
    )
    return value | {"digest": digest(value)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", choices=["before", "after"])
    args = parser.parse_args()
    record = campaign()
    if args.save:
        out = Path("artifacts/Delivery-026") / (args.save + ".json")
        with out.open("x", encoding="utf-8") as stream:
            json.dump(record, stream, separators=(",", ":"))
        print(record["status"], len(record["results"]), record["digest"])
    else:
        print(json.dumps(record, separators=(",", ":")))
    if record["status"] != "COMPLETE":
        raise SystemExit(1)
