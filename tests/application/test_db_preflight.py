"""Regression tests for the Windows first-start guard, without live Docker mutations."""

import json
import subprocess
from ipaddress import IPv4Network
from unittest.mock import Mock

import pytest

from eks.settings import Settings
from tools import db_preflight as guard

TABLE = """Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT
eth0 00000000 016018AC 0003 0 0 0 00000000 0 0 0
eth0 006018AC 00000000 0001 0 0 0 00F0FFFF 0 0 0
"""
CIDR = "10.246.210.0/28"


def test_project_override_and_wsl_endianness(monkeypatch):
    monkeypatch.setenv("EKS_DB_SUBNET", "10.42.5.0/28")
    config = Settings(_env_file=None, environment="test", db_port=5433, api_port=8001)
    assert config.db_subnet == IPv4Network("10.42.5.0/28")
    routes = guard.linux_routes(TABLE)
    assert routes == [IPv4Network("0.0.0.0/0"), IPv4Network("172.24.96.0/20")]
    guard.check_subnet(str(config.db_subnet), routes)
    with pytest.raises(ValueError):
        guard.linux_routes("unavailable")


@pytest.mark.parametrize("cidr", ["10.246.210.1/28", "10.0.0.0/8", "127.0.0.0/28", "8.8.8.0/28"])
def test_reject_non_private_or_invalid_subnets(cidr):
    with pytest.raises(ValueError):
        guard.check_subnet(cidr, [])


@pytest.mark.parametrize("cidr", [CIDR, "172.24.96.0/28", "192.168.99.0/28"])
def test_conflicts_in_any_inventory_stop_startup(monkeypatch, cidr):
    responses = ["bridge", json.dumps([{"Subnet": "192.168.99.0/24"}]), "running-linux", TABLE]
    commands = Mock(side_effect=responses)
    monkeypatch.setattr(guard, "run", commands)
    with pytest.raises(ValueError, match="overlaps"):
        guard.check_networks(cidr, ["10.246.210.1/32"])
    assert commands.call_args.args == (
        "wsl.exe",
        "-d",
        "running-linux",
        "--exec",
        "cat",
        "/proc/net/route",
    )


def volume(**changes):
    data = {
        "Name": guard.VOLUME,
        "Scope": "local",
        "Driver": "local",
        "Options": None,
        "CreatedAt": "original",
        "Labels": {
            "com.docker.compose.project": guard.PROJECT,
            "com.docker.compose.volume": "pgdata",
        },
    }
    return json.dumps([data | changes])


@pytest.mark.parametrize(
    "changes",
    [
        {"Name": "unrelated"},
        {"Labels": None},
        {"Driver": "other"},
        {"Options": {"type": "bind"}},
        {"Labels": {"com.docker.compose.project": "other"}},
    ],
)
def test_unrecognized_volume_never_mounted(monkeypatch, changes):
    commands = Mock(return_value=volume(**changes))
    monkeypatch.setattr(guard, "run", commands)
    with pytest.raises(ValueError, match="Unexpected volume"):
        guard.check_empty_volume("image")
    commands.assert_called_once_with("docker", "volume", "inspect", guard.VOLUME)


@pytest.mark.parametrize(
    "responses",
    [
        [volume(), "stopped-container"],
        [volume(), "", "occupied"],
        [volume(), "", "", volume(CreatedAt="replacement"), ""],
        [volume(), "", "", volume(), "new-container"],
        [volume(), "", subprocess.CalledProcessError(1, "inspection")],
    ],
)
def test_unsafe_or_failed_inspection_stops_recovery(monkeypatch, responses):
    monkeypatch.setattr(guard, "run", Mock(side_effect=responses))
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        guard.check_empty_volume("image")


def test_empty_inspection_is_read_only_and_rechecks_usage(monkeypatch):
    commands = Mock(side_effect=[volume(), "", "", volume(), ""])
    monkeypatch.setattr(guard, "run", commands)
    guard.check_empty_volume("image")
    first, users, probe, second, recheck = commands.call_args_list
    assert first == second and users == recheck
    assert users.args == ("docker", "ps", "-aq", "--filter", f"volume={guard.VOLUME}")
    assert "--network=none" in probe.args and "--read-only" in probe.args
    assert "--pull=never" in probe.args
    assert probe.args[probe.args.index("--mount") + 1].endswith(",readonly,volume-nocopy")
    assert probe.args[probe.args.index("--entrypoint") + 1] == "/usr/bin/find"


def test_remote_context_never_contacts_daemon(monkeypatch):
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_TLS_VERIFY", raising=False)
    monkeypatch.setattr("sys.argv", ["preflight", "--resume-empty-volume"])
    commands = Mock(side_effect=["remote", "tcp://remote.invalid:2376"])
    monkeypatch.setattr(guard, "run", commands)
    with pytest.raises(ValueError, match="local Docker"):
        guard.main()
    assert all(call.args[:2] == ("docker", "context") for call in commands.call_args_list)
