"""Frozen public identities and bounded local I/O. Standard library only."""

import json
import os
import stat
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

from eks.bge_assets import BGE, CPU_PROFILE
from tools.audit_records import reject_constant, unique_keys

ROOT = Path(__file__).resolve().parents[2]
STORE = ROOT / "artifacts" / "scifact-vector-020b3"
GROUPS = ("development", "validation")
BATCH = 4
K = 10
WIDTH = 384
MAX_BYTES = 65536
RECIPE_SHA = "55c73c706468d2e8b2b46f7bc257b2e84e02e8585e2900336b7f4edeabe659c3"
PREFIX = "Represent this sentence for searching relevant passages: "
PROFILE = dict(
    name=CPU_PROFILE,
    model=BGE.repository,
    revision=BGE.revision,
    dimensions=WIDTH,
    max_tokens=512,
    tokenizer="tokenizers==0.22.2",
    runtime="onnxruntime==1.32.0",
    query_prefix=PREFIX,
    document_prefix="",
    pooling="cls",
    normalization="l2",
    truncation="right-keep-sep",
    precision="float32",
    metric="cosine",
)
RECIPE = dict(
    version="scifact-document-vector-v1",
    profile=PROFILE,
    artifacts=[asdict(item) for item in sorted(BGE.files, key=lambda f: f.name)],
    packages=[PROFILE["tokenizer"], PROFILE["runtime"], "numpy==2.5.5"],
    input="retained-body-v1",
    utf8_limit=MAX_BYTES,
    document="title + LF + text if title else text",
    order="physical",
    query="raw per ID, provider prefix once",
    instruction_tokens=8,
    query_body=502,
    document_body=510,
    padded_tokens=2048,
    batch=BATCH,
    cpu=dict(sessions=1, intra=2, inter=1, numeric=1, tokenizer_parallel=False),
    search="exact_top_k: renormalize fp64, 1-clip(dot,-1,1), ascending",
    tie="lex-input-v1 logical key ascending",
    top_k=K,
)
# Order follows tools.retrieval_metrics.METRICS. Verified against regression in application tests.
BASELINES = {
    "fts": {
        "development": (643, 0.453992, 0.556895, 0.101089, 0.063297, 0.393742, 0.426904),
        "validation": (164, 0.523780, 0.588313, 0.115854, 0.065244, 0.436065, 0.464984),
    },
    "bm25": {
        "development": (643, 0.732633, 0.804821, 0.162364, 0.090513, 0.643379, 0.677579),
        "validation": (164, 0.691768, 0.751423, 0.148780, 0.082317, 0.600743, 0.632489),
    },
}


def require(value):
    if not value:
        raise ValueError("Invalid evaluation evidence")


def token_pair(pair, query):
    require(type(pair) is list and len(pair) == 2 and all(type(n) is int for n in pair))
    original, used = pair
    require((11 if query else 3) <= original <= MAX_BYTES * 4 + 10 and used == min(original, 512))


def timed(guard, extra, fn, *args, **kwargs):
    guard.require(extra)
    start = perf_counter_ns()
    result = fn(*args, **kwargs)
    ns = perf_counter_ns() - start
    guard.require(0)
    require(ns > 0)
    return result, ns


def encode(data):
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


def no_nul(value):
    if isinstance(value, dict):
        return all(no_nul(k) and no_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return all(map(no_nul, value))
    return not isinstance(value, str) or "\0" not in value


def parse(raw):
    data = json.loads(
        raw.decode("utf-8"), object_pairs_hook=unique_keys, parse_constant=reject_constant
    )
    encode(data)  # Reject overflows and unpaired surrogates, including in metadata.
    require(no_nul(data))
    return data


def digest(raw):
    return sha256(raw).hexdigest()


def direct(path: Path, *, directory=False):
    """Check each existing component, including Windows junctions and the leaf."""
    require(path.is_absolute())
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        if directory or part != path:
            require(stat.S_ISDIR(info.st_mode))
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    require(path.resolve(strict=True) == path)
    return info


def read(path, limit):
    info = direct(path)
    require(0 < info.st_size <= limit)
    with path.open("rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())))
        raw = stream.read(limit + 1)
    require(len(raw) == info.st_size and os.path.samestat(info, direct(path)))
    return raw
