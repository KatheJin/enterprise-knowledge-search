"""Opt-in workstation operator. Only the spawned child performs privileged actions."""

import argparse
import base64
import hmac
import json
import multiprocessing
import os
import re
import secrets
import sys
from contextlib import contextmanager
from pathlib import Path
from time import time
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from eks.api import create_app
from eks.authorization import AccessDenied, AuthorizationService
from eks.bridge import MAX_MESSAGE, Relay
from eks.database import build_engine
from eks.file_input import FileRejected, LocalFile
from eks.indexing import InvalidBuild
from eks.knowledge import enable, importer, publish
from eks.local_library import BINDINGS, manage, private_reader
from eks.saved_build import Builder
from eks.services import CorpusService, StaleFile
from eks.settings import Settings
from eks.startup import StartupError, inspect_app, serve
from eks.web import WebProfile
from tools.history_restore import restore
from tools.ingest_resources import ReserveReached, WindowsBudget


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    nonce: UUID
    issued: int


class Unlock(Command):
    action: Literal["unlock"]


class Create(Command):
    action: Literal["create"]
    name: str = Field(min_length=1, max_length=120)


class Publish(Command):
    action: Literal["publish"]
    corpus: UUID


class PublishBM25(Command):
    action: Literal["publish_bm25"]
    corpus: UUID
    fts_epoch: int = Field(ge=0, le=2**53 - 1)
    bm_epoch: int = Field(ge=0, le=2**53 - 1)


class Upload(Command):
    guard: str = Field(pattern="^[a-f0-9]{64}$")
    action: Literal["upload"]
    corpus: UUID
    name: str = Field(min_length=1, max_length=160)
    data: str = Field(max_length=5592408, repr=False)
    expected: UUID | None = None


class Remove(Command):
    guard: str = Field(pattern="^[a-f0-9]{64}$")
    action: Literal["remove"]
    corpus: UUID
    document: UUID
    expected: UUID
    confirm: Literal["unlink"]


class Restore(Command):
    action: Literal["restore"]
    corpus: UUID
    document: UUID
    expected: UUID
    target: UUID
    permit: UUID
    guard: str = Field(pattern="^[a-f0-9]{64}$")
    confirm: UUID


class Saved(Command):
    action: Literal["saved"]
    operation: Literal["create", "pause", "advance", "cancel", "publish", "rollback"]
    corpus: UUID
    epoch: int = Field(ge=0, le=2**53 - 1)
    serial: int = Field(ge=0, le=2**53 - 1)
    stamp: str = Field(pattern="^[a-f0-9]{64}$")
    target: UUID | None
    confirm: UUID | None = None


Commands = TypeAdapter(
    Annotated[
        Unlock | Create | Publish | PublishBM25 | Upload | Remove | Saved | Restore,
        Field(discriminator="action"),
    ]
)


def operator_key(folder: Path, *, pair=False):
    path = folder / "web_operator"
    if folder.is_symlink() or path.is_symlink():
        raise AccessDenied()
    if pair and not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(secrets.token_hex(32))
    if not path.is_file() or path.stat().st_size != 64:
        raise AccessDenied()
    key = path.read_bytes()
    if not re.fullmatch(b"[a-f0-9]{64}", key) or path.stat().st_nlink != 1:
        raise AccessDenied()
    login = folder / "web_login"
    if login.is_file() and hmac.compare_digest(login.read_bytes(), key):
        raise AccessDenied()
    return key


class Operator:
    def __init__(self, auth, folder, guard, *, saved=False):
        self.saved = saved
        self.auth = auth
        self.folder = folder
        self.guard = guard
        self.instance = secrets.token_hex(32)
        self.used = {}

    def submit(self, session: bytes, proof: bytes, body: bytes):
        if len(session) != 32 or len(proof) != 32 or len(body) > MAX_MESSAGE:
            raise AccessDenied()
        challenge = (self.instance + session.hex() + ".").encode()
        expected = hmac.digest(operator_key(self.folder), challenge + body, "sha256")
        if not hmac.compare_digest(proof, expected):
            raise AccessDenied()
        command = Commands.validate_json(body)
        now = int(time() * 1000)
        self.used = {key: expiry for key, expiry in self.used.items() if expiry >= now}
        if (
            not now - 60000 <= command.issued <= now + 5000
            or command.nonce in self.used
            or len(self.used) >= 512
        ):
            raise AccessDenied()
        self.used[command.nonce] = command.issued + 60000
        if isinstance(command, Unlock):
            return dict(status="unlocked")
        self.guard()
        if isinstance(command, Create):
            corpus = manage(self.auth.settings, self.folder, command.name)
            self.guard()
            enable(self.auth.settings, self.folder, corpus)
            return dict(status="created", corpus=str(corpus))
        if isinstance(command, (Publish, PublishBM25)):
            try:
                return publish(
                    self.auth,
                    self.folder,
                    command.corpus,
                    self.guard,
                    bm25=command.action == "publish_bm25",
                    epochs=(command.fts_epoch, command.bm_epoch)
                    if isinstance(command, PublishBM25)
                    else None,
                )
            except InvalidBuild:
                return dict(status="failed", error="publication_rejected")
        if isinstance(command, Upload) and "/" in command.name:
            raise AccessDenied()
        reader = private_reader(self.folder, command.corpus)
        with self.auth.authorized(reader.actor, command.corpus, "read"):
            pass
        files = importer(self.folder, command.corpus)
        if isinstance(command, Saved):
            if not self.saved:
                raise AccessDenied()
            try:
                return Builder(
                    self.auth.settings, reader.actor, files.actor, command.corpus, self.guard
                ).execute(command)
            except InvalidBuild:
                return dict(status="failed", error="index_changed")
        if isinstance(command, Remove):
            CorpusService(self.auth).remove_file(
                files.actor,
                reader.actor,
                command.corpus,
                files.source,
                command.document,
                command.expected,
                command.guard,
            )
            return dict(status="removed")
        try:
            if isinstance(command, Restore):
                return restore(self.auth, reader.actor, files, command, self.guard)
            file = LocalFile(command.name, base64.b64decode(command.data, validate=True))
            return files.put(
                self.auth,
                file,
                self.guard,
                reader=reader.actor,
                expected=command.expected,
                review=command.guard,
            )
        except StaleFile:
            return dict(status="failed", error="stale_version")
        except FileRejected as exc:
            return dict(status="failed", error=str(exc))


def serve_operator(pipe):
    # No listener and no pickle deserialization on the request channel.
    with pipe:
        settings = Settings()
        if settings.environment != "development":
            return
        operator_key(BINDINGS)
        try:
            guard = WindowsBudget({}, settings.db_port)
        except ReserveReached as exc:
            print(str(exc) or "Operator resource check failed.", file=sys.stderr)
            return
        engine = build_engine(settings)
        try:
            op = Operator(
                AuthorizationService(engine, settings),
                BINDINGS,
                guard,
                saved=os.getenv("EKS_SAVED_INDEX") == "1",
            )
            pipe.send_bytes(op.instance.encode())
            while True:
                packet = pipe.recv_bytes(MAX_MESSAGE + 64)
                try:
                    result = op.submit(packet[:32], packet[32:64], packet[64:])
                except ReserveReached:
                    pipe.send_bytes(b'{"status":"stopped"}')
                    return
                except Exception:
                    result = {}
                pipe.send_bytes(json.dumps(result).encode())
                del packet
        except (EOFError, OSError, KeyboardInterrupt):
            return
        finally:
            engine.dispose()


@contextmanager
def companion(settings, *, verbose=False):
    if settings.environment != "development":
        raise AccessDenied()
    WindowsBudget({}, settings.db_port, verbose=verbose)
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=serve_operator, args=(child,))
    process.start()
    child.close()
    try:
        with parent:
            yield Relay(parent)
    finally:
        process.join()


def main(argv=None):
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("action", choices=("pair", "serve"))
    try:
        settings = Settings()
        if args.parse_args(argv).action == "pair":
            WebProfile.workstation(settings)
            operator_key(BINDINGS, pair=True)
            print("Private web operator credential ready.")
            return 0
        print("Checking local Docker, resource reserves and operator pairing...", flush=True)
        inspect_app(settings, library=True)
        WebProfile.workstation(settings)
        operator_key(BINDINGS)
        with companion(settings, verbose=True) as relay:
            app = create_app(settings, web=WebProfile.workstation(settings, relay))
            return serve(app, settings, library=True, limit=16)
    except (ReserveReached, StartupError) as exc:
        print(str(exc) or "Check Docker and resource reserves.", file=sys.stderr)
        return 1
    except Exception:
        print(
            "Operator unavailable. Check both local keys and run python -m eks --status --library."
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
