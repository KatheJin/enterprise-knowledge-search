"""Read-only checks for an already running project on the Windows workstation."""

import ctypes
import os
import shutil
import subprocess
from time import monotonic, sleep

from eks.settings import ROOT
from tools.db_preflight import PROJECT

GIB = 1024**3


class ReserveReached(RuntimeError):
    pass


def windows_memory():
    status = ctypes.create_string_buffer(64)
    ctypes.c_uint32.from_buffer(status).value = 64
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ReserveReached()
    return ctypes.c_uint64.from_buffer(status, 16).value


def peak_working_set():
    # PROCESS_MEMORY_COUNTERS begins with two DWORDs followed by eight SIZE_Ts.
    size = 8 + 8 * ctypes.sizeof(ctypes.c_size_t)
    info = ctypes.create_string_buffer(size)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(info), size):
        raise ReserveReached()
    return ctypes.c_size_t.from_buffer(info, 8).value


def docker(*args):
    return (
        subprocess.check_output(["docker", *args], timeout=15, stderr=subprocess.DEVNULL)
        .decode()
        .strip()
    )


class WindowsBudget:
    def __init__(self, output: dict, port: int):
        self.output = output
        self.next_check = 0
        if os.name != "nt" or os.getenv("DOCKER_HOST") or os.getenv("DOCKER_TLS_VERIFY"):
            raise ReserveReached()
        self.host()
        self.context = docker("context", "show")
        endpoint = docker(
            "context", "inspect", self.context, "--format", "{{.Endpoints.docker.Host}}"
        )
        if endpoint not in (
            "npipe:////./pipe/dockerDesktopLinuxEngine",
            "npipe:////./pipe/docker_engine",
        ):
            raise ReserveReached()
        name = f"{PROJECT}-postgres-1"
        state = self.local(
            "inspect",
            "--format",
            '{{.Id}} {{.State.Health.Status}} {{index .Config.Labels "com.docker.compose.project"}} {{.HostConfig.Memory}}',
            name,
        )
        self.container, health, project, limit = state.split()
        if (health, project, int(limit)) != ("healthy", PROJECT, 512 * 1024**2) or self.local(
            "port", self.container, "5432/tcp"
        ) != f"127.0.0.1:{port}":
            raise ReserveReached()
        self.sample()

    def local(self, *args):
        return docker("--context", self.context, *args)

    def host(self):
        # Called only between transactions. Never hold a session or write lock while waiting.
        deadline = monotonic() + 600
        while True:
            available = windows_memory()
            self.output["host_min"] = min(self.output.get("host_min", available), available)
            if available >= 2 * GIB:
                return
            start = monotonic()
            left = deadline - start
            if left <= 0:
                raise ReserveReached()
            sleep(min(30, left))
            now = monotonic()
            self.output["paused_s"] = self.output.get("paused_s", 0) + now - start
            self.next_check = 0

    def sample(self):
        self.host()
        disk = shutil.disk_usage(ROOT).free
        if disk < 31 * GIB:
            raise ReserveReached()
        raw = self.local(
            "exec",
            self.container,
            "sh",
            "-ec",
            "grep '^MemAvailable:' /proc/meminfo && cat /sys/fs/cgroup/memory.current && df -Pk /var/lib/postgresql/data",
        )
        mem, used, _, storage = raw.splitlines()
        guest = int(mem.split()[1]) * 1024
        free = int(storage.split()[3]) * 1024
        obs = self.output
        obs["samples"] = obs.get("samples", 0) + 1
        obs["guest_min"] = min(obs.get("guest_min", guest), guest)
        obs["container_sample_max"] = max(obs.get("container_sample_max", 0), int(used))
        obs["disk_min"] = min(obs.get("disk_min", disk), disk)
        obs["data_disk_min"] = min(obs.get("data_disk_min", free), free)
        obs["process_peak"] = peak_working_set()
        if guest < GIB or free < 31 * GIB:
            raise ReserveReached()
        self.next_check = monotonic() + 8
        self.host()

    def __call__(self):
        self.host()
        while monotonic() >= self.next_check:
            self.sample()
