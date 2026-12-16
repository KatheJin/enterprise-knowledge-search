"""Private Windows HTTP qualification against a short-lived server owned by this run."""

import argparse
import json
import socket
import subprocess
import sys
from contextlib import contextmanager
from http.client import HTTPConnection
from threading import Thread
from time import sleep

import uvicorn

from eks.api import create_app
from eks.bm25 import PROFILE
from eks.search import FTS
from eks.settings import Settings
from eks.web import LOGIN, WebProfile
from tools.ingest_resources import WindowsBudget
from tools.lexical_baseline import PROBES, require
from tools.search import CORPORA


@contextmanager
def server(settings, workspace=None):
    # Pass a pre-bound socket to avoid sending credentials to a different listener.
    web = WebProfile.workstation(settings, workspace)
    config = uvicorn.Config(
        create_app(settings, web=web), access_log=False, proxy_headers=False, log_level="error"
    )
    api = uvicorn.Server(config)
    with socket.socket() as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", settings.api_port))
        thread = Thread(target=api.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if api.started:
                    yield
                    return
                require(thread.is_alive())
                sleep(0.05)
            raise RuntimeError("Server startup failed")
        finally:
            api.should_exit = True
            thread.join(10)
            require(not thread.is_alive())


def check(settings, budget, both=False):
    headers = {"Content-Type": "application/json"}

    def call(method, path, data=None, status=200):
        budget()
        client = HTTPConnection("127.0.0.1", settings.api_port, timeout=10)
        try:
            client.request(
                method, "/api/v1/" + path, None if data is None else json.dumps(data), headers
            )
            response = client.getresponse()
            require(response.status == status and response.getheader("Cache-Control") == "no-store")
            return json.load(response)
        finally:
            client.close()

    call("GET", "corpora", status=401)
    auth = call("POST", "session", {"password": LOGIN.read_text("ascii")})
    headers["Authorization"] = "Bearer " + auth["token"]
    rows = call("GET", "corpora")

    def qualify(name, archive, method):
        count = {"confluence": 189, "scifact": 5183}[name]
        row = next(r for r in rows if r["kind"] == "benchmark" and r["documents"] == count)
        corpus = row["id"]
        require(call("GET", f"corpora/{corpus}/index-status") == row and row["covered"] == count)
        query = PROBES[archive][0]
        require(method in call("GET", f"corpora/{corpus}/profiles"))
        req = dict(corpus=corpus, query=query, top_k=3, profile=method)
        first = call("POST", "search", req)
        require(first["profile"] == method and first["cursor"])
        second = call("POST", "search", req | {"cursor": first["cursor"]})
        require(second["profile"] == method)
        require(len({h["document_id"] for h in first["hits"] + second["hits"]}) == 6)
        doc = first["hits"][0]
        full = call("GET", "documents/" + doc["document_id"] + "?corpus=" + corpus)
        require(full["body"].startswith(doc["excerpt"]) and full["version_id"] == doc["version_id"])
        call("POST", "search", req | {"cursor": "tampered"}, 422)
        if both:
            other = FTS if method == PROFILE else PROFILE
            call("POST", "search", req | dict(profile=other, cursor=first["cursor"]), 422)
        budget()
        output = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-m",
                "tools.search",
                name,
                query,
                "--top-k",
                "3",
                "--profile",
                method,
            ],
            capture_output=True,
            timeout=60,
            check=True,
        )
        cli = json.loads(output.stdout)
        require(
            first["hits"]
            == [{k: v for k, v in h.items() if k != "external_id"} for h in cli["hits"]]
        )
        require(first["cursor"] == cli["cursor"])
        print(
            name, method, count, "covered, two distinct pages, detail, cursor and CLI parity passed"
        )

    for name, archive in CORPORA.items():
        for method in (FTS, PROFILE) if both else (FTS,):
            qualify(name, archive, method)
    call("DELETE", "session")
    call("GET", "corpora", status=401)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--both", action="store_true", help="Require both published search profiles"
    )
    args = parser.parse_args()
    try:
        settings = Settings()
        budget = WindowsBudget({}, settings.db_port)
        with server(settings):
            check(settings, budget, args.both)
        return 0
    except Exception as exc:
        print("HTTP qualification failed", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
