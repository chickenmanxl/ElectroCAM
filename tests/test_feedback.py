import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from electrocam.feedback import Heights, reach
from electrocam.gcode import parse
from electrocam.physics import Settings
from electrocam.simulation import Assembly


SAMPLE = (Path(__file__).parents[1]/"electrocam/static/field-example.nc").read_text()


def options(**kwargs):
    return Settings(**dict(dict(dialect="mill", domain="jet", variable_overcut=True,
                                auto_z=True, edge_side="left", tip_diameter=1.9,
                                side_overcut=.15, wall_depth=.15), **kwargs))


class FieldTests(unittest.TestCase):
    def test_threshold_interpolation_and_missing_support(self):
        depth = np.array([[.3,.1,0], [.2,.2,.2], [0.,0.,0.], [.3,np.nan,0]])
        r = reach(depth, np.array([1.,1.2,1.4]), np.full(4,.15))
        np.testing.assert_allclose(r, [1.15,1.4,1.,np.nan])

    def test_joint_simulation_restarts_stock_and_exports_adjusted_xyz(self):
        cfg = options()
        job = Assembly(cfg, SAMPLE, {})
        original = job.fill.copy()
        pilot = job.preview()
        self.assertAlmostEqual(pilot["program"]["bounds"][0][2], -.15+cfg.target)
        stream = job.run()
        row = next(stream)
        self.assertEqual(row["kind"], "planning")
        while row["kind"] == "planning":
            row = next(stream)
        self.assertEqual(row["kind"], "preview")
        np.testing.assert_array_equal(job.fill, original)
        self.assertEqual((job.elapsed, job.solves, job.removed_volume()), (0,0,0))
        report = row["program"]["feedback"]
        self.assertEqual(report["stage"], "corrected")
        self.assertGreater(np.ptp(report["side_overcut"]), .03)
        self.assertGreater(np.ptp(report["z_lift"]), .03)
        self.assertGreater(report["initial_error"], 0)
        path = np.array([r[0] for r in row["path"]])
        np.testing.assert_allclose(path[0,:2], path[1,:2])
        np.testing.assert_allclose(path[-1,:2], path[-2,:2])
        np.testing.assert_allclose(path[[0,-1],2], [cfg.start[2],1.5])
        self.assertTrue(np.all(np.abs(path[1:-1,2] - (-.15+cfg.target)) <= cfg.correction_limit+1e-10))
        self.assertTrue(np.all(np.abs(path[:,1] - (-1.5+.95+.15)) <= cfg.correction_limit+1e-10))
        np.testing.assert_allclose(row["program"]["bounds"], [
            np.minimum(cfg.start,path.min(axis=0)), np.maximum(cfg.start,path.max(axis=0))])
        rows = list(stream)
        json.dumps(rows,allow_nan=False)
        self.assertGreater(rows[-1]["floor_error"], 0)
        replay = [m for m in parse(rows[-1]["code"], cfg.start, cfg.pitch) if m.mode != "cmd"]
        self.assertEqual(len(replay), len(rows)-1)
        for m, step in zip(replay, rows):
            self.assertEqual(m.powered,step["powered"])
            np.testing.assert_allclose(m.end, step["end"], atol=1e-8)
            self.assertGreaterEqual(step["gap"]+1e-9, cfg.minimum)
            if step["line"] in (10,11):
                self.assertAlmostEqual(step["end"][2]-step["adjustment"][2], -.15)

    def test_variable_offset_probes_toward_posted_wall_and_exports_center(self):
        for side, sign in [('wall_left', -1), ('wall_right', 1)]:
            cfg = options(edge_side=side, auto_z=False, side_overcut=None, slot_width=2.2)
            job = Assembly(cfg, "G0 X-1 Y0\nG1 X1 F10\nG0 Z1.5", {})
            np.testing.assert_allclose(job.edges[0], [[-1,0,1.2],[1,0,1.2]])
            np.testing.assert_allclose(job.plan.pilot[0].end[:2], [-1,sign*1.1])
            def probe(xy):
                if xy.ndim == 3:
                    self.assertTrue(np.all(sign*xy[:,:,1] < .2))
                    self.assertTrue(np.all(sign*np.diff(xy[:,:,1]) < 0))
                return np.full_like(xy, [-.25, .25])
            with patch("electrocam.feedback.Heights") as heights:
                heights.return_value.sample.side_effect = probe
                rows = list(job.run())
            preview = next(r for r in rows if r["kind"] == "preview")
            self.assertEqual(preview["edges"], job.edges)
            np.testing.assert_allclose([r[0][1] for r in preview["path"]], sign*1.35)
            replay = parse(rows[-1]["code"], cfg.start, cfg.pitch)
            cut = [m for m in replay if m.powered and m.mode == "G1"]
            self.assertTrue(cut)
            np.testing.assert_allclose([m.end[1] for m in cut], sign*1.35)

    def test_window_revisits_and_conservation(self):
        cfg = options(scope="window", auto_z=False, threshold=0)
        code = "G0 X-3.5 Y-2.6\nG1 X.25 F16\nG0 Z1.5"
        job = Assembly(cfg, code, {})
        rows = list(job.run())
        steps = [r for r in rows if r["kind"] == "step"]
        self.assertAlmostEqual(steps[-1]["removed"],
            sum(r["seconds"]*r["amps"] for r in steps)*cfg.mm3_per_coulomb)
        self.assertTrue(all(r["adjustment"][2] == 0 for r in steps))
        self.assertIsNone(rows[-1]["floor_error"])
        query = job.plan.points[1:-1,:2]
        z = Heights(job).sample(query)
        self.assertTrue(np.all(z[:,1] > 0))
        self.assertGreater(np.ptp(z[:,1]), 1e-5)

    def test_centerline_z_only_and_dwell(self):
        cfg = Settings(dialect="mill", auto_z=True, domain="jet", correction_limit=.025)
        job = Assembly(cfg, "G1 Z-.1 F10\nG4 P.1\nG1 X-3.25 F8\nG4 P.2\nG0 Z2", {})
        rows = list(job.run())
        self.assertEqual(rows[-1]["kind"], "done")
        for r in rows:
            if r["kind"] == "step":
                np.testing.assert_allclose(r["adjustment"][:2], 0, atol=1e-10)
                if r["mode"] == "G4":
                    self.assertLessEqual(abs(r["adjustment"][2]-cfg.target),.0250001)
        self.assertEqual(job.moves[-1].end[2], 2)

    def test_closed_contour_uses_correct_side_and_continuous_seam(self):
        for side in ("inside", "outside"):
            cfg = options(edge_side=side, correction_limit=.1)
            code = "G0 X-2 Y-2\nG1 Z-.1 F3\nX2\nY2\nX-2\nY-2\nG0 Z2"
            job = Assembly(cfg, code, {})
            end = next(iter(job.plan.passes))
            start = job.plan.passes[end]
            def probe(xy):
                depth = .2 if xy.ndim == 2 else .25
                return np.full_like(xy, [-depth, depth])
            with patch("electrocam.feedback.Heights") as heights:
                heights.return_value.sample.side_effect = probe
                job.plan.measure(job, end, True)
            job.plan.corrected()
            path = job.plan.points
            np.testing.assert_allclose(path[start], path[end])
            self.assertLessEqual(np.max(np.linalg.norm((path-job.plan.nominal)[:,:2],axis=1)), .1000001)
            self.assertAlmostEqual(path[end,2], -.1+cfg.target+.1)
            dx = path[:,0].max()-job.plan.nominal[:,0].max()
            self.assertGreater(dx if side=="outside" else -dx, 0.)

    def test_no_calibration_starts_at_tool_radius(self):
        cfg = options(side_overcut=None, auto_z=False)
        job = Assembly(cfg, SAMPLE.replace("Z-0.15", "Z0.65"), {})
        self.assertEqual(job.report["compensation"]["overcut"], 0)
        self.assertEqual(job.report["compensation"]["distance"], .95)

    def test_limits_fail_closed_and_cancel(self):
        for params in [dict(edge_side="off"),dict(correction_limit=-1),dict(wall_depth=0)]:
            with self.assertRaises(ValueError):
                options(**params)
        cfg = Settings(dialect="mill", auto_z=True, domain="jet")
        for code in ("G1 X1 F10", "G1 Z.6 F4\nX1", "G1 X1 Z-.1 F2",
                     "G1 Z-.1 F1\nX1\nG0 X3"):
            with self.assertRaises(ValueError):
                Assembly(cfg, code, {})
        with self.assertRaisesRegex(ValueError, "power ceiling"):
            Assembly(options(power_z=.5), SAMPLE, {})
        with self.assertRaises(InterruptedError):
            list(Assembly(cfg, SAMPLE, {}).run(lambda: True))
        with self.assertRaisesRegex(ValueError,"No measurable dissolution"):
            list(Assembly(options(threshold=1e8,auto_z=False), "G0 Y-2.6\nG1 X-3.3 F10\nG0 Z1.5", {}).run())
