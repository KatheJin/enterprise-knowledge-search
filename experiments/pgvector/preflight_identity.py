"""One reviewed labeled event. Use public GitHub reads without checkout credentials."""

import http.client
import json
import os
import platform
import re
import sys
from pathlib import Path
from typing import NamedTuple

from .contract import require
from .linux_ci import BRANCH, REPOSITORY, runner
from .session import ROOT, TEMP

OWNER = "KatheJin"
OWNER_ID = 195938572
REPO_ID = 1494951939
BASE = "795599578fd152b77b772eef75972b510184e46d"
NUMBER = 1
NAME = "Linux Runner Preflight"
WORKFLOW = ".github/workflows/pgvector-preflight.yml"
ENTRY = "experiments/pgvector/preflight.py"
REF = "refs/pull/17/merge"


class Workflow(NamedTuple):
    name: str
    path: str
    entry: str
    prefix: str


PREFLIGHT = Workflow(NAME, WORKFLOW, ENTRY, "pf")
FUNCTIONAL = Workflow(
    "Linux pgvector Functional Qualification",
    ".github/workflows/pgvector-functional.yml",
    "experiments/pgvector/functional.py",
    "qf",
)


def number(value, expected):
    require(type(value) is int and value == expected, "number")


def owner(user):
    number(user["id"], OWNER_ID)
    require(user["type"] == "User" and user["login"] == OWNER, "owner")


def repository(repo):
    number(repo["id"], REPO_ID)
    require(
        repo["full_name"] == REPOSITORY and repo["fork"] is False and repo["private"] is False,
        "origin",
    )
    owner(repo["owner"])


def pull(pr, head):
    number(pr["number"], 17)
    require(pr["draft"] is True and pr["state"] == "open" and pr["merged"] is False, "draft")
    for key, ref, sha in (("head", BRANCH, head), ("base", "main", BASE)):
        repository(pr[key]["repo"])
        require(pr[key]["ref"] == ref and pr[key]["sha"] == sha, "revision")


def context(event, env, policy=PREFLIGHT):
    repository(event["repository"])
    owner(event["sender"])
    number(event["number"], 17)
    require(event["action"] == "labeled", "event")
    head = event["pull_request"]["head"]["sha"]
    workflow = env["GITHUB_WORKFLOW_SHA"]
    merge = env["GITHUB_SHA"]
    require(
        all(re.fullmatch("[0-9a-f]{40}", v) for v in (head, workflow, merge))
        and len({head, BASE, merge}) == 3
        and workflow in (head, merge),
        "ref",
    )
    pull(event["pull_request"], head)
    label = event["label"]
    require(
        label["name"] == f"{policy.prefix}-{NUMBER}-{head}"
        and type(label["id"]) is int
        and label["id"] > 0,
        "approval",
    )
    expected = dict(
        GITHUB_REPOSITORY_ID=str(REPO_ID),
        GITHUB_REPOSITORY_OWNER_ID=str(OWNER_ID),
        GITHUB_REPOSITORY_OWNER=OWNER,
        GITHUB_TRIGGERING_ACTOR=OWNER,
        GITHUB_ACTOR=OWNER,
        GITHUB_ACTOR_ID=str(OWNER_ID),
        GITHUB_REF=REF,
        GITHUB_WORKFLOW=policy.name,
        GITHUB_WORKFLOW_REF=f"{REPOSITORY}/{policy.path}@{REF}",
        GITHUB_RUN_NUMBER=str(NUMBER),
        GITHUB_RUN_ATTEMPT="1",
        GITHUB_EVENT_NAME="pull_request",
        GITHUB_REPOSITORY=REPOSITORY,
        GITHUB_HEAD_REF=BRANCH,
        GITHUB_BASE_REF="main",
        RUNNER_ENVIRONMENT="github-hosted",
        RUNNER_OS="Linux",
        RUNNER_ARCH="X64",
        ImageOS="ubuntu24",
    )
    require(all(env[k] == v for k, v in expected.items()), "job")
    require(
        re.fullmatch("[1-9][0-9]{0,18}", env["GITHUB_RUN_ID"])
        and re.fullmatch(r"[0-9]{8}\.[0-9]{1,6}\.[0-9]{1,6}", env["ImageVersion"]),
        "runner_version",
    )
    job = dict(
        repository=REPOSITORY,
        pr=17,
        branch=BRANCH,
        base_ref="main",
        head=head,
        base=BASE,
        workflow_sha=workflow,
        run_id=int(env["GITHUB_RUN_ID"]),
        attempt=1,
    )
    return dict(job=job, merge=merge, label_id=label["id"], image=env["ImageVersion"])


def local(policy=PREFLIGHT):
    require(
        sys.implementation.name == "cpython"
        and sys.flags.isolated
        and sys.dont_write_bytecode
        and sys.platform == "linux"
        and sys.version_info[:2] == (3, 12)
        and Path.cwd() == ROOT
        and TEMP.resolve(strict=True) == TEMP,
        "interpreter",
    )
    path = Path(os.environ["GITHUB_EVENT_PATH"])
    require(
        path == TEMP / "_github_workflow" / "event.json" and path.resolve(strict=True) == path,
        "event_path",
    )
    state = context(json.loads(path.read_bytes()), os.environ, policy)
    runner(state["job"])
    return state


def public(path, *, raw=False):
    # Fixed HTTPS authority. Reject redirects, rate limits and partial or oversized replies.
    connection = http.client.HTTPSConnection("api.github.com", timeout=5)
    try:
        connection.request(
            "GET",
            f"/repos/{REPOSITORY}/{path}",
            headers={
                "User-Agent": "eks-preflight",
                "Cache-Control": "no-cache",
                "Accept": "application/vnd.github.raw+json"
                if raw
                else "application/vnd.github+json",
            },
        )
        with connection.getresponse() as result:
            require(result.status == 200, "github")
            data = result.read(1024**2 + 1)
            require(0 < len(data) <= 1024**2, "response")
            return data if raw else json.loads(data)
    finally:
        connection.close()


def verify(state, policy=PREFLIGHT):
    """The event grants scope. Current PR and run state can only revoke it."""
    job = state["job"]
    run = public(f"actions/runs/{job['run_id']}")
    number(run["id"], job["run_id"])
    number(run["run_number"], NUMBER)
    number(run["run_attempt"], 1)
    repository(run["repository"])
    owner(run["actor"])
    owner(run["triggering_actor"])
    require(
        run["event"] == "pull_request"
        and run["status"] == "in_progress"
        and run["path"] == policy.path
        and run["name"] == policy.name
        and run["head_sha"] in (job["head"], state["merge"]),
        "workflow",
    )
    for path, sha in ((policy.path, job["workflow_sha"]), (policy.entry, job["head"])):
        file = ROOT / path
        require(
            file.resolve(strict=True) == file
            and public(f"contents/{path}?ref={sha}", raw=True) == file.read_bytes(),
            "reviewed_bytes",
        )
    for ref, sha in (("main", BASE), (BRANCH, job["head"])):
        actual = public(f"git/ref/heads/{ref}")
        require(
            actual["ref"] == f"refs/heads/{ref}"
            and actual["object"]["type"] == "commit"
            and actual["object"]["sha"] == sha,
            "live_branch",
        )
    pr = public("pulls/17")
    pull(pr, job["head"])
    require(
        pr["merge_commit_sha"] == state["merge"]
        and any(
            label["name"] == f"{policy.prefix}-{NUMBER}-{job['head']}"
            and type(label["id"]) is int
            and label["id"] == state["label_id"]
            for label in pr["labels"]
        ),
        "approval_revoked",
    )


def summary(state):
    job = state["job"]
    return dict(
        head=job["head"],
        base=job["base"],
        merge_sha=state["merge"],
        workflow_sha=job["workflow_sha"],
        run_id=job["run_id"],
        run_number=NUMBER,
        run_attempt=job["attempt"],
        runner_image=state["image"],
        python=platform.python_version(),
    )
