"""Start a loopback-only HTTP process with project settings."""

import argparse
import logging

import uvicorn

from eks.api import create_app
from eks.settings import Settings
from eks.web import WebProfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--library", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = Settings()
    uvicorn.run(
        create_app(settings, web=WebProfile.workstation(settings) if args.library else None),
        host="127.0.0.1",
        port=settings.api_port,
        access_log=False,
        proxy_headers=False,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
