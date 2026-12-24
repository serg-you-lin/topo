"""
tests/engine/geometry/test_recognize.py

`topo.geometry.recognize`: which line or conic a primitive is. Curves with known
numbers go in as splines and the numbers come back; a curve of no family stays
unnamed.
"""

import math
import os
import random
import tempfile
import unittest

import topo
import topo_dxf
from topo.core.geometry.nearest import nearest_on
from topo.core.geometry.spline_fit import approximate_bspline
from topo.model import OpenCurve
from topo.primitives import (BSplineSeg, CircleSeg, ClothoidSeg, EllipseSeg, FormulaSeg, HyperbolaSeg, InvoluteSeg,
                             LineSeg, ParabolaSeg)
from topo.precision import SAME_POINT

recognize = topo.geometry.recognize


def as_cubic(seg, tolerance=1e-5):
    """The cubic spline within `tolerance` of `seg`: what a CAD writes when it has no such curve."""
    t0, t1 = seg.t_range
    control, knots = approximate_bspline([seg.point_at(t0 + (t1 - t0) * k / 400) for k in range(401)], 3, tolerance)
    return BSplineSeg(degree=3, control_points=control, knots=knots)


def samples(seg, n=40):
    t0, t1 = seg.t_range
    return [seg.point_at(t0 + (t1 - t0) * k / n) for k in range(n + 1)]


KNOWN = {
    "line": LineSeg(start=(0, 0), end=(40, 7)),
    "circle": CircleSeg(center=(5, 3), radius=20, start_angle=0.3, end_angle=2.5),
    "parabola": ParabolaSeg((10, 5), (13, 9), -20, 25),
    "ellipse": EllipseSeg(center=(3, -2), major_axis=(28, 3), ratio=0.4, start_param=0.3, end_param=2.5),
    "hyperbola": HyperbolaSeg((4, 2), (20, 5), 0.6, -1, 1.1),
}


class TestRecognize(unittest.TestCase):

    def assertNear(self, p, q, delta):
        self.assertLess(math.dist(p, q), delta)

    def test_every_family_from_its_own_curve_and_from_a_cubic(self):
        for family, curve in KNOWN.items():
            for form in (curve, curve.reversed(), as_cubic(curve)):
                with self.subTest(family, form=type(form).__name__):
                    found = recognize(form)
                    self.assertEqual((found.family, type(found.segment)), (family, type(curve)))
                    self.assertLessEqual(found.deviation, SAME_POINT)
                    for a, b in zip(found.segment.endpoints(), form.endpoints()):
                        self.assertNear(a, b, SAME_POINT)
                    # each lies on the other, not only the one asked about
                    self.assertLessEqual(max(math.dist(p, nearest_on(form, p)[1]) for p in samples(found.segment)), SAME_POINT)

    def test_the_numbers_come_back_from_a_dxf(self):
        for family in ("parabola", "hyperbola"):
            curve = KNOWN[family]
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "curve.dxf")
                topo_dxf.to_dxf(topo.Result([], loose=[OpenCurve(role="curve", segments=[curve])])).saveas(path)
                read, = topo_dxf.load_dxf(path).edges
            self.assertIsInstance(read.segment, BSplineSeg)
            found = recognize(read.segment).segment
            self.assertIs(type(found), type(curve))
            if family == "parabola":
                self.assertNear(found.vertex, curve.vertex, 1e-7)
                self.assertNear(found.focus, curve.focus, 1e-7)
            else:
                self.assertNear(found.center, curve.center, 1e-7)
                self.assertNear(found.major_axis, curve.major_axis, 1e-7)
                self.assertAlmostEqual(found.ratio, curve.ratio, places=7)

    def test_random_parabolas_anywhere(self):
        rng = random.Random(7)
        for _ in range(25):
            vertex, angle, f = (rng.uniform(-2000, 2000), rng.uniform(-2000, 2000)), rng.uniform(0, 2 * math.pi), rng.uniform(1, 40)
            start = rng.uniform(-4, 1) * f
            curve = ParabolaSeg(vertex, (vertex[0] + f * math.cos(angle), vertex[1] + f * math.sin(angle)),
                                start, start + rng.uniform(4, 8) * f)
            found = recognize(curve.to_bspline())
            self.assertEqual(found.family, "parabola", curve)
            self.assertNear(found.segment.vertex, curve.vertex, 1e-5)
            self.assertNear(found.segment.focus, curve.focus, 1e-5)

    def test_a_curve_of_no_family(self):
        for curve in (ClothoidSeg((0, 0), 0, 30, 5, 45), InvoluteSeg((0, 0), 0, 20, 0.3, 1.5), FormulaSeg("t", "3*sin(t/8)", 0, 40)):
            self.assertIsNone(recognize(curve))
            self.assertIsNone(recognize(curve.to_bspline()))
        self.assertIsNone(recognize(BSplineSeg(3, [(0, 0), (10, 12), (30, -15), (50, 0)], [0, 0, 0, 0, 1, 1, 1, 1])))

    def test_a_parabola_off_by_more_than_the_tolerance(self):
        spline = as_cubic(KNOWN["parabola"])
        points = list(spline.control_points)
        middle = len(points) // 2
        points[middle] = (points[middle][0] + 0.05, points[middle][1])
        bent = BSplineSeg(3, points, spline.knots)
        self.assertNotEqual(getattr(recognize(bent), "family", None), "parabola")
        found = recognize(bent, tolerance=0.05)
        self.assertEqual(found.family, "parabola")
        self.assertGreater(found.deviation, SAME_POINT)

    def test_the_simpler_family_wins(self):
        # a short stretch of a parabola is an arc within the tolerance, a longer one is not
        self.assertEqual(recognize(ParabolaSeg((0, 0), (0, 5), 2, 3)).family, "circle")
        self.assertEqual(recognize(ParabolaSeg((0, 0), (0, 5), 2, 12)).family, "parabola")
        self.assertEqual(recognize(EllipseSeg(center=(0, 0), major_axis=(10, 0), ratio=1.0, start_param=0, end_param=2)).family, "circle")
        self.assertEqual(recognize(CircleSeg(center=(0, 0), radius=1e6, start_angle=0, end_angle=1e-5)).family, "line")

    def test_closed_curves(self):
        circle = CircleSeg(center=(0, 0), radius=5)
        self.assertEqual(recognize(circle).segment, circle)
        ellipse = EllipseSeg(center=(1, 2), major_axis=(9, 0), ratio=0.5, start_param=0, end_param=2 * math.pi)
        self.assertEqual(recognize(as_cubic(ellipse)).family, "ellipse")

    def test_the_question_changes_nothing(self):
        spline = as_cubic(KNOWN["parabola"])
        before = (list(spline.control_points), list(spline.knots))
        recognize(spline)
        self.assertEqual(before, (spline.control_points, spline.knots))

    def test_tolerance_must_be_positive(self):
        for bad in (0, -1, math.inf, math.nan):
            with self.assertRaises(ValueError):
                recognize(KNOWN["line"], tolerance=bad)


if __name__ == "__main__":
    unittest.main()
