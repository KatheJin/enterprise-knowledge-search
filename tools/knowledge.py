"""Windows operator CLI. Read only an explicit local root and relative selection."""

import argparse
import json
import os
import stat
import unicodedata
from pathlib import Path
from uuid import UUID

from eks.authorization import AccessDenied, AuthorizationService
from eks.database import build_engine
from eks.file_input import FORMATS, MAX_BYTES, FileRejected, LocalFile, relative_name
from eks.knowledge import enable, importer, publish
from eks.local_library import BINDINGS, manage
from eks.services import ImportConflict, WriteRejected
from eks.settings import Settings
from tools.ingest_resources import WindowsBudget

MAX_FILES = 32
MAX_TOTAL = 32 * 1024 * 1024


def inspect(path: Path, directory: bool):
    info = path.lstat()
    if (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (directory and not stat.S_ISDIR(info.st_mode))
        or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
    ):
        raise FileRejected("unsafe_path")
    return info


def local_root(path: Path):
    if not path.is_absolute() or ".." in path.parts or path == Path(path.anchor):
        raise FileRejected("unsafe_root")
    if os.name == "nt":
        import ctypes

        if len(path.drive) != 2 or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3:
            raise FileRejected("unsafe_root")
        for part in path.parts[1:]:
            relative_name(part)
    for part in (*reversed(path.parents), path):
        inspect(part, True)
    return path


def selection(root: Path, names: list[str] | None):
    local_root(root)
    files = []
    total = 0
    seen = set()
    entries = 0

    def include(name):
        nonlocal total
        relative_name(name)
        identity = unicodedata.normalize("NFC", name).casefold()
        if identity in seen:
            raise FileRejected("duplicate_path")
        seen.add(identity)
        path = root
        for component in name.split("/")[:-1]:
            path /= component
            inspect(path, True)
        path = root / name
        try:
            info = inspect(path, False)
        except FileNotFoundError:
            info = None
        if info and info.st_size <= MAX_BYTES:
            total += info.st_size
        files.append((name, info))
        if len(files) > MAX_FILES or total > MAX_TOTAL:
            raise FileRejected("batch_limit")

    def walk(directory):
        nonlocal entries
        inspect(directory, True)
        with os.scandir(directory) as items:
            for item in items:
                entries += 1
                if entries > 128:
                    raise FileRejected("batch_limit")
                child = Path(item.path)
                name = relative_name(child.relative_to(root).as_posix())
                if item.is_dir(follow_symlinks=False):
                    walk(child)
                else:
                    include(name)

    if names is None:
        walk(root)
    else:
        for name in names:
            include(name)
    if not files:
        raise FileRejected("empty_selection")
    return sorted(files) if names is None else files


def read_local(root: Path, name, info):
    if not info:
        raise FileRejected("missing")
    if not 0 < info.st_size <= MAX_BYTES:
        raise FileRejected("file_size")
    path = root / relative_name(name)
    if path.suffix.lower()[1:] not in FORMATS:
        raise FileRejected("unsupported")
    local_root(path.parent)
    if not os.path.samestat(inspect(path, False), info):
        raise FileRejected("changed")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as f:
        current = os.fstat(f.fileno())
        if (
            not os.path.samestat(current, info)
            or current.st_nlink != 1
            or current.st_size != info.st_size
        ):
            raise FileRejected("changed")
        if os.name == "nt":
            import ctypes
            import msvcrt

            buf = ctypes.create_unicode_buffer(32768)
            size = ctypes.windll.kernel32.GetFinalPathNameByHandleW(
                ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno())), buf, len(buf), 0
            )
            if not 0 < size < len(buf) or os.path.normcase(buf.value) != os.path.normcase(
                "\\\\?\\" + str(path)
            ):
                raise FileRejected("unsafe_path")
        elif Path(f"/proc/self/fd/{f.fileno()}").resolve(strict=True) != path:
            raise FileRejected("unsafe_path")
        raw = f.read(info.st_size + 1)
        if len(raw) != info.st_size or os.fstat(f.fileno()).st_mtime_ns != info.st_mtime_ns:
            raise FileRejected("changed")
    return LocalFile(name, raw)


def batch(auth, files, root, names, guard):
    results = []
    for n, (name, info) in enumerate(selection(root, names), 1):
        guard()
        try:
            item = files.put(auth, read_local(root, name, info), guard)
        except (AccessDenied, PermissionError):
            raise
        except (FileRejected, WriteRejected, ImportConflict, OSError) as exc:
            item = dict(
                status="failed", error=str(exc) if isinstance(exc, FileRejected) else "unavailable"
            )
        results.append(dict(item, number=n))
    errors = sum(row["status"] == "failed" for row in results)
    return dict(
        status="failed" if errors == len(results) else "partial" if errors else "complete",
        files=results,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("create").add_argument("name")
    for action in ("enable", "publish", "import"):
        cmd = sub.add_parser(action)
        cmd.add_argument("corpus", type=UUID)
        if action == "import":
            cmd.add_argument("--root", required=True, type=Path)
            group = cmd.add_mutually_exclusive_group(required=True)
            group.add_argument("--files", nargs="+")
            group.add_argument("--folder", action="store_true")
    args = parser.parse_args()
    try:
        settings = Settings()
        if settings.environment != "development":
            raise AccessDenied()
        guard = WindowsBudget({}, settings.db_port)
        if args.action in ("create", "enable"):
            corpus = (
                manage(settings, BINDINGS, args.name) if args.action == "create" else args.corpus
            )
            print(json.dumps(dict(corpus=str(corpus))), flush=True)
            guard()
            enable(settings, BINDINGS, corpus)
            return 0
        engine = build_engine(settings)
        try:
            auth = AuthorizationService(engine, settings)
            if args.action == "publish":
                report = publish(auth, BINDINGS, args.corpus, guard)
            else:
                report = batch(auth, importer(BINDINGS, args.corpus), args.root, args.files, guard)
            print(json.dumps(report))
            return 0 if report["status"] in ("published", "complete") else 2
        finally:
            engine.dispose()
    except Exception as exc:
        print(
            json.dumps(
                dict(
                    status="stopped",
                    reason=str(exc)
                    if isinstance(exc, FileRejected)
                    else "Check scope, resources and configuration. Retry completed files safely.",
                )
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
