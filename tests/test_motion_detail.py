import unittest
from unittest.mock import patch

import numpy as np

from electrocam import geometry as geo
from electrocam.compute import LIMITS
from electrocam.physics import Settings, electrolyte, erode
from electrocam.simulation import Assembly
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
