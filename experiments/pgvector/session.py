"""Explicit per-run binding. Never discover credentials or a worker on PATH."""

import filecmp
import hashlib
import os
import re
import secrets
import stat
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from .contract import Rejected, require

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ROLES = ("bootstrap", "provisioner", "writer", "runtime", "diagnostic")
FILES = (*ROLES, "instance", "marker", "proof")
TEMP = Path("/home/runner/work/_temp")
_active = ContextVar("pgvector_run")


def private(path, directory=False):
    entry = path.lstat()
    require(
        path.resolve(strict=True) == path
        and entry.st_uid == os.getuid()
        and stat.S_IMODE(entry.st_mode) == (0o700 if directory else 0o600)
        and (
            stat.S_ISDIR(entry.st_mode)
            if directory
            else stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1
        ),
        "private_file",
    )


def owned(path):
    entry = path.stat()
    require(entry.st_uid == os.getuid() and not entry.st_mode & 0o022, "environment_owner")


@dataclass(frozen=True)
class LinuxRun:
    nonce: str
    seals: tuple = field(default=(), repr=False)

    def __post_init__(self):
        require(sys.platform == "linux" and re.fullmatch("[0-9a-f]{32}", self.nonce), "linux_run")

    @property
    def root(self):
        return TEMP / ("eks-vector-" + self.nonce)

    def create(self):
        require(self.root.parent.resolve(strict=True) == TEMP, "temp_path")
        self.root.mkdir(mode=0o700)
        private(self.root, True)

    def provision_files(self):
        private(self.root, True)
        directory = self.root / "secrets"
        directory.mkdir(mode=0o700)
        private(directory, True)
        seals = []
        for name in FILES:
            path = directory / name
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as out:
                value = secrets.token_hex(32)
                out.write(value)
                seals.append(hashlib.sha256(value.encode()).digest())
            private(path)
        sealed = LinuxRun(self.nonce, tuple(seals))
        require(len({sealed.read(k) for k in FILES}) == len(FILES), "credential_inventory")
        return sealed

    def read(self, name):
        require(name in FILES and len(self.seals) == len(FILES), "secret_name")
        private(self.root, True)
        directory = self.root / "secrets"
        private(directory, True)
        path = directory / name
        private(path)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as file:
            value = file.read(65)
        require(re.fullmatch(b"[0-9a-f]{64}", value), "credential")
        require(hashlib.sha256(value).digest() == self.seals[FILES.index(name)], "credential_drift")
        return value.decode("ascii")

    def worker(self):
        return self.interpreter("math")

    def interpreter(self, name):
        require(name in ("math", "client"), "environment")
        private(self.root, True)
        venv = self.root / name
        private(venv, True)
        exe = venv / "bin" / "python"
        cfg = venv / "pyvenv.cfg"
        require(
            exe.resolve(strict=True) == exe
            and exe.is_file()
            and os.access(exe, os.X_OK)
            and filecmp.cmp(exe, sys.executable, shallow=False)
            and cfg.is_file()
            and cfg.resolve() == cfg,
            "environment_path",
        )
        for path in (exe.parent, exe, cfg):
            owned(path)
        settings = {}
        for line in cfg.read_text(encoding="utf8").splitlines():
            key, sep, value = line.partition("=")
            key = key.strip().lower()
            require(sep and key not in settings, "environment_config")
            settings[key] = value.strip()
        require(
            settings["include-system-site-packages"] == "false"
            and sys.version_info[:2] == (3, 12)
            and settings["version"] == ".".join(map(str, sys.version_info[:3])),
            "isolated_environment",
        )
        return exe


@dataclass(frozen=True)
class WindowsRun:
    def read(self, name):
        from .host import secret as local_secret

        return local_secret(name)

    def worker(self):
        return ROOT / ".venv-embedding" / "Scripts" / "python.exe"


@contextmanager
def bind(run):
    require(
        (type(run) is LinuxRun and sys.platform == "linux")
        or (type(run) is WindowsRun and sys.platform == "win32"),
        "platform",
    )
    require(_active.get(None) is None, "nested_run")
    token = _active.set(run)
    try:
        yield
    finally:
        _active.reset(token)


def current():
    try:
        return _active.get()
    except LookupError:
        raise Rejected("missing_run") from None


def secret(name):
    return current().read(name)
