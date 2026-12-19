"""Library boundary only. No CLI, workflow, installer, image acquisition or label handling."""

import contextlib
import importlib.metadata
import importlib.util
import io
import json
import logging
import os
import platform
import re
import secrets
import subprocess
import sys
from pathlib import Path

from . import linux_docker
from .contract import require
from .linux_resources import Guard
from .session import FILES, ROOT, TEMP, LinuxRun, bind, current, private

REPOSITORY = "KatheJin/enterprise-knowledge-search"
BRANCH = "codex/pgvector-exact-qualification"


def job_check(job):
    require(
        type(job) is dict
        and set(job)
        == set("repository pr branch base_ref head base workflow_sha run_id attempt".split()),
        "job_fields",
    )
    require(
        job["repository"] == REPOSITORY
        and job["branch"] == BRANCH
        and job["base_ref"] == "main"
        and type(job["pr"]) is int
        and job["pr"] == 17
        and type(job["attempt"]) is int
        and job["attempt"] == 1
        and type(job["run_id"]) is int
        and job["run_id"] > 0
        and all(re.fullmatch("[a-f0-9]{40}", job[k]) for k in ("head", "base", "workflow_sha")),
        "job",
    )


def runner(job):
    job_check(job)
    env = os.environ
    require(
        sys.platform == "linux"
        and platform.machine() == "x86_64"
        and sys.version_info[:2] == (3, 12)
        and platform.freedesktop_os_release()["VERSION_ID"] == "24.04"
        and platform.freedesktop_os_release()["ID"] == "ubuntu"
        and not any(
            k.startswith(("PG", "DOCKER_", "COMPOSE_", "ACTIONS_ID_TOKEN_"))
            or k in ("DATABASE_URL", "GITHUB_TOKEN", "GH_TOKEN")
            for k in env
        ),
        "runner",
    )
    for k, v in dict(
        GITHUB_ACTIONS="true",
        RUNNER_ENVIRONMENT="github-hosted",
        RUNNER_OS="Linux",
        RUNNER_ARCH="X64",
        RUNNER_TEMP=str(TEMP),
        GITHUB_WORKSPACE=str(ROOT),
        GITHUB_EVENT_NAME="pull_request",
        GITHUB_REPOSITORY=job["repository"],
        GITHUB_HEAD_REF=job["branch"],
        GITHUB_BASE_REF=job["base_ref"],
        GITHUB_RUN_ID=str(job["run_id"]),
        GITHUB_RUN_ATTEMPT=str(job["attempt"]),
        GITHUB_WORKFLOW_SHA=job["workflow_sha"],
    ).items():
        require(env[k] == v, "job_context")
    path = Path(env["GITHUB_EVENT_PATH"])
    require(
        path.resolve(strict=True) == path == TEMP / "_github_workflow" / "event.json", "event_path"
    )
    event = json.loads(path.read_bytes())
    pr = event["pull_request"]
    require(
        event["number"] == job["pr"]
        and pr["draft"] is True
        and pr["state"] == "open"
        and all(
            pr[k]["sha"] == job[k] and pr[k]["repo"]["full_name"] == job["repository"]
            for k in ("head", "base")
        ),
        "pull_request",
    )

    def git(*args):
        return (
            subprocess.run(
                ["/usr/bin/git", *args],
                env={"PATH": "/usr/bin:/bin"},
                cwd=ROOT,
                capture_output=True,
                timeout=5,
                check=True,
            )
            .stdout.decode()
            .strip()
        )

    require(
        git("rev-parse", "HEAD") == job["head"] and not git("status", "--porcelain"), "checkout"
    )


def capacity():
    from .linux_engine import capacity as measure

    return measure()


def perform(job, prepare, guard):
    # Only execute() supplies the monitor. The reviewed preparation code gets a check callback.
    require(type(guard) is Guard, "guard")
    guard.check()
    run = current()
    require(
        all(importlib.util.find_spec(k) is None for k in ("psycopg", "sqlalchemy", "numpy")),
        "fresh_client",
    )
    guard.check()
    approved = linux_docker.probe(linux_docker.command)
    guard.check()
    prepare(run.root, guard.check)
    guard.check()
    from . import fixtures
    from . import linux_engine as engine

    guard.check()
    runner(job)
    require(
        all(
            importlib.metadata.version(k) == v
            for k, v in (
                ("psycopg", "3.3.10"),
                ("psycopg-binary", "3.3.10"),
                ("SQLAlchemy", "2.0.59"),
            )
        ),
        "client",
    )
    guard.check()
    docker, compose = engine.check_engine()
    require((docker, compose) == approved, "engine_drift")
    guard.check()
    versions = dict(python=platform.python_version(), docker=docker, compose=compose)
    fixtures.generate(guard.check, digest_only=True)
    guard.check()
    for name in FILES:
        run.read(name)
    guard.check()
    record = engine.create(guard, approved)
    guard.check()
    start = engine.LinuxStart(record["container"], {}, "")
    return start, record, versions


def stages(job, guard, start, record, versions):
    from . import database, trial
    from . import linux_audit as audit

    run = current()
    guard.check()
    device = start.boot(record, guard)
    guard.check()
    database.provision()
    guard.check()
    database.verify_schema()
    guard.check()
    start.observe()
    expected = audit.identity(
        job,
        run.nonce,
        audit.digest(audit.encode(guard.baseline)),
        audit.digest(audit.encode([record, device, start.process])),
        versions,
        device,
    )
    folder = run.root / run.nonce
    folder.mkdir(mode=0o700)
    private(folder, True)
    report = dict(**audit.header(expected), primary=0, status="stopped", checkpoint=1, checks={})

    def checkpoint():
        audit.write(folder, "part-1.json", report)

    trial.qualify(guard, report, checkpoint, int(run.nonce[:6], 16) * 10)
    guard.check()
    start.observe()
    return folder, expected, report


def execute(job, prepare):
    runner(job)
    run = LinuxRun(secrets.token_hex(16))
    run.create()
    with bind(run.provision_files()):
        start = primary = None
        try:
            with Guard(capacity) as guard:
                start, record, versions = perform(job, prepare, guard)
                guard.check()
                result = stages(job, guard, start, record, versions)
            total, stage, failed = guard.snapshot()
            require(not failed, "monitor")
        except BaseException as exc:
            primary = exc
            raise
        finally:
            if start is not None:
                start.finish(record, primary)
        require(start.cleanup == "verified_stopped" and start.request == "confirmed", "stop")
        runner(job)
        for key in FILES:
            current().read(key)
        folder, expected, report = result
        report.update(resources=total, checkpoint=2, status="candidate")
        report["1000"]["resource_window"] = stage
        return folder, expected, report


def run(job, prepare):
    """Only a fixed object may cross this boundary. Never log an exception or a candidate."""
    capture = io.StringIO()
    log = logging.StreamHandler(capture)
    logger = logging.getLogger()
    previous = logger.handlers
    logger.handlers = [log]
    try:
        with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
            folder, expected, report = execute(job, prepare)
            from . import linux_audit as audit

            require(not capture.getvalue(), "client_output")
            report["exit"] = audit.EXIT.copy()
            seal = audit.candidate(folder, report)
            verified = audit.independent(folder, expected, seal)
            require(
                verified
                == {"qualification": "linux-ci-functional", "result": "PASS", **audit.COUNTS}
                and not capture.getvalue(),
                "verdict",
            )
            return {"qualification": "linux-ci-functional", "result": "PASS", **audit.COUNTS}
    except (KeyboardInterrupt, SystemExit):
        return {"result": "CANCELLED"}
    except BaseException:
        return {"result": "REJECTED"}
    finally:
        logger.handlers = previous
