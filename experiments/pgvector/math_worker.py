"""One-way, generated numerical data only. No credentials, DB or inference imports."""

import hashlib
import json
import os
import struct
import sys
from pathlib import Path


def main():
    for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS"):
        os.environ[key] = "1"
    import numpy as np

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from eks.embedding import cosine_distance

    if np.__version__ != "2.5.5":
        raise ValueError
    rng = np.random.Generator(np.random.PCG64(20261216))

    def draw(n):
        x = rng.standard_normal((n, 384), dtype=np.float64)
        return np.ascontiguousarray(x / np.linalg.norm(x, axis=1, keepdims=True), dtype="<f4")

    docs, queries = draw(1000), draw(100)

    def fingerprint(x):
        return hashlib.sha256(struct.pack("!II", *x.shape) + x.tobytes()).hexdigest()

    print(json.dumps([fingerprint(a) for a in (docs, queries, docs[:100])]), flush=True)
    if sys.argv[1:] == ["--digest"]:
        return
    # Additional probes use a separate basis fixture. Never serialize credentials.
    e = np.eye(2, 384)
    edge = [e[0]] * 60 + [e[1]] * 60 + [-e[0]] * 60
    for delta in (1e-6, 2e-5):
        for sign in (1, -1):
            x = e[1] + sign * delta * e[0]
            edge.append(x / np.linalg.norm(x))
    probes = np.asarray(edge, dtype="<f4")
    checksum = hashlib.sha256()

    def send(block):
        checksum.update(block)
        sys.stdout.buffer.write(block)

    for matrix, qs in ((docs, queries), (probes, probes[:1])):
        for x in (matrix, qs):
            for i in range(0, len(x), 32):
                send(x[i : i + 32].tobytes())
        for q in qs:
            send(cosine_distance(q, matrix).astype("<f8").tobytes())
    sys.stdout.buffer.write(checksum.digest())


if __name__ == "__main__":
    main()
