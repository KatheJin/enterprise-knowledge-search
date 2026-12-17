"""Freeze independent generated inputs. Bounded records, no protocol for sending data to the worker."""

import hashlib
import json
import os
import struct
import subprocess
from dataclasses import dataclass

from .contract import ROW, encode, require, wire
from .host import HERE, ROOT

FINGERPRINTS = [
    "5b9ab5440fc03da13652391ef5479dd5e04916080fe12cea0ffa70e0fd612178",
    "b00790e8eab4b2feb7205fcd6345ee03128e5f8c41f121a4919fe7c87dd80647",
    "92606483379a090e83f9ad8cf6840fd3d3f673fe9631b1fbf92c3648747540da",
]


@dataclass(repr=False)
class Data:
    docs: list
    queries: list
    distances: list

    def checksum(self, fixture):
        digest = hashlib.sha256()
        for d in sorted(fixture.members - fixture.deleted):
            digest.update(struct.pack("!ii", d, fixture.versions[d]))
            digest.update(wire(self.docs[d - 1]))
        return digest.digest()


def receive(stream, n, q):
    def read(count):
        data = stream.read(count)
        require(len(data) == count, "short_worker_output")
        return data

    docs = [read(ROW.size) for _ in range(n)]
    queries = [read(ROW.size) for _ in range(q)]
    scores = [struct.unpack(f"<{n}d", read(8 * n)) for _ in range(q)]
    return Data(docs, [encode(row) for row in queries], scores), queries


def generate():
    env = {
        k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "TEMP", "TMP", "WINDIR"}
    }
    with subprocess.Popen(
        [ROOT / ".venv-embedding" / "Scripts" / "python.exe", "-I", HERE / "math_worker.py"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
    ) as proc:
        stream = proc.stdout
        require(json.loads(stream.readline(512)) == FINGERPRINTS, "math_pin")
        normal, queries = receive(stream, 1000, 100)
        edge, _ = receive(stream, 184, 1)
        require(not stream.read(1) and proc.wait(timeout=10) == 0, "worker")
    for rows, expected in zip((normal.docs, queries, normal.docs[:100]), FINGERPRINTS, strict=True):
        data = struct.pack("!II", len(rows), 384) + b"".join(rows)
        require(hashlib.sha256(data).hexdigest() == expected, "fixture_digest")
    return normal, edge
