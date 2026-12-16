"""Local interactive server checks. No request data or driver diagnostics in CLI errors."""

import asyncio
import http.client
import json
import socket
import sys
from contextlib import contextmanager

import uvicorn
from sqlalchemy.exc import SQLAlchemyError

from eks.database import EXPECTED_REVISION, RevisionMismatch, build_engine, check_ready
from eks.settings import ROOT


class StartupError(Exception):
    """Only static, safe messages for the operator."""


def ready(settings):
    engine = build_engine(settings)
    try:
        check_ready(engine, settings)
    finally:
        engine.dispose()


def inspect_app(settings, *, library):
    built = all(
        path.is_file() and path.stat().st_size
        for path in (ROOT / "web" / f for f in ("index.html", "dist/main.js", "dist/main.css"))
    )
    print(f"Web assets: {'built' if built else 'missing'}.", flush=True)
    try:
        ready(settings)
    except RevisionMismatch:
        raise StartupError(
            f"Database revision mismatch. Expected {EXPECTED_REVISION}. "
            "Verify the project target and run python -m alembic current before upgrading."
        ) from None
    except SQLAlchemyError:
        raise StartupError(
            "Cannot verify PostgreSQL. Check container health, loopback port, login and migration status."
        ) from None
    except RuntimeError:
        raise StartupError(
            "Database identity or role check failed. Verify local project settings."
        ) from None
    print(f"PostgreSQL verified: {settings.database}, revision {EXPECTED_REVISION}.", flush=True)
    if library and not built:
        raise StartupError("Missing web assets. Run npm.cmd --prefix web run build before serving.")


def probe(port):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        client.request("GET", "/health/ready")
        response = client.getresponse()
        return response.status == 200 and json.loads(response.read(128)) == {"status": "ready"}
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        client.close()


class LocalServer(uvicorn.Server):
    available = False
    library = False

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if not self.started or self.should_exit:
            return
        self.available = await asyncio.to_thread(probe, self.config.port)
        if self.available:
            print(
                f"Ready at http://127.0.0.1:{self.config.port}/ — press Ctrl+C to stop.", flush=True
            )
        elif self.library:
            self.should_exit = True
        else:
            print(
                "Health listener active but not ready. Check PostgreSQL and the schema revision.",
                file=sys.stderr,
                flush=True,
            )


@contextmanager
def listener(port):
    with socket.socket() as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            raise StartupError(
                f"Loopback port {port} busy or unavailable. Check EKS_API_PORT and retry."
            ) from None
        print(f"Loopback port {port} was free and is now reserved.", flush=True)
        yield sock


def serve(app, settings, *, library, limit=None):
    port = settings.api_port
    with listener(port) as sock:
        server = LocalServer(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=port,
                access_log=False,
                proxy_headers=False,
                log_level="warning",
                limit_concurrency=limit,
            )
        )
        server.library = library
        print("Starting local service. Waiting for HTTP readiness...", flush=True)
        server.run(sockets=[sock])
        if not server.started or (library and not server.available):
            raise StartupError(
                "HTTP readiness failed. Check PostgreSQL and run python -m eks --status --library."
            )
    return 0
