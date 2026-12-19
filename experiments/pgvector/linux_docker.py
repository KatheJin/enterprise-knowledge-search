"""Standard-library checks for the local Engine before any experiment installation."""

import json
import re
import stat
import subprocess
from pathlib import Path

from .contract import require
from .session import current

SOCKET = Path("/run/docker.sock")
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


def server_version(value):
    # Admit only unadorned stable releases. API compatibility is a separate gate.
    component = r"(?:0|[1-9][0-9]*)"
    require(
        type(value) is str and re.fullmatch(rf"{component}\.{component}\.{component}", value),
        "engine_version",
    )
    require(tuple(map(int, value.split("."))) >= (28, 0, 0), "engine_version")
    return value


def probe(read):
    return server_details(read)[:2]


def server_details(read):
    server = json.loads(read("version", "--format", "{{json .Server}}"))
    require(type(server) is dict, "engine_version")
    release = server_version(server.get("Version"))

    def version(value):
        require(type(value) is str and re.fullmatch(r"[0-9]+\.[0-9]+", value), "api")
        return tuple(map(int, value.split(".")))

    require(
        version(server.get("MinAPIVersion")) <= API <= version(server.get("ApiVersion"))
        and (server.get("Os"), server.get("Arch")) == ("linux", "amd64"),
        "engine_api",
    )
    info = read("info", "--format", "{{.DockerRootDir}} {{.CgroupVersion}}")
    require(info == "/var/lib/docker 2", "engine_storage")
    return (
        release,
        read("compose", "version", "--short").removeprefix("v"),
        server["MinAPIVersion"],
        server["ApiVersion"],
    )
