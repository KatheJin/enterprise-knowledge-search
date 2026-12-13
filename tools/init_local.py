"""Generate local credentials once, before initializing a new project volume."""

import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    env = ROOT / ".env"
    if not env.exists():
        with env.open("x", encoding="utf-8") as target:
            target.write((ROOT / ".env.example").read_text(encoding="utf-8"))
    directory = ROOT / ".eks-secrets"
    if directory.exists():
        raise SystemExit("Local secrets already exist. Refusing to replace them.")
    directory.mkdir(mode=0o700)
    for name in (
        "bootstrap",
        "cluster_id",
        "dev_runtime",
        "dev_migrator",
        "test_runtime",
        "test_migrator",
    ):
        path = directory / name
        # Compose bind-mounts each file into the container for its postgres UID.
        # The private (0700) parent directory restricts access on the host.
        path.touch(mode=0o644, exist_ok=False)
        path.write_text(secrets.token_hex(32), encoding="ascii")
        path.chmod(0o644)
    print("Initialized project-local credentials. Keep .eks-secrets with its PostgreSQL volume.")


if __name__ == "__main__":
    main()
