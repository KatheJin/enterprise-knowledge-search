"""Verify a fresh in-memory ledger against the appropriate frozen Windows reference."""

import hashlib
import io
import json

from tools.lexical_baseline import require, run
from tools.retrieval_metrics import METRICS

# SHA-256 of the original private JSONL with LF line endings, including the final LF.
RANKING = "bcfd724c8fcc1146027da6e2e2c9961eb18287dcef4bf15a848c10a7f7fc888f"
SPLIT = "29ab4a0fd10ad7d636ec880b87240f78cd80de82107aa3ca267999b075d20e70"
SNAPSHOT = "6b15067a3fc5075584f6fdc40ec38923c99393efe158a088c72bb313a6dabe7a"
EXPECTED = {
    "development": (643, 0.453992, 0.556895, 0.101089, 0.063297, 0.393742, 0.426904),
    "validation": (164, 0.523780, 0.588313, 0.115854, 0.065244, 0.436065, 0.464984),
}
BM25_EXPECTED = {
    "development": (643, 0.732633, 0.804821, 0.162364, 0.090513, 0.643379, 0.677579),
    "validation": (164, 0.691768, 0.751423, 0.148780, 0.082317, 0.600743, 0.632489),
}
# Independent 2026-12-16 reproduction at 74e6552, not the original paired study.
BM25_RANKING = "8e4366a79073b303734791999278cdf964e8d1a454192d967fb799da776ebe33"


def verify(report, ledger):
    require(checked_digest(report, ledger, "en-or-v1", EXPECTED) == RANKING)


def checked_digest(report, ledger, recipe, expected_groups):
    require(
        report["recipe"] == recipe and report["documents"] == 5183 and report["digest"] == SNAPSHOT
    )
    quality = report["quality"]
    require(
        quality["manifest"] == SPLIT and quality["reserved"] == 300 and quality["excluded"] == 2
    )
    for name, expected in expected_groups.items():
        row = quality[name]
        require(row["empty"] == row["failed"] == 0)
        require((row["count"], *(round(row[k], 6) for k in METRICS)) == expected)
    require(len(ledger.splitlines()) == 807 and ledger.endswith("\n") and "\r" not in ledger)
    return hashlib.sha256(ledger.encode("utf-8")).hexdigest()


def bm25_digest(report, ledger, *, verify_pinned=True):
    digest = checked_digest(report, ledger, "bm25-en-v1", BM25_EXPECTED)
    if verify_pinned:
        require(digest == BM25_RANKING)
    return digest


def main():
    report = {"resources": {}}
    try:
        with io.StringIO() as private:
            run("measure", "scifact", private, report)
            verify(report, private.getvalue())
    except Exception as exc:
        print("Regression check stopped", type(exc).__name__)
        return 1
    print(
        json.dumps(
            dict(
                status="matched",
                rankings=807,
                epoch=report["epoch"],
                quality=report["quality"],
                resources=report["resources"],
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
