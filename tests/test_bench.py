"""Offline unit tests for empirical Big-O curve fitting and benchmark runners."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from algo_complexity_guard.bench import (
    fit_scaling_curve,
    run_builtin_benchmark,
    run_target_benchmark,
)


class BenchTests(unittest.TestCase):
    def test_fit_scaling_curve_classes_and_o1_jitter(self) -> None:
        o1 = fit_scaling_curve([(100, 0.21), (200, 0.19), (400, 0.22)])
        self.assertEqual(o1.estimated_class, "O(1) / O(log n)")
        self.assertTrue(o1.reliable)

        on = fit_scaling_curve([(100, 1.0), (200, 2.0), (400, 4.0)])
        self.assertEqual(on.estimated_class, "O(n) / O(n log n)")
        self.assertTrue(on.reliable)

        on2 = fit_scaling_curve([(100, 1.0), (200, 4.0), (400, 16.0)])
        self.assertEqual(on2.estimated_class, "O(n^2)")
        self.assertAlmostEqual(on2.slope_alpha or 0.0, 2.0, places=2)
        self.assertTrue(on2.reliable)

        o2n = fit_scaling_curve([(16, 0.2), (20, 3.2), (24, 51.2)])
        self.assertEqual(o2n.estimated_class, "O(2^n)")
        self.assertTrue(o2n.reliable)

        too_fast = fit_scaling_curve([(100, 0.01), (200, 0.02), (400, 0.04)])
        self.assertFalse(too_fast.reliable)

    def test_fit_scaling_curve_rejects_invalid_inputs(self) -> None:
        with self.assertRaises(ValueError):
            fit_scaling_curve([(100, 1.0), (200, 2.0)])
        with self.assertRaises(ValueError):
            fit_scaling_curve([(200, 2.0), (100, 1.0), (400, 4.0)])
        with self.assertRaises(ValueError):
            fit_scaling_curve([(100, 1.0), (100, 1.2), (400, 4.0)])
        with self.assertRaises(ValueError):
            fit_scaling_curve([(100, 1.0), (200, float("nan")), (400, 4.0)])
        with self.assertRaises(ValueError):
            fit_scaling_curve([(True, 1.0), (200, 2.0), (400, 4.0)])  # type: ignore[list-item]

    def test_builtin_benchmark_suite_runs_cleanly_and_shows_speedups(self) -> None:
        res = run_builtin_benchmark(rule_id="all", repeats=2)
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 7)
        by_id = {row["rule_id"]: row for row in res["results"]}
        for rid in ("ALG-001", "ALG-002", "ALG-003", "ALG-004", "ALG-005", "ALG-006", "ALG-007"):
            self.assertIn(rid, by_id)
            self.assertGreater(by_id[rid]["speedup_x"], 1.0, msg=f"{rid} showed no speedup: {by_id[rid]}")

        with self.assertRaises(ValueError):
            run_builtin_benchmark(repeats=0)
        with self.assertRaises(ValueError):
            run_builtin_benchmark(repeats=21)
        with self.assertRaises(ValueError):
            run_builtin_benchmark(repeats=True)  # type: ignore[arg-type]

    def test_target_benchmark_subprocess_and_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mod_path = Path(tmp) / "user_algo.py"
            mod_path.write_text(
                "import time\n"
                "def fast_sum(xs):\n"
                "    return sum(xs)\n"
                "def sleepy(xs):\n"
                "    time.sleep(2.5)\n"
                "    return len(xs)\n",
                encoding="utf-8",
            )
            ok_res = run_target_benchmark(
                mod_path,
                "fast_sum",
                input_kind="int_list",
                sizes=[1000, 2000, 4000],
                repeats=2,
                timeout_seconds=10,
            )
            self.assertTrue(ok_res["ok"])
            self.assertFalse(ok_res["timed_out"])

            timeout_res = run_target_benchmark(
                mod_path,
                "sleepy",
                input_kind="int_list",
                sizes=[10, 20, 30],
                repeats=1,
                timeout_seconds=1,
            )
            self.assertFalse(timeout_res["ok"])
            self.assertTrue(timeout_res["timed_out"])


if __name__ == "__main__":
    unittest.main()
