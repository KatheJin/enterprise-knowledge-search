"""Small, synthetic CPU contract checks. No native session or model files in CI."""

import hashlib
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from eks.bge_assets import BGE, Artifact

try:
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name != "numpy":
        raise
    raise unittest.SkipTest("Install the separate embedding math lock") from None

from eks.bge_cpu import INPUTS, OUTPUT, PROFILE, BgeCpu, Limits
from eks.embedding import (
    EmbeddingError,
    cosine_distance,
    cosine_similarity,
    exact_top_k,
    normalized,
)


class Tokenizer:
    calls = 0

    def token_to_id(self, name):
        return {"[PAD]": 0, "[CLS]": 1, "[SEP]": 2}[name]

    def encode(self, text, *, add_special_tokens):
        self.calls += 1
        self.text = text
        # Simulate the pinned normalizer deleting characters and separating punctuation.
        cleaned = text.translate(dict.fromkeys(map(ord, "\u200b\u0301\0\ufeff\1")))
        pieces = cleaned.replace(":", " : ").split()
        ids = [self.token_to_id(p) if p in ("[CLS]", "[SEP]") else 3 + len(p) for p in pieces]
        return SimpleNamespace(ids=[1, *ids, 2] if add_special_tokens else ids)


class Session:
    dtype = np.float32
    first = (3, 4)

    def get_providers(self):
        return ["CPUExecutionProvider"]

    def get_inputs(self):
        return [SimpleNamespace(name=k, type="tensor(int64)", shape=[None, None]) for k in INPUTS]

    def get_outputs(self):
        return [SimpleNamespace(name=OUTPUT, type="tensor(float)", shape=[None, None, 384])]

    def run(self, names, feed):
        self.names = names
        self.feed = feed
        hidden = np.zeros((*feed["input_ids"].shape, 384), dtype=self.dtype)
        hidden[:, 0, :2] = self.first
        hidden[:, 1:, 1] = 33
        return [hidden]


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.tok = Tokenizer()
        self.session = Session()
        self.encoder = BgeCpu(self.tok, self.session, Limits())

    def test_cls_padding_and_normalization(self):
        a, b = self.encoder.encode_documents(["a", "b c"])
        self.assertEqual(self.session.names, [OUTPUT])
        feed = self.session.feed
        np.testing.assert_array_equal(feed["attention_mask"], [[1, 1, 1, 0], [1, 1, 1, 1]])
        np.testing.assert_array_equal(feed["token_type_ids"], 0)
        self.assertEqual(feed["input_ids"][0, -1], 0)
        for x in a, b:
            self.assertEqual(x.vector.shape, (384,))
            self.assertEqual(x.vector.dtype, np.float32)
            np.testing.assert_allclose(x.vector[:2], [0.6, 0.8])
            self.assertAlmostEqual(np.linalg.norm(x.vector), 1)
            self.assertFalse(x.truncated)
            self.assertNotIn("array", repr(x))

    def test_query_only_instruction(self):
        for s in ["文档", "カフェ", "A\u030a حروف 🐦", "mixed 日本語"]:
            self.encoder.encode_query(s)
            self.assertEqual(
                self.tok.text, "Represent this sentence for searching relevant passages: " + s
            )
            self.encoder.encode_documents([s])
            self.assertEqual(self.tok.text, s)

    def test_no_content_after_tokenization(self):
        with patch.object(self.session, "run") as inference:
            for s in ("\u200b", "\u0301", "\0", "\ufeff", "\1", "[CLS] [SEP]"):
                with self.assertRaises(EmbeddingError):
                    self.encoder.encode_query(s)
                with self.assertRaises(EmbeddingError):
                    self.encoder.encode_documents(["valid", s])
            inference.assert_not_called()

    def test_one_pass_matches_original_encoding(self):
        for s in ("green hills", "文档", "小さな森", "café 混合 🚲", "\u200btree\0\ufeff"):
            for query in (True, False):
                text = (PROFILE.query_prefix if query else "") + s
                ids = Tokenizer().encode(text, add_special_tokens=True).ids
                calls = self.tok.calls
                result = (
                    self.encoder.encode_query(s) if query else self.encoder.encode_documents([s])[0]
                )
                self.assertEqual(self.tok.calls, calls + 1)
                self.assertEqual(result.used_tokens, len(ids))
                self.assertTrue(np.array_equal(self.session.feed["input_ids"], [ids]))
                self.assertTrue((self.session.feed["attention_mask"] == 1).all())
                self.assertTrue(np.allclose(result.vector[:2], [0.6, 0.8]))

    def test_query_and_document_content_limits(self):
        for query, limit in ((True, 502), (False, 510)):
            for extra in (0, 1):
                s = "tree " * (limit + extra)
                result = (
                    self.encoder.encode_query(s) if query else self.encoder.encode_documents([s])[0]
                )
                self.assertEqual((result.original_tokens, result.used_tokens), (512 + extra, 512))
                self.assertEqual(result.truncated, bool(extra))
                original = (PROFILE.query_prefix if query else "") + s
                ids = Tokenizer().encode(original, add_special_tokens=True).ids
                self.assertTrue(np.array_equal(self.session.feed["input_ids"], [[*ids[:511], 2]]))
                self.assertTrue((self.session.feed["attention_mask"] == 1).all())

    def test_repeats_and_batch_limits(self):
        expected = self.encoder.encode_documents(["synthetic"])[0]
        for n in (1, 4, 8, 16):
            enc = BgeCpu(self.tok, self.session, Limits(batch=n))
            for actual in enc.encode_documents(["synthetic"] * n):
                np.testing.assert_allclose(actual.vector, expected.vector, atol=1e-6)

    def test_truncation_retains_both_special_tokens(self):
        a, b = self.encoder.encode_documents(["word " * 510, "word " * 511])
        self.assertFalse(a.truncated)
        self.assertTrue(b.truncated)
        self.assertEqual((b.original_tokens, b.used_tokens), (513, 512))
        self.assertEqual(self.session.feed["input_ids"][1, -1], 2)
        self.assertEqual(self.session.feed["input_ids"][1, 0], 1)

    def test_reject_unbounded_or_empty(self):
        for inputs in [[], [""], [" \t"], "abc", [None], ["a"] * 5, ["世" * 22000], ["\ud800"]]:
            with self.assertRaises(EmbeddingError):
                self.encoder.encode_documents(inputs)
        with self.assertRaises(EmbeddingError):
            self.encoder.encode_query(" ")
        enc = BgeCpu(self.tok, self.session, Limits(batch=16))
        with self.assertRaisesRegex(EmbeddingError, "padded"):
            enc.encode_documents(["word " * 511] + ["word"] * 4)

    def test_no_invalid_embeddings(self):
        for self.session.first in [(0, 0), (np.nan, 0), (np.inf, -np.inf)]:
            with self.assertRaises(EmbeddingError):
                self.encoder.encode_query("sample")
        self.session.dtype = np.float64
        with self.assertRaisesRegex(EmbeddingError, "output"):
            self.encoder.encode_query("sample")

    def test_signature_and_failures(self):
        with (
            patch.object(self.session, "get_outputs", return_value=[]),
            self.assertRaises(EmbeddingError),
        ):
            BgeCpu(self.tok, self.session, Limits())
        with (
            patch.object(self.session, "get_providers", return_value=["other"]),
            self.assertRaises(EmbeddingError),
        ):
            BgeCpu(self.tok, self.session, Limits())
        with (
            patch.object(self.session, "run", side_effect=RuntimeError("private")),
            self.assertRaises(EmbeddingError) as cm,
        ):
            self.encoder.encode_query("sample")
        self.assertNotIn("private", str(cm.exception))

    def test_configuration_is_scoped(self):
        self.assertEqual(replace(PROFILE, dimensions=256).dimensions, 256)
        for options in [
            dict(dimensions=True),
            dict(max_tokens=-1),
            dict(pooling=""),
            dict(runtime=" "),
        ]:
            with self.assertRaises(EmbeddingError):
                replace(PROFILE, **options)
        for options in [dict(threads=3), dict(batch=0), dict(batch=17), dict(token_budget=2049)]:
            with self.assertRaises(EmbeddingError):
                Limits(**options)

    def test_missing_corrupt_and_same_length_tamper(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(EmbeddingError):
                BgeCpu.load(root)
            file = root / "fake.onnx"
            asset = Artifact(file.name, 3, hashlib.sha256(b"abc").hexdigest())
            manifest = replace(BGE, files=(asset,))
            file.write_bytes(b"abc")
            manifest.verify(root)
            for payload in [b"xyz", b"ab"]:
                file.write_bytes(payload)
                with self.assertRaises(ValueError):
                    manifest.verify(root)

    def test_no_load_fallback(self):
        with (
            patch("eks.bge_cpu._open", side_effect=OSError("private")),
            self.assertRaises(EmbeddingError) as cm,
        ):
            BgeCpu.load()
        self.assertNotIn("private", str(cm.exception))
        with (
            patch("eks.bge_cpu.BGE"),
            patch("eks.bge_cpu.version", return_value="unknown"),
            self.assertRaises(EmbeddingError),
        ):
            BgeCpu.load()


class ReferenceTests(unittest.TestCase):
    def test_distance_and_stable_ties(self):
        q = [2, 0]
        rows = [[1, 0], [4, 0], [0, 9], [-1, 0]]
        keys = ["b", "a", "z", "c"]
        np.testing.assert_allclose(cosine_similarity(q, rows), [1, 1, 0, -1])
        np.testing.assert_allclose(cosine_distance(q, rows), [0, 0, 1, 2])
        self.assertEqual(exact_top_k(q, rows, keys, 1), [("a", 0)])
        self.assertEqual(
            exact_top_k(q, rows[::-1], keys[::-1], 8), [("a", 0), ("b", 0), ("z", 1), ("c", 2)]
        )

    def test_magnitude_and_no_mutation(self):
        a = np.array([[3.0, 4.0]])
        np.testing.assert_allclose(cosine_similarity([1, 0], a), [0.6])
        np.testing.assert_allclose(normalized([[1e300, 1e300], [1e-300, 1e-300]], 2), 2**-0.5)
        np.testing.assert_array_equal(a, [[3, 4]])

    def test_invalid_reference(self):
        for x in [[], [0, 0], [[0, 0]], [[1]], [[np.nan, 0]], [[np.inf, 1]], [["x", "y"]]]:
            with self.assertRaises(EmbeddingError):
                cosine_distance([1, 2], x)
        with self.assertRaises(EmbeddingError):
            cosine_distance([0, 0], [[1, 0]])
        for keys, k in [
            (["a", "b"], True),
            (["a", "b"], 0),
            (["z", "z"], 2),
            (["a"], 1),
            ("ab", 2),
        ]:
            with self.assertRaises(EmbeddingError):
                exact_top_k([1], [[1], [1]], keys, k)
