"""Start a loopback-only HTTP process with project settings."""

import argparse
import logging
import os
import sys
from subprocess import SubprocessError

from eks.api import create_app
from eks.settings import Settings
from eks.startup import StartupError, inspect_app, serve
from eks.web import WebProfile
from tools.ingest_resources import ReserveReached, WindowsBudget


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
        if args.status or args.library:
            inspect_app(settings, library=args.library)
            if os.name == "nt" and settings.environment == "development":
                WindowsBudget({}, settings.db_port, verbose=True, wait=not args.status)
        web = WebProfile.workstation(settings) if args.library else None
        if args.status:
            print(
                f"Checks passed. Configured port {settings.api_port}. No listener started or tested."
            )
            return 0
        return serve(create_app(settings, web=web), settings, library=args.library)
    except (StartupError, ReserveReached) as exc:
        error = str(exc) or "Resource checks failed. Verify Docker and Windows availability."
    except SubprocessError:
        error = "Check the local Docker engine and PostgreSQL container."
    except (ValueError, OSError):
        error = "Check project settings, credentials and local reader pairing for --library."
    print(error, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
