"""Linux Runner Preflight. No mode switch, database connection or qualification receipt."""

import contextlib
import io
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
from contextvars import ContextVar
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.pgvector import fixtures, linux_docker, linux_inspect
from experiments.pgvector import preflight_identity as identity
from experiments.pgvector.contract import require
from experiments.pgvector.linux_resources import MIB, Guard, effective
from experiments.pgvector.session import ROOT, LinuxRun, bind, current, private

LOCKS = (("client", "requirements.lock"), ("math", "requirements-embedding-math.lock"))
STAGE = ContextVar("preflight_stage")
REJECTIONS = {
    name: f"PREFLIGHT_REJECTED {name}"
    for name in (
        "IDENTITY",
        "ENGINE",
        "ADMISSION",
        "INSTALL",
        "WORKER",
        "COMPOSE",
        "STABILITY",
        "FINAL_APPROVAL",
        "SUMMARY",
    )
}
UNMEASURED = (
    "image_identity",
    "bootstrap_access",
    "database_cgroup",
    "volume_device",
    "container_lifecycle",
    "acl",
    "publication",
    "scoring",
    "stage_b",
)


def read_only(*args, source=None, timeout=8):
    """The only permitted Compose operation resolves a local in-memory document."""
    if args[:1] == ("compose",) and source is not None:
        require(
            args
            == (
                "compose",
                "--project-directory",
                str(current().root),
                "--env-file",
                "/dev/null",
                "-p",
                linux_inspect.project(),
                "-f",
                "-",
                "config",
                "--format",
                "json",
            )
            and source == linux_inspect.source(),
            "compose_only",
        )
    else:
        require(
            source is None
            and (
                args
                in (
                    ("version", "--format", "{{json .Server}}"),
                    ("info", "--format", "{{.DockerRootDir}} {{.CgroupVersion}}"),
                    ("info", "--format", "{{.MemTotal}}"),
                    ("compose", "version", "--short"),
                    ("ps", "--no-trunc", "-q"),
                    ("ps", "-aq"),
                    ("stats", "--no-stream", "--no-trunc", "--format", "{{.ID}} {{.MemUsage}}"),
                    ("network", "ls", "-q"),
                    ("volume", "ls", "-q"),
                )
                or (
                    args[:2] == ("network", "inspect")
                    and len(args) > 2
                    and all(re.fullmatch("[a-f0-9]{12,64}", v) for v in args[2:])
                )
            ),
            "read_only",
        )
    return linux_docker.command(*args, source=source, timeout=timeout)


def capacity():
    return linux_inspect.capacity(read_only)


def engine(check):
    check()
    socket_id = linux_docker.endpoint()
    version, compose, minimum, maximum = linux_docker.server_details(read_only)
    require(linux_docker.endpoint() == socket_id, "socket_drift")
    require(
        re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", compose) and len(version) <= 32,
        "version",
    )
    check()
    return version, compose, minimum, maximum, socket_id


def child(args, check, seconds, *, source=None):
    root = str(current().root)
    check()
    deadline = time.monotonic() + seconds
    sending = source is not None
    proc = subprocess.Popen(
        args,
        cwd=root,
        start_new_session=True,
        stdin=subprocess.DEVNULL if source is None else subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin", "HOME": root, "TMPDIR": root, "PIP_CONFIG_FILE": os.devnull},
    )
    try:
        while True:
            check()
            remaining = deadline - time.monotonic()
            require(remaining > 0, "child_timeout")
            try:
                timeout = min(0.25, remaining)
                if not sending:
                    code = proc.wait(timeout=timeout)
                else:
                    data, source = source, None
                    proc.communicate(input=data, timeout=timeout)
                    code = proc.returncode
            except subprocess.TimeoutExpired:
                continue
            check()
            require(code == 0 and time.monotonic() <= deadline, "child_exit")
            return
    finally:
        # Only this unreaped child's dedicated process group can be signaled.
        if proc.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)


def install(check):
    run = current()
    for name, filename in LOCKS:
        check()
        target = run.root / name
        target.mkdir(mode=0o700)
        private(target, True)
        lock = ROOT / filename
        require(lock.resolve(strict=True) == lock and lock.is_file(), "lock")
        child([sys.executable, "-I", "-B", "-m", "venv", "--copies", str(target)], check, 45)
        check()
        pip = [
            str(run.interpreter(name)),
            "-I",
            "-B",
            "-m",
            "pip",
            "--isolated",
            "--no-input",
            "--no-cache-dir",
            "--disable-pip-version-check",
        ]
        child(
            [
                *pip,
                "install",
                "--require-hashes",
                "--only-binary=:all:",
                "--no-deps",
                "--retries",
                "0",
                "--timeout",
                "20",
                "-r",
                str(lock),
            ],
            check,
            120,
        )
        check()
        child([*pip, "check"], check, 20)
        check()


def resources(guard):
    rows, _, failed = guard.snapshot()
    require(
        not failed
        and guard.ledger.m0 is None
        and guard.db is None
        and guard.split is None
        and rows[0] == guard.baseline
        and rows[-1]["mode"] == "preflight",
        "resource_exit",
    )
    stable = [r for r in rows if r["mode"] == "stable"]
    require(len(stable) == 31, "window")

    def minimum(samples):
        return min(effective(r["available_kib"], r["levels"]) for r in samples)

    return dict(
        stable_samples=len(stable),
        stable_min_mib=minimum(stable),
        host_min_mib=minimum(rows),
        final_mib=minimum(rows[-1:]),
        docker_min_mib=min(
            (r["docker"]["total_bytes"] - r["docker"]["used_bytes"]) // MIB
            for r in rows
            if r["docker"] is not None
        ),
        filesystems=len(guard.ledger.low),
        initial_disk_min_bytes=min(guard.baseline["free"].values()),
        disk_min_bytes=min(guard.ledger.low.values()),
        total_growth_bytes=guard.ledger.growth,
    )


def recheck(guard, state):
    guard.check()
    require(identity.local() == state, "context_drift")
    identity.verify(state)
    guard.check()


def preflight():
    STAGE.set("IDENTITY")
    state = identity.local()
    identity.verify(state)
    STAGE.set("ADMISSION")
    run = LinuxRun(secrets.token_hex(16))
    run.create()
    with bind(run.provision_files()), Guard(capacity, preflight=True) as guard:
        STAGE.set("ENGINE")
        versions = engine(guard.check)
        STAGE.set("ADMISSION")
        guard.before_install()
        STAGE.set("INSTALL")
        install(guard.check)
        STAGE.set("ENGINE")
        require(engine(guard.check) == versions, "engine_drift")
        STAGE.set("WORKER")
        guard.check()
        fixtures.generate(guard.check, digest_only=True)
        guard.check()
        STAGE.set("COMPOSE")
        linux_inspect.resolved(read_only, guard.check)
        STAGE.set("IDENTITY")
        recheck(guard, state)
        STAGE.set("ENGINE")
        require(engine(guard.check) == versions, "engine_drift")
        STAGE.set("STABILITY")
        guard.finish_preflight()
        # The sampler stays active while the original approval is checked outside its lock.
        STAGE.set("FINAL_APPROVAL")
        recheck(guard, state)
        STAGE.set("STABILITY")
    STAGE.set("SUMMARY")
    return dict(
        name=identity.NAME,
        result="preflight_passed",
        **identity.summary(state),
        docker=versions[0],
        compose=versions[1],
        resources=resources(guard),
        checks=[
            "current_approval",
            "clean_head",
            "engine",
            "locked_client",
            "locked_math",
            "pip_check",
            "three_worker_digests",
            "loopback_port",
            "routes",
            "compose_config",
        ],
        unmeasured=UNMEASURED,
    )


def main():
    capture = io.StringIO()
    token = STAGE.set(None)
    try:
        require(len(sys.argv) == 1, "arguments")
        with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
            result = preflight()
            require(not capture.getvalue(), "unexpected_output")
            output = json.dumps(result, allow_nan=False, sort_keys=True)
    except (KeyboardInterrupt, SystemExit):
        print("PREFLIGHT_CANCELLED", flush=True)
        return 1
    except BaseException:
        print(REJECTIONS.get(STAGE.get(), "PREFLIGHT_REJECTED"), flush=True)
        return 1
    finally:
        STAGE.reset(token)
    print(output, flush=True)
    return 0


if __name__ == "__main__":

    def cancel(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, cancel)
    signal.signal(signal.SIGALRM, cancel)
    signal.alarm(480)
    sys.exit(main())
