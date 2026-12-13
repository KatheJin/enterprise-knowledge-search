"""Regenerate the CPython 3.12 x86-64 lock from a reviewed Windows pip report."""

import json
import re
from pathlib import Path
from urllib.request import urlopen


def hashes(item):
    download = item["download_info"]
    windows = download["archive_info"]["hashes"]["sha256"]
    if download["url"].endswith("-any.whl"):
        return [windows]
    if not download["url"].endswith("-win_amd64.whl"):
        raise ValueError("Resolve on Windows x86-64 with binary wheels only")
    metadata = item["metadata"]
    url = f"https://pypi.org/pypi/{metadata['name']}/{metadata['version']}/json"
    with urlopen(url, timeout=30) as response:
        wheels = json.load(response)["urls"]
    linux = [
        wheel["digests"]["sha256"]
        for wheel in wheels
        if not wheel["yanked"]
        and re.search(r"-(cp312-cp312|py3-none)-manylinux[\w.]+_x86_64\.whl$", wheel["filename"])
    ]
    if not linux:
        raise ValueError(f"No Linux wheel for {metadata['name']}")
    return sorted({windows, *linux})


def main():
    data = json.loads(Path("artifacts/resolution.json").read_bytes())
    lines = ["# CPython 3.12 / Windows AMD64 and Linux x86-64. See docs/development.md."]
    for item in data["install"]:
        package = item["metadata"]
        name = package["name"].lower().replace("_", "-")
        # Specify the driver extra even when installing only from the lock.
        if name == "psycopg":
            name += "[binary]"
        marker = ' ; sys_platform == "win32"' if name in {"colorama", "tzdata"} else ""
        pins = " ".join("--hash=sha256:" + digest for digest in hashes(item))
        lines.append(f"{name}=={package['version']}{marker} {pins}")
    Path("requirements.lock").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
