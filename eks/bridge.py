"""The HTTP process holds only a private byte channel and a public challenge."""

import json
from threading import Lock
from typing import Protocol

from eks.authorization import AccessDenied

MAX_MESSAGE = 6 * 1024 * 1024


class Workspace(Protocol):
    instance: str

    def submit(self, session: bytes, proof: bytes, body: bytes) -> dict: ...


class Relay:
    def __init__(self, pipe):
        self.pipe = pipe
        self.instance = pipe.recv_bytes(64).decode("ascii")
        self.lock = Lock()

    def submit(self, session: bytes, proof: bytes, body: bytes) -> dict:
        if not self.lock.acquire(blocking=False):
            raise AccessDenied()
        try:
            if len(body) > MAX_MESSAGE or len(session) != 32 or len(proof) != 32:
                raise AccessDenied()
            self.pipe.send_bytes(session + proof + body)
            response = json.loads(self.pipe.recv_bytes(2048))
            if not response:
                raise AccessDenied()
            return response
        except (EOFError, OSError, ValueError):
            raise AccessDenied() from None
        finally:
            self.lock.release()
