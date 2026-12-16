"""Windows-only offline qualification. Synthetic inputs in, aggregate JSON lines out."""

import argparse
import ctypes
import json
import math
import os
import shutil
import sys
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic, perf_counter, process_time, sleep

from tools.embedding_record import BATCHES, DOCUMENTS, TRIALS, record

MIB = 2**20
RESERVE = 2048
LOAD_MIB = 448
ROOT = Path(__file__).resolve().parents[1]


class ResourceError(RuntimeError):
    pass


def emit(stage, **metrics):
    print(json.dumps({"stage": stage, **metrics}, allow_nan=False), flush=True)


def counters():
    """Win64 MEMORYSTATUSEX and PROCESS_MEMORY_COUNTERS_EX, in MiB."""
    status = ctypes.create_string_buffer(64)
    ctypes.c_uint32.from_buffer(status).value = 64
    info = ctypes.create_string_buffer(80)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(
        ctypes.byref(status)
    ) or not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(info), 80):
        raise RuntimeError("Memory counters unavailable")
    return (
        ctypes.c_uint64.from_buffer(status, 16).value / MIB,
        ctypes.c_size_t.from_buffer(info, 8).value / MIB,
        ctypes.c_size_t.from_buffer(info, 72).value / MIB,
    )


class Budget:
    """One caller. A sampling thread observes native work without running inference."""

    def __init__(self):
        self.stop = Event()
        self.lock = Lock()
        self.minimum = math.inf
        self.private = self.peak = 0.0
        self.failed = False

    def sample(self):
        try:
            available, peak, private = counters()
        except Exception:
            self.fail()
            raise ResourceError("Memory counters unavailable") from None
        with self.lock:
            self.minimum = min(available, self.minimum)
            self.peak = max(peak, self.peak)
            self.private = max(private, self.private)
            if available < RESERVE:
                self.failed = True
        return available

    def observe(self):
        try:
            while not self.stop.wait(0.05):
                self.sample()
        except Exception:
            self.fail()

    def fail(self):
        with self.lock:
            self.failed = True

    def check(self):
        with self.lock:
            if self.failed:
                raise ResourceError("Resource guard stopped")

    def require(self, extra):
        start = monotonic()
        while True:
            self.check()
            free = self.sample()
            try:
                disk_free = shutil.disk_usage(ROOT).free
            except OSError:
                self.fail()
                raise ResourceError("Disk counter unavailable") from None
            if disk_free < 31 * 1024**3:
                self.fail()
                raise ResourceError("Resource floor reached")
            self.check()
            if free >= RESERVE + extra:
                return free
            elapsed = monotonic() - start
            if elapsed >= 600:
                self.fail()
                raise ResourceError("Admission timeout")
            emit(
                "waiting",
                available_mib=int(free),
                required_mib=RESERVE + extra,
                elapsed_s=int(elapsed),
            )
            sleep(min(30, 600 - elapsed))

    def report(self):
        with self.lock:
            return dict(
                min_available_mib=round(self.minimum, 2) if math.isfinite(self.minimum) else None,
                peak_ws_mib=round(self.peak, 2),
                max_sampled_private_mib=round(self.private, 2),
            )


def summary(latencies, documents, tokens, cpu):
    elapsed = sum(latencies)
    ordered = sorted(latencies)
    percentiles = {
        f"p{p}_ms": round(ordered[math.ceil(len(ordered) * p / 100) - 1] * 1000, 3)
        for p in (50, 95, 99)
    }
    return dict(
        calls=len(ordered),
        seconds=elapsed,
        cpu_s=cpu,
        records_s=round(documents / elapsed, 2),
        tokens_s=round(tokens / elapsed, 2),
        cpu_cores=round(cpu / elapsed, 3),
        **percentiles,
    )


def measure(encoder, guard, count, width, batch, trial, *, query=False):
    timings = []
    cpu = tokens = 0
    for start in range(0, count, batch):
        n = min(batch, count - start)
        texts = tuple(
            ("river " if i % 2 else "tree ") * (width - 2) for i in range(start, start + n)
        )
        guard.require(128 if width > 64 else 64)
        cpu_start = process_time()
        before = perf_counter()
        output = (encoder.encode_query(texts[0]),) if query else encoder.encode_documents(texts)
        timings.append(perf_counter() - before)
        cpu += process_time() - cpu_start
        guard.require(0)
        if len(output) != n or any(
            r.truncated or r.used_tokens != (12 if query else width) for r in output
        ):
            raise ValueError("Unexpected token counts")
        tokens += sum(r.used_tokens for r in output)
    emit(
        "query" if query else "documents",
        trial=trial,
        count=count,
        width=12 if query else width,
        tokens=tokens,
        batch=batch,
        **summary(timings, count, tokens, cpu),
        **guard.report(),
    )


def verify(encoder, guard):
    import numpy as np

    from eks.embedding import EmbeddingError

    samples = ("green hills", "小さな森", "文档检查", "café 混合 🚲")
    worst = 0

    def check(value, reference):
        nonlocal worst
        if (
            value.shape != (384,)
            or value.dtype != np.float32
            or not np.isfinite(value).all()
            or abs(float(np.linalg.norm(value)) - 1) > 1e-6
        ):
            raise ValueError("Invalid output")
        worst = max(worst, float(np.max(np.abs(value - reference))))
        if worst > 2e-5:
            raise ValueError("Encoding drift")

    singles = []
    for s in samples:
        guard.require(64)
        singles.append(encoder.encode_documents([s])[0].vector)
    for size in (1, 4, 8, 16):
        guard.require(64)
        result = encoder.encode_documents((samples * 4)[:size])
        for i, r in enumerate(result):
            check(r.vector, singles[i % len(samples)])
    guard.require(64)
    q = encoder.encode_query(samples[0])
    guard.require(64)
    check(q.vector, encoder.encode_documents([encoder.profile.query_prefix + samples[0]])[0].vector)
    guard.require(64)
    check(q.vector, encoder.encode_query(samples[0]).vector)
    guard.require(128)
    long = encoder.encode_documents(["tree " * 600])[0]
    if not long.truncated or (long.used_tokens, long.original_tokens) != (512, 602):
        raise ValueError("Wrong truncation")
    guard.require(128)
    check(long.vector, encoder.encode_documents(["tree " * 510])[0].vector)
    for text in (" ", "\u200b", "\u0301", "\0", "\ufeff", "\1"):
        for encode, value in ((encoder.encode_query, text), (encoder.encode_documents, [text])):
            guard.require(64)
            try:
                encode(value)
            except EmbeddingError:
                continue
            raise ValueError("Missing body accepted")
    guard.require(0)
    emit("parity", max_absolute_delta=worst, **guard.report())


def verify_boundaries(encoder, guard):
    """Use the unchanged passage recipe as a reference for valid prefixed queries."""
    import numpy as np

    for text in ("green hills", "小さな森", "文档检查", "café 混合 🚲", "\u200btree\0\ufeff"):
        guard.require(64)
        query = encoder.encode_query(text)
        guard.require(64)
        passage = encoder.encode_documents([encoder.profile.query_prefix + text])[0]
        if query.used_tokens != passage.used_tokens or not np.allclose(
            query.vector, passage.vector, atol=2e-5, rtol=0
        ):
            raise ValueError("Query encoding drift")
    for limit in (502, 510):
        for extra in (0, 1):
            guard.require(128)
            text = "tree " * (limit + extra)
            result = (
                encoder.encode_query(text) if limit == 502 else encoder.encode_documents([text])[0]
            )
            if (result.original_tokens, result.used_tokens) != (512 + extra, 512):
                raise ValueError("Token boundary drift")
            if extra == 0:
                reference = result.vector
            elif not np.allclose(result.vector, reference, atol=2e-5, rtol=0):
                raise ValueError("Truncation drift")
    guard.require(0)


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("Network disabled for qualification")


def provider():
    from eks.bge_cpu import BgeCpu, Limits

    return BgeCpu, Limits(batch=16)


def run(guard, *, smoke=False):
    import_free = guard.require(LOAD_MIB)
    before = perf_counter()
    adapter, limits = provider()
    imported = perf_counter()
    # Importing the numerical stack can consume the previous cushion. Never
    # include a second admission wait in either of the cold-start timers.
    load_free = guard.require(LOAD_MIB)
    emit("admitted", import_available_mib=int(import_free), available_mib=int(load_free))
    guard.check()
    loading = perf_counter()
    encoder = adapter.load(limits=limits)
    loaded = perf_counter()
    guard.require(0)
    emit(
        "load",
        import_ms=round((imported - before) * 1000, 3),
        load_ms=round((loaded - loading) * 1000, 3),
        **guard.report(),
    )
    guard.require(64)
    before = perf_counter()
    first = encoder.encode_query("tree tree")
    latency = perf_counter() - before
    guard.require(0)
    emit("first_query", ms=round(latency * 1000, 3), tokens=first.used_tokens, **guard.report())
    if smoke:
        verify(encoder, guard)
        verify_boundaries(encoder, guard)
        return
    for trial in TRIALS:
        measure(encoder, guard, 100, 4, 1, trial, query=True)
    verify(encoder, guard)
    for count, width in DOCUMENTS:
        for trial in TRIALS:
            for batch in BATCHES:
                measure(encoder, guard, count, width, batch, trial)
    guard.require(0)


def qualify(*, smoke=False):
    if (
        sys.platform != "win32"
        or ctypes.sizeof(ctypes.c_void_p) != 8
        or sys.version_info[:2] != (3, 12)
    ):
        emit("stopped", cause="Requires Windows x64 Python 3.12")
        return 2
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TOKENIZERS_PARALLELISM="false",
        RAYON_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
    )
    sys.addaudithook(offline)
    guard = Budget()
    sampler = Thread(target=guard.observe, daemon=True)
    try:
        sampler.start()
        run(guard, smoke=smoke)
    except ResourceError as error:
        emit("stopped", cause=str(error), **guard.report())
        return 1
    except (KeyboardInterrupt, Exception) as error:
        emit(
            "stopped",
            cause=type(error).__name__,
            hint="Check reserves, verified files and isolated lock.",
        )
        return 1
    finally:
        guard.stop.set()
        if sampler.ident is not None:
            sampler.join()
    if guard.failed:
        emit("stopped", cause="resources")
        return 1
    emit("smoke_complete" if smoke else "complete", **guard.report())
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--smoke", action="store_true", help="Check parity without timed trials")
    modes.add_argument("--record", action="store_true", help="Save a private aggregate run")
    args = parser.parse_args()
    if args.record:
        return record(qualify)
    return qualify(smoke=args.smoke)


if __name__ == "__main__":
    raise SystemExit(main())
