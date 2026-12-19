"""Load only the freshly installed Client wheels in the isolated one-shot parent."""

import importlib.metadata
import importlib.util
import sys
from pathlib import Path

from .contract import require
from .session import current, owned

PINS = {"psycopg": "3.3.10", "psycopg_binary": "3.3.10", "sqlalchemy": "2.0.59"}


def clean():
    require(
        sys.flags.isolated
        and sys.flags.no_site
        and sys.dont_write_bytecode
        and sys.version_info[:2] == (3, 12)
        and not any(importlib.util.find_spec(k) for k in (*PINS, "numpy")),
        "fresh_client",
    )


def verify_source(path, root):
    require(
        path.is_relative_to(root) and path.resolve(strict=True) == path,
        "client_source",
    )
    owned(path)


def bind_client(check):
    """No site initialization, .pth processing, math path or inherited venv."""
    check()
    clean()
    run = current()
    exe = run.interpreter("client")
    base = run.root / "client"
    require(exe == base / "bin" / "python", "client_interpreter")
    site = base / "lib" / "python3.12" / "site-packages"
    for folder in (site.parent.parent, site.parent, site):
        verify_source(folder, base)
    sys.path.append(str(site))
    importlib.invalidate_caches()
    require(importlib.util.find_spec("numpy") is None, "math_in_client")
    for name, version in PINS.items():
        spec = importlib.util.find_spec(name)
        require(spec is not None and spec.origin, "client_module")
        verify_source(Path(spec.origin), site)
        dist = importlib.metadata.distribution(name.replace("_", "-"))
        require(dist.version == version and dist.locate_file("") == site, "client_distribution")
    check()
    for name, version in PINS.items():
        module = importlib.import_module(name)
        verify_source(Path(module.__file__), site)
        require(module.__version__ == version, "client_version")
    require(sys.modules["psycopg"].pq.__impl__ == "binary", "client_driver")
    for name in ("psycopg_binary.pq", "psycopg_binary._psycopg", "sqlalchemy.pool"):
        verify_source(Path(importlib.import_module(name).__file__), site)
    check()
