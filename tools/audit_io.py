"""Read-only input checks and bounded ZIP processing for Phase 0."""

import hashlib
import re
import stat
import struct
import zipfile
import zlib
from collections import Counter
from pathlib import Path

MIB = 1024 * 1024
MAX_INPUT = 64 * MIB
MAX_MEMBER = 16 * MIB
MAX_TOTAL = 64 * MIB
MAX_ENTRIES = 4096
MAX_RATIO = 100
RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)


def unsafe_path(info: zipfile.ZipInfo) -> bool:
    # Use the original spelling, before ZipInfo truncates NUL or rewrites separators.
    name = info.orig_filename
    parts = name.removesuffix("/").split("/")
    kind = stat.S_IFMT(info.external_attr >> 16)
    return (
        kind not in (0, stat.S_IFDIR, stat.S_IFREG)
        or any(c in '\\:<>|"*?' or ord(c) < 32 for c in name)
        or any(not p or p.endswith((".", " ")) or RESERVED.fullmatch(p) for p in parts)
    )


def preflight(archive: zipfile.ZipFile, result: dict, errors: Counter) -> bool:
    entries = archive.infolist()
    total = sum(i.file_size for i in entries)
    result.update(
        entries=len(entries),
        expanded_bytes=total,
        largest_member_bytes=max((i.file_size for i in entries), default=0),
        max_ratio=round(max((i.file_size / max(i.compress_size, 1) for i in entries), default=0), 2),
    )
    if not entries:
        errors["empty_archive"] += 1
    if len(entries) > MAX_ENTRIES or total > MAX_TOTAL:
        errors["archive_limit"] += 1
    seen = set()
    for info in entries:
        key = info.filename.removesuffix("/").casefold()
        if unsafe_path(info):
            errors["unsafe_path_or_type"] += 1
        if key in seen:
            errors["duplicate_path"] += 1
        seen.add(key)
        if info.file_size > MAX_MEMBER or info.file_size > MAX_RATIO * info.compress_size:
            errors["member_limit"] += 1
        if info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            errors["unsupported_member"] += 1
    return not errors


def read_archive(stream, consume, errors: Counter) -> dict:
    """Verify every member to EOF (including CRC). Never extract a file."""
    result = {"preflight": "not_run", "crc": "not_run"}
    try:
        with zipfile.ZipFile(stream) as archive:
            checks = Counter()
            if not preflight(archive, result, checks):
                errors.update(checks)
                result["preflight"] = "failed"
                return result
            result["preflight"] = "passed"
            for info in archive.infolist():
                with archive.open(info) as member:
                    if not info.is_dir():
                        consume(info.filename, member)
                    elif info.file_size:
                        errors["nonempty_directory"] += 1
                    # Drain even unexpected members or streams rejected by a parser.
                    while member.read(65536):
                        pass
                    if member.tell() != info.file_size:
                        raise zipfile.BadZipFile()
            result["crc"] = "passed"
    except (zipfile.BadZipFile, EOFError, OSError, ValueError, NotImplementedError,
            RuntimeError, zlib.error, struct.error):
        errors["invalid_zip_or_crc"] += 1
        if result["preflight"] == "passed":
            result["crc"] = "failed"
        else:
            result["preflight"] = "failed"
    return result


def inspect_file(path: Path, expected: dict, consume) -> dict:
    errors = Counter()
    result = {"exists": path.is_file(), "errors": errors}
    if not result["exists"]:
        errors["missing_file"] += 1
        return result
    try:
        with path.open("rb") as stream:
            result["bytes"] = stream.seek(0, 2)
            if result["bytes"] != expected["bytes"]:
                errors["size_mismatch"] += 1
            stream.seek(0)
            sha = hashlib.sha256()
            md5 = hashlib.md5(usedforsecurity=False) if "published_md5" in expected else None
            while block := stream.read(MIB):
                sha.update(block)
                if md5:
                    md5.update(block)
            result["sha256"] = sha.hexdigest()
            if result["sha256"] != expected["sha256"]:
                errors["sha256_mismatch"] += 1
            if md5:
                result["md5"] = md5.hexdigest()
                if result["md5"] != expected["published_md5"]:
                    errors["md5_mismatch"] += 1
            if result["bytes"] > MAX_INPUT:
                errors["input_limit"] += 1
                return result
            stream.seek(0)
            if path.suffix == ".zip":
                result["zip"] = read_archive(stream, consume, errors)
            else:
                consume(path.name, stream)
    except OSError:
        errors["read_failure"] += 1
    return result
