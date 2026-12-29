"""Compare sampler and worker progress on generated work. No inference or model files."""

import json
import multiprocessing
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from shutil import disk_usage

FRESH = 2.0
FLOOR = 2048
TICK = 0.05


def available():
    if os.name == "nt":
        from tools.ingest_resources import windows_memory

        return windows_memory() // 2**20
    fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    return int(fields["MemAvailable"].split()[0]) // 1024


@dataclass
class Watch:
    external: float
    internal: float
    progress: float
    deadline: float
    failure: str = ""

    def stop(self, reason):
        self.failure = self.failure or reason

    def observe(self, now, memory):
        if memory < FLOOR:
            self.stop("memory")
        if now - self.external > FRESH:
            self.stop("observer_gap")
        if now - self.internal > FRESH:
            self.stop("sampler_gap")
        if now - self.progress > FRESH:
            self.stop("no_progress")
        if now > self.deadline:
            self.stop("timeout")
        self.external = now


def workload(channel, ending, case, prewarm=False):
    lock = threading.Lock()
    done = threading.Event()
    sampled = threading.Event()

    def send(kind):
        with lock:
            channel.send((kind, time.monotonic()))

    def sample():
        try:
            while not done.is_set():
                if available() < FLOOR:
                    send("memory")
                    return
                send("sample")
                sampled.set()
                if case == "lost":
                    send("monitor_exit")
                    return
                if case == "slow":
                    # Stay stalled until the observer responds or the bounded work ends.
                    done.wait()
                    return
                done.wait(TICK)
        except Exception:
            send("sample_error")

    if prewarm and available() < FLOOR:
        send("memory")
        channel.close()
        return
    worker = threading.Thread(target=sample, daemon=True)
    startup = time.monotonic()
    send("ready")
    worker.start()
    try:
        while not sampled.wait(TICK):
            if ending.is_set() or not worker.is_alive():
                return
            if time.monotonic() - startup > FRESH:
                send("sampler_gap")
                return
        start = time.monotonic()
        if ending.is_set() or not worker.is_alive():
            return
        if start - startup > FRESH:
            send("sampler_gap")
            return
        send("work")
        if case.startswith("service_"):
            from experiments.workbench.service_faults import exercise

            reason = exercise(case, ending, lambda: send("work"))
            if reason:
                send(reason)
            elif worker.is_alive() and not ending.is_set():
                send("verified")
            else:
                send("monitor_exit")
            return
        while time.monotonic() - start < FRESH + 0.4 and not ending.wait(TICK):
            if not worker.is_alive():
                send("monitor_exit")
                return
            if case == "paused":
                continue
            sum(i * i for i in range(500))
            send("work")
    finally:
        done.set()
        worker.join(timeout=1)
        send("monitor_exit" if worker.is_alive() else "done")
        channel.close()


def compare(case="normal", *, prewarm=False):
    from experiments.workbench.service_faults import FAULTS

    if case not in ("normal", "paused", "slow", "lost", "cancel") and case not in FAULTS:
        raise ValueError
    initial = available()
    if initial < FLOOR + 256 or os.name == "nt" and disk_usage(".").free < 31 * 2**30:
        raise RuntimeError("Insufficient reserve")
    ctx = multiprocessing.get_context("spawn")
    ending = ctx.Event()
    rx, tx = ctx.Pipe(duplex=False)
    child = ctx.Process(target=workload, args=(tx, ending, case, prewarm))
    child.start()
    tx.close()
    start = time.monotonic()
    state = Watch(start, start, start, start + 10)
    inner = outer = work = 0
    first_sample = None
    peak = [0.0, 0.0, 0.0]
    minimum = initial
    ready = done = verified = False
    try:
        while not done and not state.failure:
            if rx.poll(TICK):
                try:
                    kind, at = rx.recv()
                except EOFError:
                    state.stop("worker_exit")
                    break
                if kind == "ready":
                    ready = True
                elif kind == "sample":
                    if not inner:
                        first_sample = round(1000 * (at - start))
                    inner += 1
                    peak[1] = max(peak[1], at - state.internal)
                    if at - state.internal > FRESH:
                        state.stop("sampler_gap")
                    state.internal = at
                elif kind == "work":
                    work += 1
                    peak[2] = max(peak[2], at - state.progress)
                    if at - state.progress > FRESH:
                        state.stop("no_progress")
                    state.progress = at
                elif kind == "verified":
                    verified = True
                elif kind == "done":
                    done = True
                else:
                    state.stop(kind)
            memory = available()
            minimum = min(minimum, memory)
            now = time.monotonic()
            outer += 1
            for i, t in enumerate([state.external, state.internal, state.progress]):
                peak[i] = max(peak[i], now - t)
            state.observe(now, memory)
            if case == "cancel" and ready:
                state.stop("cancelled")
            if case == "service_cancel" and work >= 2:
                state.stop("cancelled")
    except Exception:
        state.stop("observer_error")
    finally:
        ending.set()
        child.join(timeout=3)
        if child.is_alive():
            state.stop("cleanup_timeout")
            child.terminate()
            child.join(timeout=2)
        rx.close()
    clean = not child.is_alive() and child.exitcode == 0
    if case in FAULTS and not verified:
        state.stop("unverified")
    if not clean or not (done and ready and inner and work):
        state.stop("incomplete")
    return dict(
        case=case,
        accepted=not state.failure,
        reason=state.failure,
        clean=clean,
        delivered=verified and clean and not state.failure,
        external=outer,
        internal=inner,
        progress=work,
        first_sample_ms=first_sample,
        max_gap_ms=[round(1000 * t) for t in peak],
        elapsed_ms=round(1000 * (time.monotonic() - start)),
        available_min_mib=minimum,
    )


if __name__ == "__main__":
    for scenario in ("normal", "paused", "slow", "lost", "cancel"):
        result = compare(scenario)
        print(json.dumps(result))
        if not result["clean"] or result["reason"] in (
            "memory",
            "observer_gap",
            "observer_error",
            "sample_error",
        ):
            raise SystemExit(1)
