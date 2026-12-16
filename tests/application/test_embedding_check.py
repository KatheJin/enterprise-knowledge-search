"""No host probes or sleep in qualification tool regressions."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from tools import embedding_check as check


class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.guard = check.Budget()
        self.disk = self.enterContext(patch.object(check.shutil, "disk_usage"))
        self.disk.return_value.free = 31 * 1024**3
        self.counters = self.enterContext(patch.object(check, "counters"))
        self.counters.return_value = (2496, 175, 99)
        self.emit = self.enterContext(patch.object(check, "emit"))
        self.sleep = self.enterContext(patch.object(check, "sleep"))

    def test_cumulative_peak_and_reserve_trip(self):
        self.guard.require(448)
        self.counters.return_value = (2047, 202, 70)
        with self.assertRaises(check.ResourceError):
            self.guard.require(0)
        self.counters.return_value = (3000, 202, 75)
        with self.assertRaises(check.ResourceError):
            self.guard.require(0)
        self.assertEqual(
            self.guard.report(),
            dict(min_available_mib=2047, peak_ws_mib=202, max_sampled_private_mib=99),
        )

    def test_wait_for_cushion(self):
        self.counters.side_effect = [(2495, 80, 70), (2496, 80, 70)]
        self.guard.require(448)
        self.sleep.assert_called_once_with(30)

    def test_disk_and_timeout(self):
        self.disk.return_value.free -= 1
        with self.assertRaises(check.ResourceError):
            self.guard.require(0)
        self.disk.return_value.free += 1
        self.counters.return_value = (2050, 80, 70)
        with (
            patch.object(check, "monotonic", side_effect=[0, 0, 600]),
            self.assertRaisesRegex(check.ResourceError, "timeout"),
        ):
            self.guard.require(64)
        self.assertEqual(self.sleep.call_args_list, [call(30)])

    def test_network_guard(self):
        for event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            with self.assertRaises(PermissionError):
                check.offline(event, ())
        check.offline("import", ())

    def test_nearest_rank_and_partial_batch(self):
        result = check.summary([i / 1000 for i in range(1, 101)], 100, 1200, 2.0)
        self.assertEqual([result[f"p{i}_ms"] for i in (50, 95, 99)], [50, 95, 99])
        encoder = Mock()
        encoder.encode_documents.side_effect = lambda rows: (
            [SimpleNamespace(truncated=False, used_tokens=32)] * len(rows)
        )
        with patch.object(check, "perf_counter", side_effect=[0, 0.001, 1, 1.002]):
            check.measure(encoder, self.guard, 10, 32, 8, 1)
        report = self.emit.call_args.kwargs
        self.assertEqual((report["tokens"], report["calls"], report["seconds"]), (320, 2, 0.003))

    def test_abort_before_inference(self):
        encoder = Mock()
        self.counters.return_value = (2047, 80, 70)
        with self.assertRaises(check.ResourceError):
            check.measure(encoder, self.guard, 10, 32, 8, 1)
        encoder.encode_documents.assert_not_called()
        self.emit.assert_not_called()
