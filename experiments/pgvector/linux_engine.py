"""Dedicated hosted job only. No contexts, ambient Docker config or project .env."""

import http.client
import json
import math
import re
import socket
import stat
import subprocess
import time
from datetime import datetime
from ipaddress import ip_network
from pathlib import Path

from tools.db_preflight import check_subnet, linux_routes

from . import cli, host
from .contract import require
from .session import HERE, current, secret

SOCKET = Path("/run/docker.sock")
PORT = "127.0.0.1:5434"
DATA = "/var/lib/postgresql/data"
BOOT = "/run/secrets/bootstrap"
API = (1, 47)


def endpoint():
    entry = SOCKET.lstat()
    require(
        SOCKET.resolve(strict=True) == SOCKET
        and stat.S_ISSOCK(entry.st_mode)
        and entry.st_uid == 0
        and not entry.st_mode & 0o002,
        "local_socket",
    )
    return entry.st_dev, entry.st_ino


def command(*args, timeout=8, source=None, logs=False):
    endpoint()
    root = str(current().root)
    result = subprocess.run(
        ["/usr/bin/docker", "--host", "unix://" + str(SOCKET), *args],
        env={"HOME": root, "PATH": "/usr/bin:/bin", "DOCKER_CONFIG": root + "/docker"},
        cwd=root,
        capture_output=True,
        input=source,
        timeout=timeout,
    )
    require(result.returncode == 0, "docker_command")
    if logs:
        return (result.stdout + result.stderr).decode("utf8")
    return result.stdout.decode("utf8").strip()


def check_engine():
    server = json.loads(command("version", "--format", "{{json .Server}}"))

    def version(value):
        require(re.fullmatch(r"\d+\.\d+", value), "api")
        return tuple(map(int, value.split(".")))

    require(
        version(server["MinAPIVersion"]) <= API <= version(server["ApiVersion"])
        and (server["Os"], server["Arch"]) == ("linux", "amd64"),
        "engine_api",
    )
    info = command("info", "--format", "{{.DockerRootDir}} {{.CgroupVersion}}")
    require(info == "/var/lib/docker 2", "engine_storage")
    return server["Version"], command("compose", "version", "--short").removeprefix("v")


def capacity():
    total = int(command("info", "--format", "{{.MemTotal}}", timeout=3))
    ids = command("ps", "--no-trunc", "-q", timeout=3).splitlines()
    lines = command(
        "stats", "--no-stream", "--no-trunc", "--format", "{{.ID}} {{.MemUsage}}", timeout=5
    )
    samples = [line.split(" ", 1) for line in lines.splitlines()]
    require(sorted(k for k, _ in samples) == sorted(ids), "docker_stats")
    return dict(
        total_bytes=total,
        used_bytes=sum(math.ceil(host.used_mib(v) * host.MIB) for _, v in samples),
    )


def project():
    return "eks-ci-" + current().nonce


def image():
    obj = json.loads(command("image", "inspect", host.IMAGE))[0]
    require(
        (obj["Os"], obj["Architecture"]) == ("linux", "amd64")
        and re.fullmatch("sha256:[a-f0-9]{64}", obj["Id"])
        and any(
            v
            in (
                "pgvector/pgvector@" + host.MANIFEST,
                "docker.io/pgvector/pgvector@" + host.MANIFEST,
            )
            for v in obj["RepoDigests"]
        )
        and "PG_VERSION=16.16-1.pgdg12+1" in obj["Config"]["Env"],
        "image",
    )
    return obj["Id"]


def source():
    template = (HERE / "compose.yaml").read_text(encoding="utf8")
    data = template.replace("../../.eks-vector-lab-secrets/bootstrap", "./secrets/bootstrap")
    data = data.replace(host.PROJECT, project()).replace(
        "${LAB_INSTANCE:?missing lab identity}", secret("instance")
    )
    require(host.PROJECT not in data and ".." not in data and "$" not in data, "template")
    return data.encode()


def config(doc):
    name = project()
    labels = {"eks.lab.instance": secret("instance")}
    require(
        doc["name"] == name
        and list(doc["services"]) == ["postgres"]
        and list(doc["networks"]) == ["database"]
        and list(doc["volumes"]) == ["pgdata"]
        and list(doc["secrets"]) == ["bootstrap"]
        and doc["secrets"]["bootstrap"]["file"] == str(current().root / "secrets" / "bootstrap"),
        "project",
    )
    net, vol = doc["networks"]["database"], doc["volumes"]["pgdata"]
    require(
        net["name"] == name + "_database"
        and vol["name"] == name + "_pgdata"
        and net["labels"] == vol["labels"] == labels
        and net["ipam"]["config"] == [{"subnet": host.CIDR}]
        and not any(
            obj.get(k) for obj in (net, vol) for k in ("external", "driver_opts", "driver")
        ),
        "ownership",
    )
    s = doc["services"]["postgres"]
    require(
        s["image"] == host.IMAGE
        and s["platform"] == "linux/amd64"
        and s["pull_policy"] == "never"
        and s["container_name"] == name + "-postgres-1"
        and s["labels"] == labels
        and int(s["mem_limit"]) == int(s["memswap_limit"]) == 512 * host.MIB
        and s["pids_limit"] == 64
        and float(s["cpus"]) == 1
        and s["restart"] == "no"
        and not any(
            s.get(k)
            for k in (
                "build",
                "privileged",
                "entrypoint",
                "devices",
                "cap_add",
                "network_mode",
                "env_file",
            )
        ),
        "service",
    )
    require(
        s["environment"]
        == dict(
            POSTGRES_DB="eks_vector_lab",
            POSTGRES_USER="lab_bootstrap",
            POSTGRES_PASSWORD_FILE=BOOT,
            POSTGRES_INITDB_ARGS="--auth-host=scram-sha-256 --encoding=UTF8 --locale=C",
        ),
        "environment",
    )
    require(
        len(s["ports"]) == len(s["volumes"]) == len(s["secrets"]) == 1
        and list(s["networks"]) == ["database"],
        "bindings",
    )
    port, mount, auth = s["ports"][0], s["volumes"][0], s["secrets"][0]
    require(
        (port["host_ip"], str(port["published"]), port["target"], port["protocol"])
        == ("127.0.0.1", "5434", 5432, "tcp")
        and (mount["type"], mount["source"], mount["target"]) == ("volume", "pgdata", DATA)
        and mount["volume"]["nocopy"] is True
        and auth["source"] == "bootstrap"
        and auth.get("target", "bootstrap") in ("bootstrap", BOOT),
        "binding",
    )
    # Share the reviewed PostgreSQL settings, including all logging restrictions.
    template = source().decode().split("    command:\n")[1].split("    healthcheck:")[0]
    require(s["command"] == [line.strip()[2:] for line in template.splitlines()], "settings")
    return s


def inspect(cid):
    name = project()
    obj = json.loads(command("container", "inspect", cid))[0]
    vol = json.loads(command("volume", "inspect", name + "_pgdata"))[0]
    net = json.loads(command("network", "inspect", name + "_database"))[0]
    iid = image()
    host.verify_resources(obj, vol, net, cid, name, secret("instance"), iid, command)
    mounts = {m["Destination"]: m for m in obj["Mounts"]}
    require(
        obj["Id"] == cid
        and obj["RestartCount"] == 0
        and obj["HostConfig"]["PidsLimit"] == 64
        and vol["Name"] == name + "_pgdata"
        and net["Name"] == name + "_database"
        and len(obj["Mounts"]) == 2
        and mounts[BOOT]["Type"] == "bind"
        and mounts[BOOT]["Source"] == str(current().root / "secrets" / "bootstrap")
        and mounts[DATA]["Type"] == "volume"
        and mounts[DATA]["RW"]
        and mounts[DATA]["Source"]
        == vol["Mountpoint"]
        == "/var/lib/docker/volumes/" + vol["Name"] + "/_data",
        "identity_drift",
    )
    return dict(
        container=cid,
        network=net["Id"],
        volume=vol["CreatedAt"],
        project=name,
        image=iid,
        socket=endpoint(),
    ), obj


def vacant():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 5434))
    routes = linux_routes(Path("/proc/net/route").read_text(encoding="ascii"))
    ids = command("network", "ls", "-q").splitlines()
    require(
        ids
        and project() + "_pgdata" not in command("volume", "ls", "-q").splitlines()
        and not command("ps", "-aq"),
        "fresh_engine",
    )
    for net in json.loads(command("network", "inspect", *ids)):
        require(net["Name"] != project() + "_database", "network_exists")
        routes.extend(ip_network(i["Subnet"]) for i in net["IPAM"]["Config"] or [] if "Subnet" in i)
    check_subnet(host.CIDR, routes)


def create(guard):
    image()
    args = (
        "compose",
        "--project-directory",
        str(current().root),
        "--env-file",
        "/dev/null",
        "-p",
        project(),
        "-f",
        "-",
    )
    data = source()
    service = config(json.loads(command(*args, "config", "--format", "json", source=data)))
    vacant()
    guard.check()
    command(
        *args,
        "create",
        "--no-build",
        "--pull",
        "never",
        "--no-recreate",
        "postgres",
        source=data,
        timeout=60,
    )
    cid = command("container", "inspect", project() + "-postgres-1", "--format", "{{.Id}}")
    require(re.fullmatch("[0-9a-f]{64}", cid), "container_id")
    record, obj = inspect(cid)
    require(
        obj["State"]["Status"] == "created"
        and obj["Config"]["Cmd"] == service["command"]
        and all(f"{k}={v}" in obj["Config"]["Env"] for k, v in service["environment"].items()),
        "unexpected_container",
    )
    return record


def post_start(cid):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(8)
        sock.connect(str(SOCKET))
        sock.sendall(
            (
                f"POST /v1.47/containers/{cid}/start HTTP/1.1\r\n"
                "Host: docker\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            ).encode("ascii")
        )
        with http.client.HTTPResponse(sock) as response:
            response.begin()
            return response.status


def clean_log(text):
    cli.scan(text, secret)
    require(
        secret("instance") not in text
        and not re.search(
            r"(?i)\b(parameters?|statement|detail|bind|execute|password)\s*[:=]|\$\d+\s*=", text
        ),
        "log_detail",
    )


class LinuxStart(cli.Start):
    def command(self, *args, **kwargs):
        return command(*args, **kwargs)

    def state(self):
        return cli.inspect_state(self.cid, self.command, project() + "-postgres-1")

    def resources(self):
        return inspect(self.cid)[0]

    def logs(self):
        clean_log(command("logs", self.cid, logs=True, timeout=12))

    def send(self):
        require(self.request == "not_sent" and re.fullmatch("[0-9a-f]{64}", self.cid), "start")
        endpoint()
        self.request = "pending"
        self.receipt(str(post_start(self.cid)).encode())
        require(
            self.request == "confirmed",
            "external_start" if self.request == "external" else "unknown_start",
        )

    def _observe(self):
        state = super()._observe()
        try:
            valid = datetime.fromisoformat(state["StartedAt"]) >= datetime.fromisoformat(self.since)
        except (ValueError, TypeError):
            valid = False
        require(valid, "start_unattributed")
        return state

    def ready(self, record):
        require(self.resources() == record, "identity_drift")
        self.since = command("info", "--format", "{{.SystemTime}}", timeout=3)
        self.before = self.state()
        s = self.before
        require(
            s["Status"] == "created"
            and not s["Running"]
            and not s["OOMKilled"]
            and s["ExitCode"] == s["Pid"] == 0
            and s["StartedAt"]
            and s["FinishedAt"]
            and self.since,
            "external_start",
        )

    def boot(self, record, guard):
        guard.admit(lambda: self.ready(record))
        guard.check()
        self.send()
        state = self.observe()
        guard.attach(state["Pid"], self.cid)
        for _ in range(45):
            guard.check()
            state = self.observe()
            require(not state["OOMKilled"], "oom")
            if state["Health"]["Status"] == "healthy":
                break
            time.sleep(1)
        else:
            require(False, "health_timeout")
        if self.resources() != record or command("port", self.cid, "5432/tcp") != PORT:
            self.dispute = "identity_drift"
            require(False, "identity_drift")
        device = command("exec", self.cid, "stat", "-c", "%d", DATA)
        require(device == guard.ledger.mounts["docker"], "volume_device")
        return device
