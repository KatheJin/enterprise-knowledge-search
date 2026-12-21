"""Cross-check the isolated adapter against the actual application, without a DB."""

import json
from dataclasses import replace
from hashlib import sha256
from uuid import UUID
from zipfile import BadZipFile, ZipFile, ZipInfo

import pytest
from scifact_samples import DOCS, HELD, SEALED, TEXTS, TRAIN, inputs, members, pack

from eks.benchmark import NAMESPACES, release_digest
from eks.static_sources import Source, records
from experiments.scifact_vector import source as src
from experiments.scifact_vector.protocol import (
    BASELINES,
    GROUPS,
    RECIPE,
    RECIPE_SHA,
    ROOT,
    digest,
    encode,
    parse,
)
from tools import regression
from tools.lexical_baseline import expected_digest
from tools.retrieval_metrics import split


@pytest.mark.parametrize("end", [b"\n", b"\r\n"])
def test_projection(end):
    payload, manifest, pins = inputs(pack(members(end).items()))
    source = Source(*(UUID(int=i) for i in range(1, 5)), src.ARCHIVE, "beir-scifact/v1", len(DOCS))
    snapshot = src.decode(payload, manifest, pins)
    for line, (row, item, doc) in enumerate(
        zip(DOCS, records(source, payload), snapshot.documents, strict=True), 1
    ):
        key = json.dumps([NAMESPACES[src.ARCHIVE], item.external_id], ensure_ascii=False)
        assert doc.key == item.external_id and doc.tie == digest(key.encode())
        assert src.project(row, line) == (
            doc.tie,
            item.content_json().encode(),
            item.metadata_json().encode(),
        )
    assert src.release_digest(manifest) == release_digest(manifest, src.ARCHIVE)
    assert expected_digest(source, payload, manifest) == (len(DOCS), bytes.fromhex(pins.snapshot))
    groups, _ = split(TEXTS, TRAIN, HELD)
    for name in GROUPS:
        assert [q.key for q in snapshot.groups[name]] == groups[name]


def test_public_pins():
    manifest = parse((ROOT / "docs" / "dataset-manifest.json").read_bytes())
    pin = manifest["files"][src.ARCHIVE]
    assert (pin["bytes"], pin["sha256"]) == (src.FROZEN.size, src.FROZEN.archive)
    assert release_digest(manifest, src.ARCHIVE).hex() == src.FROZEN.release
    assert src.FROZEN.snapshot == regression.SNAPSHOT and src.FROZEN.split == regression.SPLIT
    assert BASELINES == {"fts": regression.EXPECTED, "bm25": regression.BM25_EXPECTED}
    assert digest(encode(RECIPE)) == RECIPE_SHA


def test_fixed_paths(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "checkout"
    (root / "docs").mkdir(parents=True)
    data = root.parent / "enterprise-knowledge-search-data"
    data.mkdir()
    payload, manifest, pins = inputs()
    (root / "docs" / "dataset-manifest.json").write_bytes(encode(manifest))
    archive = data / src.ARCHIVE
    archive.write_bytes(payload)
    monkeypatch.setattr(src, "ROOT", root)
    monkeypatch.setattr(src, "FROZEN", pins)
    assert src.load() == src.decode(payload, manifest, pins)
    archive.write_bytes(payload + b"x")
    with pytest.raises(ValueError):
        src.load()


def test_seeded_split():
    train = {**TRAIN, "7": {"01": 0}, "8": {"03": 2}, "9": {"04": 1}}
    texts = {**TEXTS, "7": "no positive", "8": " 研究 α", "9": "研究 α "}
    held = {sha256(texts[k].encode()).digest() for k in HELD}
    assert src.partition({k: texts[k] for k in train}, train, held) == split(texts, train, HELD)


def test_open_boundary(monkeypatch):
    args = inputs()
    seen = []
    original = ZipFile.open

    def track(self, member, *args, **kwargs):
        name = member.filename if isinstance(member, ZipInfo) else member
        assert name != SEALED
        seen.append(name)
        return original(self, member, *args, **kwargs)

    monkeypatch.setattr(ZipFile, "open", track)
    payload, manifest, pins = args
    with pytest.raises(ValueError):
        src.decode(payload[:-1] + bytes([payload[-1] ^ 1]), manifest, pins)
    assert not seen
    src.decode(*args)
    assert seen == [src.TRAIN, src.CORPUS, src.QUERIES]


@pytest.mark.parametrize("member", [src.TRAIN, src.CORPUS, src.QUERIES])
def test_crc_before_acceptance(member):
    files = members()
    payload = pack(files.items())
    offset = payload.index(files[member])
    damaged = payload[:offset] + bytes([payload[offset] ^ 1]) + payload[offset + 1 :]
    with pytest.raises(BadZipFile):
        src.decode(*inputs(damaged))


@pytest.mark.parametrize(
    "field",
    [
        "archive",
        "size",
        "release",
        "snapshot",
        "documents",
        "train",
        "judgments",
        "reserved",
        "collisions",
        "split",
        "groups",
    ],
)
def test_identity(field):
    payload, manifest, pins = inputs()
    with pytest.raises((ValueError, TypeError)):
        src.decode(payload, manifest, replace(pins, **{field: () if field == "groups" else 0}))


@pytest.mark.parametrize(
    "member,old,new",
    [
        (src.CORPUS, b'"_id": "000"', b'"_id":"000", "_id":"000"'),
        (src.QUERIES, b'"_id": "01"', b'"_id":"1"'),
        (src.CORPUS, b'"000"', b"0"),
        (src.CORPUS, b'"001"', b'"000"'),
        (src.CORPUS, b'"title"', b'"unknown"'),
        (src.CORPUS, b'"metadata"', b'"extra"'),
        (src.CORPUS, b"null", b"NaN"),
        (src.CORPUS, b"null", b"1e9999"),
        (src.CORPUS, b" body ", b"\\u0000"),
        (src.CORPUS, b" body ", b"\xff"),
        (src.CORPUS, " body 行\\n ".encode(), b" "),
        (src.CORPUS, b" body ", b"x" * 65536),
        (src.QUERIES, b"contrast 1", b"x" * 65537),
        (src.QUERIES, b'"metadata"', b'"title"'),
        (src.QUERIES, b'"01"', b'"99"'),
        (src.TRAIN, b"score", b"grades"),
        (src.TRAIN, b"001\t1", b"001\t0"),
        (src.TRAIN, b"001\t1", b"001\t01"),
        (src.TRAIN, b"001\t1", b"002\t1"),
        (src.TRAIN, b"001\t1", b"999\t1"),
    ],
    ids=[f"invalid-{i}" for i in range(20)],
)
def test_rows(member, old, new):
    files = members()
    assert old in files[member]
    files[member] = files[member].replace(old, new, 1)
    with pytest.raises((ValueError, KeyError)):
        src.decode(*inputs(pack(files.items())))


def test_structure(monkeypatch):
    link = ZipInfo("scifact/link")
    link.external_attr = 0o120777 << 16
    files = list(members().items())
    for invalid in (
        files[:-1],
        files + files[-1:],
        files + [("../escape", b"")],
        files + [("extra", b"")],
        files + [(link, b"target")],
    ):
        with pytest.raises(ValueError):
            src.decode(*inputs(pack(invalid)))
    monkeypatch.setattr(src, "MAX_LINE", 32)
    with pytest.raises(ValueError):
        src.decode(*inputs())
