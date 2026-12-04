"""
tests/engine/geometry/test_intersection_shape.py
-------------------------------------------------
Where two curves meet, said on the curves: an `Intersection` is a point with
its parameter on each curve and how they meet; `overlaps` gives the stretches
two pieces of one line or one circle share; `Gap` says on which primitive and
at which parameter its two points fall.
"""

import math
import pickle
import unittest

import topo
from topo.core.geometry.measure import FLOAT_NOISE
from topo.core.primitives import BSplineSeg, CircleSeg, EllipseSeg, LineSeg

intersections = topo.geometry.intersections
overlaps = topo.geometry.overlaps


def _line(a, b):
    return LineSeg(start=a, end=b)


class TestIntersectionIsAPoint(unittest.TestCase):

    def setUp(self):
        self.p = intersections(_line((0, -1), (10, 1)), _line((0, 1), (10, -1)))[0]

    def test_is_the_tuple_of_its_coordinates(self):
        self.assertIsInstance(self.p, tuple)
        self.assertEqual(self.p, (5.0, 0.0))
        x, y = self.p
        self.assertEqual((x, y), (5.0, 0.0))
        self.assertEqual(math.dist(self.p, (5.0, 3.0)), 3.0)

    def test_survives_pickle_with_its_fields(self):
        q = pickle.loads(pickle.dumps(self.p))
        self.assertIsInstance(q, topo.geometry.Intersection)
        self.assertEqual((q, q.t_a, q.t_b, q.kind), (self.p, self.p.t_a, self.p.t_b, self.p.kind))


class TestParameters(unittest.TestCase):

    def test_parameter_gives_back_the_point_on_both_curves(self):
        spline = BSplineSeg(degree=2, control_points=[(0, -5), (5, 10), (10, -5)], knots=[0, 0, 0, 1, 1, 1])
        arc = CircleSeg(center=(5, 0), radius=3)
        for a, b in [(_line((0, 1), (10, 1)), spline), (spline, arc), (arc, _line((0, 2), (10, 2)))]:
            found = intersections(a, b)
            self.assertTrue(found)
            for p in found:
                with self.subTest(a=type(a).__name__, b=type(b).__name__, p=p):
                    self.assertLess(math.dist(a.point_at(p.t_a), p), 1e-3)
                    self.assertLess(math.dist(b.point_at(p.t_b), p), 1e-3)

    def test_parameter_is_exactly_the_end_at_an_end(self):
        line = _line((0, 0), (10, 0))
        arc = CircleSeg(center=(5, 0), radius=3, start_angle=0, end_angle=math.pi)
        found = sorted(intersections(line, arc))
        self.assertEqual([(p.t_b, p.kind) for p in found], [(math.pi, "end"), (0.0, "end")])
        self.assertEqual([p.t_a for p in found], [0.2, 0.8])


class TestKind(unittest.TestCase):

    def test_crossing(self):
        self.assertEqual(intersections(_line((0, -1), (10, 1)), _line((0, 1), (10, -1)))[0].kind, "crossing")

    def test_line_tangent_to_a_circle(self):
        p, = intersections(_line((0, 3), (10, 3)), CircleSeg(center=(5, 0), radius=3))
        self.assertEqual(p.kind, "tangent")

    def test_circles_tangent_outside(self):
        p, = intersections(CircleSeg(center=(0, 0), radius=2), CircleSeg(center=(5, 0), radius=3))
        self.assertEqual(p.kind, "tangent")

    def test_tangent_is_below_the_angle_derived_from_the_noise(self):
        # the limit: sin θ = 2·FLOAT_NOISE / SAME_POINT = 2e-3
        for sin, kind in [(1e-3, "tangent"), (4e-3, "crossing")]:
            with self.subTest(sin=sin):
                h = 5 * sin / math.sqrt(1 - sin * sin)
                p, = intersections(_line((0, 0), (10, 0)), _line((0, -h), (10, h)))
                self.assertEqual(p.kind, kind)

    def test_end_on_the_middle_of_a_line(self):
        p, = intersections(_line((0, 0), (10, 0)), _line((4, 0), (4, 5)))
        self.assertEqual((p.kind, p.t_a, p.t_b), ("end", 0.4, 0.0))

    def test_end_wins_over_tangent(self):
        # a fillet ending tangent on a straight side
        p, = intersections(_line((0, 0), (10, 0)), CircleSeg(center=(5, 2), radius=2, start_angle=-math.pi / 2, end_angle=0))
        self.assertEqual(p.kind, "end")

    def test_a_full_circle_has_no_ends(self):
        p, = intersections(_line((5, 0), (5, 10)), CircleSeg(center=(0, 0), radius=5))
        self.assertEqual(p.kind, "end")   # the end of the line
        q, = intersections(_line((0, 5), (10, 5)), CircleSeg(center=(5, 0), radius=5))
        self.assertEqual(q.kind, "tangent")   # on the circle's start: still no end


class TestTouchOnOneCarrier(unittest.TestCase):
    """Two pieces of one line or one circle that touch end to end meet in that point."""

    def test_collinear_lines_end_to_end(self):
        p, = intersections(_line((0, 0), (10, 0)), _line((10, 0), (20, 0)))
        self.assertEqual((p, p.t_a, p.t_b, p.kind), ((10.0, 0.0), 1.0, 0.0, "end"))

    def test_arcs_of_one_circle_end_to_end(self):
        a = CircleSeg(center=(0, 0), radius=5, start_angle=0, end_angle=1)
        b = CircleSeg(center=(0, 0), radius=5, start_angle=1, end_angle=2)
        p, = intersections(a, b)
        self.assertLess(math.dist(p, (5 * math.cos(1), 5 * math.sin(1))), FLOAT_NOISE)
        self.assertEqual(p.kind, "end")

    def test_overlapping_lines_still_give_no_point(self):
        self.assertEqual(intersections(_line((0, 0), (10, 0)), _line((5, 0), (15, 0))), [])


class TestOverlaps(unittest.TestCase):

    def test_lines_running_the_other_way(self):
        o, = overlaps(_line((0, 0), (10, 0)), _line((15, 0), (5, 0)))
        self.assertEqual((o.start, o.end, o.t_a, o.t_b), ((5.0, 0.0), (10.0, 0.0), (0.5, 1.0), (1.0, 0.5)))

    def test_touch_end_to_end_is_no_stretch(self):
        self.assertEqual(overlaps(_line((0, 0), (10, 0)), _line((10, 0), (20, 0))), [])

    def test_two_arcs_share_two_stretches(self):
        a = CircleSeg(center=(0, 0), radius=2, start_angle=0, end_angle=4)
        b = CircleSeg(center=(0, 0), radius=2, start_angle=3, end_angle=1)
        found = overlaps(a, b)
        self.assertEqual([tuple(round(t, 12) for t in o.t_a) for o in found], [(0.0, 1.0), (3.0, 4.0)])
        for o in found:
            self.assertLess(math.dist(b.point_at(o.t_b[0]), o.start), FLOAT_NOISE)
            self.assertLess(math.dist(b.point_at(o.t_b[1]), o.end), FLOAT_NOISE)

    def test_stretch_across_the_start_of_a_full_circle(self):
        circle = CircleSeg(center=(0, 0), radius=2)
        arc = CircleSeg(center=(0, 0), radius=2, start_angle=1, end_angle=2, ccw=False)   # all but (1, 2)
        o, = overlaps(circle, arc)
        self.assertAlmostEqual(o.t_a[0], 2.0, places=12)
        self.assertAlmostEqual(o.t_a[1], 1.0, places=12)
        self.assertGreater(o.t_b[0], o.t_b[1])

    def test_whole_circle(self):
        o, = overlaps(CircleSeg(center=(0, 0), radius=2), CircleSeg(center=(0, 0), radius=2, start_angle=3, end_angle=3 + 2 * math.pi))
        self.assertEqual(o.start, o.end)
        self.assertAlmostEqual(o.t_b[0], o.t_b[1], places=9)

    def test_no_stretch_between_a_line_and_a_conic(self):
        self.assertEqual(overlaps(_line((0, 0), (10, 0)), CircleSeg(center=(0, 5), radius=5)), [])
        self.assertEqual(overlaps(_line((0, 0), (10, 0)), EllipseSeg(center=(0, 0), major_axis=(5, 0), ratio=0.5, start_param=0, end_param=2 * math.pi)), [])

    def test_pairs_not_computed_raise(self):
        ellipse = EllipseSeg(center=(0, 0), major_axis=(5, 0), ratio=0.5, start_param=0, end_param=2 * math.pi)
        spline = BSplineSeg(degree=1, control_points=[(0, 0), (10, 0)], knots=[0, 0, 1, 1])
        for a, b in [(ellipse, ellipse), (spline, _line((0, 0), (10, 0)))]:
            with self.subTest(a=type(a).__name__, b=type(b).__name__):
                with self.assertRaises(NotImplementedError):
                    overlaps(a, b)


class TestGapSaysWhere(unittest.TestCase):

    def test_one_primitive_alone(self):
        g = topo.geometry.gap(_line((0, 5), (10, 5)), CircleSeg(center=(5, 0), radius=3))
        self.assertAlmostEqual(g.distance, 2.0, places=12)
        self.assertEqual((g.index_a, g.index_b), (0, 0))
        self.assertAlmostEqual(g.t_a, 0.5, places=12)
        self.assertAlmostEqual(g.t_b, math.pi / 2, places=12)

    def test_index_and_parameter_on_a_contour(self):
        square = topo.geometry.rectangle(10, 10, center=(0, 0))
        g = topo.geometry.gap(square, _line((20, -2), (20, 2)))
        seg = square[g.index_a]
        self.assertLess(math.dist(seg.point_at(g.t_a), g.on_a), FLOAT_NOISE)
        self.assertAlmostEqual(g.distance, 15.0, places=12)


if __name__ == "__main__":
    unittest.main()
