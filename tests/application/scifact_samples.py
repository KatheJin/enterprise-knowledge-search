"""Tiny generated ZIP. No external inputs or model fixtures."""

import io
import json
import warnings
from hashlib import sha256
from zipfile import ZipFile

from experiments.scifact_vector import source as src
from experiments.scifact_vector.protocol import GROUPS, digest
from tools.retrieval_metrics import split

SEALED = "scifact/qrels/test.tsv"
CANARY = "Synthetic-Sensitive-Canary"
DOCS = [
    dict(_id=f"{i:03}", text=" body 行\n ", metadata={"nested": [None, i, CANARY]})
    for i in range(15)
]
DOCS[0]["title"] = " A\n"
DOCS[1]["title"] = ""
DOCS[2]["title"] = " "
DOCS[3]["text"] = "e\u0301 vs é"
TEXTS = {
    "01": "contrast 1",
    "1": "contrast 1",
    "2": "contrast 6",
    "3": " 研究 α ",
    "4": CANARY,
    "5": CANARY,
    "6": CANARY + "!",
}
TRAIN = {
    "01": {"001": 1, "002": 1},
    "1": {"000": 1},
    "2": {"009": 1},
    "3": {"014": 1},
    "4": {"003": 1},
}
HELD = {"5": {}, "6": {}}


def members(eol=b"\n"):
    def lines(records):
        return b"".join(json.dumps(row, ensure_ascii=False).encode() + eol for row in records)

    return {
        "scifact/": b"",
        "scifact/qrels/": b"",
        src.CORPUS: lines(DOCS),
        src.QUERIES: lines(dict(_id=k, text=v, metadata={}) for k, v in TEXTS.items()),
        src.TRAIN: b"query-id\tcorpus-id\tscore"
        + eol
        + b"".join(
            f"{k}\t{doc}\t{grade}".encode() + eol
            for k, v in TRAIN.items()
            for doc, grade in v.items()
        ),
        SEALED: b"excluded",
    }


def pack(files):
    buf = io.BytesIO()
    with warnings.catch_warnings(), ZipFile(buf, "w") as archive:
        warnings.simplefilter("ignore", UserWarning)
        for name, value in files:
            archive.writestr(name, value)
    return buf.getvalue()


def inputs(payload=None):
    if payload is None:
        payload = pack(members().items())
    manifest = dict(
        schema_version=1,
        id="phase0-confluence-0002-scifact",
        datasets={"BEIR/SciFact": {"synthetic": True}},
        files={
            src.ARCHIVE: dict(dataset="BEIR/SciFact", bytes=len(payload), sha256=digest(payload))
        },
    )
    release = src.release_digest(manifest)
    logical = []
    for i, row in enumerate(DOCS, 1):
        key, content, meta = src.project(row, i)
        logical.append(
            bytes.fromhex(key) + sha256(content).digest() + sha256(meta).digest() + release
        )
    groups, fingerprint = split(TEXTS, TRAIN, HELD)
    counts = tuple((len(groups[g]), len({TEXTS[k] for k in groups[g]})) for g in GROUPS)
    pins = src.Pins(
        len(payload),
        digest(payload),
        release.hex(),
        digest(b"lex-input-v1\0" + b"".join(sorted(logical))),
        fingerprint,
        15,
        5,
        6,
        2,
        1,
        counts,
    )
    return payload, manifest, pins
