"""Exercise both endpoints over loopback with a short-lived project API process."""

import json
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener
from uuid import UUID

from eks.settings import Settings


def main():
    port = Settings().api_port
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    client = build_opener(ProxyHandler({}))
    with subprocess.Popen([sys.executable, "-m", "eks"]) as api:
        try:
            for probe, expected in (("live", "live"), ("ready", "ready")):
                for attempt in range(40):
                    if api.poll() is not None:
                        raise RuntimeError("API failed to start")
                    try:
                        with client.open(
                            f"http://127.0.0.1:{port}/health/{probe}", timeout=6
                        ) as response:
                            request_id = UUID(response.headers["X-Request-ID"])
                            if response.status != 200 or json.load(response) != {
                                "status": expected
                            }:
                                raise RuntimeError("Unexpected HTTP response")
                            print(f"GET /health/{probe} 200 {expected} {request_id.hex}")
                            break
                    except HTTPError:
                        raise
                    except URLError:
                        if attempt == 39:
                            raise
                        time.sleep(0.25)
        finally:
            if api.poll() is None:
                api.terminate()


if __name__ == "__main__":
    main()
