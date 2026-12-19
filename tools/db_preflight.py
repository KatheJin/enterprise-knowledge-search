"""Network and interrupted first-start checks for scripts/start-db.ps1."""

import argparse
import json
import os
import subprocess
import sys
from ipaddress import IPv4Address, IPv4Network, ip_network

PROJECT = "eks-foundation"
VOLUME = f"{PROJECT}_pgdata"
NETWORK = f"{PROJECT}_database"
PGDATA = "/var/lib/postgresql/data"
PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def run(*args: str) -> str:
    output = subprocess.check_output(args, timeout=30)
    # wsl --list uses UTF-16LE. Commands inside the distribution return UTF-8.
    return output.decode("utf-16" if b"\0" in output else "utf-8").strip()


def linux_routes(table: str) -> list[IPv4Network]:
    """Decode Linux /proc/net/route without requiring iproute2 in Docker Desktop."""
    rows = table.splitlines()
    if not rows or "Destination" not in rows[0] or "Mask" not in rows[0]:
        raise ValueError("Cannot read WSL route table")
    routes = []
    for row in rows[1:]:
        fields = row.split()
        destination = IPv4Address(bytes.fromhex(fields[1])[::-1])
        mask = IPv4Address(bytes.fromhex(fields[7])[::-1])
        routes.append(IPv4Network(f"{destination}/{mask}", strict=False))
    return routes


def check_subnet(cidr: str, routes) -> None:
    subnet = IPv4Network(cidr)
    if subnet.prefixlen != 28 or not any(subnet.subnet_of(block) for block in PRIVATE):
        raise ValueError("Choose an aligned private IPv4 /28 for the project")
    for route in routes:
        if route.version == 4 and route.prefixlen and subnet.overlaps(route):
            raise ValueError("Project subnet overlaps a host, Docker or WSL route")


def check_networks(cidr: str, windows: list[str]) -> None:
    routes = [IPv4Network(route, strict=False) for route in windows]
    if not routes:
        raise ValueError("Missing Windows routes")
    ids = run("docker", "network", "ls", "-q").splitlines()
    if not ids:
        raise ValueError("Missing Docker networks")
    for line in run(
        "docker", "network", "inspect", *ids, "--format", "{{json .IPAM.Config}}"
    ).splitlines():
        for entry in json.loads(line) or []:
            if "Subnet" in entry:
                routes.append(ip_network(entry["Subnet"], strict=False))
    active = run("wsl.exe", "--list", "--running", "--quiet").splitlines()
    for distro in active:
        table = run("wsl.exe", "-d", distro, "--exec", "cat", "/proc/net/route")
        routes.extend(linux_routes(table))
    check_subnet(cidr, routes)
    print(f"Checked {cidr} against Windows, Docker and {len(active)} running WSL distributions.")


def verify_volume() -> str:
    info = json.loads(run("docker", "volume", "inspect", VOLUME))[0]
    labels = info.get("Labels") or {}
    if (
        info["Name"] != VOLUME
        or info["Driver"] != "local"
        or info["Scope"] != "local"
        or info.get("Options")
        or labels.get("com.docker.compose.project") != PROJECT
        or labels.get("com.docker.compose.volume") != "pgdata"
    ):
        raise ValueError("Unexpected volume owner, driver or storage options")
    if run("docker", "ps", "-aq", "--filter", f"volume={VOLUME}"):
        raise ValueError("Another container references the project volume")
    return info["CreatedAt"]


def check_empty_volume(image: str) -> None:
    created = verify_volume()
    # Use the pinned PG image's declared data directory, so there is no anonymous
    # data volume. No entrypoint initialization, network, copying or named-volume writes.
    occupied = run(
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=16",
        "--memory=32m",
        "--mount",
        f"type=volume,src={VOLUME},dst={PGDATA},readonly,volume-nocopy",
        "--entrypoint",
        "/usr/bin/find",
        image,
        PGDATA,
        "-mindepth",
        "1",
        "-maxdepth",
        "1",
        "-printf",
        "occupied",
        "-quit",
    )
    if occupied:
        raise ValueError("Project volume contains entries. Refusing initialization")
    if verify_volume() != created:
        raise ValueError("Project volume changed during inspection")
    print("Confirmed project-owned, unreferenced, empty volume using a read-only mount.")


def main():
    from eks.settings import read_secret

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume-empty-volume", action="store_true")
    args = parser.parse_args()
    if os.environ.get("DOCKER_HOST") or os.environ.get("DOCKER_TLS_VERIFY"):
        raise ValueError("Unexpected Docker host override")
    context = run("docker", "context", "show")
    endpoint = run(
        "docker", "context", "inspect", context, "--format", "{{.Endpoints.docker.Host}}"
    )
    if endpoint not in {
        "npipe:////./pipe/dockerDesktopLinuxEngine",
        "npipe:////./pipe/docker_engine",
    }:
        raise ValueError("A local Docker Desktop pipe is required")
    for name in (
        "bootstrap",
        "cluster_id",
        "dev_runtime",
        "dev_migrator",
        "test_runtime",
        "test_migrator",
    ):
        read_secret(name)
    config = json.loads(
        run("docker", "compose", "-p", PROJECT, "-f", "compose.yaml", "config", "--format", "json")
    )
    network = config["networks"]["database"]
    volume = config["volumes"]["pgdata"]
    image = config["services"]["postgres"]["image"]
    if (
        network["name"] != NETWORK
        or volume["name"] != VOLUME
        or network.get("external")
        or volume.get("external")
        or not image.startswith("postgres:16.16-bookworm@sha256:")
    ):
        raise ValueError("Unexpected Compose resources")
    check_networks(network["ipam"]["config"][0]["subnet"], sys.stdin.read().splitlines())
    if args.resume_empty_volume:
        check_empty_volume(image)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError) as exc:
        raise SystemExit(f"Preflight stopped: {exc}") from None
