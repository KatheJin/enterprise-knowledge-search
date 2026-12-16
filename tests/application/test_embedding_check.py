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
        self.provider = self.enterContext(patch.object(check, "provider"))
        self.adapter = Mock()
        self.provider.return_value = self.adapter, object()

    def stages(self):
        return [event.args[0] for event in self.emit.call_args_list]

    def test_import_then_reserve_breach(self):
        self.counters.side_effect = [(2600, 80, 70), (2047, 90, 75), (3000, 90, 75)]
        with self.assertRaises(check.ResourceError):
            check.run(self.guard)
        self.assertTrue(self.guard.failed)
        with self.assertRaises(check.ResourceError):
            check.run(self.guard)
        self.provider.assert_called_once()
        self.adapter.load.assert_not_called()
        self.emit.assert_not_called()

    def test_import_consumes_cushion_until_timeout(self):
        self.counters.side_effect = [(2600, 80, 70), (2200, 90, 75), (2200, 90, 75)]
        with (
            patch.object(check, "monotonic", side_effect=[0, 1, 1, 601]),
            self.assertRaisesRegex(check.ResourceError, "timeout"),
        ):
            check.run(self.guard)
        self.provider.assert_called_once()
        self.adapter.load.assert_not_called()
        self.assertEqual(self.stages(), ["waiting"])

    def test_import_cushion_recovers_before_load(self):
        self.counters.side_effect = [(2600, 80, 70), (2200, 90, 75), (2501, 90, 75)]
        self.sleep.side_effect = lambda _: self.adapter.load.assert_not_called()
        self.adapter.load.side_effect = check.ResourceError("mock load failure")
        with self.assertRaises(check.ResourceError):
            check.run(self.guard)
        self.adapter.load.assert_called_once()
        self.assertEqual(self.stages(), ["waiting", "admitted"])
        self.emit.assert_called_with("admitted", import_available_mib=2600, available_mib=2501)

    def test_sampler_latches_during_import_even_if_memory_recovers(self):
        def import_provider():
            self.counters.return_value = (2047, 90, 75)
            self.guard.sample()
            self.counters.return_value = (3000, 90, 75)
            return self.adapter, object()

        self.provider.side_effect = import_provider
        with self.assertRaises(check.ResourceError):
            check.run(self.guard)
        self.adapter.load.assert_not_called()
        self.emit.assert_not_called()

    def test_sampler_error_before_first_sample(self):
        self.counters.side_effect = OSError()
        with patch.object(self.guard.stop, "wait", return_value=False):
            self.guard.observe()
        self.counters.side_effect = None
        with self.assertRaises(check.ResourceError):
            check.run(self.guard)
        self.assertIsNone(self.guard.report()["min_available_mib"])
        self.provider.assert_not_called()

    def test_failure_during_admission_output_prevents_load(self):
        self.emit.side_effect = lambda *args, **kw: self.guard.fail()
        with self.assertRaises(check.ResourceError):
            check.run(self.guard)
        self.adapter.load.assert_not_called()

    def qualify(self):
        self.enterContext(patch.object(check.sys, "platform", "win32"))
        self.enterContext(patch.object(check.sys, "addaudithook"))
        self.enterContext(patch.dict(check.os.environ))
        self.enterContext(patch.object(check, "Budget", return_value=self.guard))
        self.thread = self.enterContext(patch.object(check, "Thread")).return_value

    def test_guarded_normal_path(self):
        self.qualify()
        with patch.object(check, "measure") as measure, patch.object(check, "verify") as verify:
            self.assertEqual(check.qualify(), 0)
        self.assertEqual(self.stages(), ["admitted", "load", "first_query", "complete"])
        self.assertEqual(measure.call_count, 51)
        verify.assert_called_once()
        self.thread.join.assert_called_once()

    def test_smoke_cannot_report_full_completion(self):
        self.qualify()
        with (
            patch.object(check, "measure") as measure,
            patch.object(check, "verify"),
            patch.object(check, "verify_boundaries") as boundaries,
        ):
            self.assertEqual(check.qualify(smoke=True), 0)
        boundaries.assert_called_once()
        measure.assert_not_called()
        self.assertEqual(self.stages()[-1], "smoke_complete")

    def test_query_workload_alternates_and_checks_width(self):
        encoder = Mock()
        result = SimpleNamespace(truncated=False, used_tokens=12)
        encoder.encode_query.return_value = result
        with patch.object(check, "perf_counter", side_effect=range(200)):
            check.measure(encoder, self.guard, 100, 4, 1, 1, query=True)
        inputs = [entry.args[0] for entry in encoder.encode_query.call_args_list]
        self.assertTrue(inputs[0] != inputs[1] and inputs == inputs[:2] * 50)
        self.assertEqual(self.emit.call_args.kwargs["tokens"], 1200)
        result.used_tokens = 11
        with self.assertRaises(ValueError):
            check.measure(encoder, self.guard, 1, 4, 1, 1, query=True)
        self.emit.assert_called_once()

    def test_stopped_on_sampler_failure_at_shutdown(self):
        self.qualify()
        self.thread.join.side_effect = self.guard.fail
        with patch.object(check, "run"):
            self.assertEqual(check.qualify(), 1)
        self.assertEqual(self.stages(), ["stopped"])

    def test_sampler_cannot_start(self):
        self.qualify()
        self.thread.start.side_effect = RuntimeError()
        self.thread.ident = None
        self.assertEqual(check.qualify(), 1)
        self.assertEqual(self.stages(), ["stopped"])
        self.provider.assert_not_called()

    def test_disk_probe_error_is_terminal(self):
        self.disk.side_effect = OSError()
        with self.assertRaises(check.ResourceError):
            check.run(self.guard)
        self.assertTrue(self.guard.failed)
        self.provider.assert_not_called()

    def test_interruption_is_not_success(self):
        self.qualify()
        self.adapter.load.side_effect = KeyboardInterrupt()
        self.assertEqual(check.qualify(), 1)
        self.assertEqual(self.stages(), ["admitted", "stopped"])
        self.thread.join.assert_called_once()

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
        self.assertTrue(self.guard.failed)
        self.guard = check.Budget()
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
        self.assertEqual((report["tokens"], report["calls"]), (320, 2))
        self.assertAlmostEqual(report["seconds"], 0.003)

    def test_abort_before_inference(self):
        encoder = Mock()
        self.counters.return_value = (2047, 80, 70)
        with self.assertRaises(check.ResourceError):
            check.measure(encoder, self.guard, 10, 32, 8, 1)
        encoder.encode_documents.assert_not_called()
        self.emit.assert_not_called()
