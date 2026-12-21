"""No worker, model or existing credential paths are opened here."""

import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from experiments.pgvector import database, fixtures, session
from experiments.pgvector.contract import Rejected


def test_context_and_windows_path(monkeypatch):
    with pytest.raises(Rejected, match="missing_run"):
        database.proof(1, 1)
    monkeypatch.setattr(session, "sys", SimpleNamespace(platform="win32"))
    with pytest.raises(Rejected):
        session.LinuxRun("b" * 32)
    with session.bind(session.WindowsRun()):
        assert (
            session.current().worker()
            == session.ROOT / ".venv-embedding" / "Scripts" / "python.exe"
        )
        with pytest.raises(Rejected), session.bind(session.WindowsRun()):
            pass
    monkeypatch.setattr(session, "sys", SimpleNamespace(platform="linux"))
    with pytest.raises(Rejected), session.bind(session.WindowsRun()):
        pass
    with pytest.raises(Rejected):
        session.LinuxRun("../outside")


@pytest.mark.skipif(os.name != "posix", reason="POSIX ownership and link semantics")
def test_run_sealing_and_thread_drift(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "TEMP", tmp_path)
    run = session.LinuxRun("b" * 32)
    run.create()
    with pytest.raises(FileExistsError):
        run.create()
    sealed = run.provision_files()
    with pytest.raises(FileExistsError):
        run.provision_files()
    with session.bind(sealed), ThreadPoolExecutor(2) as workers:
        expected = database.proof(2, 1)
        assert workers.submit(copy_context().run, database.proof, 2, 1).result() == expected
        with pytest.raises(Rejected):
            workers.submit(database.marker).result()
        folder = run.root / "secrets"
        proof = folder / "proof"
        proof.write_bytes(b"0" * 64)
        with pytest.raises(Rejected, match="credential_drift"):
            workers.submit(copy_context().run, database.proof, 2, 1).result()
        proof.unlink()
        proof.symlink_to(folder / "marker")
        with pytest.raises(Rejected):
            database.proof(2, 1)
        (folder / "runtime").chmod(0o644)
        with pytest.raises(Rejected):
            session.secret("runtime")
        (run.root / "math").symlink_to(tmp_path)
        with pytest.raises((Rejected, OSError)):
            sealed.worker()


@pytest.mark.parametrize("fault", ("ok", "drift", "exit", "oversize", "frame"))
def test_supervised_digest(monkeypatch, fault):
    monkeypatch.setattr(session, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(
        session.LinuxRun, "worker", lambda self: self.root / "math" / "bin" / "python"
    )
    monkeypatch.setenv("PGPASSWORD", "never_forward")
    data = json.dumps(fixtures.FINGERPRINTS).encode()
    if fault == "drift":
        data = data.replace(b"5b", b"6b")
    if fault == "oversize":
        data = b"0" * (fixtures.MAX_OUTPUT + 1)
    proc = Mock(stdout=io.BytesIO(data), returncode=int(fault == "exit"))
    proc.poll.return_value = proc.returncode
    popen = Mock(return_value=proc)
    monkeypatch.setattr(fixtures.subprocess, "Popen", popen)
    with session.bind(session.LinuxRun("c" * 32)):
        if fault == "ok":
            assert fixtures.generate(Mock(), digest_only=True) is None
        else:
            with pytest.raises(Rejected):
                fixtures.generate(Mock(), digest_only=fault != "frame")
    args, kwargs = popen.call_args
    assert args[0][1] == "-I" and ("--digest" in args[0]) == (fault != "frame")
    assert kwargs["stdin"] == fixtures.subprocess.DEVNULL and "PGPASSWORD" not in kwargs["env"]
    proc.wait.assert_called_once()
    assert proc.stdout.closed
