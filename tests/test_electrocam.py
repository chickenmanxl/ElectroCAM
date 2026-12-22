import base64
import io
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

import numpy as np

from electrocam import geometry as geo
from electrocam.gcode import parse
from electrocam.physics import Settings, solve, erode, electrolyte, FARADAY
from electrocam.simulation import Assembly, DEMO


class ElectricalTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Settings(pitch=.2, conductivity=12, threshold=0)
        self.a = np.zeros((4, 5, 7), bool)
        self.c = self.a.copy()
        self.a[:, :, 0] = True
        self.c[:, :, -1] = True
        self.wet = ~(self.a | self.c)

    def test_parallel_plates_and_faraday(self):
        cfg = self.cfg
        f = solve(self.a, self.c, self.wet, cfg)
        h = cfg.pitch/1000
        j = cfg.voltage/(5*h/cfg.conductivity +
                         1e-6*(cfg.anode_r+cfg.cathode_r+cfg.film_r))
        self.assertAlmostEqual(f.amps, j*20*h*h, places=8)
        np.testing.assert_allclose(f.peak, j/1e4, rtol=1e-8)
        np.testing.assert_allclose(np.diff(f.potential[1, 1, 1:-1]), -j*h/cfg.conductivity)
        self.assertLess(f.residual, 1e-9)
        fill = self.a.astype(float)
        dt = erode(fill, f.rate, .2)
        lost = (20-fill.sum())*cfg.pitch**3
        self.assertAlmostEqual(lost, f.amps*dt*1000*.85*55.845/(7.87*2*FARADAY), places=10)

    def test_passivation_and_open_circuit(self):
        f = solve(self.a, self.c, self.wet, Settings(threshold=1e6))
        self.assertGreater(f.amps, 0)
        self.assertFalse(f.rate.any())
        self.wet[:, :, 4] = False
        with self.assertRaisesRegex(ValueError, "No connected"):
            solve(self.a, self.c, self.wet, self.cfg)

    def test_mask_and_local_conservation(self):
        a = self.a.copy()
        a[1, 1, 0] = False
        f = solve(a, self.c, self.wet, self.cfg)
        self.assertEqual(f.rate[1, 1, 0], 0)
        fill = np.ones((3, 3, 3))
        fill[1, 1, 1] = .02
        mask = np.zeros(fill.shape, bool)
        mask[1, 1, 0] = True
        rate = np.zeros(fill.shape)
        rate[1, 1, 1] = 1
        before = fill.sum()
        dt = erode(fill, rate, .2, mask)
        self.assertAlmostEqual(before-fill.sum(), dt)
        self.assertEqual(fill[1, 1, 0], 1)
        self.assertEqual(fill[1, 1, 1], 0)

    def test_wetting(self):
        a = Assembly(Settings(), DEMO, {})
        stock = a.fill > 0
        tool = np.zeros_like(stock)
        def size(domain):
            return electrolyte(a.grid, stock, tool, a.mask, a.position,
                               Settings(domain=domain, radius=1, thickness=.25)).sum()
        self.assertLess(0, size("film"))
        self.assertLess(size("film"), size("bath"))
        self.assertLess(size("jet"), size("bath"))
        with self.assertRaisesRegex(ValueError, "No connected"):
            list(Assembly(Settings(domain="film", thickness=.25), "G4 P1", {}).run())


class MotionTests(unittest.TestCase):
    def test_modal_and_arcs(self):
        m = parse("N5 G20G91G1X.1F2 (inches)\nY.1; move", [1, 0, 1], .2)
        np.testing.assert_allclose(m[-1].end, [3.54, 2.54, 1])
        self.assertAlmostEqual(m[-1].feed, 50.8)
        for spec in ["G3 X-1 I-1", "G3 X-1 R1", "G2 X-1 R1"]:
            m = parse(spec+" Z2 F5", [1, 0, 0], .2)
            np.testing.assert_allclose(m[-1].end, [-1, 0, 2])
            self.assertGreater(len(m), 10)
            self.assertEqual(np.sign(m[0].end[1]), 1 if spec[1]=="3" else -1)
        for bad in ["G28", "G1 X1", "G54 G0 X2", "G1 X1 A45 F1",
                    "M3\nG0 X45", "G1 X2 F0", "G1 X2 F1\nM30\nX3"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(bad, [0]*3, .25)

    def test_rapid_and_unpowered(self):
        job = Assembly(Settings(max_feed=5), "M5\nG0 X0\nG1 X1 F100\nM30", {})
        rows = list(job.run())
        self.assertEqual(rows[-2]["removed"], 0)
        self.assertEqual(rows[-2]["feed"], 5)
        self.assertIn("M30", rows[-1]["code"])
        self.assertEqual(job.solves, 0)

    def test_plunge_replay_and_export(self):
        cfg = Settings(domain="jet", start=(0, 0, 1.25), threshold=0)
        rows = list(Assembly(cfg, "G1 Z-0.4 F10", {}).run())
        steps, done = rows[1:-1], rows[-1]
        self.assertEqual(done["kind"], "done")
        self.assertGreater(len(set(s["feed"] for s in steps)), 3)
        self.assertTrue(all(s["gap"] >= cfg.minimum-1e-9 and s["feed"] <= 10 for s in steps))
        replay = parse(done["code"], cfg.start, cfg.pitch)
        self.assertEqual(len(replay), len(steps))
        t, charge = 0, 0
        pos = np.array(cfg.start)
        for m, r in zip(replay, steps):
            dt = np.linalg.norm(m.end-pos)*60/m.feed
            charge += dt*r["amps"]
            t += dt
            self.assertAlmostEqual(t, r["elapsed"], places=5)
            pos = m.end
        self.assertAlmostEqual(steps[-1]["removed"], charge*cfg.mm3_per_coulomb, places=5)
        mesh = geo.read("final.stl", base64.b64decode(done["stl"]), cfg.pitch)
        self.assertGreater(mesh.GetNumberOfPolys(), 0)

    def test_refined_powered_plunge_and_cross_block_retry_match_export(self):
        for start, code in [(.36, "G1 Z.15 F10"), (.4, "G1 Z.35 F10\nZ.15")]:
            for scope in ("window", "full"):
                cfg = Settings(dialect="mill", domain="jet", scope=scope, segment_length=1,
                               start=(0,0,start), conductivity=7.01, threshold=0, target=.55)
                rows = list(Assembly(cfg, code, {}).run())
                steps = [r for r in rows if r["kind"] == "step"]
                self.assertGreater(steps[0]["retries"], 0)
                self.assertGreaterEqual(steps[0]["end"][2]+1e-9, cfg.minimum)
                self.assertAlmostEqual(steps[-1]["end"][2], .15)
                moves = [m for m in parse(rows[-1]["code"], cfg.start, cfg.pitch) if m.mode=="G1"]
                self.assertEqual(len(steps), len(moves))
                previous, elapsed, charge = np.array(cfg.start), 0., 0.
                for move, step in zip(moves, steps):
                    dt = 60*np.linalg.norm(move.end-previous)/move.feed
                    elapsed += dt
                    charge += step["amps"]*dt
                    self.assertAlmostEqual(dt, step["seconds"], places=5)
                    self.assertAlmostEqual(elapsed, step["elapsed"], places=5)
                    self.assertGreaterEqual(step["gap"]+1e-9, cfg.minimum)
                    previous = move.end
                self.assertAlmostEqual(steps[-1]["removed"], charge*cfg.mm3_per_coulomb, places=5)

    def test_close_wall_feed_and_blocked_plunge(self):
        cfg = Settings(start=(0,0,.35), domain="jet", dialect="mill", edge_side="wall_left",
                       tip_diameter=2., side_overcut=.1)
        rows = list(Assembly(cfg, "G0 Y1.1\nG1 X.25 F10", {}).run())
        self.assertAlmostEqual(rows[-2]["minimum"], cfg.minimum)
        np.testing.assert_allclose(rows[-2]["end"], [.25, 0, .35])
        self.assertGreater(rows[-2]["removed"], 0)
        for code in ["G0 Z.1", "M5\nG1 Z.1 F10", "G1 Z.1 F10"]:
            job = Assembly(Settings(start=(0,0,.35)), code, {})
            with self.assertRaisesRegex(ValueError, "Swept gap"):
                list(job.run())
            self.assertEqual(job.removed_volume(), 0)

    def test_collision_withholds_output(self):
        with self.assertRaisesRegex(ValueError, "overlaps"):
            Assembly(Settings(start=(0, 0, -1)), "G0 X1", {})
        rows = []
        with self.assertRaisesRegex(ValueError, "Swept gap"):
            for row in Assembly(Settings(), "G0 Z-1", {}).run():
                rows.append(row)
        self.assertFalse(any(r["kind"] == "done" for r in rows))

    def test_mask_and_sleeve_frames(self):
        mesh = base64.b64decode(geo.stl(geo.demo("stock")))
        with self.assertRaisesRegex(ValueError, "overlaps"):
            Assembly(Settings(), "G0 X1", {"sleeve": ("coat.stl", mesh)})
        with self.assertRaisesRegex(ValueError, "No connected"):
            list(Assembly(Settings(), "G4 P1", {"mask": ("coat.stl", mesh)}).run())

    def test_invalid_settings_and_resource_bounds(self):
        with self.assertRaises(ValueError):
            Settings(minimum=.1, pitch=.2)
        with self.assertRaisesRegex(ValueError, "2,000,000"):
            Assembly(Settings(), "G0 Z2000", {})


class GeometryTests(unittest.TestCase):
    def test_step(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"box.step"
            writer = STEPControl_Writer()
            writer.Transfer(BRepPrimAPI_MakeBox(3, 4, 5).Shape(), STEPControl_AsIs)
            writer.Write(str(path))
            box = geo.read(path.name, path.read_bytes(), .25)
            lo, hi = geo.bounds(box)
            np.testing.assert_allclose(hi-lo, [3, 4, 5])

    def test_obj_and_3mf(self):
        vertices = [(0,0,0),(1,0,0),(0,1,0),(0,0,1)]
        faces = [(0,2,1),(0,1,3),(0,3,2),(1,2,3)]
        obj = "".join(f"v {x} {y} {z}\n" for x,y,z in vertices)
        obj += "".join(f"f {a+1} {b+1} {c+1}\n" for a,b,c in faces)
        self.assertEqual(geo.read("box.obj", obj.encode(), .1).GetNumberOfPolys(), 4)
        with self.assertRaisesRegex(ValueError, "solid|non-manifold"):
            geo.read("bad.obj", obj.rsplit("f", 1)[0].encode(), .1)
        v = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x,y,z in vertices)
        f = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a,b,c in faces)
        data = io.BytesIO()
        with ZipFile(data, "w") as z:
            z.writestr("3D/3dmodel.model", f"""<model unit="centimeter" xmlns="urn:3mf">
              <resources><object id="1"><mesh><vertices>{v}</vertices>
              <triangles>{f}</triangles></mesh></object></resources>
              <build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 2 0 0"/></build></model>""")
        mesh = geo.read("test.3mf", data.getvalue(), .1)
        np.testing.assert_allclose(geo.bounds(mesh), [[20,0,0],[30,10,10]])
