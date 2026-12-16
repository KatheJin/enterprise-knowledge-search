"""Start a loopback-only HTTP process with project settings."""

import argparse
import logging
import sys

import uvicorn
from sqlalchemy.exc import SQLAlchemyError

from eks.api import create_app
from eks.database import EXPECTED_REVISION, build_engine, check_ready
from eks.settings import ROOT, Settings
from eks.web import WebProfile


def ready(settings):
    engine = build_engine(settings)
    try:
        check_ready(engine, settings)
    finally:
        engine.dispose()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", action="store_true", help="Enable authenticated local search")
    parser.add_argument(
        "--status", action="store_true", help="Check readiness without starting a listener"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        settings = Settings()
        url = f"http://127.0.0.1:{settings.api_port}"
        if args.status or args.library:
            ready(settings)
        web = None
        if args.library:
            web = WebProfile.workstation(settings)
        if args.status:
            built = all((ROOT / "web" / "dist" / f"main.{ext}").is_file() for ext in ("js", "css"))
            print(
                f"Ready: {settings.database} at revision {EXPECTED_REVISION}. "
                f"Web assets: {'built' if built else 'missing'}. Configured API: {url}"
            )
            return 0
        mode = "reader library" if web else "health only"
        print(
            f"Starting {mode} at {url}. Check {url}/health/ready. Press Ctrl+C to stop.", flush=True
        )
        uvicorn.run(
            create_app(settings, web=web),
            host="127.0.0.1",
            port=settings.api_port,
            access_log=False,
            proxy_headers=False,
            log_level="warning",
        )
        return 0
    except SQLAlchemyError:
        error = "Cannot reach the project database. Check the local PostgreSQL container, port and login."
    except RuntimeError:
        error = f"Verify the database identity and Alembic revision ({EXPECTED_REVISION})."
    except (ValueError, OSError):
        error = "Check project settings, credentials and local reader pairing for --library."
    print(error, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
