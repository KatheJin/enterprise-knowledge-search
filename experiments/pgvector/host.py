"""Windows-only lab guard. No inherited application, Compose or PostgreSQL settings."""

import ctypes
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from ipaddress import ip_network
from pathlib import Path

from tools.db_preflight import check_subnet, linux_routes

from .contract import require
from .session import FILES, ROOT
from .session import HERE as HERE
from .session import ROLES as ROLES

PRIVATE = ROOT / ".eks-vector-lab-secrets"
OUTPUT = ROOT / "artifacts" / "pgvector"
PROJECT = "eks-vector-lab"
NAME = PROJECT + "-postgres-1"
VOLUME = PROJECT + "_pgdata"
NETWORK = PROJECT + "_database"
CIDR = "10.246.211.0/28"
INDEX = "sha256:074426f828739ebf16d1f67451d784117337662be1b699f255346cfbfbb7f281"
MANIFEST = "sha256:528ab4ba04e040144feb324be63a80898e46dc33d60b36f974f7366bf89845be"
TAG = "1.0.0-pg16-bookworm"
IMAGE = f"docker.io/pgvector/pgvector:{TAG}@{MANIFEST}"
MIB = 1024**2
GIB = 1024**3


def run(*args, timeout=20):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("COMPOSE_", "PG", "EKS_", "DOCKER_", "LAB_"))
    }
    p = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, timeout=timeout)
    require(p.returncode == 0, "command_" + Path(args[0]).stem)
    return p.stdout.decode("utf-16-le" if b"\0" in p.stdout else "utf-8").strip()


def docker(*args, **kw):
    return run("docker", "--context", "desktop-linux", *args, **kw)


def ps(script):
    return run(
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        "$ErrorActionPreference='Stop';" + script,
    )


def active_wsl():
    active = run("wsl.exe", "--list", "--running", "--quiet").splitlines()
    require("docker-desktop" in active, "desktop_offline")
    return active


def guest(*args):
    active_wsl()
    return run("wsl.exe", "-d", "docker-desktop", "--exec", *args)


def windows():
    status = (ctypes.c_ulonglong * 8)()
    status[0] = 64
    require(ctypes.windll.kernel32.GlobalMemoryStatusEx(status), "windows_sample")
    return status[2] // MIB


def storage():
    data = Path(os.environ["LOCALAPPDATA"]) / "Docker" / "wsl" / "disk" / "docker_data.vhdx"
    require(data.is_file() and data.resolve().drive == data.drive, "backing_disk")
    settings = Path(os.environ["APPDATA"]) / "Docker" / "settings-store.json"
    configured = json.loads(settings.read_text(encoding="utf-8-sig")).get("DiskImageLocation")
    if configured:
        require(data.resolve().is_relative_to(Path(configured).resolve()), "storage_override")
    return min(shutil.disk_usage(p).free for p in (ROOT, data.parent))


def admission(win, linux, headroom, physical, virtual):
    require(win >= 3328, "host_start")
    require(linux >= 1792 and headroom >= 1536, "guest_start")
    require(min(physical, virtual) >= 33 * GIB, "disk_start")


def used_mib(line):
    value, unit = re.fullmatch(r"([\d.]+)(B|KiB|MiB|GiB)", line.split()[0]).groups()
    return float(value) * 1024 ** (["B", "KiB", "MiB", "GiB"].index(unit) - 2)


def network_check(resume=False):
    require(
        not ps(
            "Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq 5434 | Select-Object -ExpandProperty LocalPort"
        ),
        "listener",
    )
    for family in ("ipv4", "ipv6"):
        excluded = run("netsh", "interface", family, "show", "excludedportrange", "protocol=tcp")
        require(excluded, "exclusions")
        for lo, hi in re.findall(r"(?m)^\s*(\d+)\s+(\d+)", excluded):
            require(not int(lo) <= 5434 <= int(hi), "excluded")
    windows_routes = ps(
        "Get-NetRoute -AddressFamily IPv4 | Select-Object -ExpandProperty DestinationPrefix"
    ).splitlines()
    require(windows_routes, "windows_routes")
    routes = [ip_network(x, strict=False) for x in windows_routes]
    active = active_wsl()
    for distro in active:
        routes.extend(
            linux_routes(run("wsl.exe", "-d", distro, "--exec", "cat", "/proc/net/route"))
        )
    ids = docker("network", "ls", "-q").splitlines()
    require(ids, "networks")
    for line in docker(
        "network", "inspect", *ids, "--format", "{{.Name}} {{json .IPAM.Config}}"
    ).splitlines():
        name, raw = line.split(" ", 1)
        if resume and name == NETWORK:
            continue
        require(name != NETWORK, "network_exists")
        routes.extend(
            ip_network(x["Subnet"], strict=False) for x in json.loads(raw) or [] if "Subnet" in x
        )
    check_subnet(CIDR, routes)
    if not resume:
        require(
            not PRIVATE.exists() and VOLUME not in docker("volume", "ls", "-q").splitlines(),
            "existing_identity",
        )
        require(
            NAME not in docker("ps", "-a", "--format", "{{.Names}}").splitlines(),
            "container_exists",
        )
        for category in ("container", "network", "volume"):
            args = ["-a"] if category == "container" else []
            require(
                not docker(
                    category,
                    "ls",
                    *args,
                    "-q",
                    "--filter",
                    f"label=com.docker.compose.project={PROJECT}",
                ),
                "project_exists",
            )
    print(
        json.dumps(dict(routes=len(routes), networks=len(ids), wsl=len(active), port_free=True)),
        flush=True,
    )


def endpoint():
    require(
        Path.cwd().resolve() == ROOT
        and not any(
            os.getenv(k)
            for k in (
                "DOCKER_HOST",
                "DOCKER_CONTEXT",
                "DOCKER_TLS_VERIFY",
                "PGSERVICE",
                "PGHOST",
                "PGPORT",
                "PGDATABASE",
                "PGUSER",
                "PGPASSWORD",
            )
        ),
        "environment",
    )
    require(
        docker("context", "inspect", "desktop-linux", "--format", "{{.Endpoints.docker.Host}}")
        == "npipe:////./pipe/dockerDesktopLinuxEngine",
        "endpoint",
    )


def docker_free():
    engine = docker("info", "--format", "{{.OSType}} {{.Architecture}} {{.MemTotal}}").split()
    require(engine[:2] == ["linux", "x86_64"], "engine")
    usage = sum(
        used_mib(x)
        for x in docker("stats", "--no-stream", "--format", "{{.MemUsage}}").splitlines()
    )
    return int(int(engine[2]) / MIB - usage)


def preflight(full=False):
    endpoint()
    headroom = docker_free()
    free = int(guest("df", "-Pk", "/mnt/docker-desktop-disk").splitlines()[-1].split()[3]) * 1024
    mem = int(re.search(r"MemAvailable:\s+(\d+)", guest("cat", "/proc/meminfo"))[1]) // 1024
    disk = storage()
    win = windows()
    print(
        json.dumps(
            dict(
                windows=win,
                linux=mem,
                docker_free=int(headroom),
                disk_gib=round(disk / GIB, 2),
                virtual_gib=round(free / GIB, 2),
            )
        ),
        flush=True,
    )
    admission(win, mem, headroom, disk, free)
    if full:
        require(win >= 4352, "qualification_start")
    return win, mem, disk, free, headroom


def verify_tag(tag):
    images = [i for i in tag["images"] if (i["architecture"], i["os"]) == ("amd64", "linux")]
    require(
        tag["digest"] == INDEX
        and len(images) == 1
        and images[0]["digest"] == MANIFEST
        and images[0]["size"] == 162557514
        and images[0]["size"] < 200 * MIB,
        "registry",
    )


def acquire():
    endpoint()
    network_check()
    url = "https://hub.docker.com/v2/repositories/pgvector/pgvector/tags/" + TAG
    verify_tag(
        json.loads(
            ps(
                f"Invoke-RestMethod -UseBasicParsing -TimeoutSec 15 '{url}' | ConvertTo-Json -Depth 8 -Compress"
            )
        )
    )
    preflight()
    docker("pull", "--platform=linux/amd64", IMAGE, timeout=240)
    image_id()


def image_id():
    info = json.loads(docker("image", "inspect", IMAGE))[0]
    require(
        (info["Architecture"], info["Os"]) == ("amd64", "linux")
        and any(x.endswith("@" + MANIFEST) for x in info["RepoDigests"])
        and "PG_VERSION=16.16-1.pgdg12+1" in info["Config"]["Env"],
        "image",
    )
    print(json.dumps({"image_mib": round(info["Size"] / MIB, 2)}), flush=True)
    return info["Id"]


def secret(name):
    path = PRIVATE / name
    require(name in FILES and path.resolve() == path and not path.is_symlink(), "secret_path")
    value = path.read_text(encoding="ascii")
    require(re.fullmatch("[0-9a-f]{64}", value), "secret_format")
    return value


def create_secrets():
    for name in (
        ".eks-vector-lab-secrets/bootstrap",
        "artifacts/pgvector/results.json",
        ".eks-vector-lab-local/compose.env",
    ):
        run("git", "check-ignore", "-q", "--", name)
    PRIVATE.mkdir()
    sid = ps("[Security.Principal.WindowsIdentity]::GetCurrent().User.Value")
    require(re.fullmatch("S-[0-9-]+", sid), "principal")
    run("icacls", str(PRIVATE), "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F")
    for name in FILES:
        with (PRIVATE / name).open("x", encoding="ascii") as out:
            out.write(secrets.token_hex(32))
    # Non-secret instance nonce binds Compose labels to this private directory.
    with (PRIVATE / "compose.env").open("x", encoding="ascii") as out:
        out.write("LAB_INSTANCE=" + secret("instance") + "\n")


def inspect_lab():
    cid = docker("container", "inspect", NAME, "--format", "{{.Id}}")
    obj = json.loads(docker("container", "inspect", cid))[0]
    vol = json.loads(docker("volume", "inspect", VOLUME))[0]
    net = json.loads(docker("network", "inspect", NETWORK))[0]
    verify_resources(obj, vol, net, cid, PROJECT, secret("instance"), image_id(), docker)
    return cid, obj["State"], vol["CreatedAt"], net["Id"]


def verify_resources(obj, vol, net, cid, project, instance, image, command):
    name, volume, network = project + "-postgres-1", project + "_pgdata", project + "_database"
    for item, kind, key in (
        (obj["Config"], "service", "postgres"),
        (net, "network", "database"),
        (vol, "volume", "pgdata"),
    ):
        labels = item["Labels"]
        require(
            labels["com.docker.compose.project"] == project
            and labels["com.docker.compose." + kind] == key
            and labels["eks.lab.instance"] == instance,
            "labels",
        )
    require(obj["Image"] == image and obj["Name"] == "/" + name, "container")
    config = obj["HostConfig"]
    require(
        (config["Memory"], config["MemorySwap"], config["NanoCpus"])
        == (512 * MIB, 512 * MIB, 10**9)
        and not config["Privileged"]
        and config["RestartPolicy"]["Name"] == "no",
        "limits",
    )
    require(
        config["PortBindings"] == {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "5434"}]},
        "port",
    )
    require(
        set(obj["NetworkSettings"]["Networks"]) == {network}
        and net["Driver"] == "bridge"
        and [x["Subnet"] for x in net["IPAM"]["Config"]] == [CIDR]
        and set(net.get("Containers") or {}) <= {cid},
        "network",
    )
    require(
        vol["Driver"] == "local"
        and vol["Scope"] == "local"
        and not vol.get("Options")
        and command("ps", "-aq", "--no-trunc", "--filter", "volume=" + volume) == cid,
        "volume",
    )
    mounts = {x["Destination"]: x for x in obj["Mounts"]}
    require(
        len(mounts) == 2
        and mounts["/var/lib/postgresql/data"]["Name"] == volume
        and not mounts["/run/secrets/bootstrap"]["RW"],
        "mount",
    )


def identity():
    cid, state, created, network = inspect_lab()
    return dict(container=cid, volume=created, network=network), state


def disk_sample(base, available):
    require(available >= 30 * GIB and base - available <= 3 * GIB, "disk_runtime")


def stability():
    """One pre-start window. Keep the whole range, including the final preflight."""
    values = []
    for i in range(31):
        if i:
            time.sleep(1)
        values.append(windows())
    print(
        json.dumps({"host_min": min(values), "host_max": max(values), "readings": len(values)}),
        flush=True,
    )
    require(min(values) >= 4352, "unstable_host")
    return values


def expansion(initial, stats, growth, headroom):
    """Retain the historical floor and allow extra client, working set and cache growth."""
    win, _, physical, virtual, *_ = initial
    rows = max(8 * MIB, 20 * growth)
    additional = 32 + math.ceil(1.3 * rows / MIB)
    delta = max(win, stats["windows_max"]) - stats["windows_min"]
    budget = max(2100, math.ceil(1.30 * delta))
    peak = math.ceil(1.3 * (stats["container_max"] + rows / MIB))
    disk = math.ceil(1.3 * (max(stats["disk_growth"], stats["virtual_growth"]) + rows + 128 * MIB))
    return dict(
        windows_delta=budget,
        windows_remaining=win - budget,
        additional_mib=additional,
        container_mib=peak,
        linux_remaining=stats["linux_min"] - peak,
        docker_headroom=headroom,
        disk=disk,
        disk_remaining=min(physical, virtual) - disk,
    )


def allowed(budget):
    return (
        budget["windows_remaining"] >= 2048 + budget["additional_mib"]
        and budget["container_mib"] <= 512
        and budget["linux_remaining"] >= 1024
        and budget["docker_headroom"] >= 1536
        and budget["disk"] <= 3 * GIB
        and budget["disk_remaining"] >= 30 * GIB
    )


def window():
    return dict(
        windows_min=None,
        windows_max=0,
        linux_min=None,
        container_max=0,
        disk_growth=0,
        virtual_growth=0,
        disk_min=None,
        virtual_min=None,
        samples=0,
        cpu_usec=0,
        swap_samples=0,
        swap_streak_max=0,
        oom=0,
    )


def extremes(stats, **values):
    for key, value in values.items():
        old = stats[key]
        choose = min if key.endswith("_min") else max
        stats[key] = value if old is None else choose(old, value)


class Monitor:
    """Serialize observations, latching, snapshots and transitions. Never join under lock."""

    def __init__(self, cid, limits, readings=()):
        self.cid = cid
        self.initial = limits
        self.stopped = threading.Event()
        self.failed = threading.Event()
        self.last = 0
        self.swap = None
        self.cpu = None
        self.streak = 0
        self._total = window()
        self._phase = window()
        self._entered_b = False
        self.decision = None
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self._lock = threading.RLock()
        win, linux, disk, virtual, *_ = limits
        for s in (self._total, self._phase):
            extremes(
                s,
                windows_min=min(win, *readings) if readings else win,
                windows_max=max(win, *readings) if readings else win,
                linux_min=linux,
                disk_min=disk,
                virtual_min=virtual,
            )

    def snapshot(self):
        with self._lock:
            return self._total.copy(), self._phase.copy(), self.failed.is_set()

    def _live(self):
        require(
            not self.failed.is_set() and self.last and time.monotonic() - self.last < 12, "monitor"
        )

    def check(self):
        with self._lock:
            try:
                self._live()
                win = windows()
                disk = storage()
                for s in (self._total, self._phase):
                    extremes(
                        s,
                        windows_min=win,
                        windows_max=win,
                        disk_min=disk,
                        disk_growth=self.initial[2] - disk,
                    )
                require(win >= 2048, "windows_runtime")
                disk_sample(self.initial[2], disk)
                self._live()
            except BaseException:
                self.failed.set()
                raise

    def _guest(self):
        raw = docker(
            "exec",
            self.cid,
            "cat",
            "/proc/meminfo",
            "/proc/vmstat",
            "/sys/fs/cgroup/memory.events",
            "/sys/fs/cgroup/cpu.stat",
            "/sys/fs/cgroup/memory.current",
            timeout=6,
        )
        fields = dict(re.findall(r"(?m)^([a-zA-Z_]+):?\s+(\d+)", raw))
        space = (
            int(
                docker("exec", self.cid, "df", "-Pk", "/var/lib/postgresql/data", timeout=6)
                .splitlines()[-1]
                .split()[3]
            )
            * 1024
        )
        return (
            int(fields["MemAvailable"]) // 1024,
            int(raw.splitlines()[-1]) / MIB,
            int(fields["pswpout"]) + int(fields["pswpin"]),
            int(fields["usage_usec"]),
            int(fields["oom"]) + int(fields["oom_kill"]),
            space,
        )

    def sample(self):
        with self._lock:
            try:
                start = time.monotonic()
                require(not self.failed.is_set(), "monitor")
                if self.last:
                    self._live()
                linux, charge, swap, cpu, oom, space = self._guest()
                require(time.monotonic() - start < 12, "sample_timeout")
                if self.last:
                    self._live()
                require(
                    self.cpu is None or (cpu >= self.cpu and swap >= self.swap), "counter_reset"
                )
                self.streak = self.streak + 1 if self.swap is not None and swap > self.swap else 0
                for s in (self._total, self._phase):
                    extremes(
                        s,
                        linux_min=linux,
                        container_max=charge,
                        virtual_min=space,
                        virtual_growth=self.initial[3] - space,
                        swap_streak_max=self.streak,
                        oom=oom,
                    )
                    s["samples"] += 1
                    s["swap_samples"] += int(self.streak > 0)
                    if self.cpu is not None:
                        s["cpu_usec"] += cpu - self.cpu
                self.swap, self.cpu = swap, cpu
                require(self.streak < 3 and not oom, "pressure")
                require(linux >= 1024 and 0 < charge <= 512, "guest_runtime")
                disk_sample(self.initial[3], space)
                self.last = start
                self.check()
            except BaseException:
                self.failed.set()
                raise

    def checkpoint_snapshot(self):
        with self._lock:
            self.sample()
            return self.snapshot()

    def estimate(self, stats, growth):
        return expansion(self.initial, stats, growth, self.initial[4])

    def enter_b(self, growth):
        # All checkpoint I/O precedes this call. No unlocked sampling gap between
        # the last observation, the admission decision and advancing the window.
        with self._lock:
            try:
                self._live()
                require(not self._entered_b, "stage_replay")
                headroom = docker_free()
                self.sample()
                total, stage, _ = self.snapshot()
                budget = expansion(self.initial, total, growth, headroom)
                self.decision = budget.copy()
                require(allowed(budget), "stage_b_budget")
                self._live()
                self._phase = window()
                self._entered_b = True
                return total, stage, budget
            except BaseException:
                self.failed.set()
                raise

    def loop(self):
        try:
            while not self.stopped.wait(1):
                self.sample()
        except BaseException:
            self.failed.set()

    def __enter__(self):
        self.sample()
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stopped.set()
        self.thread.join(15)
        require(not self.thread.is_alive(), "sampler_exit")
        if exc[0] is None:
            self.sample()
