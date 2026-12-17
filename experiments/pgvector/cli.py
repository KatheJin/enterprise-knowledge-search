"""Explicit, fail-closed lifecycle for a single, reviewed local experiment."""

import argparse
import contextlib
import hashlib
import io
import json
import logging
import re
import subprocess
import sys
import time
import traceback
import uuid

import psycopg

from .contract import PIN, Rejected, require
from .database import connect, finish_pending, provision, reader_pool, verify_schema
from .fixtures import FINGERPRINTS, generate
from .host import (
    FILES,
    HERE,
    IMAGE,
    OUTPUT,
    PRIVATE,
    PROJECT,
    ROLES,
    Monitor,
    acquire,
    active_wsl,
    create_secrets,
    docker,
    endpoint,
    identity,
    image_id,
    network_check,
    preflight,
    run,
    secret,
    stability,
    windows,
)
from .trial import CANARY, negative, qualify

IDFILE = PRIVATE / "identity.json"
COMPLETE = PRIVATE / "initialized"
COMPOSE = HERE / "compose.yaml"


def save_once(path, data):
    with path.open("x", encoding="ascii") as dest:
        json.dump(data, dest, sort_keys=True)


def prepare():
    endpoint()
    network_check()
    image_id()
    preflight()
    create_secrets()
    args = (
        "compose",
        "--project-directory",
        str(HERE),
        "--env-file",
        str(PRIVATE / "compose.env"),
        "-p",
        PROJECT,
        "-f",
        str(COMPOSE),
    )
    config = json.loads(docker(*args, "config", "--format", "json"))
    service = config["services"]["postgres"]
    require(
        list(config["services"]) == ["postgres"]
        and service["image"] == IMAGE
        and service["pull_policy"] == "never"
        and not service.get("build"),
        "compose",
    )
    preflight()
    docker(
        *args, "create", "--no-build", "--pull", "never", "--no-recreate", "postgres", timeout=60
    )
    record, state = identity()
    require(state["Status"] == "created", "unexpected_start")
    save_once(IDFILE, record)


def verified(first):
    want = json.loads(IDFILE.read_text(encoding="ascii"))
    got, state = identity()
    require(want == got and not state["OOMKilled"] and not state["Running"], "resource_identity")
    if first == "pending":
        require(
            state["Status"] == "exited" and state["ExitCode"] == 0 and not COMPLETE.exists(),
            "pending_only",
        )
    elif first:
        require(state["Status"] == "created" and not COMPLETE.exists(), "partial_setup")
    else:
        require(
            state["Status"] == "exited"
            and state["ExitCode"] == 0
            and json.loads(COMPLETE.read_text(encoding="ascii")) == got,
            "not_initialized",
        )
    return got


def scan(data):
    tokens = [CANARY, *[secret(name) for name in (*ROLES, "proof", "marker")]]
    require(
        not any(value in data for value in tokens)
        and not re.search(r"SCRAM-SHA-256\$|\[(?:[-+eE.\d]+,){12}|\b[0-9a-f]{64}\b", data),
        "log_leak",
    )


def check_logs(cid):
    # The Docker CLI routes the container's PostgreSQL stderr to its own stderr.
    result = subprocess.run(
        ["docker", "--context", "desktop-linux", "logs", cid], capture_output=True, timeout=12
    )
    require(result.returncode == 0, "log_read")
    scan((result.stdout + result.stderr).decode(errors="replace"))


def local_credentials():
    require(len({secret(key) for key in FILES}) == len(FILES), "credential_inventory")
    require(
        (PRIVATE / "compose.env").read_text(encoding="ascii")
        == "LAB_INSTANCE=" + secret("instance") + "\n",
        "instance_file",
    )
    for file in (IDFILE, COMPLETE, PRIVATE / "compose.env"):
        require(file.resolve() == file and file.is_file(), "identity_files")
    return hashlib.sha256(b"".join(secret(key).encode() for key in FILES)).digest()


def check_resume():
    """Never start Desktop or a database. Password authentication requires a running server."""
    endpoint()
    active_wsl()
    docker("info", "--format", "{{.OSType}}")
    local_credentials()
    verified(False)
    network_check(resume=True)
    print("retained_lab_stopped_identity_and_limits_ok", flush=True)
    preflight(full=True)


@contextlib.contextmanager
def running(first):
    endpoint()
    active_wsl()
    network_check(resume=True)
    record = verified(first)
    cid = record["container"]
    readings = []
    if not first:
        credentials = local_credentials()
        readings = stability()
        require(credentials == local_credentials() and verified(False) == record, "resume_drift")
    limits = preflight(full=not first)
    started = False
    try:
        require(
            docker("inspect", cid, "--format", "{{.State.Running}}") == "false", "external_start"
        )
        if not first:
            readings.append(windows())
            require(readings[-1] >= 4352, "final_host")
        docker("start", cid, timeout=45)
        started = True
        for _ in range(45):
            readings.append(windows())
            require(readings[-1] >= 2048, "host_boot")
            state = json.loads(docker("inspect", cid, "--format", "{{json .State}}"))
            require(state["Running"] and not state["OOMKilled"], "boot")
            if state["Health"]["Status"] == "healthy":
                break
            time.sleep(1)
        else:
            raise Rejected("health_timeout")
        require(identity()[0] == record, "changed_container")
        binding = docker("port", cid, "5432/tcp")
        require(binding == "127.0.0.1:5434", "binding")
        with Monitor(cid, limits, readings) as guard:
            yield record, guard
    finally:
        # Only the exact container whose stopped identity was verified may be stopped.
        if started and docker("inspect", cid, "--format", "{{.State.Running}}") == "true":
            docker("stop", "--timeout", "30", cid, timeout=45)
        state = json.loads(docker("inspect", cid, "--format", "{{json .State}}"))
        require(
            state["Status"] == "exited" and not state["OOMKilled"] and state["ExitCode"] == 0,
            "stop",
        )
        check_logs(cid)
        print("verified_lab_stopped", flush=True)


def initialize():
    with running(True) as (record, guard):
        guard.check()
        provision()
        guard.check()
        verify_schema()
    save_once(COMPLETE, record)


def recover():
    with running("pending") as (record, guard):
        guard.check()
        finish_pending()
        guard.check()
        verify_schema()
    save_once(COMPLETE, record)


def probe():
    """Isolate the fault matrix. This cannot emit a qualification result."""
    report = {"checks": {}}
    with running(False) as (_, guard):
        verify_schema()
        _, edge = generate(guard.check)
        with reader_pool() as pool, connect("writer") as writer, connect("diagnostic") as diag:
            negative(edge, guard, pool, writer, diag, report, int(uuid.uuid4().hex[:6], 16) * 10)
    print(json.dumps(report))


def guarded_trial():
    require(not run("git", "status", "--porcelain"), "dirty_tree")
    revision = run("git", "rev-parse", "HEAD")
    folder = OUTPUT / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=False)
    report = {
        "format": 2,
        "run": folder.name,
        "status": "stopped",
        "profile": PIN,
        "inputs": FINGERPRINTS,
        "image": IMAGE,
        "code": revision,
        "primary": 0,
        "checks": {},
    }
    seq = 0

    def checkpoint():
        nonlocal seq
        seq += 1
        report["checkpoint"] = seq
        save_once(folder / f"part-{seq}.json", report)
        print(json.dumps({"primary": report["primary"], "checkpoint": seq}), flush=True)

    captured = io.StringIO()
    handler = logging.StreamHandler(captured)
    logging.getLogger().addHandler(handler)
    guard = None
    try:
        with running(False) as (_, guard):
            verify_schema()
            report["resources"] = guard.snapshot()[0]
            report["initial"] = guard.initial
            with contextlib.redirect_stderr(captured):
                qualify(guard, report, checkpoint, int(folder.name[:6], 16) * 10)
        total, stage, failed = guard.snapshot()
        require(not failed, "monitor_exit")
        report["resources"] = total
        report["1000"]["resource_window"] = stage
        require(
            report["primary"] == 10800
            and run("git", "rev-parse", "HEAD") == revision
            and not run("git", "status", "--porcelain"),
            "completion",
        )
    except BaseException:
        if guard is not None:
            total, stage, failed = guard.snapshot()
            report["resources"] = total
            report["monitor_failed"] = failed
            if guard.decision is not None:
                report["stage_b_estimate"] = guard.decision
            if str(report.get("stage")) in report:
                report[str(report["stage"])]["resource_window"] = stage
        checkpoint()
        raise
    finally:
        logging.getLogger().removeHandler(handler)
        # Stopped runs must pass the same in-memory leakage check.
        scan(captured.getvalue())
    from .audit import validate

    report["exit"] = {
        "worker_reaped": True,
        "monitor_clean": True,
        "container_exit": 0,
        "docker_log_clean": True,
        "client_log_clean": True,
    }
    checkpoint()
    report["status"] = "complete"
    validate(json.loads(json.dumps(report, allow_nan=False)), revision)
    data = json.dumps(report, sort_keys=True, allow_nan=False).encode()
    (folder / "aggregate.json").write_bytes(data)
    save_once(
        folder / "complete.json",
        {
            "sha256": hashlib.sha256(data).hexdigest(),
            "run": folder.name,
            "code": revision,
            "checkpoint": seq,
            "parts": [
                hashlib.sha256((folder / f"part-{n}.json").read_bytes()).hexdigest()
                for n in range(1, seq + 1)
            ],
        },
    )
    print("qualified_10800", flush=True)


def failure(exc):
    # No driver text, locals, SQL, bound values, host paths or tracebacks.
    frames = traceback.extract_tb(exc.__traceback__)
    result = {
        "status": "stopped",
        "kind": type(exc).__name__,
        "frames": [(f.name, f.lineno) for f in frames if "pgvector" in f.filename],
    }
    if isinstance(exc, Rejected) and re.fullmatch("[a-zA-Z0-9_]+", str(exc)):
        result["reason"] = str(exc)
    if isinstance(exc, psycopg.Error):
        result["state"] = exc.sqlstate
        result["position"] = exc.diag.statement_position
        result["internal_position"] = exc.diag.internal_position
        result["timeout"] = "statement timeout" in (exc.diag.message_primary or "")
        lines = re.findall(r"line (\d+)", exc.diag.context or "")
        result["function_lines"] = [int(x) for x in lines[:3]]
    return result


def main():
    actions = {
        "check-resume": check_resume,
        "check": lambda: (endpoint(), network_check(), preflight()),
        "acquire": acquire,
        "prepare": prepare,
        "initialize": initialize,
        "finish-pending": recover,
        "probe": probe,
        "qualify": guarded_trial,
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=actions)
    action = parser.parse_args().action
    try:
        actions[action]()
    except (Exception, KeyboardInterrupt) as exc:
        print(json.dumps(failure(exc)), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
