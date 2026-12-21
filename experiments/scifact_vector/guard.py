"""One Windows process. Keep the observer independent of foreground checks."""

import math
import shutil
from contextlib import contextmanager
from threading import Event, RLock, Thread
from time import monotonic, sleep

from tools.embedding_check import MIB, RESERVE, Budget, counters

from .protocol import ROOT, require

# Estimated incremental MiB, including retained allocations.
PYTHON, INPUT, LOAD, WORKSPACE, MATRIX, EXACT, RECORDS = 128, 160, 448, 640, 8, 96, 64
INFERENCE = WORKSPACE + MATRIX + EXACT + RECORDS
IMPORT = LOAD + INFERENCE
READ = INPUT + IMPORT
START = max(4352, RESERVE + math.ceil((PYTHON + READ) * 1.3))
FLOOR = max(31 * 1024, 30 * 1024 + RECORDS)
WINDOW, WAIT, STALE = 31, 600, 2


def disk_mib():
    # Fixed paths share a drive. Reparse points (including mounted volumes) are forbidden.
    return min(shutil.disk_usage(path).free for path in (ROOT, ROOT.parent)) // MIB


class Guard(Budget):
    def __init__(self, *, memory=counters, disk=disk_mib, clock=monotonic, pause=sleep):
        super().__init__()
        self.lock = RLock()
        self.memory, self.disk, self.clock, self.pause = memory, disk, clock, pause
        self.ready = Event()
        self.worker = Thread(target=self.observe, daemon=True)
        self.beat = None
        self.exited = False
        self.samples = self.ticks = self.dips = 0
        self.disk_min = math.inf
        self.overlap_min = math.inf
        self.waited = 0.0
        self.window = []
        self.admitted = None
        self.initial = None

    def ensure(self, condition):
        if not condition:
            self.fail()
        self.check()

    def fresh(self, now):
        self.ensure(
            not self.stop.is_set()
            and self.worker.is_alive()
            and self.beat is not None
            and 0 <= now - self.beat <= STALE
        )

    def sample(self, *, monitor=False, closing=False):
        try:
            self.check()
            before = self.clock()
            available, peak, private = self.memory()
            disk = self.disk()
            with self.lock:
                now = self.clock()
                self.ensure(0 <= now - before <= STALE and type(disk) is int and disk >= FLOOR)
                self.ensure(
                    all(
                        type(n) in (int, float) and math.isfinite(n) and n > 0
                        for n in (available, peak, private)
                    )
                )
                if self.beat is not None:
                    self.ensure(0 <= now - self.beat <= STALE)
                if closing:
                    self.ensure(self.exited and self.stop.is_set() and not self.worker.is_alive())
                    self.ensure(available >= RESERVE)
                    return int(available)
                if monitor:
                    self.beat = now
                    self.ticks += 1
                    self.overlap_min = min(self.overlap_min, int(available))
                else:
                    self.fresh(now)
                self.samples += 1
                self.peak = max(self.peak, math.ceil(peak))
                self.private = max(self.private, math.ceil(private))
                self.disk_min = min(self.disk_min, disk)
                self.minimum = min(self.minimum, int(available))
                self.dips += int(available < START)
                self.ensure(available >= RESERVE)
                return int(available)
        except BaseException:
            self.fail()
            raise

    def observe(self):
        try:
            while True:
                self.sample(monitor=True)
                self.ready.set()
                if self.stop.wait(0.05):
                    self.exited = True
                    return
        except BaseException:
            self.fail()
            self.ready.set()

    def __enter__(self):
        try:
            self.worker.start()
            self.ensure(self.ready.wait(STALE))
            self.admit()
            return self
        except BaseException:
            self.fail()
            self.shutdown()
            raise

    def shutdown(self):
        self.stop.set()
        if self.worker.ident is not None:
            self.worker.join(STALE)
        if self.worker.is_alive() or not self.exited:
            self.fail()

    def __exit__(self, kind, exc, tb):
        try:
            if kind is not None:
                self.fail()
            else:
                self.require(0)
                self.fresh(self.clock())
        finally:
            self.shutdown()
        if kind is None:
            self.check()

    def extrema(self):
        with self.lock:
            return dict(
                samples=self.samples,
                ticks=self.ticks,
                min_available_mib=self.minimum,
                min_disk_mib=self.disk_min,
                peak_ws_mib=self.peak,
                max_private_mib=self.private,
            )

    @contextmanager
    def _decision(self):
        """One foreground caller. Include every observer publication up to the decision."""
        with self.lock:
            self.overlap_min = math.inf
            before = self.clock()
        value = self.sample()  # Both counters run unlocked, including slow disk I/O.
        with self.lock:
            now = self.clock()
            self.ensure(0 <= now - before <= STALE)
            self.fresh(now)
            # Only update admission state under this lock. Never sleep or run work here.
            yield min(value, self.overlap_min), now

    def admit(self):
        start = self.clock()
        dips = self.dips
        while True:
            with self._decision() as (value, now):
                elapsed = now - start
                self.ensure(0 <= elapsed <= WAIT)
                if dips != self.dips:
                    self.window.clear()
                    dips = self.dips
                if value >= START:
                    if len(self.window) == WINDOW:
                        self.admitted = value
                        self.waited = elapsed
                        self.initial = self.extrema()
                        return
                    self.window.append(value)
                    if len(self.window) == WINDOW:
                        continue  # fresh confirmation, independent of the last scheduled sample
            self.pause(min(1, WAIT - elapsed))
            self.ensure(self.clock() - start < WAIT)

    def require(self, extra):
        threshold = RESERVE + max(128, math.ceil(1.3 * extra)) if extra else RESERVE
        start = self.clock()
        waiting = False
        while True:
            with self._decision() as (value, now):
                elapsed = now - start
                if waiting:
                    self.ensure(0 <= elapsed and self.waited + elapsed <= WAIT)
                if value >= threshold:
                    if waiting:
                        self.waited += elapsed
                    return value
                waiting = True
                remaining = WAIT - self.waited - elapsed
                self.ensure(remaining > 0)
            self.pause(min(1, remaining))

    def evidence(self):
        self.ensure(self.exited and self.stop.is_set() and not self.worker.is_alive())
        return dict(
            window=self.window,
            admitted=self.admitted,
            initial=self.initial,
            stopped=True,
            **self.extrema(),
        )


def resources(data, calls, measured_ns):
    """Validate private observations. Expose extrema and counts only."""
    keys = {
        "samples",
        "ticks",
        "min_available_mib",
        "min_disk_mib",
        "peak_ws_mib",
        "max_private_mib",
    }
    require(
        type(data) is dict and data.keys() == keys | {"window", "stopped", "initial", "admitted"}
    )
    initial = data["initial"]
    require(type(initial) is dict and initial.keys() == keys)
    require(
        data["stopped"] is True and type(data["window"]) is list and len(data["window"]) == WINDOW
    )
    readings = data["window"] + [data["admitted"]]
    values = [*readings, *initial.values(), *(data[k] for k in keys)]
    require(all(type(x) is int and 0 < x < 2**53 for x in values))
    minimum = min(readings)
    require(
        minimum >= START
        and RESERVE <= data["min_available_mib"] <= initial["min_available_mib"] <= minimum
    )
    require(FLOOR <= data["min_disk_mib"] <= initial["min_disk_mib"])
    for key in ("peak_ws_mib", "max_private_mib", "ticks"):
        require(data[key] >= initial[key])
    foreground = initial["samples"] - initial["ticks"]
    require(initial["ticks"] * STALE >= WINDOW - 1 and foreground >= WINDOW + 1)
    require(data["samples"] - data["ticks"] >= foreground + 2 * calls)
    # The last interval may end before another tick. Compare integer nanoseconds.
    intervals = data["ticks"] - initial["ticks"] + 1
    require(type(measured_ns) is int and 0 < measured_ns <= intervals * STALE * 1_000_000_000)
    return dict(
        stability_min_mib=minimum, admitted=data["admitted"], **{k: data[k] for k in sorted(keys)}
    )
