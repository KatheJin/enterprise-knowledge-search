"""Use the installed browser in a new, temporary Playwright profile."""

import json
import subprocess

from eks.settings import ROOT, Settings
from eks.web import LOGIN
from tools.ingest_resources import WindowsBudget
from tools.web_check import server


def main():
    try:
        settings = Settings()
        budget = WindowsBudget({}, settings.db_port)
        with server(settings):
            budget()
            data = json.dumps(dict(password=LOGIN.read_text("ascii"), port=settings.api_port))
            result = subprocess.run(
                ["node", "verify.mjs"], input=data, text=True, cwd=ROOT / "web", timeout=120
            )
            budget.sample()
            return result.returncode
    except Exception as exc:
        print("Browser qualification unavailable", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
