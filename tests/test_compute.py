import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

import numpy as np

from electrocam import compute
from electrocam.physics import Settings, solve
from electrocam.simulation import Assembly


class ComputeTests(unittest.TestCase):
    @unittest.skipUnless(compute.kernel, "Build the OpenMP kernel for equivalence checks")
    def test_irregular_domain_matches_reference_and_thread_counts(self):
        stock = np.zeros((42, 40, 32), bool)
        tool = stock.copy()
        stock[:, :, 0] = True
        stock[:15, 10:20, 1:5] = True
        tool[3:-3, 6:-6, -4:] = True
        wet = ~(stock | tool)
        wet[15:20, :10, 3:22] = False
        cfg = Settings(threads=1, film_r=15)
        with patch.object(compute, "kernel", None):
            ref = solve(stock, tool, wet, cfg)
        serial = solve(stock, tool, wet, cfg)
        cfg.threads = 2
        parallel = solve(stock, tool, wet, cfg)
        self.assertEqual(parallel.threads, min(2, compute.MAX_THREADS))
        self.assertEqual(serial.iterations, parallel.iterations)
        np.testing.assert_array_equal(serial.potential, parallel.potential)
        np.testing.assert_allclose(parallel.potential, ref.potential, atol=1e-8)
        np.testing.assert_allclose(parallel.rate, ref.rate, atol=1e-9)
        self.assertAlmostEqual(parallel.amps, ref.amps, places=8)
        self.assertLessEqual(parallel.residual, 2e-9)
        warm = solve(stock, tool, wet, cfg, parallel.potential)
        self.assertEqual(warm.iterations, 0)
        self.assertEqual(warm.threads, parallel.threads)

    @unittest.skipUnless(compute.kernel, "OpenMP kernel unavailable")
    def test_failed_convergence_and_small_fields(self):
        adj = np.array([[1,2,2,2,2,2], [0,2,2,2,2,2]], dtype=np.int32)
        _, iters, residual, threads = compute.accelerated(
            adj, np.array([2., 2.]), np.array([1., 0.]), np.zeros(2), 4, 1, 1e-9)
        self.assertEqual(threads, 1)
        self.assertLess(iters, 0)
        self.assertGreater(residual, 2e-9)
        adj[0, 1] = -1
        with self.assertRaises(ValueError):
            compute.accelerated(adj, np.ones(2), np.ones(2), np.zeros(2), 1, 1, 1e-9)

    def test_caps(self):
        for key in ("solves", "segments"):
            with patch.dict(compute.LIMITS, {key: 1}):
                with self.assertRaisesRegex(ValueError, "Exceeded 1 "):
                    list(Assembly(Settings(domain="jet"), "G1 X-2.5 F10", {}).run())
        with self.assertRaises(ValueError):
            Settings(threads=65)
        with patch.dict(os.environ, ELECTROCAM_MAX_THREADS="0"):
            with self.assertRaises(ValueError):
                compute.capacity()

    def test_monitor_stream_and_fallback(self):
        data = json.dumps(["run", '{"threads":4}', "G1 X-3.2 F10", {}])
        out = subprocess.run([sys.executable, "-m", "electrocam.worker", "--monitor"],
                             input=data, text=True, capture_output=True, check=True,
                             env=dict(os.environ, ELECTROCAM_SOLVER="scipy",
                                      ELECTROCAM_MAX_SOLVES="1234"))
        rows = list(map(json.loads, out.stdout.splitlines()))
        self.assertEqual(rows[0]["limits"]["engine"], "SciPy")
        self.assertEqual(rows[0]["limits"]["solves"], 1234)
        self.assertEqual(rows[-1]["kind"], "done")
        times = [r["wall"] for r in rows]
        self.assertEqual(times, sorted(times))
        self.assertTrue(any(r["kind"] == "usage" and r["rss"] > 0 for r in rows))
        step = next(r for r in rows if r["kind"] == "step")
        self.assertEqual(step["field"]["threads"], 1)
        self.assertGreater(step["field"]["iterations"], 0)
