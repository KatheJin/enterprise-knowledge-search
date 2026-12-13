"""Bounded static input adapters. No database or identity credentials."""

import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from eks.canonical import CanonicalInput, serialize
from tools.audit_io import MAX_INPUT, preflight
from tools.audit_records import DOC_ID, SCIFACT_ID, reject_constant, unique_keys
from tools.dataset_audit import SCIFACT, SLICE, audit

MAX_RECORD = 1024 * 1024
CORPUS = "scifact/corpus.jsonl"


class InvalidSource(ValueError):
    def __init__(self):
        super().__init__("Invalid static input")


@dataclass(frozen=True)
class Source:
    tenant: UUID
    source: UUID
    release: UUID
    corpus: UUID
    archive: str
    parser: str
    expected: int

    def event_key(self, external_id: str) -> str:
        key = serialize(
            dict(
                tenant=str(self.tenant),
                source=str(self.source),
                release=str(self.release),
                corpus=str(self.corpus),
                external_id=external_id,
                parser=self.parser,
            )
        )
        return hashlib.sha256(key.encode()).hexdigest()

    def item(self, external: str, body: str, raw: bytes, locator: str, **fields) -> CanonicalInput:
        if not isinstance(body, str) or not body.strip() or "\0" in body:
            raise InvalidSource()
        return CanonicalInput(
            source_id=self.source,
            release_id=self.release,
            external_id=external,
            event_key=self.event_key(external),
            body=body,
            raw_payload=raw,
            parser_revision=self.parser,
            source_locator=locator,
            **fields,
        )


def verified_inputs(root: Path, manifest: dict) -> dict[str, bytes]:
    """Run Phase 0 validation, then pin strictly bounded archive snapshots for both passes."""
    for name, pin in manifest["files"].items():
        path = root / name
        if (
            not path.is_file()
            or path.is_symlink()
            or path.stat().st_size != pin["bytes"]
            or pin["bytes"] > MAX_INPUT
        ):
            raise InvalidSource()
    if audit(root, manifest)["status"] != "passed":
        raise InvalidSource()
    inputs = {}
    for name in (SLICE, SCIFACT):
        pin = manifest["files"][name]
        with (root / name).open("rb") as stream:
            data = stream.read(pin["bytes"] + 1)
        if len(data) != pin["bytes"] or hashlib.sha256(data).hexdigest() != pin["sha256"]:
            raise InvalidSource()
        inputs[name] = data
    return inputs


def confluence(source: Source, archive: zipfile.ZipFile) -> Iterator[CanonicalInput]:
    for entry in archive.infolist():
        if entry.is_dir():
            continue
        match = re.fullmatch(r"confluence/([^/]+?)__[^/]+\.txt", entry.filename)
        if not match or not DOC_ID.fullmatch(match[1]) or entry.file_size > MAX_RECORD:
            raise InvalidSource()
        raw = archive.read(entry)
        yield source.item(match[1], raw.decode("utf-8"), raw, entry.filename)


def contains_nul(value):
    if isinstance(value, str):
        return "\0" in value
    if isinstance(value, list):
        return any(contains_nul(item) for item in value)
    if isinstance(value, dict):
        return any(contains_nul(k) or contains_nul(v) for k, v in value.items())
    return False


def scifact(source: Source, archive: zipfile.ZipFile) -> Iterator[CanonicalInput]:
    # The byte digest covers a complete physical line including any LF or CRLF.
    with archive.open(CORPUS) as stream:
        line = 0
        while raw := stream.readline(MAX_RECORD + 1):
            line += 1
            if len(raw) > MAX_RECORD:
                raise InvalidSource()
            row = json.loads(
                raw.decode("utf-8"), object_pairs_hook=unique_keys, parse_constant=reject_constant
            )
            if not isinstance(row, dict) or row.keys() - {"_id", "title", "text", "metadata"}:
                raise InvalidSource()
            key = row.get("_id")
            if not isinstance(key, str) or not SCIFACT_ID.fullmatch(key):
                raise InvalidSource()
            if "title" in row and not isinstance(row["title"], str):
                raise InvalidSource()
            meta = row.get("metadata")
            if meta is not None and not isinstance(meta, dict):
                raise InvalidSource()
            # Validate even escaped surrogate pairs, NUL and non-finite floats before writing.
            json.dumps(row, ensure_ascii=False, allow_nan=False).encode()
            if contains_nul(row):
                raise InvalidSource()
            yield source.item(
                key,
                row.get("text"),
                raw,
                f"{CORPUS}#line={line}",
                title=row.get("title"),
                source_metadata=meta,
            )


def records(source: Source, payload: bytes) -> Iterator[CanonicalInput]:
    """Yield one canonical event at a time, keeping only the source ID set."""
    if len(payload) > MAX_INPUT:
        raise InvalidSource()
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            if not preflight(archive, {}, Counter()):
                raise InvalidSource()
            adapter = {SLICE: confluence, SCIFACT: scifact}[source.archive]
            seen = set()
            for item in adapter(source, archive):
                if item.external_id in seen or len(seen) >= source.expected:
                    raise InvalidSource()
                seen.add(item.external_id)
                yield item
            if len(seen) != source.expected or not seen:
                raise InvalidSource()
    except (ValueError, KeyError, RecursionError, zipfile.BadZipFile, EOFError, OSError) as exc:
        raise InvalidSource() from exc
