# tests/engine/geometry/test_gaps.py

"""`topo.geometry.gaps`: every local minimum of the distance below a threshold,
between two boundaries and within one, on shapes built with topo's own API."""

import math
import unittest
from unittest import mock

import topo
from topo.core.geometry import distance, pieces
from topo.core.geometry.measure import FLOAT_NOISE
from topo.core.primitives import BSplineSeg, CircleSeg, LineSeg
from topo.core.primitives.formula import FormulaSeg

G = topo.geometry


def _closed_cubic(ring):
    """Closed clamped cubic spline on the control polygon `ring` (first point
    not repeated): four aligned control points in a row make a straight stretch."""
    points = list(ring) + [ring[0]]
    n = len(points)
    knots = [0.0] * 4 + [float(i) for i in range(1, n - 3)] + [float(n - 3)] * 4
    return BSplineSeg(3, points, knots)


def _hourglass(width):
    """A neck with straight sides `width` apart, a round lobe on the right and
    a sharp tip (a triple control point) on the left."""
    h = width / 2
    return _closed_cubic([
        (0, -h), (0.5, -h), (1, -h), (1.5, -h), (3.5, -5), (9.5, -5), (11.5, 0), (9.5, 5), (3.5, 5),
        (1.5, h), (1, h), (0.5, h), (0, h), (-0.5, h), (-1, h), (-1.5, h),
        (-3.5, 5), (-13.5, 0), (-13.5, 0), (-13.5, 0), (-3.5, -5),
        (-1.5, -h), (-1, -h), (-0.5, -h)])


class TestBetweenTwo(unittest.TestCase):

    def test_corner_facing_a_side(self):
        found = G.gaps(G.rectangle(10, 4), G.rectangle(4, 4, center=(10, 1), angle=45), within=5)
        self.assertEqual(len(found), 1)
        g = found[0]
        self.assertAlmostEqual(g.distance, 10 - 2 * math.sqrt(2) - 5, places=9)
        self.assertAlmostEqual(g.on_a[0], 5.0, places=9)
        self.assertAlmostEqual(g.on_b[0], 10 - 2 * math.sqrt(2), places=9)

    def test_parallel_sides_give_one_gap_halfway(self):
        found = G.gaps(G.rectangle(10, 4), G.rectangle(10, 4, center=(0, 5)), within=2)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0].distance, 1.0, places=9)
        self.assertAlmostEqual(found[0].on_a[0], 0.0, places=6)
        self.assertAlmostEqual(found[0].on_a[1], 2.0, places=9)

    def test_concentric_circles_give_one_gap_at_the_start_of_a(self):
        found = G.gaps(G.circle(5), G.circle(3), within=3)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0].distance, 2.0, places=9)
        self.assertEqual(found[0].t_a, 0.0)

    def test_circles_concentric_but_for_the_rounding(self):
        for x, y in ((0.0, 0.0), (-1018.0, 165.6)):
            for off in (1.1e-13, 1e-12, 1e-9):
                with self.subTest(center=(x, y), off=off):
                    ring = [CircleSeg(center=(x, y), radius=50)]
                    hole = [CircleSeg(center=(x, y + off), radius=5)]
                    self.assertAlmostEqual(G.gap(ring, hole).distance, 45.0, places=6)
                    self.assertEqual(len(G.gaps(ring, hole, within=46)), 1)

    def test_a_crossing_is_a_minimum_at_zero(self):
        found = G.gaps(G.circle(10), G.circle(10, center=(15, 0)), within=1)
        self.assertEqual(len(found), 2)
        self.assertTrue(all(g.distance <= FLOAT_NOISE for g in found))

    def test_beyond_the_threshold_nothing(self):
        self.assertEqual(G.gaps(G.circle(1), G.circle(1, center=(10, 0)), within=7.9), [])
        self.assertEqual(len(G.gaps(G.circle(1), G.circle(1, center=(10, 0)), within=8)), 1)

    def test_an_open_end_facing_a_side(self):
        found = G.gaps(LineSeg((0, 3), (0, 10)), LineSeg((-5, 0), (5, 0)), within=5)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0].distance, 3.0, places=9)
        self.assertEqual((found[0].index_a, found[0].t_a), (0, 0.0))

    def test_where_on_each(self):
        g = G.gaps(G.rectangle(10, 4), G.rectangle(4, 4, center=(10, 1), angle=45), within=5)[0]
        for segs, i, t, at in ((G.rectangle(10, 4), g.index_a, g.t_a, g.on_a),
                               (G.rectangle(4, 4, center=(10, 1), angle=45), g.index_b, g.t_b, g.on_b)):
            p = segs[i].point_at(t)
            self.assertLessEqual(math.dist(p, at), FLOAT_NOISE)


    def test_an_end_and_a_trough_of_one_spline_piece(self):
        # one Bézier span of degree 5 advancing left to right: its trough faces the
        # line, and so does its end, where the curve rises going back
        wave = BSplineSeg(5, [(0, 0), (1, -2), (2, 2), (3, -2), (4, 2), (5, 0)], [0.0] * 6 + [1.0] * 6)
        found = G.gaps(wave, LineSeg((-1, -3), (6, -3)), within=10)
        self.assertEqual(len(found), 2)
        self.assertAlmostEqual(found[1].distance, 3.0, places=9)
        self.assertEqual((found[1].index_a, found[1].t_a), (0, 1.0))

    def test_a_formula_curve(self):
        found = G.gaps(FormulaSeg("t", "sin(t)", 0.0, 4 * math.pi), LineSeg((-1, -2), (14, -2)), within=5)
        self.assertEqual([round(g.distance, 9) for g in found], [1.0, 1.0, 2.0])
        self.assertAlmostEqual(found[0].on_a[0], 3 * math.pi / 2, places=6)
        self.assertAlmostEqual(found[1].on_a[0], 7 * math.pi / 2, places=6)
        self.assertEqual(found[2].on_a, (0.0, 0.0))


    def test_a_flat_wave_hides_no_trough(self):
        # its tangents stay within 6° of the line, yet it has three troughs and
        # its start rises: a piece bends one way only, so each trough is found
        wave = FormulaSeg("t", "0.1*sin(t)", 0.0, 6 * math.pi)
        found = G.gaps(wave, LineSeg((-1, -2), (20, -2)), within=5)
        self.assertEqual([round(g.distance, 9) for g in found], [1.9, 1.9, 1.9, 2.0])
        self.assertEqual([round(g.on_a[0], 6) for g in found[:3]],
                         [round((1.5 + 2 * k) * math.pi, 6) for k in range(3)])


class TestWithinOne(unittest.TestCase):

    def test_a_rectangle_faces_itself_across_both_ways(self):
        found = G.gaps(G.rectangle(10, 4), within=20)
        self.assertEqual([round(g.distance, 9) for g in found], [4.0, 10.0])
        self.assertAlmostEqual(found[0].on_a[0], 0.0, places=6)

    def test_corners_and_joints_are_no_minima(self):
        self.assertEqual(G.gaps(G.rectangle(10, 4), within=3.9), [])
        self.assertEqual(G.gaps(G.regular_polygon(6, 10), within=17), [])

    def test_a_slot_and_its_floor(self):
        u = G.polygon([(0, 0), (10, 0), (10, 10), (5.5, 10), (5.5, 2), (4.5, 2), (4.5, 10), (0, 10)])
        found = G.gaps(u, within=2)
        self.assertEqual([round(g.distance, 9) for g in found], [1.0, 2.0])
        self.assertAlmostEqual(found[0].on_a[1], 6.0, places=6)

    def test_a_circle_or_an_ellipse_has_none(self):
        self.assertEqual(G.gaps(G.circle(5), within=100), [])
        self.assertEqual(G.gaps(G.ellipse(10, 4), within=100), [])

    def test_a_crossing_of_one_ring(self):
        found = G.gaps(G.polygon([(0, 0), (10, 10), (10, 0), (0, 10)]), within=1)
        self.assertEqual(len(found), 1)
        self.assertLessEqual(found[0].distance, FLOAT_NOISE)
        self.assertLessEqual(math.dist(found[0].on_a, (5, 5)), FLOAT_NOISE)

    def test_a_loop_of_one_curve_crosses_once_and_is_no_stretch(self):
        # symmetric about x = 50: it crosses itself at (50, 300/7); the curve
        # near the crossing is at 0 from itself, which is no stretch
        loop = BSplineSeg(3, [(0, 0), (150, 100), (-50, 100), (100, 0)], [0.0] * 4 + [1.0] * 4)
        found = G.gaps([loop], within=1)
        self.assertEqual(len(found), 1)
        self.assertLessEqual(math.dist(found[0].on_a, (50, 300 / 7)), 1e-9)
        self.assertLessEqual(math.dist(found[0].on_b, (50, 300 / 7)), 1e-9)

    def test_the_neck_of_a_spline_and_not_its_tip(self):
        for width in (0.1, 0.5, 1.0):
            found = G.gaps(_hourglass(width), within=2)
            self.assertEqual(len(found), 1, width)
            self.assertAlmostEqual(found[0].distance, width, places=9)
            self.assertAlmostEqual(found[0].on_a[0], 0.0, places=6)

    def test_an_arc_facing_a_line_of_the_same_ring(self):
        # a square whose top side is an arc bent inwards: its lowest point faces the base
        ring = [LineSeg((0, 0), (10, 0)), LineSeg((10, 0), (10, 10)),
                CircleSeg(center=(5, 15), radius=math.sqrt(50), start_angle=-math.pi / 4,
                          end_angle=-3 * math.pi / 4, ccw=False),
                LineSeg((0, 10), (0, 0))]
        found = G.gaps(ring, within=9)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0].distance, 15 - math.sqrt(50), places=9)
        self.assertAlmostEqual(found[0].on_a[0], 5.0, places=6)

    def test_an_arc_round_the_middle_of_a_line_is_a_saddle(self):
        # a D whose arc is centred on its flat side: every arc point is 5 from the
        # middle, but nearer the flat side towards the ends, so no minimum
        d = [LineSeg((0, -5), (0, 5)), CircleSeg(center=(0, 0), radius=5, start_angle=math.pi / 2,
                                                  end_angle=-math.pi / 2, ccw=False)]
        self.assertEqual(G.gaps(d, within=6), [])


class TestCusps(unittest.TestCase):
    """The work a cusp asks for, counted: seconds depend on the machine."""

    def _counted(self, segments, within):
        with mock.patch.object(distance, "_evaluate", wraps=distance._evaluate) as evaluate:
            found = G.gaps(segments, within=within)
        return found, evaluate.call_count

    def test_two_sides_meeting_in_a_tip_do_not_descend_for_ever(self):
        # a cubic whose control point written three times is a tip: near it the value falls as s^6
        ring = [(0, -.25), (.5, -.25), (1, -.25), (1.5, -.25), (3.5, -4), (9.5, -4), (11.5, 0), (9.5, 4),
                (3.5, 4), (1.5, .25), (1, .25), (.5, .25), (0, .25), (-.5, .25), (-1, .25), (-1.5, .25),
                (-3.5, 4)] + [(-13.5, 0)] * 3 + [(-3.5, -4), (-1.5, -.25), (-1, -.25), (-.5, -.25)]
        points = ring + ring[:3]
        curve = BSplineSeg(degree=3, control_points=points, knots=[float(i) for i in range(len(points) + 4)])
        found, evaluations = self._counted(curve, 2)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0].on_a[0], 0.0, places=6)
        self.assertLess(evaluations, 20_000)

    def test_a_cusped_formula_is_cut_in_few_pieces(self):
        # 15 and 9, the pen on the rim: five cusps, five crossings on a circle of radius 3.75
        curve = FormulaSeg("6*cos(t) + 9*cos(2*t/3)", "6*sin(t) - 9*sin(2*t/3)", 0, 6 * math.pi)
        chain = pieces.chains([curve])[0][1]
        self.assertLess(len(pieces.chain_pieces(0, chain).pieces), 400)
        found, evaluations = self._counted(curve, 1e-9)
        self.assertEqual(len(found), 5)
        for g in found:
            self.assertAlmostEqual(math.hypot(*g.on_a), 3.75, places=6)
        self.assertLess(evaluations, 100_000)

    def test_a_crossing_does_not_measure_the_whole_lap(self):
        # at a crossing the chord is 0 and the lap long: no integral to know it is long
        curve = FormulaSeg("6*cos(t) + 7*cos(2*t/3)", "6*sin(t) - 7*sin(2*t/3)", 0, 6 * math.pi)
        with mock.patch.object(pieces, "arc_length", wraps=pieces.arc_length) as integral:
            self.assertEqual(len(G.gaps(curve, within=1e-9)), 10)
        self.assertLess(integral.call_count, 200)


class TestArguments(unittest.TestCase):

    def test_within_must_be_a_finite_number_not_negative(self):
        for bad in (-1, math.inf, math.nan, "1"):
            with self.assertRaises(ValueError):
                G.gaps(G.circle(1), within=bad)

    def test_empty_boundary(self):
        with self.assertRaises(ValueError):
            G.gaps([], within=1)


if __name__ == "__main__":
    unittest.main()
