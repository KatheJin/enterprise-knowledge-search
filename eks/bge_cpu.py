"""Opt-in offline BGE adapter. Imports the native runtime only after integrity checks."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import numpy as np

from eks.bge_assets import BGE, CPU_PROFILE, MODEL_DIR
from eks.embedding import EmbeddingError, EmbeddingProfile, Encoding, normalized

PROFILE = EmbeddingProfile(
    name=CPU_PROFILE,
    model=BGE.repository,
    revision=BGE.revision,
    dimensions=384,
    max_tokens=512,
    tokenizer="tokenizers==0.22.2",
    runtime="onnxruntime==1.32.0",
    query_prefix="Represent this sentence for searching relevant passages: ",
    document_prefix="",
    pooling="cls",
    normalization="l2",
    truncation="right-keep-sep",
    precision="float32",
    metric="cosine",
)
PACKAGES = (PROFILE.tokenizer, PROFILE.runtime, "numpy==2.5.5")
INPUTS = {"input_ids", "attention_mask", "token_type_ids"}
OUTPUT = "last_hidden_state"


@dataclass(frozen=True)
class Limits:
    batch: int = 4
    threads: int = 2
    token_budget: int = 2048

    def __post_init__(self):
        if any(type(n) is not int for n in (self.batch, self.threads, self.token_budget)) or not (
            1 <= self.batch <= 16
            and 1 <= self.threads <= 2
            and PROFILE.max_tokens <= self.token_budget <= 2048
        ):
            raise EmbeddingError("Invalid CPU limits")


def _open(root, limits):
    BGE.verify(root)
    for spec in PACKAGES:
        package, pin = spec.split("==")
        if version(package) != pin:
            raise EmbeddingError("Embedding dependency mismatch")
    config = json.loads((root / "config.json").read_bytes())
    pool = json.loads((root / "1_Pooling/config.json").read_bytes())
    if (
        config["hidden_size"] != PROFILE.dimensions
        or config["max_position_embeddings"] != PROFILE.max_tokens
        or pool["pooling_mode_cls_token"] is not True
    ):
        raise EmbeddingError("Model config mismatch")
    import onnxruntime as ort
    from tokenizers import Tokenizer

    ort.disable_telemetry_events()
    tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
    tokenizer.no_padding()
    tokenizer.no_truncation()
    options = ort.SessionOptions()
    options.intra_op_num_threads = limits.threads
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.enable_cpu_mem_arena = False
    options.log_severity_level = 4
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(
        str(root / "onnx/model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
    )
    return tokenizer, session


class BgeCpu:
    profile = PROFILE

    @classmethod
    def load(cls, root: Path = MODEL_DIR, limits: Limits = Limits()):
        try:
            tokenizer, session = _open(root, limits)
            return cls(tokenizer, session, limits)
        except Exception:
            raise EmbeddingError(
                "Cannot load verified CPU model. Check local files and locked versions."
            ) from None

    def __init__(self, tokenizer, session, limits: Limits):
        self.limits = limits
        self.tokenizer = tokenizer
        self.session = session
        self.cls, self.sep, self.pad = (
            tokenizer.token_to_id(s) for s in ("[CLS]", "[SEP]", "[PAD]")
        )
        ins = session.get_inputs()
        outputs = {o.name: o for o in session.get_outputs()}
        if (
            not isinstance(limits, Limits)
            or session.get_providers() != ["CPUExecutionProvider"]
            or set(i.name for i in ins) != INPUTS
            or any(i.type != "tensor(int64)" or len(i.shape) != 2 for i in ins)
            or OUTPUT not in outputs
            or outputs[OUTPUT].type != "tensor(float)"
            or len(outputs[OUTPUT].shape) != 3
            or outputs[OUTPUT].shape[2] != self.profile.dimensions
            or any(type(i) is not int or i < 0 for i in (self.cls, self.sep, self.pad))
            or len({self.cls, self.sep, self.pad}) != 3
        ):
            raise EmbeddingError("Unsupported model signature")
        # The pinned instruction ends in a space. Its wordpieces form a stable
        # prefix of the single, unchanged encoding of instruction + user text.
        try:
            self.instruction = tokenizer.encode(
                self.profile.query_prefix, add_special_tokens=False
            ).ids
        except Exception:
            raise EmbeddingError("Cannot tokenize instruction") from None
        if not self.instruction or len(self.instruction) + 2 >= self.profile.max_tokens:
            raise EmbeddingError("Invalid instruction length")

    def encode_query(self, text: str) -> Encoding:
        return self._batch((text,), self.profile.query_prefix)[0]

    def encode_documents(self, texts: Sequence[str]) -> tuple[Encoding, ...]:
        return self._batch(texts, self.profile.document_prefix)

    def _batch(self, texts, prefix):
        if (
            not isinstance(texts, Sequence)
            or isinstance(texts, (str, bytes))
            or not 1 <= len(texts) <= self.limits.batch
        ):
            raise EmbeddingError("Empty or oversized batch")
        rows = []
        original = []
        instruction = self.instruction if prefix else []
        body_start = 1 + len(instruction)
        for text in texts:
            if not isinstance(text, str) or len(text) > 65536 or not text.strip():
                raise EmbeddingError("Expected nonblank text up to 64 KiB")
            try:
                if len(text.encode("utf-8")) > 65536:
                    raise ValueError
                ids = self.tokenizer.encode(prefix + text, add_special_tokens=True).ids
            except Exception:
                raise EmbeddingError("Cannot tokenize input within 64 KiB") from None
            if (
                len(ids) <= body_start + 1
                or ids[0] != self.cls
                or ids[-1] != self.sep
                or ids[1:body_start] != instruction
            ):
                raise EmbeddingError("Invalid token sequence")
            original.append(len(ids))
            if len(ids) > self.profile.max_tokens:
                ids = [*ids[: self.profile.max_tokens - 1], self.sep]
            if not any(
                ids[i] not in (self.cls, self.sep, self.pad)
                for i in range(body_start, len(ids) - 1)
            ):
                raise EmbeddingError("No retained content tokens")
            rows.append(ids)
        width = max(map(len, rows))
        if width * len(rows) > self.limits.token_budget:
            raise EmbeddingError("Reduce batch size to meet the padded token budget")
        tokens = np.full((len(rows), width), self.pad, dtype=np.int64)
        mask = np.zeros_like(tokens)
        for i, row in enumerate(rows):
            tokens[i, : len(row)] = row
            mask[i, : len(row)] = 1
        try:
            (hidden,) = self.session.run(
                [OUTPUT],
                dict(input_ids=tokens, attention_mask=mask, token_type_ids=np.zeros_like(tokens)),
            )
        except Exception:
            raise EmbeddingError("CPU inference failed") from None
        if hidden.shape != (*tokens.shape, self.profile.dimensions) or hidden.dtype != np.float32:
            raise EmbeddingError("Invalid model output")
        vectors = normalized(hidden[:, 0, :], self.profile.dimensions).astype(np.float32)
        return tuple(Encoding(vectors[i], original[i], len(row)) for i, row in enumerate(rows))
