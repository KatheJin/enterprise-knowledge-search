"""Explicit, review-gated Windows entry. Never accepts a path or a query."""

import os
import re
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.scifact_vector import record, source
from experiments.scifact_vector.audit import ReproducibilityError
from experiments.scifact_vector.guard import IMPORT, READ, RECORDS, Guard, Phase, resource_line
from experiments.scifact_vector.protocol import (
    RECIPE,
    RECIPE_SHA,
    ROOT,
    STORE,
    digest,
    encode,
    require,
    timed,
)
from tools.embedding_check import ResourceError, offline


def checkout(commit):
    def git(*args):
        return subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            capture_output=True,
            check=True,
            cwd=ROOT,
            timeout=15,
        ).stdout.strip()

    require(Path(os.fsdecode(git("rev-parse", "--show-toplevel"))) == ROOT == Path.cwd())
    require(git("rev-parse", "--verify", "HEAD") == commit.encode())
    require(not git("status", "--porcelain", "--untracked-files=all"))
    git("check-ignore", "-q", "--", str(STORE.relative_to(ROOT) / "probe.json"))
    require(digest(encode(RECIPE)) == RECIPE_SHA)


def isolate():
    require(
        sys.platform == "win32" and sys.maxsize == 2**63 - 1 and sys.version_info[:2] == (3, 12)
    )
    require(sys.flags.isolated and sys.dont_write_bytecode)
    require(Path(sys.executable) == ROOT / ".venv-embedding" / "Scripts" / "python.exe")
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TOKENIZERS_PARALLELISM="false",
        RAYON_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        BLIS_NUM_THREADS="1",
    )
    sys.addaudithook(offline)


def backend():
    from experiments.scifact_vector import retrieval

    return retrieval


def execute(commit, run):
    isolate()
    checkout(commit)
    guard = Guard()
    with guard:
        guard.set_phase(Phase.INPUT)
        guard.require(READ)
        snapshot = source.load()
        guard.require(0)
        if run is not None:
            guard.set_phase(Phase.VERIFY)
            guard.require(RECORDS)
            result = record.audit(snapshot, commit, record.location(run))
        else:
            guard.set_phase(Phase.OUTPUT)
            folder = record.create()
            guard.set_phase(Phase.IMPORT)
            module, imports = timed(guard, IMPORT, backend)
            guard.set_phase(Phase.LOAD)
            provider, load = module.verified_provider(guard)
            raw = module.measure(snapshot, provider, guard)
            del provider
            guard.set_phase(Phase.RECORD)
            guard.require(RECORDS)
            raw.update(import_ns=imports, load_ns=load)
            expected = record.stage(snapshot, commit, folder, raw)
            guard.set_phase(Phase.VERIFY)
            guard.require(RECORDS)
            verified = record.verify(snapshot, commit, folder)
            require(verified[0] == expected)
        guard.require(0)
        checkout(commit)
    if run is not None:
        return result
    guard.set_phase(Phase.SEAL)
    return record.seal(folder, verified, guard)


def main(args):
    if not args or args in (["--help"], ["-h"]):
        print("run --commit SHA | audit --commit SHA --run NONCE (requires separate approval)")
        return 0
    try:
        with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            match args:
                case ["run", "--commit", commit]:
                    run = None
                case ["audit", "--commit", commit, "--run", run]:
                    record.location(run)
                case _:
                    raise ValueError
            require(re.fullmatch("[0-9a-f]{40}", commit))
            summary = execute(commit, run)
            output = encode(
                dict(
                    stage="audited" if run else "complete",
                    commit=commit,
                    recipe_sha256=RECIPE_SHA,
                    aggregate=summary,
                )
            )
    except ResourceError as error:
        print(resource_line(error))
    except ReproducibilityError:
        print('{"stage":"stopped","cause":"reproducibility"}')
    except KeyboardInterrupt:
        print('{"stage":"stopped","cause":"cancelled"}')
    except BaseException:
        print('{"stage":"stopped","cause":"rejected"}')
    else:
        print(output.decode())
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
