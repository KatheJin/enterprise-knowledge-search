"""Pure synthetic input contract and independent authorization/ranking oracles."""

import hashlib
import json
import math
import struct
from dataclasses import dataclass, field

PROFILE = {
    "dimensions": 384,
    "distance": "cosine",
    "dtype": "float32-le",
    "generator": "pcg64-normal-v1",
    "kind": "synthetic",
    "normalization": "l2-f64-to-f32",
    "numpy": "2.5.5",
    "schema": 1,
    "unit": "document",
}
PIN = "838509cbc7fed7dc309faf1490985499d6d5a1ce4346530bc4363b738155e07e"
EPS = 1e-5
KS = (1, 10, 50)
ROW = struct.Struct("<384f")


class Rejected(Exception):
    """Only constant reason codes may cross the reporting boundary."""


def require(ok, reason):
    if not ok:
        raise Rejected(reason)


def canonical(raw):
    def unique(items):
        obj = dict(items)
        require(len(obj) == len(items), "duplicate_field")
        return obj

    try:
        obj = json.loads(raw, object_pairs_hook=unique)
        require(isinstance(obj, dict) and obj.keys() == PROFILE.keys(), "fields")
        require(all(type(obj[k]) is type(v) for k, v in PROFILE.items()), "types")
        return json.dumps(
            obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    except (UnicodeError, ValueError, TypeError, RecursionError):
        raise Rejected("profile_encoding") from None


def digest(raw):
    return hashlib.sha256(b"eks-embedding-profile-v1\x00" + canonical(raw)).hexdigest()


def admit(raw):
    require(digest(raw) == PIN, "wrong_profile")
    return canonical(raw)


def tie(d):
    return hashlib.sha256(f"eks-lab-doc-v1/{d:08}".encode()).hexdigest()


def encode(row):
    values = ROW.unpack(row)
    require(abs(math.hypot(*values) - 1) <= EPS, "norm")
    return "[" + ",".join(format(x, ".9g") for x in values) + "]"


def wire(row):
    # vector_send has a two-int16 header, then network-order binary32 components.
    return struct.pack("!hh384f", 384, 0, *ROW.unpack(row))


@dataclass
class Fixture:
    size: int
    tenant: int
    corpus: int
    members: set = field(init=False)
    versions: dict = field(init=False)
    deleted: set = field(default_factory=set)
    readers: set = field(default_factory=lambda: {1, 2})
    grants: dict = field(default_factory=lambda: {1: "CORPUS_READ", 2: "DOCUMENT_ALLOWLIST"})
    allowed: dict = field(init=False)

    def __post_init__(self):
        self.members = set(range(1, self.size + 1))
        self.versions = dict.fromkeys(self.members, 1)
        self.allowed = {2: {d for d in self.members if d % 3 == 0}}

    def eligible(self, tenant, corpus, actor):
        if (tenant, corpus) != (self.tenant, self.corpus) or actor not in self.readers:
            return set()
        mode = self.grants.get(actor)
        if mode == "CORPUS_READ":
            ids = self.members
        elif mode == "DOCUMENT_ALLOWLIST":
            ids = self.members.intersection(self.allowed.get(actor, set()))
        else:
            return set()
        return {(d, self.versions[d]) for d in ids - self.deleted if d in self.versions}


def compare(eligible, distances, actual, duplicates=False):
    """Compare the entire independent domain before allowing any numeric tolerance."""
    keys = [(d, v) for d, v, _ in actual]
    require(len(keys) == len(eligible) and set(keys) == eligible, "eligible_set")
    errors = []
    ranks = []
    for d, _, score in actual:
        ref = distances[d - 1]
        require(0 <= score <= 2 and 0 <= ref <= 2, "distance_range")
        error = abs(score - ref)
        require(error <= EPS, "distance_error")
        errors.append(error)
        ranks.append(ref)
    require(actual == sorted(actual, key=lambda x: (x[2], tie(x[0]))), "db_order")
    # Running max tests every inversion, including every pair across the K cut.
    peak = -1
    for value in ranks:
        require(peak - value <= 2 * EPS, "inversion")
        peak = max(value, peak)
    expected = sorted(eligible, key=lambda x: (distances[x[0] - 1], tie(x[0])))
    if duplicates:
        require(keys == expected, "duplicate_boundary")
    return errors, expected


def page_result(rows, actual, expected, k):
    require(rows == actual[:k], "page_prefix")
    keys = [(d, v) for d, v, _ in rows]
    return keys == expected[:k], set(keys) == set(expected[:k])
