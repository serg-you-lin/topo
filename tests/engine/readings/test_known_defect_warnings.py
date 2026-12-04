"""
tests/engine/readings/test_known_defect_warnings.py
---------------------------------------------
The two known defects of the reading that `heal()` reports with a warning: a
spline that crosses itself, the node of a closed curve lying on another
closed curve. A clean drawing gives none.
"""

import math
import unittest

import topo
from topo.primitives import BSplineSeg


def _spline(points: list) -> BSplineSeg:
    # degree-1 spline: a polyline as a single curve
    n = len(points)
    return BSplineSeg(1, list(points), [0.0] + [float(i) for i in range(n)] + [float(n - 1)])


def _ngon(cx: float, cy: float, r: float, start: float = 0.0) -> list:
    pts = [(cx + r * math.cos(start + 2 * math.pi * k / 24), cy + r * math.sin(start + 2 * math.pi * k / 24))
           for k in range(24)]
    return pts + [pts[0]]


def _closed_cubic(overshoot: float) -> BSplineSeg:
    # clamped cubic on 12 points of a circle, its end past its start along the tangent
    pts = [(50 * math.cos(math.pi * k / 6), 50 * math.sin(math.pi * k / 6)) for k in range(12)]
    pts.append((pts[0][0], pts[0][1] + overshoot))
    inner = [float(i) for i in range(1, len(pts) - 3)]
    return BSplineSeg(3, pts, [0.0] * 4 + inner + [float(len(pts) - 3)] * 4)


def _codes(segments: list) -> dict:
    network = topo.heal(topo.load_segments(segments))
    return {w.code: w for w in network.warnings}


class TestKnownDefectWarnings(unittest.TestCase):

    def test_a_spline_crossing_itself(self):
        found = _codes([_spline([(0, 0), (100, 0), (100, 100), (0, 100), (20, -10), (10, -10), (0, 0)])])
        self.assertIn("self-crossing", found)
        (x, y), = found["self-crossing"].points
        self.assertAlmostEqual(x, 200 / 11, places=3)
        self.assertAlmostEqual(y, 0.0, places=3)

    def test_a_loop_inside_one_bezier_piece(self):
        # symmetric about x = 50: it crosses itself at (50, 300/7), on the curve
        found = _codes([BSplineSeg(3, [(0, 0), (150, 100), (-50, 100), (100, 0)], [0.0] * 4 + [1.0] * 4)])
        self.assertIn("self-crossing", found)
        (x, y), = found["self-crossing"].points
        self.assertAlmostEqual(x, 50.0, places=5)
        self.assertAlmostEqual(y, 300 / 7, places=5)

    def test_the_joint_of_a_closed_spline_is_not_a_crossing(self):
        # the end lands 1e-10 past the start, along the tangent: float noise
        # of a closed curve, not a second pass over the same point
        self.assertNotIn("self-crossing", _codes([_closed_cubic(1e-10)]))

    def test_a_corner_through_a_vanishing_side_is_not_a_crossing(self):
        # the side between the two long ones is 1e-11 long: they meet at the
        # corner, one point of the curve
        found = _codes([_spline([(0, 0), (100, 0), (100, 1e-11), (50, -50)])])
        self.assertNotIn("self-crossing", found)

    def test_the_node_of_a_closed_curve_on_another(self):
        found = _codes([_spline(_ngon(0, 0, 50)), _spline(_ngon(90, 0, 40, math.pi))])
        self.assertIn("closed-touch", found)
        self.assertTrue(all(math.dist(p, (50, 0)) < 1e-6 for p in found["closed-touch"].points))

    def test_every_reading_copies_the_warning(self):
        network = topo.heal(topo.load_segments([_spline(_ngon(0, 0, 50)), _spline(_ngon(90, 0, 40, math.pi))]))
        for reading in ("faces", "outlines"):
            with self.subTest(reading=reading):
                self.assertIn("closed-touch", {w.code for w in getattr(network, reading)().warnings})

    def test_a_clean_drawing_does_not_warn(self):
        found = _codes(topo.geometry.rectangle(200, 100) + topo.geometry.circle(10))
        self.assertNotIn("self-crossing", found)
        self.assertNotIn("closed-touch", found)


if __name__ == "__main__":
    unittest.main()
