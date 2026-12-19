"""Freeze independent generated inputs. Bounded records, no protocol for sending data to the worker."""

import hashlib
import io
import json
import math
import os
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

from .contract import ROW, encode, require, wire
from .session import HERE, current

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


MAX_OUTPUT = 3 * 1024**2


def collect(proc, check, deadline):
    """Supervise this child's pipe and exit under one deadline, including on Windows."""
    done = threading.Event()
    output = []

    def reader():
        try:
            output.append(proc.stdout.read(MAX_OUTPUT + 1))
        except OSError:
            pass
        finally:
            done.set()

    thread = threading.Thread(target=reader, daemon=True)
    try:
        thread.start()
        while True:
            check()
            left = deadline - time.monotonic()
            require(left > 0, "worker_timeout")
            if done.wait(min(0.1, left)):
                require(output and 0 < len(output[0]) <= MAX_OUTPUT, "worker_size")
                if proc.poll() is not None:
                    require(proc.returncode == 0, "worker_exit")
                    return output[0]
                time.sleep(min(0.02, left))
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
        if thread.ident is not None:
            thread.join(timeout=2)
        require(not thread.is_alive() and proc.returncode is not None, "worker_reap")
        proc.stdout.close()


def decode(payload):
    stream = io.BytesIO(payload)
    require(json.loads(stream.readline(512)) == FINGERPRINTS, "math_pin")
    require(hashlib.sha256(payload[stream.tell() : -32]).digest() == payload[-32:], "worker_digest")
    normal, queries = receive(stream, 1000, 100)
    edge, _ = receive(stream, 184, 1)
    require(len(stream.read()) == 32, "worker_frame")
    for data in (normal, edge):
        require(
            all(math.isfinite(x) and 0 <= x <= 2 for row in data.distances for x in row),
            "worker_scores",
        )
    for rows, expected in zip((normal.docs, queries, normal.docs[:100]), FINGERPRINTS, strict=True):
        data = struct.pack("!II", len(rows), 384) + b"".join(rows)
        require(hashlib.sha256(data).hexdigest() == expected, "fixture_digest")
    return normal, edge


def generate(check, *, digest_only=False):
    check()
    deadline = time.monotonic() + 30
    env = {
        k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "TEMP", "TMP", "WINDIR"}
    }
    if sys.platform == "linux":
        env = {}
    args = [current().worker(), "-I", HERE / "math_worker.py"]
    if digest_only:
        args.append("--digest")
    proc = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    payload = collect(proc, check, deadline)
    if digest_only:
        require(len(payload) <= 512 and json.loads(payload) == FINGERPRINTS, "math_pin")
        result = None
    else:
        result = decode(payload)
    check()
    require(time.monotonic() < deadline, "worker_timeout")
    return result
