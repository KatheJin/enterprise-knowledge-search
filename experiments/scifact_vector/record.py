"""Private, single-use records. Publish only a rebuilt aggregate after closure."""

import os
import re
from dataclasses import asdict
from uuid import uuid4

from tools.retrieval_metrics import SEED

from .audit import ReproducibilityError, replay
from .guard import resources
from .protocol import RECIPE, RECIPE_SHA, STORE, digest, direct, encode, parse, read, require

LIMIT = 4 * 1024**2


def location(run):
    require(re.fullmatch("[0-9a-f]{32}", run))
    return STORE / run


def create():
    direct(STORE.parent.parent, directory=True)
    for path in (STORE.parent, STORE):
        path.mkdir(exist_ok=True)
        direct(path, directory=True)
    folder = location(uuid4().hex)
    folder.mkdir()
    direct(folder, directory=True)
    return folder


def write(path, data):
    direct(path.parent, directory=True)
    raw = encode(data)
    require(len(raw) <= LIMIT)
    with path.open("xb") as stream:
        require(os.path.samestat(direct(path), os.fstat(stream.fileno())))
        require(stream.write(raw) == len(raw))
        stream.flush()
        os.fsync(stream.fileno())
    require(read(path, LIMIT) == raw)


def identity(snapshot, commit, folder):
    require(re.fullmatch("[0-9a-f]{40}", commit) and digest(encode(RECIPE)) == RECIPE_SHA)
    require(folder == location(folder.name))
    return dict(
        commit=commit,
        run=folder.name,
        recipe_sha256=RECIPE_SHA,
        seed=SEED,
        pins=asdict(snapshot.pins),
    )


def candidate(snapshot, commit, folder, raw):
    return dict(
        complete=False,
        identity=identity(snapshot, commit, folder),
        observations=raw,
        aggregate=replay(snapshot, raw),
    )


def stage(snapshot, commit, folder, raw):
    path = folder / "observations.json"
    try:
        data = candidate(snapshot, commit, folder, raw)
    except ReproducibilityError:
        write(
            path,
            dict(
                complete=False, identity=identity(snapshot, commit, folder), cause="reproducibility"
            ),
        )
        raise
    write(path, data)
    return digest(encode(data))


def verify(snapshot, commit, folder):
    data = read(folder / "observations.json", LIMIT)
    raw = parse(data)["observations"]
    rebuilt = candidate(snapshot, commit, folder, raw)
    require(encode(rebuilt) == data)
    # Replay has checked every interval. These serial calls exclude waits and scoring.
    measured_ns = (
        raw["import_ns"]
        + raw["load_ns"]
        + raw["warmup_ns"]
        + sum(raw["batches_ns"])
        + sum(encode_ns + search_ns for _, _, _, encode_ns, search_ns, _ in raw["queries"])
    )
    return digest(data), rebuilt["aggregate"], measured_ns


def receipt(sha, summary, measured_ns, evidence):
    # Heavy import, load, two warm-ups, each batch, then encode + scan per ID.
    calls = 4 + summary["documents"]["batches"]["count"] + 2 * summary["queries"]
    extrema = resources(evidence, calls, measured_ns)
    payload = dict(
        complete=True,
        observations_sha256=sha,
        ranking_sha256=summary["ranking_sha256"],
        resources=evidence,
    )
    return dict(payload=payload, sha256=digest(encode(payload))), dict(**summary, resources=extrema)


def seal(folder, verified, guard):
    proof, result = receipt(*verified, guard.evidence())
    pending = folder / "pending.json"
    write(pending, proof)
    direct(folder, directory=True)
    target = folder / "complete.json"
    require(not os.path.lexists(target))
    require(digest(read(folder / "observations.json", LIMIT)) == verified[0])
    guard.sample(closing=True)
    # Atomic, same-directory, non-replacing rename on the Windows execution path.
    pending.rename(target)
    return result


def audit(snapshot, commit, folder):
    verified = verify(snapshot, commit, folder)
    raw = read(folder / "complete.json", LIMIT)
    proof, result = receipt(*verified, parse(raw)["payload"]["resources"])
    require(raw == encode(proof))
    return result
