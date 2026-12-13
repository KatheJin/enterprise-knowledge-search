"""A logical path and original bytes are independent of the host directory."""

import json
import os
import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from uuid import UUID

from eks.canonical import CanonicalInput, serialize

MAX_BYTES = 4 * 1024 * 1024
FORMATS = {"pdf", "docx", "md", "markdown", "html", "htm", "txt", "csv", "xlsx"}


class FileRejected(ValueError):
    """Only a public reason code should cross an input boundary."""


def relative_name(name: str) -> str:
    parts = name.split("/")
    if (
        not 1 <= len(name) <= 480
        or len(parts) > 12
        or any(
            not part
            or part in (".", "..")
            or part.endswith((" ", "."))
            or len(part) > 160
            or not part.isprintable()
            or re.search(r'[<>:"\\|?*]', part)
            or PureWindowsPath(part).is_reserved()
            for part in parts
        )
    ):
        raise FileRejected("unsafe_path")
    return name


@dataclass(frozen=True)
class Parsed:
    title: str | None
    body: str = field(repr=False)
    revision: str
    positions: list[dict]
    format: str


@dataclass(frozen=True)
class LocalFile:
    relative: str
    data: bytes = field(repr=False)

    def __post_init__(self):
        relative_name(self.relative)
        if self.format not in FORMATS:
            raise FileRejected("unsupported")
        if not 0 < len(self.data) <= MAX_BYTES:
            raise FileRejected("file_size")

    @property
    def format(self):
        return Path(self.relative).suffix.lower()[1:]

    @property
    def identity(self):
        # Explicit Windows-style logical naming across CLI and browser.
        return unicodedata.normalize("NFC", self.relative).casefold()

    def parse(self) -> Parsed:
        try:
            child = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).with_name("extract.py")),
                    self.format,
                ],
                input=self.data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=True,
                env={
                    k: v
                    for k, v in os.environ.items()
                    if k.upper() in {"SYSTEMROOT", "WINDIR", "LANG"}
                },
            )
            result = json.loads(child.stdout)
            if "error" in result:
                raise FileRejected(result["error"])
            return Parsed(**result)
        except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as exc:
            raise FileRejected("parser_limit") from exc

    def canonical(
        self, parsed: Parsed, source: UUID, release: UUID, corpus: UUID
    ) -> CanonicalInput:
        raw = sha256(self.data).hexdigest()
        metadata = {"format": parsed.format, "positions": parsed.positions, "raw_sha256": raw}
        # The storage service adds the prior revision inside its locked transaction.
        event = serialize(
            dict(
                source=str(source),
                corpus=str(corpus),
                release=str(release),
                path=self.relative,
                digest=raw,
                parser=parsed.revision,
            )
        )
        return CanonicalInput(
            source_id=source,
            release_id=release,
            external_id=self.identity,
            event_key=sha256(event.encode()).hexdigest(),
            body=parsed.body,
            title=parsed.title,
            parser_revision=parsed.revision,
            source_locator=self.relative,
            source_revision=raw,
            source_metadata=metadata,
            raw_payload=self.data,
        )
