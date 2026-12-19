"""Dedicated hosted job only. No contexts, ambient Docker config or project .env."""

import http.client
import json
import re
import socket
import time
from datetime import datetime

from . import cli, host, linux_inspect
from .contract import require
from .linux_docker import SOCKET, command, endpoint, probe
from .linux_inspect import BOOT, DATA, project
from .session import current, secret

PORT = "127.0.0.1:5434"


def check_engine():
    return probe(command)


def capacity():
    return linux_inspect.capacity(command)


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


def create(guard, expected_engine):
    guard.check()
    require(check_engine() == expected_engine, "engine_drift")
    guard.check()
    image()
    args, data, service = linux_inspect.resolved(command, guard.check)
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
    guard.check()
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
        guard.check()
        guard.admit(lambda: self.ready(record))
        guard.check()
        self.send()
        guard.check()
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
