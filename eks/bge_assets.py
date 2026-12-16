"""Trusted package manifest. Model directories supply data only, never instructions."""

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Artifact:
    name: str
    size: int
    sha256: str

    def verify(self, file: Path):
        if file.is_symlink() or not file.is_file() or file.stat().st_size != self.size:
            raise ValueError("Missing or invalid model file")
        with file.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != self.sha256:
                raise ValueError("Model integrity check failed")


@dataclass(frozen=True)
class Manifest:
    repository: str
    revision: str
    license: str
    files: tuple[Artifact, ...]

    def verify(self, root: Path):
        if root.is_symlink() or (root / "onnx").is_symlink() or (root / "1_Pooling").is_symlink():
            raise ValueError("Unsupported model directory")
        for asset in self.files:
            asset.verify(root / asset.name)


BGE = Manifest(
    "BAAI/bge-small-en-v1.5",
    "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
    "MIT",
    (
        Artifact(
            "1_Pooling/config.json",
            190,
            "d1caf60c96f5fba2157c0c26b76d80818fad6cf0b8eb5e73ec372ff9818eba5c",
        ),
        Artifact(
            "config.json", 743, "094f8e891b932f2000c92cfc663bac4c62069f5d8af5b5278c4306aef3084750"
        ),
        Artifact(
            "sentence_bert_config.json",
            52,
            "84e39fda68ccbff05bfa723ae9c0e70e23e2ec373b76e0f8c6e71af72a693cbf",
        ),
        Artifact(
            "special_tokens_map.json",
            125,
            "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3",
        ),
        Artifact(
            "tokenizer.json",
            711396,
            "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
        ),
        Artifact(
            "tokenizer_config.json",
            366,
            "9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3",
        ),
        Artifact(
            "onnx/model.onnx",
            133093490,
            "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
        ),
    ),
)
MODEL_DIR = Path(__file__).resolve().parents[1] / "artifacts" / "embedding-020b1" / BGE.revision
CPU_PROFILE = "bge-small-en-v1.5-onnx-cpu-v1"
