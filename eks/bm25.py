"""Frozen bm25-en-v1 analyzer and posting weights. No source or database dependencies."""

import re
import unicodedata
from collections import Counter
from math import log1p

PROFILE = "bm25-en-v1"
ANALYZER = "unicode-words-en-v1"
K1 = 1.2
B = 0.75
STOP = frozenset(
    """
a an and are as at be been being by can do does for from had has have he her his in into
is it its of on or our that the their there these they this those to was were which who
will with would
""".split()
)
WORD = re.compile(r"[^\W_]+")


def tokens(value: str):
    if unicodedata.unidata_version != "15.0.0":
        raise RuntimeError("Analyzer requires Unicode 15.0")
    for match in WORD.finditer(unicodedata.normalize("NFC", value).casefold()):
        term = match.group()
        if len(term) <= 64 and term not in STOP:
            yield term


def frequencies(title: str | None, body: str) -> Counter[str]:
    counts = Counter(tokens(title or ""))
    counts.update(tokens(body))
    return counts


def weight(tf: int, df: int, dl: int, n: int, avgdl: float) -> float:
    if not (0 < df <= n and 0 < tf <= dl and avgdl > 0):
        raise ValueError("Inconsistent posting")
    return log1p((n - df + 0.5) / (df + 0.5)) * tf * (K1 + 1) / (tf + K1 * (1 - B + B * dl / avgdl))
