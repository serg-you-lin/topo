"""
tests/engine/geometry/test_recognize.py

`topo.geometry.recognize`: which line, conic, involute or clothoid a
primitive is; `fit_involute`, `fit_clothoid`: the one nearest a curve. Curves with known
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

recognize, fit_involute, fit_clothoid = topo.geometry.recognize, topo.geometry.fit_involute, topo.geometry.fit_clothoid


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
        for curve in (FormulaSeg("t", "3*sin(t/8)", 0, 40),):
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


BASE = 20 * math.cos(math.radians(20))      # pitch radius 20, pressure angle 20 degrees
CENTER = (100.0, 50.0)


def unwound(radius, base=BASE):
    """The parameter at which the involute is `radius` from the centre."""
    return math.sqrt((radius / base) ** 2 - 1)


class TestInvolute(unittest.TestCase):

    def stretch(self, start=19.0, end=22.0, base=BASE, **kw):
        return InvoluteSeg(CENTER, 2.9, base, unwound(start, base), unwound(end, base), **kw)

    def assertSame(self, found, curve, delta=1e-7):
        self.assertAlmostEqual(found.segment.base_radius, curve.base_radius, delta=delta)
        self.assertLess(math.dist(found.segment.center, curve.center), delta)
        self.assertEqual(found.segment.left, curve.left)
        for a, b in zip(found.segment.endpoints(), curve.endpoints()):
            self.assertLess(math.dist(a, b), delta)

    def test_both_hands_both_ways(self):
        for left in (True, False):
            curve = self.stretch(left=left)
            for form in (curve, curve.reversed()):
                found = fit_involute(form)
                self.assertSame(found, form)
                self.assertLess(found.deviation, 1e-9)

    def test_from_the_cusp(self):
        curve = InvoluteSeg(CENTER, 0.3, BASE, 0, unwound(22))
        for form in (curve, curve.reversed()):
            self.assertSame(fit_involute(form), form)
            self.assertSame(fit_involute(form, center=CENTER), form)

    def test_the_known_centre_holds_the_radius(self):
        spline = as_cubic(self.stretch(20.5), 1e-3)
        free, fixed = fit_involute(spline), fit_involute(spline, center=CENTER)
        self.assertEqual(fixed.segment.center, CENTER)
        self.assertLess(abs(fixed.segment.base_radius - BASE), 0.0005)
        self.assertGreater(abs(free.segment.base_radius - BASE), 0.01)

    def test_in_pieces_and_as_strokes(self):
        curve = self.stretch()
        s0, s1 = curve.start_param, curve.end_param
        middle = (s0 + s1) / 2
        pieces = [InvoluteSeg(CENTER, 2.9, BASE, s0, middle), InvoluteSeg(CENTER, 2.9, BASE, middle, s1)]
        self.assertSame(fit_involute(pieces), curve)
        points = samples(curve, 60)
        strokes = fit_involute([LineSeg(start=a, end=b) for a, b in zip(points, points[1:])], center=CENTER)
        self.assertAlmostEqual(strokes.segment.base_radius, BASE, delta=0.001)

    def test_a_wrong_one_shows(self):
        curve = self.stretch()
        start, middle, end = (curve.point_at(curve.t_range[1] * f) for f in (0, 0.5, 1))
        arc = topo.geometry.arc_through(start, middle, end)
        self.assertGreater(fit_involute(arc, center=CENTER).deviation, 0.01)
        # another pressure angle is a true involute, of another base circle
        other = fit_involute(self.stretch(20, 22, base=20 * math.cos(math.radians(14.5))), center=CENTER)
        self.assertLess(other.deviation, 1e-9)
        self.assertGreater(other.segment.base_radius - BASE, 0.5)

    def test_random_ones_far_from_the_origin(self):
        rng = random.Random(3)
        for _ in range(60):
            start = rng.uniform(0, 1)
            curve = InvoluteSeg((rng.uniform(-2000, 2000), rng.uniform(-2000, 2000)), rng.uniform(-3, 3), rng.uniform(2, 300),
                                start, start + rng.uniform(0.2, 2), left=rng.random() < 0.5)
            self.assertSame(fit_involute(curve), curve, delta=1e-6)

    def test_nothing_to_fit(self):
        for curve in (LineSeg(start=(0, 0), end=(9, 1)), CircleSeg(center=(1, 2), radius=9), FormulaSeg("t", "3*sin(t/8)", 0, 40),
                      CircleSeg(center=(1, 2), radius=9, start_angle=0, end_angle=2), InvoluteSeg((0, 0), 0, 20, -0.5, 0.8)):
            self.assertIsNone(fit_involute(curve), curve)

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            fit_involute([])
        with self.assertRaises(ValueError):
            fit_involute([LineSeg(start=(0, 0), end=(1, 0)), LineSeg(start=(2, 0), end=(3, 1))])

    def test_recognize_names_a_long_one(self):
        curve = InvoluteSeg((0, 0), 0, 20, 0.3, 1.5)
        for form in (curve, as_cubic(curve)):
            self.assertEqual(recognize(form).family, "involute")
        self.assertNotEqual(recognize(self.stretch()).family, "involute")      # 3 mm: a simpler one is as near


class TestClothoid(unittest.TestCase):

    def assertSame(self, found, curve, delta=1e-7):
        self.assertAlmostEqual(found.segment.a, curve.a, delta=delta)
        self.assertLess(math.dist(found.segment.origin, curve.origin), delta)
        for a, b in zip(found.segment.endpoints(), curve.endpoints()):
            self.assertLess(math.dist(a, b), delta)

    def test_both_hands_both_ways(self):
        for left in (True, False):
            curve = ClothoidSeg((100, 50), 2.9, 30, 5, 45, left=left)
            for form in (curve, curve.reversed()):
                found = fit_clothoid(form)
                self.assertSame(found, form)
                self.assertEqual(found.segment.left, left)
                self.assertAlmostEqual(found.segment.start_param, form.start_param)
                self.assertAlmostEqual(found.segment.end_param, form.end_param)
                self.assertLess(found.deviation, 1e-9)

    def test_across_the_inflection_and_on_the_other_arm(self):
        self.assertSame(fit_clothoid(ClothoidSeg((100, 50), 1, 30, -20, 40)), ClothoidSeg((100, 50), 1, 30, -20, 40))
        curve = ClothoidSeg((100, 50), 1, 30, -40, -10)
        found = fit_clothoid(curve)
        self.assertSame(found, curve)
        self.assertAlmostEqual(found.segment.start_param, 40)       # the same stretch, named on the arm s > 0

    def test_random_ones_far_from_the_origin(self):
        rng = random.Random(3)
        for _ in range(60):
            a = rng.uniform(1, 500)
            start = rng.uniform(-2, 2) * a
            curve = ClothoidSeg((rng.uniform(-2000, 2000), rng.uniform(-2000, 2000)), rng.uniform(-3, 3), a, start,
                                start + rng.choice((-1, 1)) * rng.uniform(0.3, 4) * a, left=rng.random() < 0.5)
            self.assertSame(fit_clothoid(curve), curve, delta=1e-5)

    def test_a_transition_from_a_dxf(self):
        first, second = topo.geometry.clothoid_corner((0, 0), (1, 0), (0, 1), 10)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "corner.dxf")
            topo_dxf.to_dxf(topo.Result([], loose=[OpenCurve(role="curve", segments=[first])])).saveas(path)
            read, = topo_dxf.load_dxf(path).edges
        self.assertIsInstance(read.segment, BSplineSeg)
        found = fit_clothoid(read.segment)
        self.assertLessEqual(found.deviation, SAME_POINT)
        self.assertAlmostEqual(found.segment.a, first.a, delta=0.01)
        self.assertAlmostEqual(found.segment.start_param, 0, delta=0.01)
        self.assertSame(fit_clothoid(second), second)

    def test_in_pieces_and_as_strokes(self):
        curve = ClothoidSeg((100, 50), 1, 30, 0, 40)
        self.assertSame(fit_clothoid([ClothoidSeg((100, 50), 1, 30, 0, 17), ClothoidSeg((100, 50), 1, 30, 17, 40)]), curve)
        points = samples(curve, 60)
        strokes = fit_clothoid([LineSeg(start=a, end=b) for a, b in zip(points, points[1:])])
        self.assertAlmostEqual(strokes.segment.a, 30, delta=0.01)

    def test_a_wrong_one_shows(self):
        for curve in (InvoluteSeg((0, 0), 0, 20, 0.3, 1.5), ParabolaSeg((0, 0), (0, 5), 2, 40)):
            self.assertGreater(fit_clothoid(curve).deviation, 0.05)

    def test_nothing_to_fit(self):
        for curve in (LineSeg(start=(0, 0), end=(9, 1)), CircleSeg(center=(1, 2), radius=9),
                      CircleSeg(center=(12345.6, 2345), radius=9000, start_angle=0, end_angle=0.1)):
            self.assertIsNone(fit_clothoid(curve), curve)

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            fit_clothoid([])
        with self.assertRaises(ValueError):
            fit_clothoid([LineSeg(start=(0, 0), end=(1, 0)), LineSeg(start=(2, 0), end=(3, 1))])

    def test_recognize_tells_the_two_spirals_apart(self):
        for family, curve in (("clothoid", ClothoidSeg((0, 0), 0, 30, 5, 45)), ("involute", InvoluteSeg((0, 0), 0, 20, 0.3, 1.5))):
            for form in (curve, as_cubic(curve)):
                self.assertEqual(recognize(form).family, family)


class TestPolynomialCoefficients(unittest.TestCase):
    """`polynomial_coefficients`: the inverse of `polynomial`."""

    @staticmethod
    def of(segment):
        return topo.geometry.polynomial_coefficients(segment)

    def assertCoefficients(self, segment, wanted, delta=1e-9):
        got = self.of(segment)
        self.assertIsNotNone(got)
        self.assertEqual(len(got), len(wanted), got)
        for a, b in zip(got, wanted):
            self.assertAlmostEqual(a, b, delta=delta)

    def test_the_inverse_of_polynomial(self):
        rng = random.Random(5)
        for degree in range(8):
            for _ in range(20):
                c = [rng.uniform(1, 5) * rng.choice((-1, 1)) for _ in range(degree + 1)]
                a = rng.uniform(-3, 2)
                (seg,) = topo.geometry.polynomial(c, a, a + rng.uniform(0.5, 3))
                self.assertCoefficients(seg, c, 1e-7)
                self.assertCoefficients(seg.reversed(), c, 1e-7)

    def test_every_primitive_that_is_a_graph(self):
        self.assertCoefficients(LineSeg((0, 1), (4, 9)), (1, 2))
        self.assertCoefficients(LineSeg((5, 3), (0, 3)), (3,))
        # y = 2 + (x - 1)² / 4·f with f = 0.4
        arch = ParabolaSeg((1, 2), (1, 2.4), -4, 3)
        self.assertCoefficients(arch, (2 + 1 / 1.6, -2 / 1.6, 1 / 1.6))
        self.assertCoefficients(arch.to_bspline(), (2 + 1 / 1.6, -2 / 1.6, 1 / 1.6))
        self.assertCoefficients(FormulaSeg("2*t + 1", "t**n - 3", 4, 0, params={"n": 2}), (-2.75, -0.5, 0.25))
        self.assertCoefficients(FormulaSeg("t", "t**5 - t**5 + t", 0, 3), (0, 1))

    def test_inner_knots_do_not_matter_if_the_polynomial_is_one(self):
        # y = x³ written with a knot at 1: each control point is the product of three knots in a row
        knots = [0, 0, 0, 0, 1, 2, 2, 2, 2]
        control = [(sum(knots[i + 1:i + 4]) / 3, math.prod(knots[i + 1:i + 4])) for i in range(5)]
        self.assertCoefficients(BSplineSeg(3, control, knots), (0, 0, 0, 1))
        control[2] = (control[2][0], control[2][1] + 1e-4)
        self.assertIsNone(self.of(BSplineSeg(3, control, knots)))

    def test_not_a_graph(self):
        g = topo.geometry
        (cubic,) = g.polynomial([1, 2, 3, 4], -1, 2)
        for name, segment in {"vertical": LineSeg((1, 0), (1, 5)), "turned": cubic.rotated(0.1),
                              "sideways": g.parabola(10, 8)[0], "circle": g.circle(3)[0],
                              "ellipse": g.ellipse(4, 3)[0], "clothoid": g.clothoid(9, 3)[0],
                              "involute": g.involute(5, 2)[0], "sine": FormulaSeg("t", "sin(t)", 0, 1),
                              "x not even": FormulaSeg("t**2", "t", 0, 1),
                              "weights": BSplineSeg(2, [(0, 0), (1, 3), (2, 0)], [0, 0, 0, 1, 1, 1], weights=[1, 2, 1]),
                              "no knots": BSplineSeg(3, [(0, 0), (1, 1), (2, 0), (3, 3)], [])}.items():
            with self.subTest(name):
                self.assertIsNone(self.of(segment))

    def test_far_from_the_origin_the_graph_still_lies_on_the_curve(self):
        (seg,) = topo.geometry.polynomial([1, 2, 3, 0.4], 1000, 1010)
        c = self.of(seg)
        for t in (0, 0.3, 1):
            x, y = seg.point_at(t)
            self.assertAlmostEqual(sum(k * x ** i for i, k in enumerate(c)), y, delta=1e-5)

    def test_a_power_too_large_is_said(self):
        with self.assertRaises(ValueError):
            self.of(FormulaSeg("t", "t**120", 0, 1))


if __name__ == "__main__":
    unittest.main()
