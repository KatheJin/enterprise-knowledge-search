"""Exercise both endpoints over loopback with a short-lived project API process."""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener
from uuid import UUID

from eks.settings import Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Exercise a refused DB connection")
    args = parser.parse_args()
    settings = Settings()
    # Match the server's POSIX TIME_WAIT handling while rejecting active listeners.
    with socket.create_server(("127.0.0.1", settings.api_port)):
        pass
    if args.offline:
        with socket.socket() as unavailable:
            unavailable.bind(("127.0.0.1", 0))
            run_probes(settings.api_port, unavailable.getsockname()[1], 503, "not_ready")
    else:
        run_probes(settings.api_port, settings.db_port, 200, "ready")


def run_probes(port, db_port, ready_code, ready_status):
    client = build_opener(ProxyHandler({}))
    env = {**os.environ, "EKS_DB_PORT": str(db_port)}
    with subprocess.Popen([sys.executable, "-m", "eks"], env=env) as api:
        try:
            for probe, code, expected in (
                ("live", 200, "live"),
                ("ready", ready_code, ready_status),
            ):
                for attempt in range(40):
                    if api.poll() is not None:
                        raise RuntimeError("API failed to start")
                    try:
                        response = client.open(f"http://127.0.0.1:{port}/health/{probe}", timeout=6)
                    except HTTPError as exc:
                        response = exc
                    except URLError:
                        if attempt == 39:
                            raise
                        time.sleep(0.25)
                        continue
                    with response:
                        request_id = UUID(response.headers["X-Request-ID"])
                        if response.status != code or json.load(response) != {"status": expected}:
                            raise RuntimeError(
                                f"Unexpected /health/{probe} response ({response.status})"
                            )
                        print(f"GET /health/{probe} {code} {expected} {request_id.hex}")
                        break
        finally:
            if api.poll() is None:
                api.terminate()


if __name__ == "__main__":
    main()
