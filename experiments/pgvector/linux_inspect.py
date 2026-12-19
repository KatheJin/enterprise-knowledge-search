"""Read-only Compose, route and capacity checks shared by both hosted paths."""

import json
import math
import socket
from ipaddress import ip_network
from pathlib import Path

from tools.db_preflight import check_subnet, linux_routes

from . import host
from .contract import require
from .session import HERE, current, secret

DATA = "/var/lib/postgresql/data"
BOOT = "/run/secrets/bootstrap"


def capacity(command):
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


def vacant(command):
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


def resolved(command, check):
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
    check()
    service = config(json.loads(command(*args, "config", "--format", "json", source=data)))
    check()
    vacant(command)
    check()
    return args, data, service
