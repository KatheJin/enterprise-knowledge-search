"""Read-only checks for an already running project on the Windows workstation."""

import ctypes
import os
import shutil
import subprocess
import sys
from time import monotonic, sleep

from eks.settings import ROOT
from tools.db_preflight import PROJECT

GIB = 1024**3
HOST_MIN = 2 * GIB
DISK_MIN = 31 * GIB
WAIT_SECONDS = 600
RETRY_SECONDS = 30


def progress(message):
    print(message, file=sys.stderr, flush=True)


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
    verbose = False
    wait = True

    def __init__(self, output: dict, port: int, *, verbose=False, wait=True):
        self.output = output
        self.verbose = verbose
        self.wait = wait
        self.next_check = 0
        if os.name != "nt" or os.getenv("DOCKER_HOST") or os.getenv("DOCKER_TLS_VERIFY"):
            raise ReserveReached(
                "Use Windows and a local Docker named pipe without host overrides."
            )
        if verbose:
            progress(
                f"Windows available {windows_memory() // 2**20} MiB. Minimum 2048 MiB, "
                "Linux 1024 MiB, project and data disks 31 GiB each."
            )
        if not verbose:
            self.host()
        else:
            progress("Checking local Docker connection...")
        try:
            self.inspect_project(port)
        except (OSError, subprocess.SubprocessError, ValueError):
            raise ReserveReached(
                "Local Docker or project PostgreSQL unavailable. "
                "Check Docker Desktop and the existing project container."
            ) from None
        try:
            self.sample()
        except (OSError, subprocess.SubprocessError, ValueError):
            raise ReserveReached(
                "Unable to check Docker memory and data disk. Verify the local engine."
            ) from None

    def inspect_project(self, port):
        self.context = docker("context", "show")
        endpoint = docker(
            "context", "inspect", self.context, "--format", "{{.Endpoints.docker.Host}}"
        )
        if endpoint not in (
            "npipe:////./pipe/dockerDesktopLinuxEngine",
            "npipe:////./pipe/docker_engine",
        ):
            raise ReserveReached("Docker context rejected. Select the existing local engine.")
        if self.verbose:
            try:
                self.local("version", "--format", "{{.Server.Version}}")
            except (OSError, subprocess.SubprocessError):
                raise ReserveReached(
                    "Docker connection failed. Check the local Docker Desktop engine."
                ) from None
            progress("Docker connected to local engine. Checking PostgreSQL...")
        name = f"{PROJECT}-postgres-1"
        state = self.local(
            "inspect",
            "--format",
            '{{.Id}} {{.State.Status}} {{.State.Health.Status}} {{index .Config.Labels "com.docker.compose.project"}} {{.HostConfig.Memory}}',
            name,
        )
        self.container, running, health, project, limit = state.split()
        if running != "running" or health != "healthy":
            raise ReserveReached(
                "PostgreSQL is stopped or unhealthy. Check the existing container's health."
            )
        if (project, int(limit)) != (PROJECT, 512 * 1024**2) or self.local(
            "port", self.container, "5432/tcp"
        ) != f"127.0.0.1:{port}":
            raise ReserveReached(
                "Check PostgreSQL project ownership, memory limit and loopback port."
            )
        if self.verbose:
            progress(f"PostgreSQL container healthy on loopback port {port}.")

    def local(self, *args):
        return docker("--context", self.context, *args)

    def host(self):
        # Called only between transactions. Never hold a session or write lock while waiting.
        started = monotonic()
        deadline = started + WAIT_SECONDS
        waited = False
        while True:
            available = windows_memory()
            self.output["host_min"] = min(self.output.get("host_min", available), available)
            if available >= HOST_MIN:
                if waited:
                    progress(
                        f"Windows reserve restored after {monotonic() - started:.0f}s. Available {available // 2**20} MiB."
                    )
                return
            start = monotonic()
            left = deadline - start
            if left <= 0 or not self.wait:
                reason = "Timed out after 600s" if self.wait else "Insufficient Windows memory"
                raise ReserveReached(
                    f"{reason}. Available {available // 2**20} MiB. "
                    "Retry when at least 2048 MiB is available. No database reset is needed."
                )
            delay = min(RETRY_SECONDS, left)
            progress(
                f"Waiting for Windows memory: {available // 2**20} MiB available, "
                f"2048 MiB required. Waited {start - started:.0f}s of 600s. Retrying in {delay:.0f}s."
            )
            waited = True
            sleep(delay)
            now = monotonic()
            self.output["paused_s"] = self.output.get("paused_s", 0) + now - start
            self.next_check = 0

    def sample(self):
        self.host()
        disk = shutil.disk_usage(ROOT).free
        if disk < DISK_MIN:
            raise ReserveReached("Project disk below 31 GiB free. Defer until space is available.")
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
        if guest < GIB or free < DISK_MIN:
            raise ReserveReached(
                "Linux requires 1024 MiB available and the data disk requires 31 GiB free."
            )
        if self.verbose and obs["samples"] == 1:
            progress(
                f"Linux available {guest // 2**20} MiB. Free disk space "
                f"{disk // GIB} GiB (project), {free // GIB} GiB (PostgreSQL)."
            )
        self.next_check = monotonic() + 8
        self.host()

    def __call__(self):
        self.host()
        while monotonic() >= self.next_check:
            self.sample()
