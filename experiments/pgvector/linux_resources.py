"""Hosted Linux policy v1. No application imports before the disk baseline."""

import copy
import os
import re
import threading
import time
from pathlib import Path

from .contract import require
from .session import ROOT, current

MIB = 1024**2
GIB = 1024**3
SECOND = 10**9
TTL = 12 * SECOND
CG = Path("/sys/fs/cgroup")
PROC = Path("/proc")
POLICY = "linux-ci-v1"
CAPACITY_SAMPLES = ("m0", "estimate", "enter", "precheck", "preflight")


def uint(value):
    require(type(value) is int and value >= 0, "counter")
    return value


def keys(obj, names):
    require(type(obj) is dict and set(obj) == set(names.split()), "metrics")


def read(path):
    return path.read_text(encoding="ascii").strip()


def values(path):
    return dict(re.findall(r"(?m)^(\w+):?[ \t]+(\d+)", read(path)))


def group(pid):
    path = read(PROC / str(pid) / "cgroup")
    require(re.fullmatch(r"0::/[^\n]*", path) and ".." not in path, "cgroup_v2")
    require(not path.startswith("0:://"), "cgroup_path")
    return CG / path[4:]


def host_memory():
    available = int(values(PROC / "meminfo")["MemAvailable"])
    node = group("self")
    levels = []
    # The v2 hierarchy root has no memory.max. Never silently skip a child.
    while node != CG:
        limit = read(node / "memory.max")
        levels.append([limit if limit == "max" else int(limit), int(read(node / "memory.current"))])
        node = node.parent
    return available, levels


def effective(available_kib, levels):
    amounts = [uint(available_kib) * 1024]
    require(type(levels) is list, "cgroup_chain")
    for level in levels:
        require(type(level) is list and len(level) == 2, "cgroup_level")
        limit, used = level
        uint(used)
        if limit != "max":
            amounts.append(uint(limit) - used)
    return min(amounts) // MIB


def charge(pid, cid):
    path = group(pid)
    require(path.name in (cid, "docker-" + cid + ".scope"), "container_group")
    events = values(path / "memory.events")
    current_bytes = int(read(path / "memory.current"))
    quota, period = read(path / "cpu.max").split()
    try:
        peak = int(read(path / "memory.peak"))
    except FileNotFoundError:
        peak = None
    return dict(
        limit=int(read(path / "memory.max")),
        swap_limit=int(read(path / "memory.swap.max")),
        pids=int(read(path / "pids.max")),
        quota=int(quota),
        period=int(period),
        cpu=int(values(path / "cpu.stat")["usage_usec"]),
        peak=peak,
        current=current_bytes,
        swap=int(read(path / "memory.swap.current")),
        oom=int(events["oom"]),
        killed=int(events["oom_kill"]),
    )


def disks():
    mounts, free = {}, {}
    for name, path in (
        ("workspace", ROOT),
        ("temp", current().root),
        ("docker", Path("/var/lib/docker")),
    ):
        device = str(path.stat().st_dev)
        mounts[name] = device
        if device not in free:
            info = os.statvfs(path)
            free[device] = info.f_bavail * info.f_frsize
    return mounts, free


def measure(mode, engine, db):
    start = time.monotonic_ns()
    capacity = engine() if mode in CAPACITY_SAMPLES else None
    container = charge(*db) if db else None
    mounts, free = disks()
    vm = values(PROC / "vmstat")
    available, levels = host_memory()
    end = time.monotonic_ns()
    require(end - start < TTL, "sample_timeout")
    return dict(
        mode=mode,
        ns=end,
        mounts=mounts,
        free=free,
        available_kib=available,
        levels=levels,
        docker=capacity,
        db=container,
        oom=int(vm["oom_kill"]),
        swap_in=int(vm["pswpin"]),
        swap_out=int(vm["pswpout"]),
    )


def margin(byte_count):
    return (13 * byte_count + 10 * MIB - 1) // (10 * MIB)


class Ledger:
    """The sampler and the independent audit apply the same rules to raw observations."""

    def __init__(self, *, preflight=False):
        self.preflight = preflight
        self.last = self.m0 = self.db = self.stable_at = None
        self.count = self.streak = self.peak = 0
        self.mode = "prepare"

    def add(self, row):
        keys(row, "mode ns mounts free available_kib levels docker db oom swap_in swap_out")
        t = uint(row["ns"])
        mode, free, mounts = row["mode"], row["free"], row["mounts"]
        keys(mounts, "workspace temp docker")
        require(all(type(x) is str and x.isdecimal() for x in mounts.values()), "devices")
        require(type(free) is dict and set(free) == set(mounts.values()), "filesystems")
        avail = effective(row["available_kib"], row["levels"])
        require(avail >= 2048, "runtime_memory")
        for key in ("oom", "swap_in", "swap_out"):
            uint(row[key])
        if self.last is None:
            require(mode == "prepare" and min(free.values()) >= 8 * GIB, "initial_disk")
            self.mounts = mounts
            self.initial = free
            self.low = free.copy()
        else:
            old = self.last
            require(0 < t - old["ns"] < TTL and self.mounts == mounts, "stale_or_mount")
            require([p[0] for p in old["levels"]] == [p[0] for p in row["levels"]], "host_limits")
            require(row["oom"] == old["oom"], "host_oom")
            require(all(row[k] >= old[k] for k in ("swap_in", "swap_out")), "counter_reset")
            paging = any(row[k] > old[k] for k in ("swap_in", "swap_out"))
            self.streak = self.streak + 1 if paging else 0
            require(self.streak < 3, "paging")
        for dev, val in free.items():
            self.low[dev] = min(self.low[dev], uint(val))
        self.growth = sum(self.initial[d] - self.low[d] for d in free)
        require(min(free.values()) >= 4 * GIB and self.growth <= 4 * GIB, "disk_runtime")
        if self.preflight:
            require(mode in ("prepare", "precheck", "stable", "preflight"), "preflight_only")
        else:
            require(mode != "preflight", "qualification_only")
        if mode == "precheck":
            require(self.mode == "prepare" and avail >= 4352, "precheck")
        elif mode == "preflight":
            require(
                self.mode in ("stable", "preflight") and self.count == 31 and avail >= 4352,
                "final_preflight",
            )
        elif mode == "stable":
            require(self.mode in ("prepare", "stable") and avail >= 4352, "stability")
            if self.count:
                require(SECOND <= t - self.stable_at <= 3 * SECOND, "cadence")
            self.count += 1
            self.stable_at = t
        elif mode in ("ready", "m0"):
            require(
                self.mode in ("stable", "ready") and self.count == 31 and avail >= 4352, "admission"
            )
        elif mode == "prepare":
            require(self.mode == "prepare", "baseline_reset")
        else:
            require(self.m0 is not None, "missing_m0")
            self.high = max(self.high, avail)
            self.minimum = min(self.minimum, avail)
            require(mode in ("boot", "active", "estimate", "enter"), "phase")
        if mode == "m0":
            self.m0 = self.high = self.minimum = avail
        self.headroom = None
        if mode in CAPACITY_SAMPLES:
            capacity = row["docker"]
            keys(capacity, "total_bytes used_bytes")
            self.headroom = (uint(capacity["total_bytes"]) - uint(capacity["used_bytes"])) // MIB
            require(self.headroom >= 1536, "docker_headroom")
        else:
            require(row["docker"] is None, "docker_measurement")
        db = row["db"]
        if mode in ("active", "estimate", "enter"):
            keys(db, "limit swap_limit pids quota period cpu peak current swap oom killed")
            for key, v in db.items():
                if key != "peak" or v is not None:
                    uint(v)
            require(
                db["quota"] == db["period"] > 0
                and db["limit"] == 512 * MIB
                and db["pids"] == 64
                and db["swap_limit"] == 0,
                "cgroup_limits",
            )
            require(not (db["oom"] or db["killed"] or db["swap"]), "container_pressure")
            peak = db["peak"]
            if self.db is not None:
                require(
                    db["cpu"] >= self.db["cpu"]
                    and (
                        (peak is None and self.db["peak"] is None)
                        or (
                            peak is not None
                            and self.db["peak"] is not None
                            and peak >= self.db["peak"]
                        )
                    ),
                    "container_reset",
                )
            require(
                0 < db["current"] <= (peak if peak is not None else 512 * MIB) <= 512 * MIB,
                "charge",
            )
            self.peak = max(self.peak, peak or db["current"])
            self.db = db
        else:
            require(db is None and self.db is None, "missing_charge")
        self.mode = "prepare" if mode == "precheck" else mode
        self.last, self.available = row, avail

    def budget(self, delta):
        require(self.mode in ("estimate", "enter"), "budget_sample")
        g = max(8 * MIB, 20 * uint(delta))
        b = max(2100, margin((self.high - self.minimum) * MIB))
        extra = 32 + margin(g)
        cap = margin(self.peak + g)
        future = margin(g + 128 * MIB) * MIB
        remaining = self.last["free"][self.mounts["docker"]] - future
        allowed = (
            min(self.m0 - b, self.available) >= 2048 + extra
            and cap <= 512
            and remaining >= 4 * GIB
            and self.growth + future <= 4 * GIB
        )
        return dict(
            mode=self.mode,
            m0_mib=self.m0,
            min_mib=self.minimum,
            max_mib=self.high,
            live_mib=self.available,
            headroom_mib=self.headroom,
            peak_bytes=self.peak,
            source="sampled" if self.db["peak"] is None else "memory.peak",
            relation_delta_bytes=delta,
            g_bytes=g,
            b_mib=b,
            e_mib=extra,
            cap_mib=cap,
            projected_mib=self.m0 - b,
            growth_bytes=self.growth,
            additional_bytes=future,
            disk_left_bytes=remaining,
            allowed=allowed,
        )


def replay(rows):
    ledger = Ledger()
    for row in rows:
        ledger.add(row)
    return ledger


class Guard:
    """One job, one in-memory baseline. No resume or baseline replacement."""

    def __init__(self, engine, *, preflight=False):
        self.engine = engine
        self.db = self.split = self.decision = None
        self.rows = []
        self.ledger = Ledger(preflight=preflight)
        self.lock = threading.RLock()
        self.failed = threading.Event()
        self.stop = threading.Event()
        self.thread = None
        self.mode = "prepare"

    def _fresh(self):
        # Called under the sampling lock, including the first and final observations.
        if (
            self.failed.is_set()
            or not self.rows
            or not 0 <= time.monotonic_ns() - self.rows[-1]["ns"] < TTL
        ):
            self.failed.set()
            require(False, "stale_or_failed")

    def check(self):
        """Foreground operations also require the sampler to be running."""
        with self.lock:
            if self.stop.is_set() or self.thread is None or not self.thread.is_alive():
                self.failed.set()
            self._fresh()

    def _take(self, mode):
        try:
            if self.rows:
                self._fresh()
            row = measure(mode, self.engine, self.db)
            self.ledger.add(row)
            self.rows.append(row)
            self._fresh()
        except BaseException:
            self.failed.set()
            raise

    def _foreground(self, mode):
        # Only startup, the sampler itself and the final observation use _take directly.
        self.check()
        self._take(mode)
        self.check()

    def _stability(self):
        for i in range(31):
            if i:
                time.sleep(1)
            self._foreground("stable")

    def before_install(self):
        with self.lock:
            self._foreground("precheck")

    def finish_preflight(self):
        with self.lock:
            require(
                self.ledger.preflight and any(r["mode"] == "precheck" for r in self.rows),
                "precheck",
            )
            self._stability()
            self._foreground("preflight")
            self.mode = "preflight"

    def admit(self, before_m0=None):
        with self.lock:
            self._stability()
            self.mode = "ready"
        # Keep sampling during remote approval and stopped-instance inspection.
        if before_m0 is not None:
            before_m0()
        with self.lock:
            self._foreground("m0")
            self.mode = "boot"

    def attach(self, pid, cid):
        with self.lock:
            require(self.mode == "boot" and self.db is None, "attach")
            self._foreground("boot")
            self.db = (pid, cid)
            self.mode = "active"
            self._foreground("active")

    def checkpoint_snapshot(self):
        with self.lock:
            self._foreground("estimate")
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            self._fresh()
            return self.rows[:], self.rows[self.split :], self.failed.is_set()

    def estimate(self, rows, growth):
        return replay(rows).budget(growth)

    def enter_b(self, growth):
        with self.lock:
            try:
                require(
                    self.split is None and any(r["mode"] == "estimate" for r in self.rows),
                    "stage_replay",
                )
                self._foreground("enter")
                decision = self.ledger.budget(growth)
                total, stage, _ = self.snapshot()
                self.check()
                self.decision = decision
                require(decision["allowed"], "stage_b_budget")
                self.split = len(self.rows)
                return total, stage, self.decision
            except BaseException:
                self.failed.set()
                raise

    def loop(self):
        try:
            while not self.stop.wait(1):
                with self.lock:
                    if not self.stop.is_set():
                        self._take(self.mode)
        except BaseException:
            self.failed.set()

    def __enter__(self):
        from contextvars import copy_context

        with self.lock:
            self._take("prepare")
        self.baseline = copy.deepcopy(self.rows[0])
        self.thread = threading.Thread(target=copy_context().run, args=(self.loop,), daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(15)
        require(not self.thread.is_alive(), "sampler_exit")
        if exc[0] is None:
            with self.lock:
                self._take(self.mode)
