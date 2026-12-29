"""Evaluate extraction and a deliberately unhelpful synthetic generator. No model calls."""

import json
import re

from experiments.workbench.field_labels import FIELD
from experiments.workbench.field_source import FieldSource
from experiments.workbench.orchard import Orchard
from experiments.workbench.orchard_labels import CASES
from experiments.workbench.quality import evaluate


class FirstSentence:
    """Independent distractor. Always offer the first sentence even if irrelevant."""

    chat = "synthetic-first-sentence"

    def identity(self, model, deadline):
        return self.chat

    def generate(self, question, excerpts, deadline):
        claims = []
        for key, excerpt in enumerate(excerpts[:3], 1):
            first = re.split(r"(?<=[.!?])\s+|(?<=[。！？])|\n", excerpt)[0].strip()
            if (
                4 <= len(first) <= 400
                and excerpt.count(first) == 1
                and all(first != c["quote"] for c in claims)
            ):
                claims.append(dict(source=key, answer=first, quote=first))
        return dict(claims=claims)


def comparison():
    for cases, source in [(CASES, Orchard()), (FIELD, FieldSource())]:
        for ask in (False, True):
            row = evaluate(source, "tfidf", FirstSentence(), generate=ask, cases=cases)
            row["mode"] = "first_sentence_stub" if ask else "extract"
            yield {k: v for k, v in row.items() if not k.endswith("_ms")}


if __name__ == "__main__":
    for result in comparison():
        print(json.dumps(result, sort_keys=True))
