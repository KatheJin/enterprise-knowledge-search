"""Runs under unittest in the isolated math environment and pytest in CI."""

import io
import json
import math
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

try:
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name != "numpy":
        raise
    raise unittest.SkipTest("Runs in the separate embedding math environment") from None

from scifact_clock import Machine
from scifact_samples import CANARY, inputs
from test_embedding import Session, Tokenizer

from eks import bge_cpu
from eks.embedding import Encoding, exact_top_k
from experiments.scifact_vector import cli, record, retrieval, source
from experiments.scifact_vector.audit import ReproducibilityError, replay
from experiments.scifact_vector.guard import STALE, START
from experiments.scifact_vector.protocol import (
    GROUPS,
    PREFIX,
    PROFILE,
    WIDTH,
    digest,
    encode,
    parse,
)
from tools.embedding_check import ResourceError
from tools.retrieval_metrics import METRICS, aggregate, score

COMMIT = "1" * 40


def unit(i=0):
    v = np.zeros(WIDTH, dtype=np.float32)
    v[i] = 1
    return v


class Provider:
    instruction = range(8)

    def __init__(self):
        self.docs = []
        self.queries = []

    def encode_documents(self, texts):
        self.docs.append(texts)
        return tuple(
            Encoding(unit(i % 2), 513 if i == 0 else 3, 512 if i == 0 else 3)
            for i in range(len(texts))
        )

    def encode_query(self, text):
        self.queries.append(text)
        return Encoding(unit(), 513, 512)


class Math(unittest.TestCase):
    def test_reference_and_boundary(self):
        # Nine closer rows, then a tie across rank ten. Small differences are not ties.
        values = [[2, 0]] * 7 + [[2, 1e-6], [2, 2e-6], [0, 9], [0, 2], [-1, 0]]
        keys = ["g", "f", "b", "c", "a", "d", "e", "z", "h", "y", "i", "j"]
        expected = sorted(
            [(key, 1 - x / math.hypot(x, y)) for key, (x, y) in zip(keys, values, strict=True)],
            key=lambda pair: (pair[1], pair[0]),
        )
        for order in (1, -1):
            for k in (10, 12):
                result = exact_top_k([3, 0], values[::order], keys[::order], k)
                self.assertEqual([a for a, _ in result], [a for a, _ in expected[:k]])
                for (_, x), (_, y) in zip(result, expected[:k], strict=True):
                    self.assertAlmostEqual(x, y, places=14)
                self.assertEqual(result[9], ("i", 1.0))
        with self.assertRaises(ValueError):
            exact_top_k([3, 0], values, ["a"] * 12, 10)

    def test_macro(self):
        labels = {"b": 1, "f": 1, "absent": 1}
        ranked = list("abcdefghij")
        ideal = 1 + 1 / math.log2(3) + 0.5
        expected = [
            1 / 3,
            2 / 3,
            1 / 5,
            2 / 10,
            1 / 2,
            (1 / math.log2(3) + 1 / math.log2(7)) / ideal,
        ]
        row = score(ranked, labels)
        macro = aggregate([(1, r, labels) for r in (ranked, [], None)])
        for k, x in zip(METRICS, expected, strict=True):
            self.assertAlmostEqual(row[k], x)
            self.assertAlmostEqual(macro[k], x / 3)
        self.assertEqual((macro["count"], macro["failed"], macro["empty"]), (3, 1, 1))

    def test_bad_vectors(self):
        for vector in [
            unit()[:-1],
            unit()[None, :],
            unit().astype(np.float64),
            unit() * 0,
            unit() * 2,
            unit() * 1.00002,
            np.full(WIDTH, np.nan, dtype=np.float32),
            np.full(WIDTH, np.inf, dtype=np.float32),
        ]:
            with self.assertRaises(ValueError):
                retrieval.check(Encoding(vector, 3, 3), False)
        for before, used in [(10, 10), (11, 10), (513, 513), (True, 1)]:
            with self.assertRaises(ValueError):
                retrieval.check(Encoding(unit(), before, used), True)
        self.assertEqual(retrieval.check(Encoding(unit(), 512, 512), True), [512, 512])


class Experiment(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = root / "artifacts" / "synthetic"
        self.snapshot = source.decode(*inputs())
        self.provider = Provider()
        self.enterContext(patch.object(record, "STORE", self.store))
        for module, name in ((source, "read"), (bge_cpu, "_open")):
            forbidden = self.enterContext(patch.object(module, name, side_effect=AssertionError))
            self.addCleanup(forbidden.assert_not_called)
        self.enterContext(patch.object(cli, "isolate"))
        self.checkout = self.enterContext(patch.object(cli, "checkout"))
        self.enterContext(patch.object(source, "load", return_value=self.snapshot))
        self.enterContext(patch.object(retrieval, "direct"))
        self.load = self.enterContext(
            patch.object(retrieval.BgeCpu, "load", return_value=self.provider)
        )
        self.machine = Machine()
        self.enterContext(patch.object(cli, "Guard", return_value=self.machine.guard))

    def command(self, run=None, *, ok=True):
        args = (
            ["run", "--commit", COMMIT]
            if run is None
            else ["audit", "--commit", COMMIT, "--run", run]
        )
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = cli.main(args)
        self.assertEqual(status, 0 if ok else 1)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertNotIn(CANARY, out.getvalue())
        result = json.loads(out.getvalue())
        if not ok:
            self.assertEqual(result["stage"], "stopped")
            if result["cause"] == "resources":
                self.assertEqual(set(result), {"stage", "cause", "diagnostic"})
                self.check_diagnostic(result["diagnostic"])
            else:
                self.assertEqual(set(result), {"stage", "cause"})
            self.assertFalse(list(self.store.glob("*/complete.json")))
            self.assertTrue(self.machine.guard.failed or self.machine.guard.exited)
        else:
            self.assertEqual(set(result), {"stage", "commit", "recipe_sha256", "aggregate"})
        return result

    def check_diagnostic(self, data):
        self.assertIn(
            data["phase"],
            {
                "admission",
                "input",
                "output_setup",
                "import",
                "model_load",
                "warmup",
                "document_encoding",
                "query_encoding",
                "search",
                "record",
                "verify",
                "monitor_exit",
                "seal",
            },
        )
        self.assertIn(data["point"], {"before", "during", "after"})
        self.assertIn(data["source"], {"foreground", "background", "closing"})
        reason = data["reason"]
        if reason in ("disk_floor", "memory_floor"):
            numbers = {"available_mib", "limit_mib"}
        elif reason in ("stale_heartbeat", "slow_sample", "slow_decision", "wait_exhausted"):
            numbers = {"elapsed_ms", "limit_ms"}
        else:
            self.assertIn(
                reason,
                {
                    "invalid_reading",
                    "counter_error",
                    "monitor_unavailable",
                    "monitor_exit",
                    "unknown",
                },
            )
            numbers = set()
        self.assertEqual(set(data), {"phase", "point", "source", "reason"} | numbers)
        for field in numbers:
            self.assertIs(type(data[field]), int)
            self.assertTrue(0 <= data[field] < 2**53)

    def run_once(self):
        result = self.command()
        (folder,) = self.store.iterdir()
        raw = (folder / "observations.json").read_bytes()
        self.assertNotIn(CANARY.encode(), raw)
        data = parse(raw)
        self.assertIs(data["complete"], False)
        self.assertEqual(
            set(data["observations"]),
            {
                "documents",
                "queries",
                "comparisons",
                "import_ns",
                "load_ns",
                "warmup_ns",
                "batches_ns",
            },
        )
        return result["aggregate"], folder, data

    def test_end_to_end(self):
        with patch.object(retrieval, "exact_top_k", wraps=exact_top_k) as search:
            result, folder, data = self.run_once()
        self.assertEqual(asdict(retrieval.PROFILE), PROFILE)
        self.assertEqual(
            asdict(self.load.call_args.kwargs["limits"]),
            dict(batch=4, threads=2, token_budget=2048),
        )
        self.assertEqual(list(map(len, self.provider.docs)), [4, 4, 4, 4, 3])
        documents = [text for batch in self.provider.docs[1:] for text in batch]
        self.assertEqual(documents, [d.text for d in self.snapshot.documents])
        self.assertEqual(documents[:3], [" A\n\n body 行\n ", " body 行\n ", " \n body 行\n "])
        questions = [q for name in GROUPS for q in self.snapshot.groups[name]]
        self.assertEqual(self.provider.queries, ["tree tree"] + [q.text for q in questions])
        self.assertEqual(self.provider.queries.count("contrast 1"), 2)
        self.assertFalse(
            any(PREFIX in s or CANARY in s for s in [*documents, *self.provider.queries])
        )
        self.assertEqual(search.call_count, 4)
        for call in search.call_args_list:
            query, matrix, keys, k = call.args
            self.assertEqual(
                (matrix.shape, matrix.dtype, len(keys), k), ((15, 384), np.float32, 15, 10)
            )
            self.assertEqual(keys, tuple(d.tie for d in self.snapshot.documents))
            self.assertEqual(query.shape, (384,))
        self.assertEqual([result[k] for k in ("queries", "positions", "comparisons")], [4, 40, 60])
        self.assertEqual(result["documents"]["tokens"]["truncated"], 4)
        self.assertEqual(result["documents"]["tokens"]["used_tokens"]["max"], 512)
        self.assertEqual(result["documents"]["tokens"]["original_tokens"]["max"], 513)
        ledger = sha256()
        ordered = sorted(enumerate(self.snapshot.documents), key=lambda p: (p[0] % 2, p[1].tie))
        ids = [doc.key for _, doc in ordered[:10]]
        for name in GROUPS:
            subset = self.snapshot.groups[name]
            for q in subset:
                ledger.update(json.dumps([name, q.key, ids]).encode() + b"\n")
            row = result["groups"][name]
            self.assertEqual(row["tokens"]["truncated"], len(subset))
            for k, v in aggregate([(1, ids, q.labels) for q in subset]).items():
                if k in METRICS:
                    self.assertEqual(row["combined"][k], v)
        self.assertEqual(ledger.hexdigest(), result["ranking_sha256"])
        self.assertNotIn("observations", result)
        self.assertNotIn("window", result["resources"])
        self.assertEqual(
            result["groups"]["validation"]["absolute_gap"]["fts"]["recall10"],
            abs(result["groups"]["validation"]["combined"]["recall10"] - 0.588313),
        )
        self.assertEqual(result, record.audit(self.snapshot, COMMIT, folder))
        with (
            patch.object(cli, "Guard", return_value=Machine().guard),
            patch.object(cli, "backend", side_effect=AssertionError),
        ):
            self.assertEqual(self.command(folder.name)["aggregate"], result)
        self.load.assert_called_once()
        with self.assertRaises(ValueError):
            record.audit(self.snapshot, "2" * 40, folder)
        with self.assertRaises(FileExistsError):
            record.write(folder / "observations.json", data)

    def test_provider_instruction_once(self):
        tokenizer = Tokenizer()
        self.load.return_value = retrieval.BgeCpu(tokenizer, Session(), retrieval.Limits())
        with patch.object(tokenizer, "encode", wraps=tokenizer.encode) as encode_text:
            self.run_once()
        expected = [PREFIX + "tree tree", *(["river river"] * 4)]
        expected.extend(d.text for d in self.snapshot.documents)
        expected.extend(PREFIX + q.text for name in GROUPS for q in self.snapshot.groups[name])
        self.assertEqual([call.args[0] for call in encode_text.call_args_list], expected)

    def test_paired_latency(self):
        _, _, data = self.run_once()
        raw = data["observations"]
        for i, row in enumerate(raw["queries"]):
            row[3:5] = [1000, 5000] if i == 0 else [5000, 1000]
        dev = replay(self.snapshot, raw)["groups"]["development"]
        self.assertAlmostEqual(dev["combined"]["p99_ms"], 0.006)
        self.assertAlmostEqual(dev["combined"]["qps"], 1e9 / 6000)

    def test_rehashed_contradictions(self):
        _, folder, _ = self.run_once()
        file = folder / "observations.json"
        marker = folder / "complete.json"
        before = file.read_bytes()
        proof = marker.read_bytes()
        changes = [
            ("identity.pins.split", "x"),
            ("identity.commit", "2" * 40),
            ("identity.recipe_sha256", "x"),
            ("identity.pins.snapshot", "x"),
            ("complete", True),
            ("aggregate.queries", 5),
            ("aggregate.positions", False),
            ("aggregate.ranking_sha256", "x"),
            ("aggregate.groups.validation.combined.count", 0),
            ("aggregate.groups.development.combined.ndcg10", 2.0),
            ("observations.queries.0.0", "validation"),
            ("observations.queries.0.1", True),
            ("observations.queries.0.1", 1),
            ("observations.queries.0.2", [514, 511]),
            ("observations.queries.0.3", 0),
            ("observations.queries.0.4", True),
            ("observations.queries.0.5", []),
            ("observations.queries.0.5", None),
            ("observations.queries.0.5", list(range(10))),
            ("observations.queries.0.5", [1] * 10),
            ("observations.queries.0.5.0", 15),
            ("observations.queries.0.5.0", -1),
            ("observations.queries.0.5.0", False),
            ("observations.comparisons", 59),
            ("observations.documents.0", [1, 1]),
            ("observations.batches_ns", [5]),
            ("observations.queries", []),
            ("observations.queries", "reverse"),
            ("proof.complete", 1),
            ("proof.ranking_sha256", "x"),
            ("proof.resources.stopped", False),
            ("proof.resources.min_available_mib", 2047),
            ("proof.resources.min_available_mib", 9999),
            ("proof.resources.window.10", 4351),
            ("proof.resources.admitted", True),
            ("proof.resources.samples", 1),
            ("proof.resources.min_disk_mib", 31743),
            ("proof.resources.peak_ws_mib", 0),
            ("proof.resources.max_private_mib", 0.1),
            ("proof.resources.initial.peak_ws_mib", 112),
            ("proof.resources.initial.min_available_mib", 4300),
            ("proof.resources.initial.ticks", 1),
            ("proof.resources.initial.samples", 9999),
            ("proof.resources.initial.min_disk_mib", 31743),
            ("proof.resources.initial.max_private_mib", 62),
        ]
        for path, value in changes:
            with self.subTest(field=path):
                obs = parse(before)
                seal = parse(proof)
                payload = seal["payload"]
                ptr = {"proof": payload} if path.startswith("proof.") else obs
                fields = [int(k) if k.isdigit() else k for k in path.split(".")]
                for k in fields[:-1]:
                    ptr = ptr[k]
                if value == "reverse":
                    ptr[fields[-1]].reverse()
                else:
                    ptr[fields[-1]] = value
                file.write_bytes(encode(obs))
                payload["observations_sha256"] = digest(encode(obs))
                seal["sha256"] = digest(encode(payload))
                marker.write_bytes(encode(seal))
                with self.assertRaises(ValueError):
                    record.audit(self.snapshot, COMMIT, folder)
        file.write_bytes(before)
        marker.write_bytes(proof + b" ")
        with self.assertRaises(ValueError):
            record.audit(self.snapshot, COMMIT, folder)
        marker.unlink()
        with self.assertRaises(FileNotFoundError):
            record.audit(self.snapshot, COMMIT, folder)

    def test_missing_heartbeats_after_long_load(self):
        def load(**kwargs):
            for _ in range(10):
                self.machine.step(1)
            return self.provider

        self.load.side_effect = load
        clock = iter(range(100))
        with patch(
            "experiments.scifact_vector.protocol.perf_counter_ns",
            side_effect=lambda: self.machine.now * 10**9 + next(clock),
        ):
            result, folder, data = self.run_once()
        self.assertGreaterEqual(data["observations"]["load_ns"], 10**10)
        self.assertEqual(record.audit(self.snapshot, COMMIT, folder), result)
        marker = folder / "complete.json"
        proof = parse(marker.read_bytes())
        evidence = proof["payload"]["resources"]
        self.assertEqual(evidence["ticks"] - evidence["initial"]["ticks"], 10)
        evidence["ticks"] = evidence["initial"]["ticks"]
        proof["sha256"] = digest(encode(proof["payload"]))
        marker.write_bytes(encode(proof))
        with self.assertRaises(ValueError):
            record.audit(self.snapshot, COMMIT, folder)
        with self.assertRaises(ValueError):
            record.receipt(*record.verify(self.snapshot, COMMIT, folder), evidence)

    def test_no_seal_without_sufficient_ticks(self):
        # Sixteen small timed calls accumulate beyond two seconds without a tick.
        with patch(
            "experiments.scifact_vector.protocol.perf_counter_ns",
            side_effect=range(0, 10**10, 150_000_000),
        ):
            self.command(ok=False)
        (folder,) = self.store.iterdir()
        self.assertFalse(parse((folder / "observations.json").read_bytes())["complete"])
        self.assertFalse((folder / "pending.json").exists())

    def test_serial_duration_bounds(self):
        _, folder, data = self.run_once()
        raw = data["observations"]
        evidence = parse((folder / "complete.json").read_bytes())["payload"]["resources"]
        # 3 setup intervals, 4 batches and 8 query intervals. No single term exceeds STALE.
        for ticks in (0, 1, 3):
            evidence["ticks"] = evidence["initial"]["ticks"] + ticks
            evidence["samples"] = evidence["initial"]["samples"] + 100 + ticks
            for margin in (-1, 0, 1):
                with self.subTest(ticks=ticks, margin=margin):
                    total = (ticks + 1) * STALE * 10**9 + margin
                    part, remainder = divmod(total, 15)
                    raw.update(
                        import_ns=part + remainder,
                        load_ns=part,
                        warmup_ns=part,
                        batches_ns=[part] * 4,
                    )
                    for row in raw["queries"]:
                        row[3:5] = [part, part]
                    data["aggregate"] = replay(self.snapshot, raw)
                    (folder / "observations.json").write_bytes(encode(data))
                    verified = record.verify(self.snapshot, COMMIT, folder)
                    if margin <= 0:
                        record.receipt(*verified, evidence)
                        if margin == 0 and ticks:
                            fewer = dict(evidence, ticks=evidence["ticks"] - 1)
                            with self.assertRaises(ValueError):
                                record.receipt(*verified, fewer)
                    else:
                        with self.assertRaises(ValueError):
                            record.receipt(*verified, evidence)

    def divergent_provider(self, change):
        original = self.provider.encode_query

        def changed(text):
            row = original(text)
            if self.provider.queries.count(text) == 2:
                if change == "tokens":
                    return replace(row, original_tokens=514)
                return replace(row, vector=unit(1))
            return row

        return changed

    def check_divergence(self, change):
        with (
            patch.object(self.provider, "encode_query", self.divergent_provider(change)),
            patch.object(retrieval, "exact_top_k", wraps=exact_top_k) as search,
        ):
            result = self.command(ok=False)
        self.assertEqual(self.provider.queries.count("contrast 1"), 2)
        self.assertEqual(search.call_count, 4)
        self.assertEqual(result["cause"], "reproducibility")
        (folder,) = self.store.iterdir()
        data = parse((folder / "observations.json").read_bytes())
        self.assertIs(data["complete"], False)
        self.assertEqual(set(data), {"complete", "identity", "cause"})
        self.assertEqual(data["cause"], "reproducibility")

    def test_duplicate_tokens(self):
        self.check_divergence("tokens")

    def test_duplicate_vector(self):
        self.check_divergence("vector")

    def test_duplicate_replay_and_rehashed_files(self):
        _, folder, data = self.run_once()
        marker = folder / "complete.json"
        proof = parse(marker.read_bytes())
        dev = self.snapshot.groups["development"]
        first, second = [i for i, q in enumerate(dev) if q.text == "contrast 1"]
        self.assertNotEqual(dev[first].labels, dev[second].labels)
        original = encode(data)
        for change in ("original", "used", "swap", "set"):
            with self.subTest(change=change):
                data = parse(original)
                raw = data["observations"]
                row = raw["queries"][second]
                order = row[-1]
                match change:
                    case "original":
                        row[2] = [514, 512]
                    case "used":
                        row[2] = [511, 511]
                    case "swap":
                        order[:2] = order[1::-1]
                    case "set":
                        order[0] = next(i for i in range(15) if i not in order)
                # Rebuild *all* other evidence with distinct input texts. Only
                # the original snapshot's repeatability check can distinguish it.
                for a, b in (("A", "a"), ("x", "x "), ("é", "e\u0301")):
                    alternate = list(dev)
                    alternate[first] = replace(dev[first], text=a)
                    alternate[second] = replace(dev[second], text=b)
                    snapshot = replace(
                        self.snapshot,
                        groups={**self.snapshot.groups, "development": tuple(alternate)},
                    )
                    data["aggregate"] = replay(snapshot, raw)
                payload = proof["payload"]
                payload["ranking_sha256"] = data["aggregate"]["ranking_sha256"]
                payload["observations_sha256"] = digest(encode(data))
                proof["sha256"] = digest(encode(payload))
                marker.write_bytes(encode(proof))
                (folder / "observations.json").write_bytes(encode(data))
                with self.assertRaises(ReproducibilityError):
                    replay(self.snapshot, raw)
                with self.assertRaises(ReproducibilityError):
                    record.audit(self.snapshot, COMMIT, folder)

    def test_concurrent_drop_blocks_load_and_seal(self):
        guard = self.machine.guard
        disk = guard.disk

        def drop():
            guard.disk = disk
            self.machine.ram = 2200
            guard.sample(monitor=True)
            return disk()

        # Arm the decline just before the guarded model load.
        retrieval.direct.side_effect = lambda _: setattr(guard, "disk", drop)
        self.assertEqual(self.command(ok=False)["cause"], "resources")
        self.load.assert_not_called()
        self.assertEqual(self.machine.now, 600)

    def test_import_budget(self):
        def imported():
            self.machine.ram = 2495
            return retrieval

        with patch.object(cli, "backend", imported):
            d = self.command(ok=False)["diagnostic"]
        self.assertEqual(
            d,
            dict(
                phase="model_load",
                point="before",
                source="foreground",
                reason="wait_exhausted",
                elapsed_ms=600000,
                limit_ms=600000,
            ),
        )
        self.load.assert_not_called()
        self.assertEqual(self.machine.now, 600)

    def test_latched_during_inference(self):
        def drop(_):
            self.machine.ram = 2047
            with self.assertRaises(ResourceError):
                self.machine.guard.sample(monitor=True)
            self.machine.ram = START
            return Encoding(unit(), 11, 11)

        with patch.object(self.provider, "encode_query", side_effect=drop) as query:
            d = self.command(ok=False)["diagnostic"]
        self.assertEqual(
            d,
            dict(
                phase="warmup",
                point="during",
                source="background",
                reason="memory_floor",
                available_mib=2047,
                limit_mib=2048,
            ),
        )
        self.assertEqual(query.call_count, 1)
        self.assertEqual(self.provider.docs, [])

    def test_bad_batch(self):
        with patch.object(self.provider, "encode_documents", return_value=()) as docs:
            self.command(ok=False)
        docs.assert_called_once()

    def test_cancel(self):
        def interrupt(_):
            print(CANARY)
            print(CANARY, file=sys.stderr)
            raise KeyboardInterrupt(CANARY)

        with patch.object(self.provider, "encode_query", interrupt):
            self.assertEqual(self.command(ok=False)["cause"], "cancelled")
        self.assertEqual(self.provider.docs, [])

    def test_bad_input(self):
        with (
            patch.object(source, "load", side_effect=ValueError(CANARY)),
            patch.object(cli, "backend") as backend,
        ):
            self.command(ok=False)
        backend.assert_not_called()
        self.load.assert_not_called()

    def test_foreground_phase_at_gate_and_return(self):
        def inject(phase, point):
            self.machine = Machine()
            g = self.machine.guard

            def memory():
                bad = g.phase.value == phase and g.point.value == point
                return (2047 if bad else START), 110, 60

            g.memory = memory
            with patch.object(cli, "Guard", return_value=g):
                d = self.command(ok=False)["diagnostic"]
            self.assertEqual(
                d,
                dict(
                    phase=phase,
                    point=point,
                    source="foreground",
                    reason="memory_floor",
                    available_mib=2047,
                    limit_mib=2048,
                ),
            )

        for phase in (
            "input",
            "import",
            "model_load",
            "warmup",
            "document_encoding",
            "query_encoding",
            "search",
            "record",
            "verify",
        ):
            with self.subTest(phase=phase):
                inject(phase, "before")
        for phase in (
            "input",
            "import",
            "model_load",
            "warmup",
            "document_encoding",
            "query_encoding",
            "search",
            "verify",
            "monitor_exit",
        ):
            with self.subTest(phase=phase):
                inject(phase, "after")

    def test_background_counter_error(self):
        g = self.machine.guard

        def broken():
            raise OSError("private/" + CANARY)

        g.memory = broken
        g.worker.start = g.observe
        d = self.command(ok=False)["diagnostic"]
        self.assertEqual(
            d, dict(phase="admission", point="before", source="background", reason="counter_error")
        )
        self.load.assert_not_called()

    def test_foreground_counter_error(self):
        g = self.machine.guard

        def broken():
            raise OSError("private/" + CANARY)

        def imported():
            g.disk = broken
            return retrieval

        with patch.object(cli, "backend", imported):
            self.assertEqual(self.command(ok=False)["cause"], "rejected")
        self.assertEqual(g.first.source.value, "foreground")
        self.assertEqual(g.first.reason.value, "counter_error")
        self.assertEqual(g.first.point.value, "after")
        self.load.assert_not_called()

    def test_background_output_setup_failure(self):
        g = self.machine.guard

        def prepare():
            self.machine.free = 31743
            with self.assertRaises(ResourceError):
                g.sample(monitor=True)
            self.machine.free = 31744
            return None

        with patch.object(record, "create", prepare), patch.object(cli, "backend") as backend:
            d = self.command(ok=False)["diagnostic"]
        backend.assert_not_called()
        self.assertEqual(
            d,
            dict(
                phase="output_setup",
                point="during",
                source="background",
                reason="disk_floor",
                available_mib=31743,
                limit_mib=31744,
            ),
        )
        self.load.assert_not_called()

    def test_latched_background_failure_does_not_mask_exceptions(self):
        for exc, cause in (
            (KeyboardInterrupt, "cancelled"),
            (OSError, "rejected"),
            (ReproducibilityError, "reproducibility"),
        ):
            with self.subTest(cause=cause):
                self.machine = Machine()
                g = self.machine.guard

                def interrupt(*args, exc=exc, g=g, **kwargs):
                    self.machine.ram = 2047
                    with self.assertRaises(ResourceError):
                        g.sample(monitor=True)
                    raise exc(CANARY)

                self.load.side_effect = interrupt
                with patch.object(cli, "Guard", return_value=g):
                    self.assertEqual(self.command(ok=False)["cause"], cause)

    def test_unconfirmed_stop(self):
        self.machine.guard.worker.join = lambda _: None
        d = self.command(ok=False)["diagnostic"]
        self.assertEqual(
            d,
            dict(phase="monitor_exit", point="during", source="foreground", reason="monitor_exit"),
        )
        (folder,) = self.store.iterdir()
        self.assertEqual({p.name for p in folder.iterdir()}, {"observations.json"})

    def test_checkout_changed_before_seal(self):
        self.checkout.side_effect = [None, ValueError(CANARY)]
        self.command(ok=False)

    def test_write_failure(self):
        with patch.object(record.os, "fsync", side_effect=[None, OSError(CANARY)]):
            self.command(ok=False)

    def test_rename_failure(self):
        with patch.object(Path, "rename", side_effect=OSError(CANARY)):
            self.command(ok=False)

    def test_disk_drop_at_commit(self):
        self.machine.guard.disk = lambda: 31743 if self.machine.guard.exited else 31744
        d = self.command(ok=False)["diagnostic"]
        self.assertEqual(
            d,
            dict(
                phase="seal",
                point="during",
                source="closing",
                reason="disk_floor",
                available_mib=31743,
                limit_mib=31744,
            ),
        )
        (folder,) = self.store.iterdir()
        self.assertEqual({p.name for p in folder.iterdir()}, {"observations.json", "pending.json"})
