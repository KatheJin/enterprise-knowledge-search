"""Read only the three permitted members from one pinned in-memory archive."""

import io
import json
import stat
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
from zipfile import ZipFile

from tools.audit_io import MAX_INPUT, MAX_MEMBER, preflight
from tools.audit_records import SCIFACT_ID
from tools.retrieval_metrics import SEED

from .protocol import GROUPS, MAX_BYTES, ROOT, digest, encode, parse, read, require

ARCHIVE = "scifact.zip"
CORPUS = "scifact/corpus.jsonl"
QUERIES = "scifact/queries.jsonl"
TRAIN = "scifact/qrels/train.tsv"
MEMBERS = {CORPUS, QUERIES, TRAIN, "scifact/qrels/test.tsv"}
MAX_LINE = 1024**2


@dataclass(frozen=True)
class Pins:
    size: int
    archive: str
    release: str
    snapshot: str
    split: str
    documents: int
    train: int
    judgments: int
    reserved: int
    collisions: int
    # (ID count, distinct text count), in GROUPS order
    groups: tuple[tuple[int, int], ...]


FROZEN = Pins(
    2816079,
    "536e14446a0ba56ed1398ab1055f39fe852686ecad24a6306c80c490fa8e0165",
    "fae8fd57fbef786911e5efd8e2a8d5f651a36a1e2882a39780b889c1e44692de",
    "6b15067a3fc5075584f6fdc40ec38923c99393efe158a088c72bb313a6dabe7a",
    "29ab4a0fd10ad7d636ec880b87240f78cd80de82107aa3ca267999b075d20e70",
    5183,
    809,
    919,
    300,
    2,
    ((643, 641), (164, 164)),
)


@dataclass(frozen=True, repr=False)
class Document:
    key: str
    tie: str
    text: str


@dataclass(frozen=True, repr=False)
class Question:
    key: str
    text: str
    labels: dict[str, int] = field(repr=False)


@dataclass(frozen=True, repr=False)
class Snapshot:
    pins: Pins
    documents: tuple[Document, ...]
    groups: dict[str, tuple[Question, ...]]


def release_digest(manifest):
    pin = manifest["files"][ARCHIVE]
    require(pin["dataset"] == "BEIR/SciFact")
    return sha256(
        encode(dict(v=1, archive=ARCHIVE, pin=pin, dataset=manifest["datasets"][pin["dataset"]]))
    ).digest()


def project(row, line):
    """Only the v1 bytes that participate in lexical snapshot identity."""
    tie = json.dumps(["BEIR SciFact", row["_id"]], ensure_ascii=False).encode()
    content = encode(dict(v=1, title=row.get("title"), body=row["text"]))
    metadata = encode(
        dict(
            v=1,
            source_metadata=row.get("metadata"),
            language=None,
            language_source=None,
            source_locator=f"{CORPUS}#line={line}",
            source_revision=None,
            source_created_at=None,
            source_updated_at=None,
            parser_revision="beir-scifact/v1",
        )
    )
    return digest(tie), content, metadata


def lines(archive, name):
    require(name in (TRAIN, CORPUS, QUERIES))
    info = archive.getinfo(name)
    with archive.open(info) as stream:
        size = 0
        while raw := stream.readline(MAX_LINE + 1):
            size += len(raw)
            require(len(raw) <= MAX_LINE and size <= MAX_MEMBER)
            yield raw
        require(size == info.file_size)


def rows(archive, name):
    seen = set()
    fields = {"_id", "text", "metadata"}
    if name == CORPUS:
        fields.add("title")
    for raw in lines(archive, name):
        row = parse(raw)
        require(type(row) is dict and row.keys() <= fields)
        key = row["_id"]
        require(type(key) is str and SCIFACT_ID.fullmatch(key) and key not in seen)
        seen.add(key)
        require(type(row["text"]) is str and row["text"].strip())
        require(type(row.get("title", "")) is str)
        require(row.get("metadata") is None or type(row["metadata"]) is dict)
        yield row
        del row, raw


def judgments(archive, pins):
    labels = defaultdict(dict)
    data = lines(archive, TRAIN)
    require(next(data).removesuffix(b"\n").removesuffix(b"\r") == b"query-id\tcorpus-id\tscore")
    count = 0
    for raw in data:
        query, doc, grade = raw.decode().removesuffix("\n").removesuffix("\r").split("\t")
        require(SCIFACT_ID.fullmatch(query) and SCIFACT_ID.fullmatch(doc) and grade == "1")
        require(doc not in labels[query])
        labels[query][doc] = 1
        count += 1
        require(count <= pins.judgments)
    require(len(labels) == pins.train and count == pins.judgments)
    return labels


def corpus(archive, release, pins):
    docs = []
    members = []
    ties = set()
    for i, row in enumerate(rows(archive, CORPUS), 1):
        tie, content, metadata = project(row, i)
        require(i <= pins.documents and tie not in ties)
        ties.add(tie)
        members.append(
            bytes.fromhex(tie) + sha256(content).digest() + sha256(metadata).digest() + release
        )
        text = row["title"] + "\n" + row["text"] if row.get("title") else row["text"]
        require(len(text.encode()) <= MAX_BYTES)
        docs.append(Document(row["_id"], tie, text))
    require(len(docs) == pins.documents)
    require(digest(b"lex-input-v1\0" + b"".join(sorted(members))) == pins.snapshot)
    return tuple(docs)


def partition(texts, train, reserved):
    """Only unsalted hashes cross from the reserved complement into this adapter."""
    require(SEED == "eks-scifact-fts-v1" and texts.keys() == train.keys())
    groups = defaultdict(list)
    for key, labels in train.items():
        raw = texts[key].encode()
        hashed = digest(SEED.encode() + b"\0" + raw)
        if sha256(raw).digest() in reserved:
            name = "collision"
        elif not any(v > 0 for v in labels.values()):
            name = "no_positive"
        else:
            name = "validation" if int(hashed, 16) % 5 == 0 else "development"
        groups[name].append((hashed, key, sorted(labels.items())))
    manifest = {name: sorted(items) for name, items in groups.items()}
    return (
        {name: [k for _, k, _ in items] for name, items in manifest.items()},
        digest(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()),
    )


def questions(archive, labels, pins):
    texts = {}
    reserved = set()
    others = 0
    for row in rows(archive, QUERIES):
        if row["_id"] in labels:
            texts[row["_id"]] = row["text"]
        else:
            reserved.add(sha256(row["text"].encode()).digest())
            others += 1
            require(others <= pins.reserved)
        del row
    require(others == pins.reserved and len(texts) == pins.train)
    groups, fingerprint = partition(texts, labels, reserved)
    require(fingerprint == pins.split and not groups.get("no_positive"))
    require(len(groups.get("collision", ())) == pins.collisions)
    result = {}
    for name, counts in zip(GROUPS, pins.groups, strict=True):
        keys = groups[name]
        require((len(keys), len({texts[k] for k in keys})) == counts)
        require(all(len(texts[k].encode()) <= MAX_BYTES for k in keys))
        result[name] = tuple(Question(k, texts[k], labels[k]) for k in keys)
    dev, val = (set(groups[k]) for k in GROUPS)
    require(dev.isdisjoint(val) and {texts[k] for k in dev}.isdisjoint(texts[k] for k in val))
    require(len(dev | val) + pins.collisions == pins.train)
    return result


def decode(payload, manifest, pins):
    release = release_digest(manifest)
    pin = manifest["files"][ARCHIVE]
    require(pin["bytes"] == len(payload) == pins.size <= MAX_INPUT)
    require(pin["sha256"] == digest(payload) == pins.archive and release.hex() == pins.release)
    with ZipFile(io.BytesIO(payload)) as archive:
        require(preflight(archive, {}, Counter()))
        files = set()
        for entry in archive.infolist():
            kind = stat.S_IFMT(entry.external_attr >> 16)
            if entry.is_dir():
                require(
                    kind in (0, stat.S_IFDIR)
                    and entry.file_size == 0
                    and entry.filename in {"scifact/", "scifact/qrels/"}
                )
            else:
                require(kind in (0, stat.S_IFREG))
                files.add(entry.filename)
        require(files == MEMBERS)
        labels = judgments(archive, pins)
        docs = corpus(archive, release, pins)
        ids = {d.key for d in docs}
        require(all(targets.keys() <= ids for targets in labels.values()))
        return Snapshot(pins, docs, questions(archive, labels, pins))


def load():
    manifest = parse(read(ROOT / "docs" / "dataset-manifest.json", 65536))
    require(manifest["schema_version"] == 1 and manifest["id"] == "phase0-confluence-0002-scifact")
    payload = read(ROOT.parent / "enterprise-knowledge-search-data" / ARCHIVE, FROZEN.size)
    return decode(payload, manifest, FROZEN)
