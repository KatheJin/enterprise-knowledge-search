"""Fresh isolated interpreters with tiny, synthetic distributions. No pip or database calls."""

import os
import subprocess
import sys
from unittest.mock import Mock

import pytest
from test_pgvector_linux_audit import example, store

from experiments.pgvector import linux_audit as audit
from experiments.pgvector import linux_client as client
from experiments.pgvector import session
from experiments.pgvector.contract import Rejected


def isolated(script, root):
    return subprocess.run(
        [sys.executable, "-I", "-B", "-S", "-c", script, str(session.ROOT), str(root)],
        capture_output=True,
        timeout=20,
    )


def test_audit_is_independent_of_both_environments(tmp_path):
    check = isolated(
        """
import sys, importlib.util
sys.path.insert(0,sys.argv[1])
from experiments.pgvector import linux_ci, linux_audit
assert all(importlib.util.find_spec(k) is None for k in ('psycopg', 'sqlalchemy', 'numpy'))
try:
    from experiments.pgvector import linux_engine
except ModuleNotFoundError as exc:
    assert exc.name == 'psycopg'
else:
    raise AssertionError
""",
        tmp_path,
    )
    assert (check.returncode, check.stdout, check.stderr) == (0, b"", b"")
    doc, first, expected = example()
    doc["checks"]["row_roundtrips"] -= 1
    args = store(tmp_path, doc, first, expected)
    with pytest.raises(Rejected, match="offline_audit"):
        audit.independent(*args)


@pytest.mark.parametrize(
    "fault", ["ok", "missing", "math", "version", "metadata", "foreign", "driver", "interpreter"]
)
def test_private_client_binding(tmp_path, fault):
    site = tmp_path / "client" / "lib" / "python3.12" / "site-packages"
    for name, version in client.PINS.items():
        folder = site / name
        folder.mkdir(parents=True)
        value = "wrong" if fault == "version" and name == "sqlalchemy" else version
        source = f"__version__ = {value!r}\n"
        if name == "psycopg":
            driver = "python" if fault == "driver" else "binary"
            source += (
                f"from types import SimpleNamespace\npq = SimpleNamespace(__impl__={driver!r})\n"
            )
        if fault == "foreign" and name == "psycopg_binary":
            source += "__file__ = __import__('sys').argv[2] + '/outside'\n"
        (folder / "__init__.py").write_text(source, encoding="utf8")
        meta = site / f"{name}-{version}.dist-info"
        meta.mkdir()
        if fault == "metadata" and name == "psycopg_binary":
            version = "0.0"
        (meta / "METADATA").write_text(f"Name: {name}\nVersion: {version}\n", encoding="utf8")
    (site / "sqlalchemy" / "pool.py").touch()
    (site / "psycopg_binary" / "pq.py").touch()
    if fault != "missing":
        (site / "psycopg_binary" / "_psycopg.py").touch()
    if fault == "math":
        (site / "numpy.py").touch()
    result = isolated(
        """
import os, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,sys.argv[1])
from experiments.pgvector import linux_client as client
root = Path(sys.argv[2])
if os.name == "nt":
    # Only the POSIX owner and mode check is substituted on Windows.
    from unittest.mock import Mock
    client.owned = Mock()
client.current = lambda: SimpleNamespace(root=root, interpreter=lambda name: root / """
        + repr("math" if fault == "interpreter" else "client")
        + """ / 'bin' / 'python')
client.bind_client(lambda: None)
""",
        tmp_path,
    )
    assert (result.returncode == 0) == (fault == "ok")
    assert not result.stdout


@pytest.mark.skipif(os.name != "posix", reason="POSIX runner permissions")
@pytest.mark.parametrize(
    "fault", ["ok", "system", "link", "executable", "writable", "writable_exe", "version"]
)
def test_interpreter_copy_and_config(monkeypatch, tmp_path, fault):
    import shutil

    monkeypatch.setattr(session, "TEMP", tmp_path)
    run = session.LinuxRun("b" * 32)
    run.create()
    venv = run.root / "client"
    venv.mkdir(mode=0o700)
    (venv / "bin").mkdir(mode=0o700)
    exe = venv / "bin" / "python"
    if fault == "link":
        exe.symlink_to(sys.executable)
    elif fault == "executable":
        exe.write_bytes(b"wrong")
        exe.chmod(0o700)
    else:
        # POSIX venv --copies sets 0755 independently of the source tool cache's mode.
        shutil.copyfile(sys.executable, exe)
        exe.chmod(0o775 if fault == "writable_exe" else 0o755)
    cfg = venv / "pyvenv.cfg"
    version = "3.12.999" if fault == "version" else ".".join(map(str, sys.version_info[:3]))
    cfg.write_text(f"version = {version}\ninclude-system-site-packages = false\n")
    if fault == "system":
        cfg.write_text(cfg.read_text() + "include-system-site-packages = true\n")
    cfg.chmod(0o666 if fault == "writable" else 0o600)
    if fault == "ok":
        assert run.interpreter("client") == exe
    elif fault in ("writable", "writable_exe"):
        with pytest.raises(Rejected, match="environment_owner"):
            run.interpreter("client")
    else:
        reason = {
            "system": "environment_config",
            "link": "environment_path",
            "executable": "environment_path",
            "version": "isolated_environment",
        }[fault]
        with pytest.raises(Rejected, match=reason):
            run.interpreter("client")


def test_import_rejected_before_touching_environment(monkeypatch):
    run = Mock()
    monkeypatch.setattr(client, "current", run)
    with pytest.raises(Rejected, match="fresh_client"):
        client.bind_client(Mock())
    run.assert_not_called()
