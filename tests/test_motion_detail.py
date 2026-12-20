import base64
import unittest
from unittest.mock import patch

import numpy as np
from scipy import ndimage

from electrocam import geometry as geo
from electrocam.compute import LIMITS
from electrocam.physics import Settings, electrolyte, erode
from electrocam.simulation import Assembly, PLAYBACK_BYTES
from electrocam.window import StockWindow


class MotionDetailTests(unittest.TestCase):
    def test_cylinder_and_old_geometry(self):
        tool = geo.demo("tool")
        np.testing.assert_allclose(geo.bounds(tool), [[-1,-1,0],[1,1,4]])
        points = np.array([tool.GetPoint(i) for i in range(tool.GetNumberOfPoints())])
        np.testing.assert_allclose(np.linalg.norm(points[:,:2], axis=1), 1, atol=1e-7)
        self.assertAlmostEqual(geo.bounds(geo.demo("tool", "stepped"))[1,0], 1.45)

    def test_radial_film_spread(self):
        class Grid:
            origin = np.zeros(3)
            shape = (10, 1, 4)
            pitch = .25
        stock = np.zeros(Grid.shape, bool)
        stock[:,:,0] = True
        def wet(spread):
            return electrolyte(Grid, stock, stock*False, stock*False, np.zeros(3),
                               Settings(domain="jet", radius=.75, film_spread=spread, thickness=.25))
        self.assertEqual(wet(0)[:,0,1].sum(), 4)
        self.assertEqual(wet(.5)[:,0,1].sum(), 6)
        self.assertEqual(wet(.5)[:,0,2].sum(), 4)
        np.testing.assert_array_equal(wet(None), wet(.75))
        with self.assertRaises(ValueError):
            wet(-.1)

    def test_cropped_film_matches_full_distance_field(self):
        class Grid:
            origin = np.array([-2., -1., -1.])
            shape = (41, 27, 29)
            pitch = .1
        rng = np.random.default_rng(103)
        stock = np.zeros(Grid.shape, bool)
        stock[7:22, 2:23, 3:12] = rng.random((15, 21, 9)) > .3
        tool, mask = (rng.random(Grid.shape) < .08 for _ in range(2))
        free = ~(stock | tool | mask)
        distance = ndimage.distance_transform_edt(~stock)*Grid.pitch
        for x, y in [(-2., -1.), (-.1, .1), (.9, 1.5), (2., 0.), (4., 0.)]:
            dx, dy = [Grid.origin[i]+np.arange(Grid.shape[i])*Grid.pitch-v
                      for i, v in enumerate((x, y))]
            r2 = dx[:, None, None]**2 + dy[None, :, None]**2
            for domain, spread in [('film', None), ('jet', None), ('jet', .31), ('jet', 0)]:
                cfg = Settings(domain=domain, radius=.45, film_spread=spread,
                               pitch=.1, thickness=.4)
                area = distance <= cfg.thickness
                if domain == "jet":
                    area = (r2 <= cfg.radius**2) | (area & (r2 <= cfg.film_radius**2))
                wet = electrolyte(Grid, stock, tool, mask, (x, y, 0.), cfg)
                np.testing.assert_array_equal(wet, free & area)

    def test_jet_and_removal_follow_lateral_cut(self):
        for scope in ("full", "window"):
            cfg = Settings(domain="jet", scope=scope, conductivity=7.01,
                           start=(-2., 0., 1.), threshold=0)
            job = Assembly(cfg, "G1 Z.75 F2\nG1 X0 F10", {})
            steps = [r for r in job.run() if r["kind"] == "step"]
            self.assertTrue(all(b["removed"] > a["removed"] for a,b in zip(steps, steps[1:])))
            self.assertEqual(steps[0]["field"]["jet"], [-2., 0.])
            for a, b in zip(steps, steps[1:]):
                expected = np.rint(np.array(a["end"][:2])/cfg.pitch)*cfg.pitch
                np.testing.assert_array_equal(b["field"]["jet"], expected)
            if scope == "window":
                self.assertGreater(job.reused, 0)

    def test_late_stock_snapshot_preserves_new_cut_within_budget(self):
        job = Assembly(Settings(pitch=.1), "G0 X4", {})
        job.next_frame = 0.
        size = 0
        # This stock takes >1 MB per unsimplified frame. The old 24 MB cap
        # stopped updating long before this late change to the top surface.
        for i in range(40):
            job.distance = i*.19
            if i == 35:
                job.fill[51:75, 31:55, 18:] = 0
            row = {}
            job.frame(row)
            self.assertTrue(row["simplified"])
            size += sum(map(len, row["mesh"]))
        self.assertLessEqual(size, PLAYBACK_BYTES)
        points = np.frombuffer(base64.b64decode(row["mesh"][0]), "<f4").reshape(-1, 3)
        center = points[(np.abs(points[:, :2]) < .8).all(axis=1)]
        self.assertAlmostEqual(center[:, 2].max(), -.5, places=5)

    def test_target_and_cap_preserve_all_samples(self):
        code = "G1 X-1.5 F10"
        def run(target):
            j = Assembly(Settings(segment_length=target, domain="jet", threshold=0), code, {})
            result = list(j.run())
            return j, result[1:-1], result[-1]["code"]
        fine, steps, _ = run(None)
        coarse, rows, output = run(1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(output.count("G1 X"), 2)
        self.assertEqual([r["samples"] for r in rows], [4,4])
        self.assertEqual(len(steps), 8)
        np.testing.assert_array_equal(coarse.fill, fine.fill)
        self.assertAlmostEqual(coarse.worst, fine.worst)
        self.assertAlmostEqual(coarse.removed_volume(),
            sum(r["amps"]*r["seconds"] for r in rows)*coarse.cfg.mm3_per_coulomb)
        with patch.dict(LIMITS, segments=4):
            job, rows, _ = run(.1)
            self.assertEqual(len(rows), 4)
            self.assertAlmostEqual(job.spacing, .5)
            self.assertTrue(all(r["length"] <= .500001 for r in rows))

    def test_boundaries_and_unsafe_motion(self):
        cfg = Settings(segment_length=5, domain="jet")
        rows = list(Assembly(cfg, "G1 X-3 F5\nG4 P.1\nG1 Y0 F4\nM5\nG0 Z2", {}).run())[1:-1]
        self.assertEqual([r['mode'] for r in rows], ['G1','G4','G1','G0'])
        self.assertEqual([r['feed'] for r in rows],[5,0,4,0])
        with self.assertRaisesRegex(ValueError,"Swept gap"):
            list(Assembly(cfg, "G0 Z-1", {}).run())
        rows = list(Assembly(cfg, "G1 Z.65 F10", {}).run())[1:-1]
        self.assertGreater(len({r['feed'] for r in rows}),1)
        with patch.dict(LIMITS, segments=1):
            with self.assertRaisesRegex(ValueError, "Exceeded 1 segments"):
                list(Assembly(cfg, "G1 Z.65 F10", {}).run())

    def test_pruned_clearance_and_near_set_match_exhaustive_query(self):
        rng = np.random.default_rng(87)
        job = Assembly(Settings(), "G0 X4", {})
        for _ in range(3):
            job.mask = rng.random(job.grid.shape)<.015
            job.tree = None
            for pos in rng.uniform([-5,-3,.2], [4,3,2], (7,3)):
                gap = job.gap(pos)
                with_near, near = job.gap(pos, True)
                moving = job.skin + (pos/job.cfg.pitch-job.anchor)
                distances, indices = job.tree.query(moving, p=np.inf)
                self.assertAlmostEqual(gap, (distances.min()-1)*job.cfg.pitch)
                self.assertEqual(gap, with_near)
                expected = np.unique(indices[distances<=distances.min()+.5])
                np.testing.assert_array_equal(np.array(near).T, job.tree.data[expected])

    def test_sliding_window_matches_complete_raster_with_edits(self):
        meshes = {k:geo.demo(k) for k in ("stock","tool")}
        meshes["mask"] = geo.demo("tool", "stepped")
        win = StockWindow(meshes, Settings(scope="window"), np.zeros(3, int))
        for xyz in [[0,0,0],[1,2,-1],[2,2,0],[-1,0,2],[10,10,-2],[45,0,0],[0,0,0]]:
            fill, mask = win.load(np.array(xyz))
            np.testing.assert_array_equal(fill, win.read(win.grid))
            np.testing.assert_array_equal(mask, win.grid.voxelize(meshes['mask'], allow_empty=True))
            if fill.any():
                fill.flat[np.flatnonzero(fill)[-1]] *= .6
            win.save(fill)

    def test_clearance_cache_is_relative_to_the_window(self):
        job = Assembly(Settings(scope="window", start=(0,0,5)), "G0 X1", {})
        initial = job.gap(job.position)
        job.position = job.position+np.array([.25,0,0])
        self.assertLess(job.gap(job.position), initial)
        job.recenter()
        self.assertEqual(job.gap(job.position), initial)

    def test_sparse_spill_rolls_back_shared_neighbors(self):
        fill = np.zeros((7,3,3))
        fill[1:4,1,1] = [.01,.8,.01]
        fill[6,1,1] = .005
        before = fill.copy()
        rate = np.zeros_like(fill)
        rate[[1,3,6],1,1] = 1
        dt = erode(fill,rate,.2)
        self.assertAlmostEqual(dt,.005)
        np.testing.assert_allclose(fill, before-rate*dt)
