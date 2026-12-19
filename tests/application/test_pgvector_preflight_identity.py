"""Adversarial labeled events and public responses. No runner or network required."""

import copy
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from experiments.pgvector import linux_ci
from experiments.pgvector import preflight as pf
from experiments.pgvector import preflight_identity as identity
from experiments.pgvector.contract import Rejected
from experiments.pgvector.preflight_identity import local as check_checkout

HEAD = "a" * 40
MERGE = "b" * 40
LABEL = "pf-1-" + HEAD


@pytest.fixture
def approval(monkeypatch):
    actor = dict(login="KatheJin", id=195938572, type="User")
    repo = dict(
        id=1494951939, full_name=identity.REPOSITORY, private=False, fork=False, owner=actor
    )
    label = dict(name=LABEL, id=123)
    pr = dict(
        number=17,
        state="open",
        draft=True,
        merged=False,
        merge_commit_sha=MERGE,
        head=dict(sha=HEAD, repo=copy.deepcopy(repo), ref=identity.BRANCH),
        base=dict(sha=identity.BASE, repo=copy.deepcopy(repo), ref="main"),
        labels=[label],
    )
    event = dict(
        repository=copy.deepcopy(repo),
        sender=actor,
        number=17,
        action="labeled",
        label=label.copy(),
        pull_request=pr,
    )
    env = dict(
        GITHUB_REPOSITORY_ID="1494951939",
        GITHUB_REPOSITORY_OWNER_ID="195938572",
        GITHUB_REPOSITORY_OWNER="KatheJin",
        GITHUB_ACTOR="KatheJin",
        GITHUB_TRIGGERING_ACTOR="KatheJin",
        GITHUB_ACTOR_ID="195938572",
        GITHUB_REF="refs/pull/17/merge",
        GITHUB_WORKFLOW=identity.NAME,
        GITHUB_WORKFLOW_REF=f"{identity.REPOSITORY}/{identity.WORKFLOW}@refs/pull/17/merge",
        GITHUB_RUN_NUMBER="1",
        GITHUB_RUN_ATTEMPT="1",
        GITHUB_RUN_ID="321",
        GITHUB_SHA=MERGE,
        GITHUB_WORKFLOW_SHA=MERGE,
        GITHUB_EVENT_NAME="pull_request",
        GITHUB_REPOSITORY=identity.REPOSITORY,
        GITHUB_HEAD_REF=identity.BRANCH,
        GITHUB_BASE_REF="main",
        RUNNER_ENVIRONMENT="github-hosted",
        RUNNER_OS="Linux",
        RUNNER_ARCH="X64",
        ImageOS="ubuntu24",
        ImageVersion="20261201.1.0",
    )
    run = dict(
        id=321,
        run_number=1,
        run_attempt=1,
        actor=actor.copy(),
        triggering_actor=actor.copy(),
        repository=copy.deepcopy(repo),
        event="pull_request",
        status="in_progress",
        path=identity.WORKFLOW,
        name=identity.NAME,
        head_sha=HEAD,
    )
    data = dict(
        event=event,
        env=env,
        run=run,
        live=copy.deepcopy(pr),
        main=identity.BASE,
        branch=HEAD,
        workflow=(identity.ROOT / identity.WORKFLOW).read_bytes(),
        entry=(identity.ROOT / identity.ENTRY).read_bytes(),
    )

    def get(path, *, raw=False):
        if raw:
            return {
                f"contents/{identity.WORKFLOW}?ref={MERGE}": data["workflow"],
                f"contents/{identity.ENTRY}?ref={HEAD}": data["entry"],
            }[path]
        if path.startswith("git/ref/heads/"):
            return {
                "ref": path.replace("git/ref/", "refs/"),
                "object": {
                    "type": "commit",
                    "sha": data["main" if path.endswith("/main") else "branch"],
                },
            }
        return {"actions/runs/321": run, "pulls/17": data["live"]}[path]

    monkeypatch.setattr(identity, "public", get)
    monkeypatch.setattr(identity, "local", lambda: identity.context(event, env))
    monkeypatch.setattr(sys, "argv", ["preflight.py"])
    return data


def test_owner_approval(approval):
    state = identity.local()
    identity.verify(state)
    assert state["job"]["head"] == HEAD and state["merge"] == MERGE
    assert state["job"]["workflow_sha"] == MERGE
    assert state["label_id"] == 123


@pytest.mark.parametrize(
    "field,value",
    [
        ("event.repository.id", 1494951939.0),
        ("event.repository.full_name", "wrong"),
        ("event.repository.owner.id", 1),
        ("event.repository.private", True),
        ("event.sender.id", 7),
        ("event.sender.login", "kathejin"),
        ("event.sender.type", "Bot"),
        ("event.action", "synchronize"),
        ("event.action", "opened"),
        ("event.number", 18),
        ("event.pull_request.number", 17.0),
        ("event.pull_request.draft", 1),
        ("event.pull_request.state", "closed"),
        ("event.pull_request.head.repo.fork", True),
        ("event.pull_request.base.repo.id", 0),
        ("event.pull_request.head.ref", "other"),
        ("event.pull_request.base.sha", "c" * 40),
        ("event.pull_request.head.sha", "d" * 40),
        ("event.label.name", "unrelated"),
        ("event.label.name", "PF-1-" + HEAD),
        ("event.label.name", "pf-01-" + HEAD),
        ("event.label.name", "qualify-1-" + HEAD),
        ("event.label.name", LABEL[:-1]),
        ("env.GITHUB_WORKFLOW_SHA", "d" * 40),
        ("env.GITHUB_WORKFLOW_REF", "other"),
        ("env.GITHUB_TRIGGERING_ACTOR", "other"),
        ("env.GITHUB_ACTOR_ID", "11"),
        ("env.GITHUB_EVENT_NAME", "pull_request_target"),
        ("env.RUNNER_ENVIRONMENT", "self-hosted"),
        ("env.GITHUB_RUN_NUMBER", "2"),
        ("env.GITHUB_RUN_ATTEMPT", "2"),
        ("env.GITHUB_RUN_NUMBER", "01"),
        ("env.GITHUB_RUN_ID", "03"),
        ("env.ImageVersion", "not-public"),
        ("run.run_number", 2),
        ("run.run_attempt", 2),
        ("main", "d" * 40),
        ("branch", "c" * 40),
        ("run.path", "rogue"),
        ("run.status", "cancelled"),
        ("run.triggering_actor.id", 8),
        ("run.head_sha", "d" * 40),
        ("live.labels", []),
        ("live.labels", [dict(name=LABEL, id=5)]),
        ("live.head.sha", "c" * 40),
        ("live.base.sha", "d" * 40),
        ("live.draft", False),
        ("live.merge_commit_sha", HEAD),
        ("workflow", b"changed"),
        ("entry", b"changed"),
    ],
)
def test_no_work_on_drift(approval, field, value, monkeypatch, capsys):
    node = approval
    *path, key = field.split(".")
    for k in path:
        node = node[k]
    node[key] = value
    expensive = Mock()
    for name in ("LinuxRun", "install", "engine", "child"):
        monkeypatch.setattr(pf, name, expensive)
    assert pf.main() == 1
    expensive.assert_not_called()
    assert capsys.readouterr() == ("PREFLIGHT_REJECTED IDENTITY\n", "")


def test_consumed_number_or_missing_authorization(approval, monkeypatch):
    approval["env"]["GITHUB_RUN_NUMBER"] = "2"
    approval["event"]["label"]["name"] = "pf-2-" + HEAD
    with pytest.raises(Rejected):
        identity.local()
    approval["env"]["GITHUB_RUN_NUMBER"] = "1"
    approval["event"]["label"]["name"] = LABEL
    monkeypatch.setattr(identity, "public", Mock(side_effect=TimeoutError()))
    monkeypatch.setattr(pf, "LinuxRun", Mock())
    with pytest.raises(TimeoutError):
        pf.preflight()
    pf.LinuxRun.assert_not_called()


def test_public_lookup_cannot_redirect(monkeypatch):
    from unittest.mock import MagicMock

    connection = MagicMock()
    connection.getresponse.return_value.__enter__.return_value.status = 302
    constructor = Mock(return_value=connection)
    monkeypatch.setattr(identity.http.client, "HTTPSConnection", constructor)
    with pytest.raises(Rejected):
        identity.public("pulls/17")
    constructor.assert_called_once_with("api.github.com", timeout=5)
    args, options = connection.request.call_args
    assert args == ("GET", "/repos/KatheJin/enterprise-knowledge-search/pulls/17")
    assert "Authorization" not in options["headers"]
    connection.close.assert_called_once()


def test_workflow_boundary():
    source = (identity.ROOT / identity.WORKFLOW).read_text(encoding="utf8")
    assert "branches: [main]" in source and "types: [labeled]" in source
    assert "github.event.label.name == format(" in source
    assert "github.event.pull_request.head.sha" in source
    assert (
        identity.BASE in source
        and str(identity.OWNER_ID) in source
        and str(identity.REPO_ID) in source
    )
    assert source.count("runs-on:") == 1 and "runs-on: ubuntu-24.04" in source
    assert source.count("run: ") == 1 and f"run: python -I -B {identity.ENTRY}" in source
    assert "contents: read" in source and "persist-credentials: false" in source
    for bad in (
        "pull_request_target",
        "push:",
        "workflow_dispatch",
        "schedule:",
        "secrets.",
        "actions/cache",
        "upload-artifact",
        "self-hosted",
        "id-token",
        "qualification.py",
    ):
        assert bad not in source


@pytest.mark.parametrize(
    "fault", ["none", "dirty", "other_sha", "wrong_temp", "inherited", "event_link"]
)
def test_strict_local_checkout(approval, tmp_path, monkeypatch, fault):
    event = tmp_path / "_github_workflow" / "event.json"
    event.parent.mkdir()
    event.write_text(json.dumps(approval["event"]), encoding="utf8")
    env = approval["env"]
    env.update(
        GITHUB_ACTIONS="true",
        RUNNER_TEMP=str(tmp_path),
        GITHUB_WORKSPACE=str(identity.ROOT),
        GITHUB_EVENT_PATH=str(event),
    )
    if fault == "wrong_temp":
        env["RUNNER_TEMP"] = "other"
    if fault == "inherited":
        env["DOCKER_HOST"] = "forbidden"
    if fault == "event_link":
        env["GITHUB_EVENT_PATH"] = str(tmp_path)
    platform = SimpleNamespace(
        machine=lambda: "x86_64",
        freedesktop_os_release=lambda: dict(ID="ubuntu", VERSION_ID="24.04"),
    )
    system = SimpleNamespace(
        implementation=SimpleNamespace(name="cpython"),
        flags=SimpleNamespace(isolated=True),
        version_info=(3, 12),
        dont_write_bytecode=True,
        platform="linux",
    )
    for mod in (identity, linux_ci):
        monkeypatch.setattr(mod, "sys", system)
        monkeypatch.setattr(mod, "os", SimpleNamespace(environ=env))
        monkeypatch.setattr(mod, "TEMP", tmp_path)
    monkeypatch.setattr(linux_ci, "platform", platform)

    def git(args, **kw):
        assert args[0] == "/usr/bin/git"
        if args[1] == "status":
            return SimpleNamespace(stdout=b"?? untracked" if fault == "dirty" else b"")
        assert args[1:] == ["rev-parse", "HEAD"]
        return SimpleNamespace(stdout=b"d" * 40 if fault == "other_sha" else HEAD.encode())

    monkeypatch.setattr(linux_ci, "subprocess", SimpleNamespace(run=git))
    if fault == "none":
        assert check_checkout()["job"]["head"] == HEAD
    else:
        with pytest.raises(Rejected):
            check_checkout()
