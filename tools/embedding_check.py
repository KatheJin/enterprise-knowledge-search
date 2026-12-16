"""Windows-only offline qualification. Synthetic inputs in, aggregate JSON lines out."""

import ctypes
import json
import math
import os
import shutil
import sys
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic, perf_counter, process_time, sleep

MIB = 2**20
RESERVE = 2048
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
        available, peak, private = counters()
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
            self.failed = True

    def require(self, extra):
        start = monotonic()
        while True:
            free = self.sample()
            if self.failed or shutil.disk_usage(ROOT).free < 31 * 1024**3:
                raise ResourceError("Resource floor reached")
            if free >= RESERVE + extra:
                return
            elapsed = monotonic() - start
            if elapsed >= 600:
                raise ResourceError("Admission timeout")
            emit(
                "waiting",
                available_mib=int(free),
                required_mib=RESERVE + extra,
                elapsed_s=int(elapsed),
            )
            sleep(min(30, 600 - elapsed))

    def report(self):
        return dict(
            min_available_mib=round(self.minimum, 2),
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
        seconds=round(elapsed, 4),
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
            r.truncated or (not query and r.used_tokens != width) for r in output
        ):
            raise ValueError("Unexpected token counts")
        tokens += sum(r.used_tokens for r in output)
    emit(
        "query" if query else "documents",
        trial=trial,
        count=count,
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
    try:
        encoder.encode_query(" ")
    except EmbeddingError:
        pass
    else:
        raise ValueError("Blank query accepted")
    guard.require(0)
    emit("parity", max_absolute_delta=worst, **guard.report())


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("Network disabled for qualification")


def run(guard):
    guard.require(448)
    emit("admitted", available_mib=int(guard.sample()))
    before = perf_counter()
    from eks.bge_cpu import BgeCpu, Limits

    imported = perf_counter()
    encoder = BgeCpu.load(limits=Limits(batch=16))
    loaded = perf_counter()
    guard.require(0)
    emit(
        "load",
        import_ms=round((imported - before) * 1000, 3),
        load_ms=round((loaded - imported) * 1000, 3),
        **guard.report(),
    )
    guard.require(64)
    before = perf_counter()
    first = encoder.encode_query("tree tree")
    latency = perf_counter() - before
    guard.require(0)
    emit("first_query", ms=round(latency * 1000, 3), tokens=first.used_tokens, **guard.report())
    for trial in range(1, 4):
        measure(encoder, guard, 100, 4, 1, trial, query=True)
    verify(encoder, guard)
    for count, width in ((10, 32), (100, 32), (100, 128), (1000, 32)):
        for trial in range(1, 4):
            for batch in (1, 4, 8, 16):
                measure(encoder, guard, count, width, batch, trial)
    guard.require(0)


def main():
    if (
        sys.platform != "win32"
        or ctypes.sizeof(ctypes.c_void_p) != 8
        or sys.version_info[:2] != (3, 12)
    ):
        emit("unsupported", requires="Windows x64 Python 3.12")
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
    sampler.start()
    try:
        run(guard)
    except ResourceError as error:
        emit("stopped", cause=str(error), **guard.report())
        return 1
    except Exception as error:
        emit(
            "stopped",
            cause=type(error).__name__,
            hint="Check reserves, verified files and isolated lock.",
        )
        return 1
    finally:
        guard.stop.set()
        sampler.join()
    if guard.failed:
        emit("stopped", cause="resources")
        return 1
    emit("complete", **guard.report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
