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
    def test_serpentine_starts_on_stock_edge(self):
        cfg = options(start=(-6,-4,1.2), edge_side="wall_right", pitch=.1,
                      minimum=.1, target=.25, segment_length=1, tip_diameter=2,
                      side_overcut=1.5, wall_depth=1, conductivity=7.01)
        code = "(Serpentine)\nG21 G90 G17 G94\nM3\nG1 Z-1 F2\nX2 F2\nG3 X2 Y4 I0 J4\nG1 X-3.5 F5\nM5\nG0 Z1.5\nM30"
        job = Assembly(cfg, code, {})
        np.testing.assert_allclose(job.plan.points[2], [-6,-1.5,-.75])
        np.testing.assert_allclose(job.plan.points[7], [-1.03835722,-1.5,-.75])
        # A uniform 0.9 mm recess exercises the actual measurement stations
        # without running thousands of field solves in the unit test.
        job.fill[:, :, -job.grid.lower[2]-9:] = 0
        end = next(iter(job.plan.sections))
        job.plan.measure(job, end, True)
        job.plan.corrected()
        self.assertAlmostEqual(job.plan.points[2,2], -.85)
        self.assertEqual(job.plan.stats["missing"], 0)

    def test_boundary_interpolation_excludes_air_but_preserves_breakthrough(self):
        for scope in ("full", "window"):
            cfg = Settings(scope=scope, start=(-6, -4, .75), pitch=.25, margin=3)
            job = Assembly(cfg, "G1 X-5 F2", {})
            i,j,k = np.rint(np.array([-6,-4,0])/cfg.pitch).astype(int)-job.grid.lower
            job.fill[i, j, k-1] = .5
            surface = Heights(job)
            points = np.array([[-6,-4], [-6,-3.75], [-5.75,-3.75],
                               [-6.001,-4], [-5.875,-4.001]])
            result = surface.sample(points)
            np.testing.assert_allclose(result[:3], [[-.125,.125],[-.0625,.0625],[-.03125,.03125]])
            self.assertTrue(np.isnan(result[3:]).all())
            job.fill[i,j,:] = 0
            self.assertTrue(np.isnan(Heights(job).sample(points)).all())

    def test_two_pass_cut_from_stock_edge(self):
        cfg = options(start=(-6,-1.1,1.2), edge_side="wall_right", segment_length=1)
        rows = list(Assembly(cfg, "G1 Z-.15 F4\nX-5.5 F5\nG0 Z1.5", {}).run())
        self.assertEqual(rows[-1]["kind"], "done")
        self.assertTrue(np.isfinite(rows[-1]["floor_error"]))
        self.assertTrue(all(r["gap"] >= cfg.minimum-1e-9
                            for r in rows if r["kind"] in ("planning", "step")))

    def test_off_stock_flank_solves_and_rechecks_the_revised_cut(self):
        # The reported center is a full radius beyond the stock at Y -4.
        cfg = options(start=(-3.5,-4,1.2), edge_side="wall_left", pitch=.25,
                      minimum=.25, target=.5, segment_length=.5, tip_diameter=2,
                      side_overcut=0, wall_depth=None, conductivity=7.01)
        code = "G1 Z-.5 F2\nX-2.5 F2\nG0 Z1.5"
        for through in (False, True):
            job = Assembly(cfg.model_copy(update={"through_cut": through}), code, {})
            np.testing.assert_allclose(job.plan.points[2], [-3.5,-5,0])
            rows = list(job.run())
            json.dumps(rows, allow_nan=False)
            self.assertEqual(rows[-1]["kind"], "done")
            self.assertGreater(job.removed_volume(), 0)
            self.assertTrue(all(r["gap"] >= cfg.minimum-1e-9
                                for r in rows if r["kind"] in ("planning","step")))
            pilot = job.plan.stats
            final = rows[-1]["feedback"]
            self.assertEqual(pilot["outside"], 3)
            self.assertEqual(pilot["missing"], 0)
            self.assertEqual(final["outside"], 3)
            if through:
                self.assertIsNone(rows[-1]["floor_error"])
                self.assertEqual(pilot["open"], 3)
                self.assertLess(final["open"], final["checked"])
                self.assertGreater(final["residual_mm"], 0)
            else:
                self.assertEqual(pilot["unmeasured"], 3)
                self.assertIsNone(pilot.get("initial_error"))
                self.assertIsNotNone(rows[-1]["floor_error"])

    def test_off_stock_floor_uses_side_depth_or_keeps_lift(self):
        for scope in ("full", "window"):
            for edge in (True, False):
                cfg = Settings(dialect="mill", scope=scope, margin=3, auto_z=True,
                               start=(-3.5,-4 if edge else -5,1.2), segment_length=1,
                               **(dict(edge_side="wall_left",tip_diameter=2,side_overcut=0) if edge else {}))
                job = Assembly(cfg, "G1 Z-.5 F2\nX-2.5 F2\nG0 Z1.5", {})
                end, start = next(iter(job.plan.passes.items()))
                job.fill[:,:,-job.grid.lower[2]-1:] = 0
                job.plan.measure(job, end, True)
                job.plan.corrected()
                np.testing.assert_allclose(job.plan.points[start:end+1,2], .05)
                self.assertEqual(job.plan.stats["outside"], 2)
                self.assertAlmostEqual(job.plan.stats["initial_error"], .25)
        cfg = options(start=(-3.5,-5,1.2), edge_side="wall_left", segment_length=1)
        job = Assembly(cfg, "G1 Z-.5 F2\nX-2.5 F2\nG0 Z1.5", {})
        rows = list(job.run())
        self.assertIsNone(rows[-1]["floor_error"])
        self.assertEqual(rows[-1]["feedback"]["unmeasured"], 2)
        self.assertEqual(job.plan.stats["missing"], 2)
        np.testing.assert_allclose(job.plan.points[:,:2], job.plan.nominal[:,:2])
        np.testing.assert_allclose(job.plan.stats["z_lift"], cfg.target)

    def test_off_stock_variable_xy_skips_air_before_stock(self):
        cfg = options(start=(-3.5,-4,1.2), edge_side="wall_left", segment_length=1,
                      tip_diameter=2, side_overcut=.5, wall_depth=.25, auto_z=False)
        job = Assembly(cfg, "G1 Z.5 F2\nX-2.5 F2\nG0 Z1.5", {})
        end, start = next(iter(job.plan.passes.items()))
        # The first half millimeter of the wall ray is exterior air.
        # Recession in the first stock column reaches the requested depth.
        i,j,k = np.rint(np.array([0,-4,0])/cfg.pitch).astype(int)-job.grid.lower
        job.fill[:, j, k-2:] = 0
        job.plan.measure(job, end, True)
        job.plan.corrected()
        self.assertEqual(job.plan.stats["missing"], 0)
        self.assertTrue(np.all(job.plan.points[start:end+1,1] < -5.5))

    def test_through_cut_finds_fractional_bridge_between_stations(self):
        with self.assertRaisesRegex(ValueError, "requires automatic Z"):
            Settings(through_cut=True, dialect="mill")
        for scope in ("full","window"):
            cfg = Settings(start=(-1,0,1.2), dialect="mill", auto_z=True, through_cut=True,
                           segment_length=2, scope=scope, margin=3, correction_limit=.1)
            job = Assembly(cfg,"G1 Z-2 F2\nX1 F2\nG0 Z1.5",{})
            end, start = next(iter(job.plan.passes.items()))
            self.assertEqual(end-start, 1)
            i,j,k = -job.grid.lower
            job.fill[i-5:i+5,j-1:j+1,:] = 0
            job.fill[i,j-1,k-8] = .5
            job.plan.measure(job, end, True)
            self.assertEqual(job.plan.stats["open"], 0)
            self.assertAlmostEqual(job.plan.stats["residual_mm"], .125)
            job.plan.corrected()
            np.testing.assert_allclose(job.plan.points[start:end+1,2], -1.3)
            job.fill[i,j-1,k-8] = 0
            job.plan.measure(job, end, False)
            self.assertEqual(job.plan.final["checked"], 2)
            self.assertEqual(job.plan.final["open"], 2)
            self.assertEqual(job.plan.final["residual_mm"], 0.)
            self.assertIsNone(job.plan.max_error)

    def test_blind_center_still_rejects_breakthrough_after_air_entry(self):
        cfg = Settings(dialect="mill", auto_z=True, start=(-7,0,1.2), segment_length=.5)
        job = Assembly(cfg,"G1 Z-.5 F2\nX-5 F2\nG0 Z1.5",{})
        job.fill[:] = 0
        with self.assertRaisesRegex(ValueError, "breakthrough near X-6.0000"):
            job.plan.measure(job, next(iter(job.plan.passes)), True)

    def test_initial_lift_is_independent_of_gap_and_bounded_on_correction(self):
        for params in [dict(initial_z_lift=.09), dict(initial_z_lift=1., auto_z=False)]:
            with self.assertRaisesRegex(ValueError, "Initial Z lift"):
                options(**params)
        cfg = options(initial_z_lift=1, target=.25, minimum=.1, pitch=.1,
                      correction_limit=.25, variable_overcut=False, edge_side="off",
                      tip_diameter=None, side_overcut=None, start=(-6,-1.5,1.2))
        job = Assembly(cfg, "G1 Z-1 F2\nX-5.5 F2\nG0 Z1.5", {})
        self.assertEqual(job.plan.pilot[0].end[2], 0)
        self.assertEqual(job.report["feedback"]["lift"], 1)
        self.assertEqual(job.cfg.target, .25)
        end = next(iter(job.plan.sections))
        job.fill[:, :, -job.grid.lower[2]-1:] = 0
        job.plan.measure(job, end, True)
        self.assertAlmostEqual(job.plan.corrected()[0].end[2], -.25)
        job.fill[:] = 0
        with self.assertRaisesRegex(ValueError, "breakthrough near X-6.0000"):
            job.plan.measure(job, end, False)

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
            def probe(xy, *, wall=False):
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
            def probe(xy, *, wall=False):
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
