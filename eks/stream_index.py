"""Opt-in bounded file pipeline. Never substitutes for saved-tf-v1 or lexical search."""

import base64
import heapq
import json
import math
import os
import re
import struct
from dataclasses import asdict, dataclass
from hashlib import sha256
from itertools import islice
from tempfile import NamedTemporaryFile

from eks.authorization import AccessDenied
from eks.passages import LimitReached


class InvalidIndex(Exception):
    pass


def require(valid):
    if not valid:
        raise InvalidIndex()


def digest(data):
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


@dataclass(frozen=True, repr=False)
class Recipe:
    tenant: str
    library: str
    generation: str
    snapshot: str
    model: str
    dimension: int
    splitter: str
    preprocessing: str
    kind: str = "synthetic"

    @property
    def key(self):
        return digest(asdict(self))

    def compatible(self, other):
        keys = ("tenant", "library", "model", "dimension", "splitter", "preprocessing", "kind")
        return all(getattr(self, k) == getattr(other, k) for k in keys)


@dataclass(frozen=True, order=True, repr=False)
class Position:
    document: str
    version: str
    start: int
    end: int
    page: int | None
    checksum: str


def unit(row, dim):
    require(
        len(row) == dim
        and 1 <= dim <= 4096
        and all(type(x) in (int, float) and math.isfinite(x) for x in row)
    )
    scale = math.hypot(*row)
    require(math.isfinite(scale) and scale > 0)
    return tuple(v / scale for v in row)


def pack(row, dim):
    unit(row, dim)
    raw = struct.pack(f"<{dim}f", *row)
    unit(struct.unpack(f"<{dim}f", raw), dim)
    return base64.b64encode(raw).decode("ascii")


def unpack(value, dim):
    return struct.unpack(f"<{dim}f", base64.b64decode(value, validate=True))


class StreamIndex:
    """Single trusted writer in an isolated directory. Each new batch is one commit."""

    def __init__(self, root, recipe, source, provider, reserve, *, enabled=False):
        if enabled is not True:
            raise AccessDenied()
        require(
            type(recipe.dimension) is int
            and 1 <= recipe.dimension <= 4096
            and recipe.kind in ("synthetic", "learned")
            and re.fullmatch("[0-9a-f]{64}", recipe.model)
            and all(
                type(v) is str and 0 < len(v) <= 128
                for k, v in asdict(recipe).items()
                if k != "dimension"
            )
        )
        self.recipe = recipe
        self.source, self.provider, self.reserve = source, provider, reserve
        self.path = root / recipe.key
        self.failed = False
        self.check()
        self.path.mkdir(exist_ok=True)
        require(not self.path.is_symlink())

    def check(self):
        if self.failed:
            raise LimitReached()
        try:
            limit = self.reserve()
            require(type(limit) is int and limit in (1, 2, 4, 8))
        except BaseException:
            self.failed = True
            raise
        r = self.recipe
        require(self.provider.identity() == (r.kind, r.model, r.dimension))
        require(self.source.identity() == (r.tenant, r.library, r.snapshot))
        return limit

    def _positions(self):
        prev = None
        for p in self.source.positions():
            require(
                isinstance(p, Position)
                and 0 <= p.start < p.end <= p.start + 480
                and (p.page is None or type(p.page) is int and p.page > 0)
                and all(type(x) is str and 0 < len(x) <= 128 for x in (p.document, p.version))
                and re.fullmatch("[0-9a-f]{64}", p.checksum)
            )
            if prev:
                require(
                    p.document > prev.document
                    or (
                        prev.document == p.document
                        and prev.version == p.version
                        and prev.start < p.start
                    )
                )
            prev = p
            yield p

    def _records(self, complete=True):
        previous = self.recipe.key
        expected = 0
        count = 0
        while (path := self.path / f"{count}.batch").exists():
            require(not path.is_symlink() and path.stat().st_size <= 256 * 1024)
            try:
                entry = json.loads(path.read_bytes())
                require(
                    isinstance(entry, dict) and set(entry) == {"seal", "parent", "offset", "items"}
                )
                proof = entry.pop("seal")
            except (ValueError, RecursionError):
                raise InvalidIndex() from None
            require(
                digest(entry) == proof
                and entry["parent"] == previous
                and entry["offset"] == expected
                and 1 <= len(entry["items"]) <= 8
            )
            for obj, encoded in entry["items"]:
                unit(unpack(encoded, self.recipe.dimension), self.recipe.dimension)
                expected += 1
                yield Position(**obj), encoded
            previous = proof
            count += 1
        # Detect gaps before resuming. Ignore only unlinked temporary names.
        require(sum(1 for _ in self.path.glob("*.batch")) == count)
        end = self.path / "complete"
        if complete or end.exists():
            require(
                end.is_file()
                and not end.is_symlink()
                and end.stat().st_size == 64
                and end.read_text("ascii") == digest([previous, expected, count])
            )
        return count, expected, previous

    def _commit(self, target, raw, rows):
        with NamedTemporaryFile(dir=self.path, delete=False) as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        try:
            self.check()
            # Source owns the live lock or transactional equivalent through the link.
            with self.source.commit(self.recipe.snapshot, rows):
                os.link(f.name, target)
        finally:
            os.unlink(f.name)

    def build(self, batch=8, *, reuse=None, on_checkpoint=lambda _: None):
        require(type(batch) is int and batch in (1, 2, 4, 8))
        self.check()
        if reuse is not None:
            require(self.recipe.compatible(reuse.recipe) and reuse.path != self.path)
            # Verify the old chain before using any block. It never supplies plaintext.
            for _ in reuse._records():
                pass
        old = reuse._records() if reuse else iter(())
        stream = self._positions()
        history = self._records(False)
        while True:
            try:
                p, _ = next(history)
            except StopIteration as stopped:
                count, offset, parent = stopped.value
                break
            require(next(stream, None) == p and self.source.allowed(p))
            next(old, None)
        first = offset
        copied = 0
        while True:
            size = min(batch, self.check())
            positions = list(islice(stream, size))
            if not positions:
                require(offset > 0)
                if not (self.path / "complete").exists():
                    self._commit(
                        self.path / "complete", digest([parent, offset, count]).encode(), []
                    )
                self.check()
                return dict(prefix=first, reused=copied, total=offset, batches=count)
            require(not (self.path / "complete").exists())
            values = {}
            work = []
            for i, p in enumerate(positions):
                if not self.source.allowed(p):
                    raise AccessDenied()
                prior = next(old, None)
                if prior and prior[0] == p:
                    values[i] = prior[1]
                    copied += 1
                else:
                    chunk = self.source.read(p)
                    require(len(chunk) == p.end - p.start and digest(chunk) == p.checksum)
                    work.append((i, chunk))
            if work:
                self.check()
                if not all(self.source.allowed(p) for p in positions):
                    raise AccessDenied()
                reply = self.provider.encode(work)
                require([k for k, _ in reply] == [k for k, _ in work])
                for idx, row in reply:
                    values[idx] = pack(row, self.recipe.dimension)
                self.check()
            items = [[asdict(p), values[i]] for i, p in enumerate(positions)]
            entry = dict(parent=parent, offset=offset, items=items)
            parent = digest(entry)
            raw = json.dumps(dict(entry, seal=parent), separators=(",", ":")).encode()
            require(len(raw) <= 256 * 1024)
            self._commit(self.path / f"{count}.batch", raw, positions)
            offset += len(items)
            count += 1
            on_checkpoint(offset)

    def search(self, query, k):
        require(type(k) is int and 1 <= k <= 50)
        self.check()
        dim = self.recipe.dimension
        q = unit(unpack(pack(query, dim), dim), dim)

        def candidates():
            best = None
            for index, (p, vector) in enumerate(self._records()):
                if index % 8 == 0:
                    self.check()
                if not self.source.allowed(p):
                    continue
                if best and best[1].document != p.document:
                    yield best
                    best = None
                score = math.sumprod(q, unit(unpack(vector, dim), dim))
                if best is None or score > best[0]:
                    best = (score, p)
            if best:
                yield best

        matches = heapq.nsmallest(
            k, candidates(), key=lambda pair: (-pair[0], pair[1].document, pair[1].start)
        )
        self.check()
        if not all(self.source.allowed(p) for _, p in matches):
            raise AccessDenied()
        return matches
