"""Local embedding contracts and independent, small-array numerical references."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np


class EmbeddingError(ValueError):
    """Sanitized failures. Never include user text, vector data or private paths."""


@dataclass(frozen=True)
class EmbeddingProfile:
    name: str
    model: str
    revision: str
    dimensions: int
    max_tokens: int
    tokenizer: str
    runtime: str
    query_prefix: str
    document_prefix: str
    pooling: str
    normalization: str
    truncation: str
    precision: str
    metric: str

    def __post_init__(self):
        if any(type(n) is not int or n < 1 for n in (self.dimensions, self.max_tokens)):
            raise EmbeddingError("Invalid embedding shape")
        if any(
            not isinstance(value, str) or not value.strip()
            for value in (
                self.name,
                self.model,
                self.revision,
                self.tokenizer,
                self.runtime,
                self.pooling,
                self.normalization,
                self.truncation,
                self.precision,
                self.metric,
            )
        ) or not all(isinstance(s, str) for s in (self.query_prefix, self.document_prefix)):
            raise EmbeddingError("Incomplete embedding profile")


@dataclass(frozen=True, eq=False)
class Encoding:
    vector: np.ndarray = field(repr=False)
    original_tokens: int
    used_tokens: int

    @property
    def truncated(self):
        return self.used_tokens < self.original_tokens


class EmbeddingProvider(Protocol):
    profile: EmbeddingProfile

    def encode_query(self, text: str) -> Encoding: ...

    def encode_documents(self, texts: Sequence[str]) -> tuple[Encoding, ...]: ...


def normalized(values, dimensions: int):
    """Validate and normalize a nonempty rank-two matrix without changing input."""
    x = np.asarray(values)
    if (
        x.ndim != 2
        or not x.shape[0]
        or x.shape[1] != dimensions
        or not dimensions
        or x.dtype.kind not in "fiu"
        or not np.isfinite(x).all()
    ):
        raise EmbeddingError("Invalid embedding matrix")
    x = x.astype(np.float64)
    scale = np.max(np.abs(x), axis=1, keepdims=True)
    if not np.isfinite(scale).all() or (scale == 0).any():
        raise EmbeddingError("Invalid vector magnitude")
    x /= scale
    return x / np.linalg.norm(x, axis=1, keepdims=True)


def cosine_similarity(query, vectors):
    """Independent float64 reference. No database, ANN, provider or model needed."""
    q = np.asarray(query)
    if q.ndim != 1:
        raise EmbeddingError("Expected a single query vector")
    unit = normalized(q[None, :], q.size)[0]
    return np.clip(normalized(vectors, q.size) @ unit, -1.0, 1.0)


def cosine_distance(query, vectors):
    return 1.0 - cosine_similarity(query, vectors)


def exact_top_k(query, vectors, keys: Sequence[str], k: int):
    """Synthetic math oracle. Keys are unique stable tie keys, never positional IDs."""
    distances = cosine_distance(query, vectors)
    if (
        type(k) is not int
        or k < 1
        or not isinstance(keys, Sequence)
        or isinstance(keys, str)
        or len(keys) != len(distances)
        or not all(isinstance(s, str) and s for s in keys)
        or len(set(keys)) != len(keys)
    ):
        raise EmbeddingError("Invalid top-k reference input")
    order = sorted(range(len(keys)), key=lambda i: (distances[i], keys[i]))
    return [(keys[i], float(distances[i])) for i in order[:k]]
