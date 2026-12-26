"""
tests/engine/tools/test_rejoin_sides.py

`topo.rejoin_sides`: a side drawn in pieces with a small step between them
becomes one curve, on every primitive; a curve written as strokes, a staircase
and a slot stay as drawn.
"""

import math
import unittest

import topo
from topo.core.geometry.rejoin import rejoin_ring
from topo.core.primitives.extend import extended
from topo.core.geometry.nearest import nearest_on
from topo.core.primitives.trim import sub_segment
from topo.primitives import (BSplineSeg, CircleSeg, ClothoidSeg, EllipseSeg, FormulaSeg, HyperbolaSeg,
                             InvoluteSeg, LineSeg, ParabolaSeg)
from tests.invariants import contour_jumps

g = topo.geometry
QUARTER = math.pi / 2


def ring(*points):
    return [LineSeg(start=a, end=b) for a, b in zip(points, points[1:] + points[:1])]


def stepped(x, h):
    """A 100 x 50 rectangle, the base in two pieces: up to `x` at 0, then at `h`."""
    return ring((0, 0), (x, 0), (x, h), (100, h), (100, 50), (0, 50))


def rounded(h, r=5, x=80):
    """The same with rounds of radius `r` in the corners."""
    def round_(cx, cy, a):
        return CircleSeg(center=(cx, cy), radius=r, start_angle=a, end_angle=a + QUARTER)

    def line(a, b):
        return LineSeg(start=a, end=b)
    return [line((r, 0), (x, 0)), line((x, 0), (x, h)), line((x, h), (100 - r, h)), round_(100 - r, r + h, -QUARTER),
            line((100, r + h), (100, 50 - r)), round_(100 - r, 50 - r, 0), line((100 - r, 50), (r, 50)),
            round_(r, 50 - r, QUARTER), line((0, 50 - r), (0, r)), round_(r, r, math.pi)]


def read(segments, max_gap=0.0):
    return topo.heal(topo.load_segments(segments), max_gap=max_gap).faces()


def one(segments, distance=0.05):
    """The outer contour after the merge, and the result."""
    result = topo.rejoin_sides(read(segments), distance=distance)
    return result.clusters[0].outer, result


def codes(messages):
    return [m.code for m in messages]


class TestSteps(unittest.TestCase):

    def test_the_longer_side_stays(self):
        for x, area in ((80, 5000.0), (20, 4998.0)):
            outer, result = one(stepped(x, 0.02))
            self.assertEqual(len(outer.segments), 4)
            self.assertAlmostEqual(outer.area, area, places=9)
            self.assertEqual([len(n.points) for n in result.notes if n.code == "sides-rejoined"], [1])

    def test_equal_lengths_give_the_middle_line(self):
        outer, _ = one(stepped(50, 0.02))
        self.assertEqual(len(outer.segments), 4)
        self.assertAlmostEqual(outer.area, 4999.0, places=9)
        self.assertAlmostEqual(outer.bbox[1], 0.01, places=12)

    def test_it_does_not_depend_on_where_the_ring_starts(self):
        for x in (20, 50, 80):
            drawn = stepped(x, 0.02)
            areas = {round(sum(a[0] * b[1] - b[0] * a[1] for a, b in
                               (s.endpoints() for s in rejoin_ring(drawn[k:] + drawn[:k], [], 0.05).segments)) / 2, 9)
                     for k in range(len(drawn))}
            self.assertEqual(len(areas), 1, x)

    def test_a_step_beyond_distance_stays(self):
        outer, result = one(stepped(80, 0.2))
        self.assertEqual(len(outer.segments), 6)
        self.assertEqual(codes(result.notes), codes(read(stepped(80, 0.2)).notes))

    def test_a_slanted_step_longer_than_distance(self):
        # the piece between is 0.4 long and the step 0.01: it turns and comes back
        for x in (20, 80):
            outer, _ = one(ring((0, 0), (x, 0), (x + 0.4, 0.01), (100, 0.01), (100, 50), (0, 50)))
            self.assertEqual(len(outer.segments), 4)

    def test_a_detached_short_side_is_closed_by_heal_first(self):
        drawn = stepped(80, 0.02)
        del drawn[1]
        outer = topo.rejoin_sides(read(drawn, max_gap=0.05), distance=0.05).clusters[0].outer
        self.assertEqual(len(outer.segments), 4)

    def test_a_round_beside_keeps_its_radius_and_its_tangents(self):
        for h in (0.02, -0.02):
            outer, _ = one(rounded(h))
            self.assertEqual(len(outer.segments), 8)
            self.assertEqual([s.radius for s in outer.segments if isinstance(s, CircleSeg)], [5.0] * 4)
            self.assertAlmostEqual(outer.area, 5000 - (4 - math.pi) * 25, places=6)
            for a, b in zip(outer.segments, outer.segments[1:] + outer.segments[:1]):
                (ux, uy), (vx, vy) = a.derivative_at(a.t_range[1]), b.derivative_at(b.t_range[0])
                self.assertAlmostEqual((ux * vy - uy * vx) / math.hypot(ux, uy) / math.hypot(vx, vy), 0.0, places=9)

    def test_two_arcs_of_nearly_one_circle_close_the_turn(self):
        drawn = [CircleSeg(center=(0, 0), radius=10, start_angle=0, end_angle=math.pi),
                 LineSeg(start=(-10, 0), end=(-10.02, 0)),
                 CircleSeg(center=(0, 0), radius=10.02, start_angle=math.pi, end_angle=2 * math.pi),
                 LineSeg(start=(10.02, 0), end=(10, 0))]
        circle, = rejoin_ring(drawn, [], 0.05).segments
        self.assertTrue(circle.full)
        self.assertAlmostEqual(circle.radius, 10.02)      # the longer of the two


class TestLeftAsDrawn(unittest.TestCase):

    def left(self, segments, distance=0.05):
        found = rejoin_ring(segments, [], distance)
        self.assertEqual(found.rejoined, [])
        self.assertEqual(found.segments, segments)
        return len(found.left)

    def test_a_staircase_climbing_beyond_distance(self):
        points = [(0, 0)]
        for k in range(5):
            points += [(20 * (k + 1), 0.04 * k), (20 * (k + 1), 0.04 * (k + 1))]
        self.assertEqual(self.left(ring(*points[:-1], (100, 50), (0, 50))), 1)

    def test_a_circle_written_as_strokes(self):
        # neighbours are 0.027 apart: two by two they would all merge
        points = [(20 * math.cos(math.radians(2 * k)), 20 * math.sin(math.radians(2 * k))) for k in range(180)]
        self.assertEqual(self.left(ring(*points)), 1)

    def test_a_corner_however_small(self):
        for h in (0.01, -0.01, 0.04):
            for x in (20, 50, 80):
                self.assertEqual(self.left(ring((0, 0), (x, h), (100, 0), (100, 50), (0, 50)), distance=0.1), 1, (h, x))

    def test_two_pieces_aligned_are_one(self):
        self.assertEqual(len(rejoin_ring(ring((0, 0), (30, 0.0005), (100, 0), (100, 50), (0, 50)), [], 0.05).segments), 4)

    def test_the_last_stroke_of_a_curve_beside_a_side(self):
        # a corner of radius 5 in strokes of 3 degrees: the last ones are within distance of the side
        strokes = [(95 + 5 * math.sin(math.radians(3 * k)), 5 - 5 * math.cos(math.radians(3 * k))) for k in range(31)]
        self.assertGreater(self.left(ring((0, 0), *strokes, (100, 50), (0, 50))), 0)

    def test_two_splines_that_meet_at_an_angle(self):
        short = BSplineSeg(3, [(0, 0), (0.2, 0.01), (0.4, 0.02), (0.6, 0.03)], [0, 0, 0, 0, 1, 1, 1, 1])
        long = BSplineSeg(3, [(0.6, 0.03), (4, 0.4), (7, 1), (10, 3)], [0, 0, 0, 0, 1, 1, 1, 1])
        self.assertEqual(self.left([short, long, LineSeg(start=(10, 3), end=(0, 10)), LineSeg(start=(0, 10), end=(0, 0))]), 1)

    def test_a_corner_found_only_roughly(self):
        # the ellipse beside grazes the arc that stays: their meeting is found 1e-4 off, and the contour would open there
        def on(r, a):
            return (r * math.cos(a), r * math.sin(a))
        beside = EllipseSeg(center=(0, -19.9999), major_axis=(12, 0), ratio=10 / 12,
                            start_param=QUARTER + 0.04, end_param=0, ccw=False)
        start, end = beside.endpoints()
        r, turn = math.hypot(*start), math.atan2(start[1], start[0]) + 2 * math.pi
        self.assertEqual(self.left([
            CircleSeg(center=(0, 0), radius=10, start_angle=1.7, end_angle=3.5), LineSeg(start=on(10, 3.5), end=on(r, 3.5)),
            CircleSeg(center=(0, 0), radius=r, start_angle=3.5, end_angle=turn), beside,
            LineSeg(start=end, end=(30, -20)), LineSeg(start=(30, -20), end=(30, 20)), LineSeg(start=(30, 20), end=on(10, 1.7))]), 1)

    def test_the_two_sides_of_a_slot(self):
        self.assertEqual(self.left(ring((0, 0), (100, 0), (100, 50), (50.3, 50), (50.3, 10), (50, 10), (50, 50), (0, 50)),
                                   distance=0.5), 0)

    def test_pieces_of_different_style(self):
        found = rejoin_ring(stepped(80, 0.02), ["red", "red", "blue", "red", "red", "red"], 0.05)
        self.assertEqual(len(found.segments), 6)

    def test_a_contour_that_would_cross_another(self):
        # the base goes down to 0 for 80 mm, up to 0.04 after: a hole 0.01 above the step
        outer = ring((0, 0), (20, 0), (20, -0.04), (100, -0.04), (100, 50), (0, 50))
        drawn = [s.mirrored() for s in outer]       # the short piece bulges out
        hole = g.rectangle(10, 10, center=(10, -5.02))
        result = read(drawn + hole)
        self.assertEqual(len(result.clusters[0].inners), 1)
        same = topo.rejoin_sides(result, distance=0.05)
        self.assertEqual(len(same.clusters[0].outer.segments), 4)       # the long side is the outer one
        drawn = ring((0, 0), (20, 0), (20, 0.04), (100, 0.04), (100, 50), (0, 50))
        hole = g.rectangle(10, 10, center=(10, 5.02))
        kept = topo.rejoin_sides(read(drawn + hole), distance=0.05)
        self.assertEqual(len(kept.clusters[0].outer.segments), 6)
        self.assertIn("sides-left", codes(kept.notes))


class TestEveryPrimitive(unittest.TestCase):

    CURVES = {
        "line": LineSeg(start=(0, 0), end=(60, 5)),
        "arc": CircleSeg(center=(0, 0), radius=30, start_angle=0.2, end_angle=2),
        "clockwise arc": CircleSeg(center=(0, 0), radius=30, start_angle=2, end_angle=0.2, ccw=False),
        "ellipse": EllipseSeg(center=(0, 0), major_axis=(30, 5), ratio=0.5, start_param=0.3, end_param=2),
        "parabola": ParabolaSeg((0, 0), (0, 20), -20, 25),
        "hyperbola": HyperbolaSeg((0, 0), (20, 0), 0.6, -1, 1.1),
        "clothoid": ClothoidSeg((0, 0), 0, 30, 5, 45),
        "involute": InvoluteSeg((0, 0), 0, 20, 0.3, 1.5),
        "formula": FormulaSeg("t", "3*sin(t/8)", 0, 40),
        "bezier": BSplineSeg(3, [(0, 0), (10, 12), (30, 15), (50, 0)], [0, 0, 0, 0, 1, 1, 1, 1]),
        "rational": BSplineSeg(2, [(0, 0), (20, 30), (50, 0)], [0, 0, 0, 1, 1, 1], [1, 0.7, 1]),
    }

    def cut(self, curve, f, h):
        """`curve` cut at the fraction `f`, the rest moved by `h` across, a side between, two lines to close."""
        t0, t1 = curve.t_range
        t = t0 + f * (t1 - t0)
        start, middle, end = curve.point_at(t0), curve.point_at(t), curve.point_at(t1)
        dx, dy = curve.derivative_at(t)
        k = math.hypot(dx, dy)
        first = sub_segment(curve, start, middle, curve.point_at((t0 + t) / 2))
        second = sub_segment(curve, middle, end, curve.point_at((t + t1) / 2)).translated(-dy / k * h, dx / k * h)
        far = ((start[0] + end[0]) / 2 + 60 * dy / k, (start[1] + end[1]) / 2 - 60 * dx / k)
        a, b = first.endpoints(), second.endpoints()
        return [first, LineSeg(start=a[1], end=b[0]), second, LineSeg(start=b[1], end=far), LineSeg(start=far, end=a[0])]

    def test_a_curve_in_two_pieces_is_one(self):
        for name, curve in self.CURVES.items():
            for f in (0.35, 0.5, 0.7):
                with self.subTest(name, f=f):
                    found = rejoin_ring(self.cut(curve, f, 0.02), [], 0.05)
                    self.assertEqual(len(found.segments), 3)
                    self.assertIs(type(found.segments[0]), type(curve))
                    for a, b in zip(found.segments, found.segments[1:] + found.segments[:1]):
                        self.assertLess(math.dist(a.endpoints()[1], b.endpoints()[0]), 1e-9)
                    # the piece that stays is the drawn curve, or half a step from it
                    for k in range(1, 20):
                        p = curve.point_at(curve.t_range[0] + (curve.t_range[1] - curve.t_range[0]) * k / 20)
                        self.assertLess(math.dist(p, nearest_on(found.segments[0], p)[1]), 0.0501)

    def test_extended_lies_on_the_same_curve(self):
        for name, curve in self.CURVES.items():
            with self.subTest(name):
                longer = extended(curve, 0.5, 1.0)
                t0, t1 = curve.t_range
                for k in range(11):
                    p = curve.point_at(t0 + (t1 - t0) * k / 10)
                    self.assertLess(math.dist(p, nearest_on(longer, p)[1]), 1e-9)
                moved = [math.dist(a, b) for a, b in zip(longer.endpoints(), curve.endpoints())]
                self.assertTrue(0.25 < moved[0] < 1 < 1.5 > moved[1] > 0.5, moved)

    def test_extended_stops_at_the_full_turn_and_where_there_is_no_curve(self):
        arc = CircleSeg(center=(0, 0), radius=1, start_angle=0, end_angle=6)
        self.assertTrue(extended(arc, 5, 5).full)
        self.assertIsNone(extended(FormulaSeg("t", "sqrt(t)", 0.1, 4), 3, 0))


class TestResult(unittest.TestCase):

    def setUp(self):
        self.result = read(stepped(80, 0.02) + g.circle(5, center=(50, 25)) + [LineSeg(start=(200, 0), end=(210, 0))])

    def test_the_input_is_not_touched(self):
        before = [list(c.segments) for c in (self.result.clusters[0].outer, *self.result.clusters[0].inners)]
        merged = topo.rejoin_sides(self.result, distance=0.05)
        self.assertEqual(before, [c.segments for c in (self.result.clusters[0].outer, *self.result.clusters[0].inners)])
        self.assertIsNot(merged.clusters[0].outer, self.result.clusters[0].outer)

    def test_the_tree_points_to_the_new_contours(self):
        cluster = topo.rejoin_sides(self.result, distance=0.05).clusters[0]
        self.assertIs(cluster.inners[0].parent, cluster.outer)
        self.assertEqual(cluster.inners[0].depth, 1)
        self.assertAlmostEqual(topo.to_shapely(cluster).area, 5000 - 25 * math.pi, delta=0.05)

    def test_loose_is_the_same_and_the_contours_are_closed(self):
        merged = topo.rejoin_sides(self.result, distance=0.05)
        self.assertEqual(merged.loose, self.result.loose)
        self.assertEqual(contour_jumps(merged), [])
        self.assertTrue(merged.is_valid)

    def test_a_second_call_changes_nothing(self):
        once = topo.rejoin_sides(self.result, distance=0.05)
        twice = topo.rejoin_sides(once, distance=0.05)
        self.assertEqual(once.clusters[0].outer.segments, twice.clusters[0].outer.segments)

    def test_distance_must_be_positive(self):
        for bad in (0, -1, math.inf, math.nan):
            with self.assertRaises(ValueError):
                topo.rejoin_sides(self.result, distance=bad)
        with self.assertRaises(TypeError):
            topo.rejoin_sides(self.result, distance="0.1")


class TestWarning(unittest.TestCase):

    def warning(self, segments, max_gap):
        return [w for w in read(segments, max_gap).warnings if w.code == "drawn-step"]

    def test_both_readings_name_the_call_that_merges_it(self):
        net = topo.heal(topo.load_segments(stepped(80, 0.02)), max_gap=0.1)
        for result in (net.faces(), net.outlines()):
            warning, = [w for w in result.warnings if w.code == "drawn-step"]
            self.assertAlmostEqual(warning.value, 0.02)
            self.assertIn("topo.rejoin_sides(result, distance=0.02)", warning.help)
            self.assertEqual(len(result.clusters[0].outer.segments), 6)     # the reading changes nothing
            merged = topo.rejoin_sides(result, distance=warning.value)
            self.assertEqual(len(merged.clusters[0].outer.segments), 4)
            self.assertNotIn("drawn-step", codes(merged.warnings))

    def test_only_up_to_the_gap_the_caller_gave(self):
        self.assertEqual(self.warning(stepped(80, 0.02), 0.0), [])
        self.assertEqual(self.warning(stepped(80, 0.2), 0.1), [])

    def test_a_curve_written_as_strokes_is_no_step(self):
        points = [(20 * math.cos(math.radians(2 * k)), 20 * math.sin(math.radians(2 * k))) for k in range(180)]
        self.assertEqual(self.warning(ring(*points), 0.1), [])


if __name__ == "__main__":
    unittest.main()
