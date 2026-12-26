"""
test_bezier_pieces.py
---------------------
`bezier_pieces`: any primitive as Bézier curves of degree 1 to 3, exact or
within the tolerance. How far they stray is measured with `hausdorff`.
"""

import math
import unittest

import topo
from topo.primitives import (BSplineSeg, CircleSeg, ClothoidSeg, EllipseSeg, FormulaSeg, HyperbolaSeg, LineSeg,
                             ParabolaSeg)

g = topo.geometry
CLAMPED = [0, 0, 0, 0, 0.5, 1, 1, 1, 1]
POINTS = [(0, 0), (10, 30), (30, -20), (40, 10), (60, 0)]


def _curves(pieces):
    return [seg for piece in pieces for seg in g.bezier(piece)]


class TestExact(unittest.TestCase):

    CASES = {
        "line": (LineSeg((1, 2), (30, -4)), 2, 1),
        "parabola": (ParabolaSeg((0, 0), (0, 5), -20, 13), 3, 1),
        "cubic spline": (BSplineSeg(3, POINTS, CLAMPED), 4, 2),
        "equal weights": (BSplineSeg(3, POINTS, CLAMPED, [2.0] * 5), 4, 2),
        "quadratic spline": (BSplineSeg(2, POINTS, [0, 0, 0, 1, 2, 3, 3, 3]), 3, 3),
        "unclamped": (BSplineSeg(3, POINTS, list(range(9))), 4, 2),
    }

    def test_the_same_curve(self):
        for name, (segment, points, count) in self.CASES.items():
            with self.subTest(name):
                pieces = g.bezier_pieces(segment, tolerance=5)      # the tolerance does not matter
                self.assertEqual([len(p) for p in pieces], [points] * count)
                self.assertLess(g.hausdorff(segment, _curves(pieces), tolerance=1e-4).distance, 1e-9)


class TestWithinTolerance(unittest.TestCase):

    CASES = {
        "circle": g.circle(100)[0],
        "clockwise arc": CircleSeg((5, 5), 30, 1.0, -2.5, ccw=False),
        "thin ellipse": g.ellipse(200, 1, angle=30)[0],
        "hyperbola": HyperbolaSeg((0, 0), (10, 0), 0.7, -2, 2.5),
        "rational spline": BSplineSeg(3, POINTS, CLAMPED, [1, 5, 0.3, 2, 1]),
        "degree 5": g.blend((0, 0), (1, 0), (10, 10), (0, 1), continuity=2)[0],
        "clothoid through its inflection": ClothoidSeg((0, 0), 0.3, 50, -90, 120),
        "clothoid backwards": ClothoidSeg((0, 0), 0.3, 50, 120, 10, left=False),
        "involute": g.involute(20, 3)[0],
        "involute mirrored": g.involute(20, 3)[0].mirrored(angle=0.4),
        "wave": FormulaSeg("t", "20 * exp(-t**2 / 8) * sin(k * t)", -6, 6, params={"k": 3}),
        "vertical start": FormulaSeg("t", "10 * sqrt(t)", 0, 10),
        "no bound at the start": FormulaSeg("t", "t**2.5", 0, 10),
    }

    def test_close_and_head_to_tail(self):
        for name, segment in self.CASES.items():
            for tolerance in (0.1, 0.001):
                with self.subTest(name, tolerance=tolerance):
                    pieces = g.bezier_pieces(segment, tolerance=tolerance)
                    self.assertTrue(all(a[-1] == b[0] for a, b in zip(pieces, pieces[1:])))
                    self.assertEqual((pieces[0][0], pieces[-1][-1]), segment.endpoints())
                    stray = g.hausdorff(segment, _curves(pieces), tolerance=tolerance / 5)
                    self.assertLessEqual(stray.distance, tolerance)

    def test_tangent_where_they_meet(self):
        for name in ("circle", "clothoid through its inflection", "involute", "wave", "rational spline"):
            pieces = g.bezier_pieces(self.CASES[name], tolerance=0.01)
            for a, b in zip(pieces, pieces[1:]):
                into = math.atan2(a[-1][1] - a[-2][1], a[-1][0] - a[-2][0])
                out = math.atan2(b[1][1] - b[0][1], b[1][0] - b[0][0])
                self.assertAlmostEqual(math.remainder(out - into, 2 * math.pi), 0, places=6, msg=name)

    def test_a_cubic_formula_is_reproduced(self):
        for formula, params in (("t**3 - 2*t", {}), ("a*t**n - 2*t", {"a": 1, "n": 3})):
            cubic = FormulaSeg("t", formula, -2, 2, params=params)
            pieces = g.bezier_pieces(cubic, tolerance=0.001)
            self.assertEqual(len(pieces), 1)
            self.assertLess(g.hausdorff(cubic, _curves(pieces), tolerance=1e-4).distance, 1e-9)


class TestRefused(unittest.TestCase):

    def test_errors(self):
        for tolerance in (0, -1, math.nan):
            with self.assertRaises(ValueError):
                g.bezier_pieces(LineSeg((0, 0), (1, 0)), tolerance=tolerance)
        with self.assertRaises(TypeError):
            g.bezier_pieces([LineSeg((0, 0), (1, 0))])


if __name__ == "__main__":
    unittest.main()
