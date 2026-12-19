from pathlib import Path
import unittest

import numpy as np

from electrocam.gcode import parse
from electrocam.physics import Settings
from electrocam.simulation import Assembly


def mill(code, start=(0., 0., 1.), **options):
    cfg = Settings(dialect='mill', start=start, **options)
    return parse(code, start, cfg.pitch, milling=cfg)


class MillTests(unittest.TestCase):
    def test_fusion_style_with_rapids_and_coolant(self):
        nc = (Path(__file__).parents[1]/"electrocam/static/milling-example.nc").read_text()
        cfg = Settings(dialect='mill', domain='jet')
        job = Assembly(cfg, nc, {})
        self.assertEqual(job.report["tool"], 1)
        self.assertEqual(job.report["wcs"], 54)
        self.assertIn("M8", job.report["ignored"])
        self.assertEqual(job.report["travel"], 3)
        self.assertTrue(all(m.powered == (m.mode == "G1") for m in job.moves))
        self.assertEqual(job.moves[2].line, 13)
        self.assertAlmostEqual(job.moves[-2].end[0], -3.5)
        self.assertFalse(job.moves[-1].powered)

    def test_height_split_and_switches(self):
        moves = mill("M3 S1000\nG1 X2 Z0 F6\nX4 Z1\nG0 X5\nG1 Z.4\nS0\nX6\nS50\nX7\nM5\nX8",
                     power_z=.5)
        self.assertEqual([m.powered for m in moves],
                         [False, True, True, False, False, False, True, False, True, False])
        np.testing.assert_allclose(moves[0].end, [1,0,.5])
        np.testing.assert_allclose(moves[2].end, [3,0,.5])
        self.assertEqual([m.line for m in moves[:4]], [2,2,3,3])

    def test_dwell_units_power_and_implicit_motion(self):
        self.assertFalse(mill("G4 P.25")[0].powered)
        dwell = mill("M3\nG4 P250", dwell_ms=True, power_dwell=True)[0]
        self.assertEqual(dwell.seconds, .25)
        self.assertTrue(dwell.powered)
        self.assertFalse(mill("G4 P1", power_dwell=True, power_z=.5)[0].powered)
        self.assertTrue(mill("G1 X.1 F1")[0].powered)
        self.assertFalse(mill("G1 X.1 F1\nM5")[0].powered)

    def test_retract_substitution_preserves_work_coordinates(self):
        code = "\ufeff%\nO42\nG90 G20\nG28 G91 Z0\nG90\nT1 M06\nG54\nS1000M03\nG0 X1\nG53 G0 Z0\nG1 Z.1 F1\nM5 M30\n%"
        moves = mill(code, retract_z=5)
        np.testing.assert_allclose(moves[0].end, [0,0,5])
        np.testing.assert_allclose(moves[1].end, [25.4,0,5])
        np.testing.assert_allclose(moves[2].end, [25.4,0,2.54])
        self.assertEqual(moves[2].feed, 25.4)
        self.assertFalse(moves[0].powered)
        self.assertEqual(len(mill("G28 G91 Z0\nG90 G0 X1", start=(0,0,8), retract_z=5)),1)

    def test_arc_planes_and_full_circle(self):
        # In G18 the oriented axes are Z,X. In G19 they are Y,Z.
        cases = [("G18 G3 Z-1 X0 K-1 I0 Y2 F5", [0,0,1], [0,2,-1], 0),
                 ("G19 G3 Y-1 Z0 J-1 K0 X2 F5", [0,1,0], [2,-1,0], 2)]
        for code, start, end, axis in cases:
            moves = mill(code, start=start)
            np.testing.assert_allclose(moves[-1].end, end)
            self.assertGreater(moves[0].end[axis], 0)
        self.assertGreater(len(mill("G17 G2 I-1 J0 F5", start=(1,0,1))), 20)

    def test_reject_ambiguous_or_unsafe_commands(self):
        for code in ("G28 G91 Z0", "G53 G0 Z0", "G43 H1 Z.5", "G54 G0 X2\nG55 X3",
                     "T1 M6\nG0 X2\nT2 M6", "G41 D1", "G81 X0 Z-1 R1 F5",
                     "G92 X0", "M0", "M1", "G90 G1 X1 B1 F5", "G1 X1 F5\nG80\nX2",
                     "G18 G2 X1 J1 F10", "G53 G1 Z0 F3", "G0 X1\nM30\nX2"):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, "Line "):
                mill(code)
        for code in ("G28 G91 X0 Z0", "G28 Z0", "G53 G0 X0", "G91 G53 G0 Z0", "G28 G91 Z2"):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, "machine coordinates"):
                mill(code, retract_z=5)

    def test_power_and_timing_round_trip(self):
        cfg = Settings(dialect='mill', domain='jet', power_z=1.1, dwell_ms=True, rapid=400)
        code = "T2 M6\nS800 M3\nM8\nG0 Z1.3\nG1 Z1 F12\nG4 P25\nX-3.25\nG0 Z1.3\nM9\nM5\nM30"
        rows = list(Assembly(cfg, code, {}).run())
        steps = rows[1:-1]
        self.assertGreater(steps[-1]['removed'], 0)
        self.assertTrue(all(r['amps'] == 0 for r in steps if not r['powered']))
        self.assertTrue(all(r['amps'] > 0 for r in steps if r['powered']))
        self.assertAlmostEqual(sum(r['seconds'] for r in steps), steps[-1]['elapsed'])
        self.assertEqual(rows[0]['rapid'], 400)
        replay = [m for m in parse(rows[-1]['code'], cfg.start, cfg.pitch) if m.mode != 'cmd']
        self.assertEqual(len(steps), len(replay))
        for step, m in zip(steps, replay):
            self.assertEqual(step['powered'], m.powered)
            np.testing.assert_allclose(step['end'], m.end, atol=1e-8)
