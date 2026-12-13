"""Initialize a dedicated local web password once, without logging it."""

import os
import secrets

from eks.local_library import profile
from eks.settings import Settings
from eks.web import LOGIN, WebProfile


def main():
    try:
        settings = Settings()
        profile(settings)
        LOGIN.parent.mkdir(mode=0o700, exist_ok=True)
        if not LOGIN.exists():
            fd = os.open(LOGIN, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(secrets.token_hex(32))
        WebProfile.workstation(settings)
    except Exception:
        print("Local browser profile unavailable")
        return 1
    print("Browser credential ready in the private bindings directory")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
