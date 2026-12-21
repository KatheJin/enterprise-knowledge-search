"""One matrix, one query at a time. No judgments or lexical results in search."""

from dataclasses import asdict

import numpy as np

from eks.bge_assets import BGE, MODEL_DIR
from eks.bge_cpu import PACKAGES, PROFILE, BgeCpu, Limits
from eks.embedding import exact_top_k

from .guard import EXACT, IMPORT, INFERENCE, RECORDS, Phase
from .protocol import BATCH, GROUPS, RECIPE, WIDTH, K, direct, require, timed, token_pair


def verified_provider(guard):
    require(asdict(PROFILE) == RECIPE["profile"] and list(PACKAGES) == RECIPE["packages"])
    require(np.__version__ == "2.5.5")
    limits = Limits(batch=BATCH, threads=2, token_budget=2048)
    for artifact in BGE.files:
        direct(MODEL_DIR / artifact.name)
    provider, elapsed = timed(guard, IMPORT, BgeCpu.load, limits=limits)
    require(len(provider.instruction) == 8)
    return provider, elapsed


def check(row, query):
    vector = row.vector
    require(type(vector) is np.ndarray and vector.dtype == np.float32 and vector.shape == (WIDTH,))
    require(
        np.isfinite(vector).all() and abs(np.linalg.norm(vector.astype(np.float64)) - 1) <= 1e-5
    )
    pair = [row.original_tokens, row.used_tokens]
    token_pair(pair, query)
    return pair


def warm(provider, guard):
    query, q = timed(guard, INFERENCE, provider.encode_query, "tree tree")
    check(query, True)
    docs, d = timed(guard, INFERENCE, provider.encode_documents, ("river river",) * BATCH)
    require(len(docs) == BATCH)
    for row in docs:
        check(row, False)
    return q + d


def measure(snapshot, provider, guard):
    guard.set_phase(Phase.WARMUP)
    warmup = warm(provider, guard)
    guard.set_phase(Phase.DOCUMENTS)
    docs = snapshot.documents
    keys = tuple(doc.tie for doc in docs)
    mapping = {key: i for i, key in enumerate(keys)}
    require(len(mapping) == len(docs) == snapshot.pins.documents and len(docs) >= K)
    guard.require(INFERENCE)
    vectors = np.empty((len(docs), WIDTH), dtype=np.float32)
    batches = []
    tokens = []
    for start in range(0, len(docs), BATCH):
        batch = tuple(doc.text for doc in docs[start : start + BATCH])
        rows, ns = timed(guard, INFERENCE, provider.encode_documents, batch)
        require(len(rows) == len(batch))
        for i, row in enumerate(rows, start):
            tokens.append(check(row, False))
            vectors[i] = row.vector
        batches.append(ns)
    guard.require(0)
    queries = []
    comparisons = 0
    for name in GROUPS:
        for index, item in enumerate(snapshot.groups[name]):
            guard.set_phase(Phase.QUERY)
            query, encoding = timed(guard, INFERENCE, provider.encode_query, item.text)
            pair = check(query, True)
            guard.set_phase(Phase.SEARCH)
            ranked, search = timed(
                guard, EXACT + RECORDS, exact_top_k, query.vector, vectors, keys, K
            )
            positions = [mapping[key] for key, _ in ranked]
            require(len(positions) == len(set(positions)) == K)
            comparisons += len(vectors)
            queries.append([name, index, pair, encoding, search, positions])
    guard.require(0)
    return dict(
        warmup_ns=warmup,
        batches_ns=batches,
        documents=tokens,
        queries=queries,
        comparisons=comparisons,
    )
