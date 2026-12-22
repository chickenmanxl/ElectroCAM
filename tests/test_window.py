import base64
import math
import struct
import unittest

import numpy as np
import vtk

from electrocam import geometry as geo
from electrocam.physics import Settings
from electrocam.presets import MATERIALS, ELECTROLYTES
from electrocam.simulation import Assembly


def cube(*bounds):
    box = vtk.vtkCubeSource()
    box.SetBounds(*bounds)
    box.Update()
    return ("fixture.stl", base64.b64decode(geo.stl(geo.closed(box.GetOutput()))))


class SelectiveTests(unittest.TestCase):
    def test_large_stock_full_resolution_export(self):
        stock = cube(-25, 25, -25, 25, -10, 0)
        cfg = Settings(scope="window", start=(0, 0, 1), pitch=.1, domain="jet")
        job = Assembly(cfg, "G1 X.2 F10", {"stock": stock})
        self.assertEqual(job.grid.shape, (54, 54, 74))
        self.assertGreater(math.prod(job.window.export_grid.shape), 25_000_000)
        rows = list(job.run())
        done = rows[-1]
        self.assertEqual(done["kind"], "done")
        self.assertTrue(done["simplified"])
        self.assertGreater(rows[-3]["removed"], 0)
        raw = base64.b64decode(done["stl"])
        count = struct.unpack_from("<I", raw, 80)[0]
        self.assertEqual(len(raw), 84 + count*50)
        verts = np.ndarray((count, 3, 3), dtype="<f4", buffer=raw, offset=96,
                           strides=(50, 12, 4))
        np.testing.assert_allclose(verts.min(axis=(0, 1)), [-25,-25,-10], atol=1e-5)
        np.testing.assert_allclose(verts.max(axis=(0, 1)), [25,25,0], atol=1e-5)

    def test_revisit_and_volume(self):
        cfg = Settings(scope="window", start=(-4, 0, 1), domain="jet", threshold=0)
        job = Assembly(cfg, "M3\nG4 P3\nM5\nG0 X4\nX-4\nM30", {})
        steps = job.run()
        next(steps)
        first = next(steps)
        changed = job.fill.copy()
        self.assertTrue(((changed > 0) & (changed < 1)).any())
        self.assertAlmostEqual(first["removed"], first["amps"]*3*cfg.mm3_per_coulomb)
        for row in steps:
            if row["kind"] == "step":
                self.assertAlmostEqual(row["removed"], first["removed"], places=9)
                if row["end"][0] == -4:
                    job.recenter()
                    np.testing.assert_array_equal(changed, job.fill)
        self.assertEqual(row["kind"], "done")
        whole = job.window.read(job.window.export_grid, final=True)
        loss = np.sum(1-whole[(whole > 0) & (whole < 1)], dtype=float)
        self.assertAlmostEqual(first["removed"], loss*cfg.pitch**3, places=6)

    def test_corner_violation_between_endpoint_and_midpoint(self):
        fixtures = {"stock": cube(-1,0,-1,0,0,1), "tool": cube(0,.5,0,.5,0,1)}
        cfg = Settings(start=(.32,.36,0))
        job = Assembly(cfg, "G0 X.4 Y.28", fixtures)
        a, b = job.position, job.moves[0].end
        for p in (a, (a+b)/2, b):
            self.assertGreater(job.gap(p), cfg.minimum)
        self.assertAlmostEqual(job.swept_gap(a,b), .34)
        with self.assertRaisesRegex(ValueError, "Swept gap"):
            list(job.run())

    def test_empty_window_and_obstacle_on_rapid(self):
        cfg = Settings(scope="window", start=(-8, 0, 4))
        rows = []
        with self.assertRaisesRegex(ValueError, "Swept gap"):
            for row in Assembly(cfg, "G0 X8", {"mask": cube(-.25,.25,-1,1,3,5)}).run():
                rows.append(row)
        self.assertTrue(math.isfinite(rows[0]["gap"]))
        self.assertEqual(rows[0]["voxels"]["stock"], ["",""])
        self.assertGreater(len(rows), 3)
        self.assertFalse(any(r["kind"] == "done" for r in rows))

    def test_fully_enclosed_at_start(self):
        with self.assertRaisesRegex(ValueError, "overlaps"):
            Assembly(Settings(scope="window"), "G0 X1",
                     {"stock": cube(-10,10,-10,10,-10,10)})

    def test_window_agrees_with_full_when_wet_region_is_contained(self):
        options = dict(domain="jet", radius=1.1, thickness=.5, start=(0, 0, 1),
                       margin=4, threshold=0)
        results = []
        for scope in ("full","window"):
            a = Assembly(Settings(scope=scope, **options), "G1 X.5 F10", {})
            steps = [r for r in a.run() if r["kind"] == "step"]
            results.append([[r[k] for k in ("feed","gap","removed","amps")] for r in steps])
        np.testing.assert_allclose(*results, rtol=1e-6, atol=1e-8)

    def test_budgets_and_small_pitch(self):
        cfg = Settings(pitch=.05, scope="window", start=(0,0,.6), margin=.85,
                       domain="jet", radius=.45, thickness=.15)
        job = Assembly(cfg, "G4 P.5", {"stock":cube(-3,3,-3,3,-1,0),
                                        "tool":cube(-.25,.25,-.25,.25,0,1)})
        self.assertGreater(list(job.run())[1]["removed"], 0)
        with self.assertRaisesRegex(ValueError, "64,000,000"):
            Assembly(cfg, "G4 P1", {"stock":cube(-20,20,-20,20,-10,0)})
        with self.assertRaisesRegex(ValueError, "2,000,000"):
            Assembly(Settings(scope="window", margin=50), "G4 P1", {})
        with self.assertRaisesRegex(ValueError, "margin"):
            Settings(scope="window", margin=.1)
        self.assertGreater(math.prod(Assembly(Settings(pitch=.1), "G4 P1", {}).grid.shape),
                           600_000)

    def test_presets(self):
        for params in [*MATERIALS.values(), *ELECTROLYTES.values()]:
            Settings(**params)
        fe2, fe3 = [Settings(**p).mm3_per_coulomb for p in list(MATERIALS.values())[:2]]
        self.assertAlmostEqual(fe2/fe3, 1.5)
        currents = []
        for salt in ("NaCl · 5 wt%", "NaCl · 15 wt%"):
            cfg = Settings(domain="jet", **ELECTROLYTES[salt])
            currents.append(list(Assembly(cfg, "G4 P.1", {}).run())[1]["amps"])
        self.assertGreater(currents[1], currents[0])
