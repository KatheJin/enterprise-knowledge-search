"""Windows-only lab guard. No inherited application, Compose or PostgreSQL settings."""

import ctypes
import json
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

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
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
ROLES = ("bootstrap", "provisioner", "writer", "runtime", "diagnostic")
FILES = (*ROLES, "instance", "marker", "proof")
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


def preflight():
    endpoint()
    engine = docker("info", "--format", "{{.OSType}} {{.Architecture}} {{.MemTotal}}").split()
    require(engine[:2] == ["linux", "x86_64"], "engine")
    usage = sum(
        used_mib(x)
        for x in docker("stats", "--no-stream", "--format", "{{.MemUsage}}").splitlines()
    )
    headroom = int(engine[2]) / MIB - usage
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
    return win, mem, disk, free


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
    for item, kind, key in (
        (obj["Config"], "service", "postgres"),
        (net, "network", "database"),
        (vol, "volume", "pgdata"),
    ):
        labels = item["Labels"]
        require(
            labels["com.docker.compose.project"] == PROJECT
            and labels["com.docker.compose." + kind] == key
            and labels["eks.lab.instance"] == secret("instance"),
            "labels",
        )
    require(obj["Image"] == image_id() and obj["Name"] == "/" + NAME, "container")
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
        set(obj["NetworkSettings"]["Networks"]) == {NETWORK}
        and net["Driver"] == "bridge"
        and [x["Subnet"] for x in net["IPAM"]["Config"]] == [CIDR]
        and set(net.get("Containers") or {}) <= {cid},
        "network",
    )
    require(
        vol["Driver"] == "local"
        and vol["Scope"] == "local"
        and not vol.get("Options")
        and docker("ps", "-aq", "--no-trunc", "--filter", "volume=" + VOLUME) == cid,
        "volume",
    )
    mounts = {x["Destination"]: x for x in obj["Mounts"]}
    require(
        len(mounts) == 2
        and mounts["/var/lib/postgresql/data"]["Name"] == VOLUME
        and not mounts["/run/secrets/bootstrap"]["RW"],
        "mount",
    )
    return cid, obj["State"], vol["CreatedAt"], net["Id"]


def identity():
    cid, state, created, network = inspect_lab()
    return dict(container=cid, volume=created, network=network), state


def disk_sample(base, available):
    require(available >= 30 * GIB and base - available <= 3 * GIB, "disk_runtime")


class Monitor:
    def __init__(self, cid, limits):
        self.cid = cid
        self.initial = limits
        self.stopped = threading.Event()
        self.failed = threading.Event()
        self.last = 0
        self.swap = None
        self.streak = 0
        self.stats = {
            "windows_min": limits[0],
            "linux_min": limits[1],
            "container_max": 0,
            "disk_growth": 0,
            "samples": 0,
            "cpu_usec": 0,
            "swap_samples": 0,
        }
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.lock = threading.Lock()

    def sample(self):
        with self.lock:
            try:
                require(not self.failed.is_set(), "monitor")
                self._sample()
            except BaseException:
                self.failed.set()
                raise

    def _sample(self):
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
        available = int(fields["MemAvailable"]) // 1024
        swap = int(fields["pswpout"]) + int(fields["pswpin"])
        self.streak = self.streak + 1 if self.swap is not None and swap > self.swap else 0
        self.swap = swap
        charge = int(raw.splitlines()[-1]) / MIB
        require(
            self.streak < 3 and not int(fields["oom"]) and not int(fields["oom_kill"]), "pressure"
        )
        require(available >= 1024 and charge <= 512, "guest_runtime")
        space = (
            int(
                docker("exec", self.cid, "df", "-Pk", "/var/lib/postgresql/data", timeout=6)
                .splitlines()[-1]
                .split()[3]
            )
            * 1024
        )
        disk_sample(self.initial[3], space)
        s = self.stats
        s.update(
            linux_min=min(available, s["linux_min"]),
            container_max=max(round(charge, 2), s["container_max"]),
            samples=s["samples"] + 1,
            cpu_usec=int(fields["usage_usec"]),
            swap_samples=s["swap_samples"] + int(self.streak > 0),
        )
        self.last = time.monotonic()
        self.check()

    def check(self):
        try:
            require(not self.failed.is_set() and time.monotonic() - self.last < 12, "monitor")
            win = windows()
            disk = storage()
            self.stats["windows_min"] = min(self.stats["windows_min"], win)
            self.stats["disk_growth"] = max(self.stats["disk_growth"], self.initial[2] - disk)
            require(win >= 2048, "windows_runtime")
            disk_sample(self.initial[2], disk)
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
            self.check()
            self.sample()
