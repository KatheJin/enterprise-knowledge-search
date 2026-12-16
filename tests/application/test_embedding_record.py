"""Recompute generated aggregate trials without model files, host sampling or Git."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import embedding_check as check
from tools import embedding_record as records


def events():
    yield dict(stage="config", commit="a" * 40, **records.CONFIG)
    yield dict(stage="admitted", import_available_mib=2600, available_mib=2500)
    yield dict(stage="load", load_ms=10, import_ms=1)
    yield dict(stage="first_query", tokens=12, ms=1)

    def row(stage, index, count, width, batch):
        calls = (count + batch - 1) // batch
        return dict(
            stage=stage,
            trial=index,
            count=count,
            width=width,
            tokens=count * width,
            batch=batch,
            min_available_mib=2200,
            **check.summary([index / 1000] * calls, count, width * count, 0.1),
        )

    for index in (1, 2, 3):
        yield row("query", index, 100, 12, 1)
    yield dict(stage="parity", max_absolute_delta=0.0)
    for count, width in ((10, 32), (100, 32), (100, 128), (1000, 32)):
        for index in (1, 2, 3):
            for batch in (1, 4, 8, 16):
                yield row("documents", index, count, width, batch)
    yield dict(stage="complete", min_available_mib=2200)


class RecordTests(unittest.TestCase):
    def test_trial_totals_and_medians(self):
        rows = list(events())
        rows.insert(3, dict(stage="waiting"))
        result = records.summarize(rows)
        for stage, expected in (
            ("query", (3, 300, 300, 3600)),
            ("documents", (48, 5232, 14520, 579840)),
        ):
            total = result["totals"][stage]
            self.assertEqual(
                tuple(total[k] for k in ("trials", "calls", "records", "tokens")), expected
            )
        self.assertEqual(len(result["summaries"]), 17)
        query = result["summaries"][0]
        self.assertEqual(query["medians"]["records_s"], 500)
        self.assertEqual(query["medians"]["p95_ms"], 2)
        self.assertEqual(query["records_s_range"], [333.33, 1000])

    def test_reject_incomplete_reordered_or_stopped(self):
        rows = list(events())
        for invalid in (
            rows[:-1],
            rows + [rows[-1]],
            rows[:-1] + [dict(stage="stopped")],
            rows[:8] + rows[9:],
            rows[:8] + [rows[8]] + rows[8:],
            rows[:4] + [rows[5], rows[4]] + rows[6:],
            rows[:4] + [dict(stage="stopped")] + rows[4:],
        ):
            with self.assertRaises(ValueError):
                records.summarize(invalid)

    def test_reject_drift(self):
        for key in (
            "trial",
            "calls",
            "count",
            "width",
            "batch",
            "tokens",
            "records_s",
            "tokens_s",
            "p50_ms",
            "seconds",
            "cpu_s",
        ):
            rows = list(events())
            rows[-2][key] += 1
            with self.assertRaises(ValueError):
                records.summarize(rows)
        rows = list(events())
        rows[0]["profile"] = "different"
        with self.assertRaises(ValueError):
            records.summarize(rows)

    def test_only_success_publishes_and_only_local_names_are_read(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(records, "ROOT", root))
        self.enterContext(patch.object(records, "revision", return_value="a" * 40))
        self.enterContext(redirect_stderr(io.StringIO()))

        def success():
            for event in list(events())[1:]:
                check.emit(**event)
            return 0

        def stopped():
            check.emit("stopped")
            return 1

        self.assertEqual(records.record(stopped), 1)
        self.assertEqual(records.record(lambda: 0), 1)
        folder = records.directory()
        self.assertEqual(len(list(folder.glob("*.partial"))), 2)
        self.assertFalse(list(folder.glob("*.jsonl")))
        self.assertEqual(records.record(success), 0)
        (path,) = folder.glob("*.jsonl")
        with (
            patch.object(records.sys, "argv", ["check", path.name]),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(records.main(), 0)
            self.assertEqual(json.loads(output.getvalue())["totals"]["query"]["calls"], 300)
        for invalid in ("../" + path.name, path.with_suffix(".partial").name, str(path)):
            with patch.object(records.sys, "argv", ["check", invalid]):
                self.assertEqual(records.main(), 1)
