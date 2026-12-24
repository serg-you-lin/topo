"""
tests/engine/geometry/test_build_curves.py
------------------------------------------
The curve constructors of `topo.geometry`: the fillet between two ends, the
graph of a polynomial, the involute, the clothoid, the triangle from the
sides, arcs, Bézier curves, conic arches, rolling circles, spirals, the
superellipse. Micro-cases with the answer in closed form.
"""

import math
import unittest

import topo
from topo.primitives import BSplineSeg, ClothoidSeg, FormulaSeg, HyperbolaSeg, InvoluteSeg, LineSeg, ParabolaSeg

g = topo.geometry
TURN = 2 * math.pi


def _turn(seg, t: float) -> float:
    """Signed curvature from the first and second derivative (numerical on the exact derivative)."""
    h = 1e-5
    (ax, ay), (bx, by) = seg.derivative_at(t - h if t > h else t), seg.derivative_at(t + h)
    span = (t + h) - (t - h if t > h else t)
    dx, dy = seg.derivative_at(t)
    return (dx * (by - ay) - dy * (bx - ax)) / span / math.hypot(dx, dy) ** 3


class TestBlend(unittest.TestCase):

    def _check_ends(self, seg, start, start_dir, end, end_dir):
        t0, t1 = seg.t_range
        self.assertEqual(seg.endpoints(), (start, end))
        for t, d in ((t0, start_dir), (t1, end_dir)):
            dx, dy = seg.derivative_at(t)
            self.assertAlmostEqual(dx * d[1] - dy * d[0], 0.0, delta=1e-12)   # parallela
            self.assertGreater(dx * d[0] + dy * d[1], 0)                       # in the same direction

    def test_two_parallels_in_the_same_direction_an_s(self):
        (seg,) = g.blend((0.0, 0.0), (1.0, 0.0), (10.0, 5.0), (1.0, 0.0))
        self.assertIsInstance(seg, BSplineSeg)
        self.assertEqual(seg.degree, 3)
        self._check_ends(seg, (0.0, 0.0), (1.0, 0.0), (10.0, 5.0), (1.0, 0.0))

    def test_two_parallels_in_opposite_directions_a_u(self):
        (seg,) = g.blend((0.0, 0.0), (1.0, 0.0), (0.0, 5.0), (-1.0, 0.0))
        self._check_ends(seg, (0.0, 0.0), (1.0, 0.0), (0.0, 5.0), (-1.0, 0.0))
        self.assertGreater(seg.point_at(seg.t_range[1] / 2)[0], 0)   # the U leaves towards the lines

    def test_continuity_2_zero_curvature_at_the_ends(self):
        (seg,) = g.blend((0.0, 0.0), (1.0, 0.0), (10.0, 5.0), (1.0, 0.0), continuity=2)
        self.assertEqual(seg.degree, 5)
        self._check_ends(seg, (0.0, 0.0), (1.0, 0.0), (10.0, 5.0), (1.0, 0.0))
        for t in seg.t_range:
            self.assertAlmostEqual(_turn(seg, t), 0.0, delta=1e-4)

    def test_refuses_coincident_ends_and_null_direction(self):
        with self.assertRaises(ValueError):
            g.blend((1.0, 1.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
        with self.assertRaises(ValueError):
            g.blend((0.0, 0.0), (0.0, 0.0), (1.0, 1.0), (0.0, 1.0))


class TestPolynomial(unittest.TestCase):

    def test_the_curve_is_the_graph_of_the_polynomial(self):
        c = [1.0, -2.0, 0.5, 0.25]
        (seg,) = g.polynomial(c, -2.0, 3.0)
        self.assertEqual(seg.degree, 3)
        t0, t1 = seg.t_range
        for k in range(51):
            x, y = seg.point_at(t0 + (t1 - t0) * k / 50)
            self.assertAlmostEqual(y, sum(ci * x ** i for i, ci in enumerate(c)), delta=1e-12)

    def test_degree_one_is_a_line(self):
        self.assertEqual(g.polynomial([3.0, 2.0], 0.0, 4.0), [LineSeg(start=(0.0, 3.0), end=(4.0, 11.0))])
        self.assertEqual(g.polynomial([3.0, 2.0, 0.0], 0.0, 4.0), [LineSeg(start=(0.0, 3.0), end=(4.0, 11.0))])


class TestInvoluteAndClothoid(unittest.TestCase):

    def test_involute_starts_from_the_circle_and_unwinds(self):
        (seg,) = g.involute(10.0, 1.2, center=(5.0, 5.0), angle=90)
        self.assertIsInstance(seg, InvoluteSeg)
        start, _ = seg.endpoints()
        self.assertAlmostEqual(start[0], 5.0, delta=1e-12)
        self.assertAlmostEqual(start[1], 15.0, delta=1e-12)
        self.assertAlmostEqual(topo.geometry.segment_length(seg), 10 * 1.2 ** 2 / 2, delta=1e-12)

    def test_clothoid_final_radius(self):
        (seg,) = g.clothoid(4.0, 7.0, start=(1.0, 2.0), angle=45)
        self.assertIsInstance(seg, ClothoidSeg)
        self.assertEqual(seg.endpoints()[0], (1.0, 2.0))
        self.assertAlmostEqual(1 / seg.curvature_at(7.0), 16 / 7, delta=1e-12)   # a²/length
        dx, dy = seg.derivative_at(0.0)
        self.assertAlmostEqual(math.degrees(math.atan2(dy, dx)), 45.0, delta=1e-12)


def turned(a, b):
    return math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1])


def smooth(corner, direction_in, direction_out, radius=None, *, distance=None):
    return g.blend_corner(corner, direction_in, direction_out, radius, distance=distance, continuity=2)


class TestCornerFamily(unittest.TestCase):
    """The same corner and the same size for every curve."""
    FAMILY = {"arc": g.arc_corner, "cubic": g.blend_corner, "quintic": smooth, "clothoid": g.clothoid_corner}
    CORNER = (700.0, -300.0)

    def corners(self):
        for degrees in (20, 60, 90, -90, 120, 150, -150):
            turn = math.radians(degrees)
            u, v = (3 * math.cos(0.4), 3 * math.sin(0.4)), (math.cos(0.4 + turn), math.sin(0.4 + turn))
            for name, build in self.FAMILY.items():
                with self.subTest(name, degrees=degrees):
                    yield build, u, v, turn

    def test_tangent_to_both_lines_at_one_distance(self):
        for build, u, v, turn in self.corners():
            chain = build(self.CORNER, u, v, distance=12.0)
            start, end = chain[0].endpoints()[0], chain[-1].endpoints()[1]
            unit = math.hypot(*u)
            self.assertLess(math.dist(start, (self.CORNER[0] - 12 * u[0] / unit, self.CORNER[1] - 12 * u[1] / unit)), 1e-9)
            self.assertLess(math.dist(end, (self.CORNER[0] + 12 * v[0], self.CORNER[1] + 12 * v[1])), 1e-9)
            self.assertAlmostEqual(turned(u, chain[0].derivative_at(chain[0].t_range[0])), 0, delta=1e-9)
            self.assertAlmostEqual(turned(v, chain[-1].derivative_at(chain[-1].t_range[1])), 0, delta=1e-9)

    def test_the_smallest_radius_is_the_one_asked(self):
        for build, u, v, turn in self.corners():
            smallest, total = math.inf, 0.0
            for seg in build(self.CORNER, u, v, 10.0):
                t0, t1 = seg.t_range
                walk = [t0 + (t1 - t0) * k / 1000 for k in range(1001)]
                points, tangents = [seg.point_at(t) for t in walk], [seg.derivative_at(t) for t in walk]
                for p, q, a, b in zip(points, points[1:], tangents, tangents[1:]):
                    turn_here = turned(a, b)
                    total += turn_here
                    if abs(turn_here) > 1e-9:
                        smallest = min(smallest, math.dist(p, q) / abs(turn_here))
            self.assertAlmostEqual(smallest, 10.0, delta=0.02)
            self.assertAlmostEqual(total, turn, delta=1e-6)         # it turns as the corner does, once

    def test_radius_and_distance_are_the_same_curve(self):
        for build, u, v, turn in self.corners():
            by_radius = build(self.CORNER, u, v, 10.0)
            by_distance = build(self.CORNER, u, v, distance=math.dist(by_radius[0].endpoints()[0], self.CORNER))
            for a, b in zip(by_radius, by_distance):
                for p, q in zip(a.endpoints(), b.endpoints()):
                    self.assertLess(math.dist(p, q), 1e-9)

    def test_an_arc_of_the_radius_asked(self):
        (arc,) = g.arc_corner((0, 0), (1, 0), (0, 1), 10)
        self.assertEqual(arc.radius, 10)
        self.assertLess(math.dist(arc.center, (-10, 10)), 1e-12)

    def test_the_quintic_starts_straight(self):
        (seg,) = smooth((0, 0), (1, 0), (0, 1), 10)
        a, b, c = seg.control_points[:3]
        self.assertAlmostEqual(turned((b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])), 0, delta=1e-12)

    def test_bad_arguments(self):
        for name, build in self.FAMILY.items():
            for args, kw in (((), {}), ((10,), {"distance": 5}), ((0,), {}), ((-1,), {}), ((), {"distance": 0}), ((math.nan,), {})):
                with self.subTest(name, args=args, kw=kw), self.assertRaises(ValueError):
                    build((0, 0), (1, 0), (0, 1), *args, **kw)
            for u, v in (((1, 0), (2, 0)), ((1, 0), (-1, 0)), ((0.3, 0.7), (-0.9, -2.1)), ((0, 0), (0, 1))):
                with self.subTest(name, u=u, v=v), self.assertRaises(ValueError):
                    build((0, 0), u, v, 10)


class TestClothoidCorner(unittest.TestCase):

    def _corner(self, deflection_deg: float, radius: float = 40.0):
        d = math.radians(deflection_deg)
        return g.clothoid_corner((0.0, 0.0), (1.0, 0.0), (math.cos(d), math.sin(d)), radius), d

    def test_two_pieces_head_to_tail_and_symmetric(self):
        for deflection in (60.0, -60.0, 20.0, 150.0):
            with self.subTest(deflection=deflection):
                (first, second), d = self._corner(deflection)
                self.assertTrue(all(isinstance(s, ClothoidSeg) for s in (first, second)))
                self.assertAlmostEqual(math.dist(first.endpoints()[1], second.endpoints()[0]), 0.0, delta=1e-12)
                t_in = math.dist(first.endpoints()[0], (0.0, 0.0))
                t_out = math.dist(second.endpoints()[1], (0.0, 0.0))
                self.assertAlmostEqual(t_in, t_out, delta=1e-12)

    def test_leaves_and_joins_the_lines_tangent(self):
        (first, second), d = self._corner(60.0)
        x0, y0 = first.derivative_at(first.t_range[0])
        self.assertAlmostEqual(math.atan2(y0, x0), 0.0, delta=1e-12)
        x1, y1 = second.derivative_at(second.t_range[1])
        self.assertAlmostEqual(math.atan2(y1, x1), d, delta=1e-12)
        # the ends lie on the two lines: on the x axis, and on the ray at angle d
        self.assertAlmostEqual(first.endpoints()[0][1], 0.0, delta=1e-12)
        q = second.endpoints()[1]
        self.assertAlmostEqual(q[0] * math.sin(d) - q[1] * math.cos(d), 0.0, delta=1e-12)

    def test_curvature_zero_at_the_ends_and_linear(self):
        (first, second), d = self._corner(60.0, radius=40.0)
        length = 40.0 * d
        self.assertAlmostEqual(first.curvature_at(0.0), 0.0, delta=1e-15)
        self.assertAlmostEqual(first.curvature_at(length), 1 / 40.0, delta=1e-12)      # the smallest radius is the one asked
        self.assertAlmostEqual(first.curvature_at(length / 2), 1 / 80.0, delta=1e-12)
        self.assertAlmostEqual(abs(second.curvature_at(0.0)), 1 / 40.0, delta=1e-12)

    def test_turns_the_way_the_corner_does(self):
        (left, _), _ = self._corner(60.0)
        (right, _), _ = self._corner(-60.0)
        self.assertGreater(left.curvature_at(10.0), 0)
        self.assertLess(right.curvature_at(10.0), 0)

    def test_parallel_directions_and_bad_arguments_raise(self):
        with self.assertRaises(ValueError):
            g.clothoid_corner((0.0, 0.0), (1.0, 0.0), (2.0, 0.0), 40.0)
        with self.assertRaises(ValueError):
            g.clothoid_corner((0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), 40.0)
        with self.assertRaises(ValueError):
            g.clothoid_corner((0.0, 0.0), (0.0, 0.0), (0.0, 1.0), 40.0)
        with self.assertRaises(ValueError):
            g.clothoid_corner((0.0, 0.0), (1.0, 0.0), (0.0, 1.0), 0.0)


class TestTriangle(unittest.TestCase):

    def test_given_sides(self):
        sides = g.triangle(3.0, 4.0, 5.0, start=(1.0, 1.0), angle=30)
        self.assertEqual([round(topo.geometry.segment_length(s), 12) for s in sides], [3.0, 4.0, 5.0])
        (cluster,) = topo.heal(topo.load_segments(sides)).faces().clusters
        self.assertAlmostEqual(cluster.area, 6.0, delta=1e-12)

    def test_right_triangle_from_the_legs(self):
        sides = g.right_triangle(3.0, 4.0, start=(10.0, 5.0), angle=30)
        self.assertEqual(sides[0].start, (10.0, 5.0))
        self.assertEqual([round(topo.geometry.segment_length(s), 12) for s in sides], [3.0, 5.0, 4.0])
        # right angle at start: the two legs perpendicular
        (ax, ay), (bx, by) = sides[0].end, sides[2].start
        self.assertAlmostEqual((ax - 10) * (bx - 10) + (ay - 5) * (by - 5), 0.0, delta=1e-12)
        (cluster,) = topo.heal(topo.load_segments(sides)).faces().clusters
        self.assertAlmostEqual(cluster.area, 6.0, delta=1e-12)

    def test_sides_that_do_not_close_refused(self):
        with self.assertRaises(ValueError):
            g.triangle(1.0, 2.0, 3.0)


class TestRoundedRectangle(unittest.TestCase):

    def test_ring_with_the_area_in_closed_form(self):
        sides = g.rounded_rectangle(60.0, 30.0, 5.0, center=(3.0, 4.0), angle=20)
        for a, b in zip(sides, sides[1:] + sides[:1]):
            self.assertAlmostEqual(math.dist(a.endpoints()[1], b.endpoints()[0]), 0.0, delta=1e-12)
        (cluster,) = topo.heal(topo.load_segments(sides)).faces().clusters
        self.assertAlmostEqual(cluster.area, 60 * 30 - (4 - math.pi) * 25, delta=1e-6)

    def test_refuses_a_radius_that_leaves_no_side(self):
        for radius in (0.0, -1.0, 2.5, 3.0):
            with self.subTest(radius=radius), self.assertRaises(ValueError):
                g.rounded_rectangle(10.0, 5.0, radius)


class TestSuperellipse(unittest.TestCase):

    def _on(self, segments, length, width, n):
        for seg in segments:
            for k in range(21):
                x, y = seg.point_at(seg.t_range[1] * k / 20)
                self.assertAlmostEqual(abs(2 * x / length) ** n + abs(2 * y / width) ** n, 1.0, delta=1e-11)

    def test_on_its_equation_and_the_area_in_closed_form(self):
        for n in (2.01, 2.5, 4.0, 10.0, 200.0):
            with self.subTest(n=n):
                pieces = g.superellipse(80.0, 50.0, n)
                self._on(pieces, 80.0, 50.0, n)
                (cluster,) = topo.heal(topo.load_segments(pieces)).faces().clusters
                area = 80 * 50 * math.exp(2 * math.lgamma(1 + 1 / n) - math.lgamma(1 + 2 / n))
                self.assertAlmostEqual(cluster.area, area, delta=1e-8)

    def test_a_ring_tangent_at_every_joint(self):
        pieces = g.superellipse(30.0, 50.0, 3.0, center=(5.0, -2.0), angle=25)
        for a, b in zip(pieces, pieces[1:] + pieces[:1]):
            self.assertAlmostEqual(math.dist(a.endpoints()[1], b.endpoints()[0]), 0.0, delta=1e-12)
            (ax, ay), (bx, by) = a.derivative_at(a.t_range[1]), b.derivative_at(0.0)
            self.assertAlmostEqual(math.atan2(ax * by - ay * bx, ax * bx + ay * by), 0.0, delta=1e-12)
        a = math.radians(25)
        first = pieces[0].endpoints()[0]
        self.assertAlmostEqual(math.dist(first, (5 + 15 * math.cos(a), -2 + 15 * math.sin(a))), 0.0, delta=1e-12)

    def test_refused(self):
        for length, width, exponent in ((0.0, 1.0, 3.0), (1.0, 1.0, 2.0), (1.0, 1.0, 1.0), (1.0, 1.0, math.inf),
                                        (10.0, 10.0, 1e9)):
            with self.subTest(exponent=exponent), self.assertRaises(ValueError):
                g.superellipse(length, width, exponent)


class TestArcs(unittest.TestCase):

    def test_through_three_points_on_either_side_and_past_half_a_turn(self):
        for middle in ((12.0, 14.0), (12.0, -14.0), (20.0, 90.0), (-15.0, 3.0)):
            with self.subTest(middle=middle):
                (arc,) = g.arc_through((0.0, 0.0), middle, (40.0, 0.0))
                start, end = arc.endpoints()
                self.assertAlmostEqual(math.dist(start, (0.0, 0.0)), 0.0, delta=1e-12)
                self.assertAlmostEqual(math.dist(end, (40.0, 0.0)), 0.0, delta=1e-12)
                self.assertAlmostEqual(math.dist(g.nearest_point([arc], middle), middle), 0.0, delta=1e-12)

    def test_through_refuses_aligned_or_coincident_points(self):
        for points in (((0, 0), (0.1, 0.1), (0.3, 0.3)), ((0, 0), (3, 3), (1, 1)), ((0, 0), (1, 1), (0, 0)),
                       ((0, 0), (0, 0), (1, 0))):
            with self.subTest(points=points), self.assertRaises(ValueError):
                g.arc_through(*points)

    def test_bulge_is_the_height_over_half_the_chord(self):
        for bulge, top in ((0.5, (20.0, -10.0)), (-0.5, (20.0, 10.0)), (1.0, (20.0, -20.0)), (2.0, (20.0, -40.0))):
            with self.subTest(bulge=bulge):
                (arc,) = g.arc_from_bulge((0.0, 0.0), (40.0, 0.0), bulge)
                self.assertAlmostEqual(math.dist(arc.point_at(arc.t_range[1] / 2), top), 0.0, delta=1e-12)
                self.assertEqual(arc.ccw, bulge > 0)

    def test_bulge_refuses_what_is_no_arc(self):
        for end, bulge in (((1, 0), 0.0), ((0, 0), 1.0), ((1, 0), math.inf), ((1, 0), math.nan)):
            with self.subTest(end=end, bulge=bulge), self.assertRaises(ValueError):
                g.arc_from_bulge((0, 0), end, bulge)


class TestBezierAndConics(unittest.TestCase):

    def test_bezier_is_the_bernstein_sum(self):
        control = [(0.0, 0.0), (10.0, 30.0), (30.0, -20.0), (40.0, 10.0)]
        (seg,) = g.bezier(control)
        self.assertEqual(seg.degree, 3)
        for k in range(11):
            u = k / 10
            b = [math.comb(3, i) * u ** i * (1 - u) ** (3 - i) for i in range(4)]
            expected = tuple(sum(w * p[axis] for w, p in zip(b, control)) for axis in (0, 1))
            self.assertAlmostEqual(math.dist(seg.point_at(u), expected), 0.0, delta=1e-12)

    def test_bezier_on_two_points_is_a_line(self):
        self.assertEqual(g.bezier([(0.0, 0.0), (4.0, 1.0)]), [LineSeg(start=(0.0, 0.0), end=(4.0, 1.0))])

    def test_bezier_refuses_too_few_points(self):
        for control in ([], [(0, 0)], [(1, 1)] * 3):
            with self.subTest(control=control), self.assertRaises(ValueError):
                g.bezier(control)

    def test_arches_have_the_measures_asked(self):
        # at 90 degrees the axis goes up: the opening is at y = 2 + 25, from x = 1 - 20 to 1 + 20
        for (seg,), kind in ((g.parabola(25.0, 40.0, vertex=(1.0, 2.0), angle=90), ParabolaSeg),
                             (g.hyperbola(25.0, 40.0, 6.0, vertex=(1.0, 2.0), angle=90), HyperbolaSeg)):
            with self.subTest(kind=kind):
                self.assertIsInstance(seg, kind)
                start, end = seg.endpoints()
                self.assertAlmostEqual(math.dist(start, (21.0, 27.0)), 0.0, delta=1e-12)
                self.assertAlmostEqual(math.dist(end, (-19.0, 27.0)), 0.0, delta=1e-12)
                self.assertAlmostEqual(math.dist(seg.point_at(seg.t_range[1] / 2), (1.0, 2.0)), 0.0, delta=1e-12)

    def test_hyperbola_tends_to_the_parabola(self):
        (flat,), (limit,) = g.hyperbola(10.0, 40.0, 1e6), g.parabola(10.0, 40.0)
        for k in range(9):
            p = flat.point_at(flat.t_range[1] * k / 8)
            self.assertAlmostEqual(math.dist(g.nearest_point([limit], p), p), 0.0, delta=1e-4)

    def test_measures_not_positive_refused(self):
        for build, measures in ((g.parabola, (0.0, 1.0)), (g.parabola, (1.0, -1.0)), (g.hyperbola, (1.0, 1.0, 0.0)),
                                (g.hyperbola, (math.nan, 1.0, 1.0))):
            with self.subTest(build=build.__name__, measures=measures), self.assertRaises(ValueError):
                build(*measures)


class TestRollingCirclesAndSpirals(unittest.TestCase):

    def test_lengths_in_closed_form(self):
        k = math.log(2.0) / TURN
        cases = {
            "cycloid, 8r an arch": (g.trochoid(6.0, 6.0, 2 * TURN), 96.0),
            "epicycloid, 8(R + r)": (g.epitrochoid(12.0, 4.0, 4.0, TURN), 128.0),
            "deltoid, 16r": (g.hypotrochoid(15.0, 5.0, 5.0, TURN), 80.0),
            "archimedean": (g.archimedean_spiral(TURN, 10.0), (10 * math.sqrt(101) + math.asinh(10)) / 2),
            "logarithmic": (g.logarithmic_spiral(5.0, 2.0, 2 * TURN), 5 * math.sqrt(1 + k * k) / k * 3),
        }
        for name, ((seg,), length) in cases.items():
            with self.subTest(name):
                self.assertIsInstance(seg, FormulaSeg)
                self.assertAlmostEqual(g.segment_length(seg), length, delta=1e-8)

    def test_trochoid_rolls_on_the_line_asked(self):
        # the line goes up from (1, 2), the circle on its left; at the contact the point is 3 beyond the line
        (seg,) = g.trochoid(4.0, 7.0, TURN, origin=(1.0, 2.0), angle=90)
        self.assertAlmostEqual(math.dist(seg.endpoints()[0], (4.0, 2.0)), 0.0, delta=1e-12)
        self.assertAlmostEqual(math.dist(seg.endpoints()[1], (4.0, 2.0 + 4 * TURN)), 0.0, delta=1e-12)

    def test_around_a_centre_starts_at_the_angle_asked(self):
        for (seg,), radius in ((g.epitrochoid(12.0, 4.0, 3.0, 1.0, center=(1.0, 2.0), angle=90), 13.0),
                               (g.hypotrochoid(12.0, 4.0, 3.0, 1.0, center=(1.0, 2.0), angle=90), 11.0),
                               (g.logarithmic_spiral(5.0, 2.0, 1.0, center=(1.0, 2.0), angle=90), 5.0)):
            with self.subTest(radius=radius):
                self.assertAlmostEqual(math.dist(seg.endpoints()[0], (1.0, 2.0 + radius)), 0.0, delta=1e-12)

    def test_spirals_grow_as_said_every_turn(self):
        (seg,) = g.archimedean_spiral(6.0, 3 * TURN, start=TURN)
        self.assertEqual([round(math.hypot(*seg.point_at(k * TURN)), 9) for k in range(3)], [6.0, 12.0, 18.0])
        (seg,) = g.logarithmic_spiral(3.0, 2.0, 3 * TURN)
        self.assertEqual([round(math.hypot(*seg.point_at(k * TURN)), 9) for k in range(4)], [3.0, 6.0, 12.0, 24.0])

    def test_a_closed_epicycloid_is_a_contour(self):
        (cluster,) = topo.heal(topo.load_segments(g.epitrochoid(12.0, 4.0, 4.0, TURN))).faces().clusters
        self.assertAlmostEqual(cluster.area, math.pi * 16 * 4 * 5, delta=1e-5)   # π·r²·(k + 1)(k + 2), k = R/r

    def test_refused(self):
        cases = {
            "distance 0": (g.trochoid, 1.0, 0.0, 1.0),
            "nothing walked": (g.trochoid, 1.0, 1.0, 0.0),
            "endless": (g.epitrochoid, 3.0, 1.0, 1.0, math.inf),
            "rolling circle as large as the fixed one": (g.hypotrochoid, 5.0, 5.0, 1.0, 1.0),
            "a diameter": (g.hypotrochoid, 10.0, 5.0, 5.0, 1.0),
            "negative turning angle": (g.archimedean_spiral, 1.0, -1.0),
            "a circle": (g.logarithmic_spiral, 1.0, 1.0, 1.0),
            "too large": (g.logarithmic_spiral, 1.0, 1e300, 1e4),
        }
        for name, (build, *measures) in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                build(*measures)


if __name__ == "__main__":
    unittest.main()
