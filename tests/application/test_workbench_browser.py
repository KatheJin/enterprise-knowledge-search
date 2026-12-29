"""Generated samples, disposable test bindings and a real loopback HTTP server.

No production entry point accepts test credentials. The normal companion is
development-only. Exercise its signed protocol in a separate test-only child.
"""

import base64
import json
import multiprocessing
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
from uuid import UUID

import pytest
import uvicorn
from sqlalchemy import text

from eks.api import create_app
from eks.authorization import AccessDenied, AuthorizationService, bind_identity
from eks.bridge import MAX_MESSAGE, Relay
from eks.database import build_engine, check_ready
from eks.local_library import private_reader
from eks.settings import RESERVED_PORTS, ROOT
from eks.web import WebProfile, digest
from experiments.workbench.replay import render
from tools.sample_docs import examples
from tools.workbench import Operator, operator_key


def companion(pipe, settings, folder):
    assert settings.database == "eks_test"
    engine = build_engine(settings)
    try:
        check_ready(engine, settings)
        op = Operator(AuthorizationService(engine, settings), folder, lambda: None, saved=True)
        with pipe:
            pipe.send_bytes(op.instance.encode())
            while True:
                try:
                    packet = pipe.recv_bytes(MAX_MESSAGE + 64)
                except EOFError:
                    break
                try:
                    result = op.submit(packet[:32], packet[32:64], packet[64:])
                except (AccessDenied, ValueError):
                    result = {}
                pipe.send_bytes(json.dumps(result).encode())
    finally:
        engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(os.environ.get("GITHUB_ACTIONS") != "true", reason="Disposable CI runner only")
def test_live_workbench(project_db, tmp_path, monkeypatch, capfd, as_owner):
    assert project_db.database == "eks_test"
    assert (ROOT / "web/dist/main.js").is_file()
    assert shutil.which("node")
    folder = tmp_path / "synthetic"
    folder.mkdir()
    secret = secrets.token_hex(32)
    key = operator_key(folder, pair=True)
    barrier = tmp_path / "withdraw"
    withdrawn = threading.Event()
    allow_history = tmp_path / "history"
    granted = threading.Event()

    def assignments(settings):
        assert settings.database == "eks_test"
        readers = tuple(private_reader(folder, UUID(hex=p.name[3:])) for p in folder.glob("kb_*"))
        if allow_history.exists() and not granted.is_set():
            (reader,) = readers
            with as_owner(reader.actor.tenant_id) as db:
                bind_identity(db, reader.actor, reader.corpus)
                db.execute(
                    text("""
                    INSERT INTO library.history_grant(tenant_id,corpus_id,principal_id,document_id,through_revision,policy,allow_restore)
                    SELECT tenant_id,:c,:p,document_id,current_revision,library.file_guard(),true
                    FROM eks.document WHERE current_revision=2 ON CONFLICT DO NOTHING
                """),
                    dict(c=reader.corpus, p=reader.actor.principal_id),
                )
            granted.set()
        if barrier.exists() and not withdrawn.is_set():
            assert len(readers) == 1
            with as_owner(readers[0].actor.tenant_id) as db:
                db.execute(text("UPDATE eks.corpus_grant SET can_read=false WHERE can_read"))
            withdrawn.set()
        return readers

    monkeypatch.setattr("eks.web.profile", assignments)
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    with socket.socket() as sock, parent:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        assert port not in RESERVED_PORTS and port != project_db.db_port
        settings = project_db.model_copy(update={"api_port": port})
        worker = ctx.Process(target=companion, args=(child, settings, folder))
        worker.start()
        child.close()
        try:
            assert parent.poll(15)
            app = create_app(
                settings, web=WebProfile(digest(secret), (), Relay(parent), saved_enabled=True)
            )
            server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=port,
                    access_log=False,
                    log_config=None,
                    proxy_headers=False,
                )
            )
            thread = threading.Thread(target=server.run, kwargs=dict(sockets=[sock]))
            thread.start()
            try:
                until = time.monotonic() + 10
                while not server.started and thread.is_alive() and time.monotonic() < until:
                    time.sleep(0.05)
                assert server.started
                replay = tmp_path / "Start-here.html"
                replay.write_text(
                    render(
                        subprocess.check_output(
                            ["git", "rev-parse", "HEAD"], text=True, cwd=ROOT
                        ).strip()
                    ),
                    encoding="utf-8",
                )
                data = dict(
                    replay=replay.as_uri(),
                    port=port,
                    barrier=str(barrier),
                    history=str(allow_history),
                    password=secret,
                    operator=key.decode(),
                    files={
                        name: base64.b64encode(raw).decode() for name, raw in examples().items()
                    },
                )
                result = subprocess.run(
                    ["node", "web/workbench-check.mjs", "--live"],
                    cwd=ROOT,
                    input=json.dumps(data).encode(),
                    capture_output=True,
                    timeout=150,
                    env={
                        k: v
                        for k, v in os.environ.items()
                        if k in {"PATH", "HOME", "LANG", "TMPDIR"}
                    },
                )
                if result.returncode == 77:
                    with capfd.disabled():
                        print("Live workbench browser unavailable with Chrome isolation enabled")
                    pytest.skip("Chrome unavailable with required isolation")
                if result.returncode:
                    # The harness emits only a fixed stage and error class.
                    message = result.stderr.decode(errors="ignore")
                    stage = next(
                        (
                            s
                            for s in message.splitlines()
                            if s.startswith("Browser check stopped at ")
                        ),
                        "browser",
                    )
                    pytest.fail(stage[:100], pytrace=False)
                assert withdrawn.is_set()
                assert granted.is_set()
                with capfd.disabled():
                    print(
                        "Live workbench browser passed with isolated test PostgreSQL including citation revocation, comparison, page navigation, six offline replays and saved index concurrent windows, publish, search, rollback and revocation"
                    )
                simulated = subprocess.run(
                    ["node", "web/workbench-check.mjs"],
                    cwd=ROOT,
                    capture_output=True,
                    timeout=120,
                    env={
                        k: v
                        for k, v in os.environ.items()
                        if k in {"PATH", "HOME", "LANG", "TMPDIR"}
                    },
                )
                if simulated.returncode:
                    stage = next(
                        (
                            s
                            for s in simulated.stderr.decode(errors="ignore").splitlines()
                            if s.startswith("Browser check stopped at ")
                        ),
                        "browser",
                    )
                    pytest.fail(stage[:100], pytrace=False)
                with capfd.disabled():
                    print(
                        "Simulated workbench browser passed with generated model responses and comparison failures"
                    )
            finally:
                server.should_exit = True
                thread.join(10)
                assert not thread.is_alive()
        finally:
            parent.close()
            worker.join(10)
            assert worker.exitcode == 0
