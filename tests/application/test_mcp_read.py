"""Independent JSON-RPC client against a subprocess plus parity on disposable PostgreSQL."""

import json
import os
import secrets
import subprocess
import sys
from threading import Event, Timer
from time import monotonic
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from test_saved import lab as lab

from eks import bm25
from eks.api import create_app
from eks.authorization import AccessDenied
from eks.knowledge import publish
from eks.library import Library
from eks.local_library import private_reader
from eks.mcp_read import TOOLS, Reader, Session
from eks.search import FTS
from eks.web import WebProfile, digest
from experiments.workbench.mcp_fixture import Sample


def make(reader=None, tools=TOOLS):
    return Session(reader or Sample(), tools, seconds=60, enabled=True)


def invoke(session, tool, **kwargs):
    return session.invoke(tool, kwargs, Event(), monotonic() + 3)


def test_pipe_client():
    with subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-m",
            "experiments.workbench.mcp_fixture",
            "--synthetic-stdio",
            "--slow",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as child:
        guard = Timer(20, child.kill)
        guard.start()
        try:

            def send(method, ident=None, **params):
                message = dict(jsonrpc="2.0", method=method, params=params)
                if ident is not None:
                    message["id"] = ident
                child.stdin.write(json.dumps(message).encode() + b"\n")
                child.stdin.flush()

            def receive(key):
                payload = child.stdout.readline(8193)
                assert 0 < len(payload) <= 8192 and b"simulated-confidential-detail" not in payload
                obj = json.loads(payload)
                assert obj["id"] == key and obj["jsonrpc"] == "2.0"
                return obj

            def call(n, op, **args):
                send("tools/call", n, name=op, arguments=args)
                return json.loads(receive(n)["result"]["content"][0]["text"])

            send("tools/list", 0)
            assert "error" in receive(0)
            send(
                "initialize",
                1,
                protocolVersion="2025-06-18",
                clientInfo=dict(name="test", version="1"),
                capabilities={},
            )
            ready = receive(1)["result"]
            assert ready["protocolVersion"] == "2025-06-18" and ready["capabilities"] == dict(
                tools={}
            )
            send("notifications/initialized")
            send("tools/list", 2)
            tools = receive(2)["result"]["tools"]
            assert {x["name"] for x in tools} == {
                "list_libraries",
                "search_documents",
                "read_evidence",
                "index_status",
            }
            assert all(
                x["annotations"]["readOnlyHint"] and not x["inputSchema"]["additionalProperties"]
                for x in tools
            )
            alias = call(3, "list_libraries")["libraries"][0]["library"]
            request = dict(library=alias, query="test", limit=1)
            first = call(4, "search_documents", **request)
            second = call(5, "search_documents", **request, cursor=first["cursor"])
            assert first["hits"] != second["hits"] and second["cursor"] is None
            doc = first["hits"][0]
            args = dict(library=alias, document=doc["document"], version=doc["version"])
            data = call(6, "read_evidence", **args, length=4)
            assert data["untrusted_text"] == "🌱 版本" and data["end"] == 4
            assert call(7, "index_status", library=alias)["fts"]
            send("tools/call", 8, name="read_evidence", arguments=args | dict(version=str(uuid4())))
            assert receive(8)["error"]["message"] == "Unavailable"
            send("tools/call", 9, name="index_status", arguments=dict(library=alias))
            send("tools/list", 10)
            assert receive(10)["error"]["message"] == "Busy"
            send("notifications/cancelled", requestId=9)
            send("ping", 11)
            assert receive(11)["result"] == {}
            for invalid in [b"{", b'{"id":2,"id":3}', b"[]", b"\xff", b'{"a":NaN}', b"x" * 8193]:
                child.stdin.write(invalid + b"\n")
                child.stdin.flush()
                assert "error" in receive(None)
            child.stdin.close()
            assert child.wait(timeout=8) == 0
            assert child.stdout.read() == child.stderr.read() == b""
        finally:
            guard.cancel()
            if child.poll() is None:
                child.kill()


@pytest.mark.parametrize(
    "extra",
    [
        {"limit": True},
        {"limit": 6},
        {"tenant": "other"},
        {"path": "x"},
        {"query": ""},
        {"method": "dense"},
        {"library": "other"},
        {"command": "import"},
        {"query": "x" * 257},
    ],
)
def test_parameters(extra):
    s = make()
    with pytest.raises((AccessDenied, ValidationError)):
        invoke(s, "search_documents", **(dict(library=s.alias, query="test") | extra))


@pytest.mark.parametrize("case", ["replay", "session", "method", "change", "query", "limit"])
def test_cursors(case):
    s = make()
    args = dict(library=s.alias, query="test", limit=1)
    args["cursor"] = invoke(s, "search_documents", **args)["cursor"]
    if case == "replay":
        invoke(s, "search_documents", **args)
    if case == "session":
        s = make(s.reader)
        args["library"] = s.alias
    if case == "method":
        args["method"] = "bm25"
    if case == "change":
        s.reader.generation += 1
    if case == "query":
        args["query"] = "another"
    if case == "limit":
        args["limit"] = 2
    with pytest.raises(AccessDenied):
        invoke(s, "search_documents", **args)


def test_grant_and_budget():
    for seconds in (0, 301, True):
        with pytest.raises(AccessDenied):
            Session(Sample(), TOOLS, seconds=seconds, enabled=True)
    with pytest.raises(AccessDenied):
        Session(Sample(), TOOLS, seconds=60)
    session = make(tools=["index_status"])
    assert len(invoke(session, None)["tools"]) == 1
    with pytest.raises(AccessDenied):
        invoke(session, "list_libraries")
    with pytest.raises(AccessDenied):
        session.invoke("index_status", {}, Event(), monotonic())
    for _ in range(30):
        invoke(session, "index_status", library=session.alias)
    with pytest.raises(AccessDenied):
        invoke(session, None)


@pytest.mark.parametrize("failure", ["revoked", "scope", "expired", "cancel"])
def test_no_delivery_after_loss(failure):
    session = make()
    stop = Event()

    def read():
        if failure == "revoked":
            session.revoked.set()
        if failure == "scope":
            session.reader.generation += 1
        if failure == "expired":
            session.expiry = monotonic()
        if failure == "cancel":
            stop.set()
        return "generated"

    session.reader.name = read
    with pytest.raises(AccessDenied):
        session.invoke("list_libraries", {}, stop, monotonic() + 3)


@pytest.mark.postgres
@pytest.mark.skipif(os.getenv("GITHUB_ACTIONS") != "true", reason="Disposable CI only")
@pytest.mark.parametrize("method,profile", [("fts", FTS), ("bm25", bm25.PROFILE)])
def test_reader_and_api(lab, auth, tmp_path, method, profile):
    source, _, _, put, owner, _ = lab
    kb = source.corpus
    put(data="春 🌱 spring plan".encode())
    put("Other.txt", b"spring plan")
    publish(auth, tmp_path, kb, lambda: None)
    if method == "bm25":
        publish(auth, tmp_path, kb, lambda: None, bm25=True)
    reader = private_reader(tmp_path, kb)
    session = make(Reader(Library(auth, (reader,)), kb))
    key = secrets.token_hex(32)
    app = create_app(auth.settings, web=WebProfile(digest(key), (reader,)))
    with TestClient(
        app, base_url=f"http://127.0.0.1:{auth.settings.api_port}", client=("127.0.0.1", 4000)
    ) as client:
        login = client.post("/api/v1/session", json=dict(password=key))
        client.headers["Authorization"] = "Bearer " + login.json()["token"]
        req = dict(corpus=str(kb), query="spring", top_k=1, profile=profile)
        url = "/api/v1/search"
        result = client.post(url, json=req).json()
        args = dict(library=session.alias, method=method, query="spring", limit=1)
        lookup = invoke(session, "search_documents", **args)
        hit = result["hits"][0]
        current = lookup["hits"][0]
        assert (current["document"], current["version"], current["score"]) == (
            hit["document_id"],
            hit["version_id"],
            hit["score"],
        )
        item = dict(library=session.alias, document=current["document"], version=current["version"])
        doc = client.get("/api/v1/documents/" + current["document"] + "?corpus=" + str(kb)).json()
        assert invoke(session, "read_evidence", **item)["untrusted_text"] == doc["body"]
        assert invoke(session, "index_status", library=session.alias)[method]
        assert lookup["cursor"]
        put(data=b"spring changes")
        put("Other.txt", b"spring changes")
        with pytest.raises(AccessDenied):
            invoke(session, "read_evidence", **item)
        with pytest.raises(AccessDenied):
            invoke(session, "search_documents", **args, cursor=lookup["cursor"])
        with owner() as db:
            db.execute(text("UPDATE eks.corpus_grant SET can_read=false WHERE can_read"))
        assert client.post(url, json=req).status_code == 403
        for name, params in (
            ("list_libraries", {}),
            ("search_documents", args),
            ("index_status", dict(library=session.alias)),
            ("read_evidence", item),
        ):
            with pytest.raises(AccessDenied):
                invoke(session, name, **params)


def test_wire_timeout_suppresses_late_result():
    from io import BytesIO

    from eks.mcp_stdio import Pipe

    session = make()
    session.expiry = monotonic() + 0.35
    started = Event()
    release = Event()

    def blocked():
        started.set()
        release.wait(2)
        return "private"

    session.reader.name = blocked
    stream = BytesIO()
    pipe = Pipe(session, stream)
    with pipe.lock:
        pipe.call(1, "tools/call", dict(name="list_libraries"))
    assert started.wait(1)
    try:
        pipe.worker.join(timeout=0.65)
        assert json.loads(stream.getvalue())["error"]["code"] == -32002
    finally:
        release.set()
        pipe.worker.join(timeout=2)
    assert len(stream.getvalue().splitlines()) == 1 and b"private" not in stream.getvalue()


def test_wire_byte_limit():
    from io import BytesIO

    from eks.mcp_stdio import Pipe

    stream = BytesIO()
    Pipe(make(), stream).send(9, dict(result="界" * 4000))
    assert json.loads(stream.getvalue())["error"]["message"] == "Limit exceeded"
