from pathlib import Path
import unittest

import numpy as np
from shapely.geometry import LineString

from electrocam.contours import compensate, offset
from electrocam.gcode import parse
from electrocam.physics import Settings
from electrocam.simulation import Assembly


def convert(code, side='inside', **options):
    cfg = Settings(dialect='mill', start=(0, 0, 3), edge_side=side, tip_diameter=1.8,
                   side_overcut=.1, **options)
    return compensate(parse(code, cfg.start, cfg.pitch, milling=cfg), cfg)


class ContourTests(unittest.TestCase):
    def test_inside_outside_independent_of_direction(self):
        box = [(0,0), (8,0), (8,5), (0,5), (0,0)]
        for xy in [box, box[::-1]]:
            for side, start in [('inside', [1,1]), ('outside', [-1,0] if xy[1][0] == 0 else [0,-1])]:
                first, segments = offset(xy, side, 1, .1)
                np.testing.assert_allclose(first, start)
                np.testing.assert_allclose(segments[-1][1], first)
                path = LineString([first, *(p for _, p in segments)])
                self.assertAlmostEqual(path.distance(LineString(box)), 1)
                if side == 'inside':
                    self.assertEqual(path.bounds, (1,1,7,4))
                else:
                    self.assertGreater(len(segments), 12)
                    self.assertEqual(path.bounds, (-1,-1,9,6))

    def test_sample_preview_uses_slot_width_and_adjusted_bounds(self):
        code = (Path(__file__).parents[1]/'electrocam/static/edge-example.nc').read_text()
        cfg = Settings(dialect='mill', edge_side='inside', tip_diameter=1.9, slot_width=2.2)
        job = Assembly(cfg, code, {})
        data = job.preview()
        self.assertAlmostEqual(data['program']['compensation']['overcut'], .15)
        np.testing.assert_allclose(data['edges'][0][0], [-4,-2.5,.65])
        np.testing.assert_allclose(data['program']['bounds'][1], [2.9,1.4,1.5])
        for i in (0,1,-2,-1):
            np.testing.assert_allclose(data['path'][i][0][:2], [-2.9,-1.4])
        self.assertEqual((job.moves[2].line, job.moves[2].feed), (10,10))

    def test_posted_wall_stays_fixed_while_tool_moves_to_other_side(self):
        for side, sign in [('wall_left', -1), ('wall_right', 1)]:
            for vector in ([2.,0.], [-2.,0.], [0.,2.], [0.,-2.], [1.2,1.6]):
                x, y = vector
                code = f'G1 Z1 F2\nG4 P.1\nG1 X{x} Y{y} F9\nG0 Z4'
                moves, edges, _ = convert(code, side)
                np.testing.assert_allclose(edges, [[[0,0,1],[x,y,1]]])
                delta = sign*np.array([-y,x])/2
                expected = np.array([[0,0],[0,0],[0,0],[x,y],[x,y]]) + delta
                np.testing.assert_allclose([m.end[:2] for m in moves], expected)
                self.assertEqual([m.mode for m in moves], ['G0','G1','G4','G1','G0'])

    def test_legacy_tool_side_and_vertical_stack_with_dwell(self):
        for side, y in [('left',1), ('right',-1)]:
            moves, _, report = convert('G1 Z1 F2\nG4 P.1\nX3 F9\nG0 Z4', side, power_z=2)
            self.assertTrue(report['added_approach'])
            np.testing.assert_allclose([m.end for m in moves],
                                       [[0,y,3],[0,y,2],[0,y,1],[0,y,1],[3,y,1],[3,y,4]])
            self.assertEqual([m.powered for m in moves], [False,False,True,False,True,False])

    def test_circles_and_repeated_depth_passes(self):
        moves, edges, _ = convert('G0 X3\nG1 Z2 F3\nG2 I-3 J0\nG1 Z1\nG3 I-3 J0\nG0 Z4')
        self.assertEqual(len(edges), 2)
        for move in moves:
            self.assertAlmostEqual(np.linalg.norm(move.end[:2]), 2, delta=.01)

    def test_invalid_geometry_and_ambiguous_inputs(self):
        for code in ['G1 X5 F1', 'G1 X5 Z1 F1', 'G1 Z2 F1',
                     'G1 X1 F1\nY6\nX0\nY0', 'G1 X5 Y5 F1\nX0\nX5 Y0\nX0',
                     'G1 Z2 F1\nG0 X5\nG1 X9\nY4\nX5\nY0']:
            with self.subTest(code=code), self.assertRaises(ValueError):
                convert(code)
        for params in [{}, {'slot_width':1}, {'side_overcut':-.1},
                       {'slot_width':2.2, 'side_overcut':.1}]:
            with self.assertRaises(ValueError):
                Settings(dialect='mill', edge_side='inside', tip_diameter=2, **params)

    def test_simulate_and_replay_adjusted_edge(self):
        cfg = Settings(dialect='mill', domain='jet', edge_side='left',
                       tip_diameter=1.9, side_overcut=.15)
        rows = list(Assembly(cfg, 'G0 Y-2.6\nG1 X-3.25 F10\nG0 Z1.4', {}).run())
        self.assertGreater(rows[-2]['removed'], 0)
        replay = [m for m in parse(rows[-1]['code'], cfg.start, cfg.pitch) if m.mode != 'cmd']
        np.testing.assert_allclose(replay[-1].end, [-3.25,-1.5,1.4])
        self.assertFalse(replay[-1].powered)
