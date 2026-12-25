"""
test_offset.py
--------------
The parallel of a primitive, `offset_segment`; the line at equal distance
from two lines, `bisector`.
"""

import itertools
import math
import unittest

import topo
from topo.core.primitives import CircleSeg, InvoluteSeg, LineSeg

g = topo.geometry


class TestOffsetSegment(unittest.TestCase):

    def assertParallel(self, seg, distance):
        """Every point of the parallel is the one of the curve moved along its left normal."""
        got = g.offset_segment(seg, distance)
        self.assertIs(type(got), type(seg))
        (a0, a1), (b0, b1) = seg.t_range, got.t_range
        for k in range(21):
            t = a0 + (a1 - a0) * k / 20
            dx, dy = seg.derivative_at(t)
            n = math.hypot(dx, dy)
            if n == 0:      # the cusp of the involute: no normal
                continue
            x, y = seg.point_at(t)
            wanted = (x - distance * dy / n, y + distance * dx / n)
            self.assertLess(math.dist(got.point_at(b0 + (b1 - b0) * k / 20), wanted), 1e-9)

    def test_lines(self):
        for end, distance in itertools.product(((10, 0), (-3, 7), (0, -5)), (2, -2, 0)):
            self.assertParallel(LineSeg((1, 1), end), distance)

    def test_left_is_inside_a_counter_clockwise_circle(self):
        self.assertAlmostEqual(g.offset_segment(CircleSeg((3, 4), 10), 2).radius, 8)
        self.assertAlmostEqual(g.offset_segment(CircleSeg((3, 4), 10).reversed(), 2).radius, 12)

    def test_arcs(self):
        for ccw, distance in itertools.product((True, False), (4, -4)):
            self.assertParallel(CircleSeg((3, 4), 10, 0.4, 2.9, ccw), distance)

    def test_involutes(self):
        for (s0, s1), left, distance in itertools.product(((1, 2), (2, 1), (-1, -2), (-2, -1)), (True, False), (3, -3)):
            with self.subTest(s0=s0, s1=s1, left=left, distance=distance):
                self.assertParallel(InvoluteSeg((3, 4), 0.7, 10, s0, s1, left=left), distance)

    def test_the_involute_from_its_base_circle_only_outwards(self):
        flank = g.involute(10, 1.5)[0]
        self.assertParallel(flank, -3)
        with self.assertRaises(ValueError):
            g.offset_segment(flank, 3)

    def test_there_and_back(self):
        for seg in (LineSeg((0, 0), (5, 2)), CircleSeg((1, 1), 6, 0, 2), InvoluteSeg((0, 0), 0.2, 5, 1, 3)):
            back = g.offset_segment(g.offset_segment(seg, 1.5), -1.5)
            for p, q in zip(seg.endpoints(), back.endpoints()):
                self.assertLess(math.dist(p, q), 1e-12)

    def test_refused(self):
        for seg, distance in ((CircleSeg((0, 0), 5), 5), (CircleSeg((0, 0), 5), 8),
                              (InvoluteSeg((0, 0), 0, 5, -1, 1), 0.1),
                              (g.ellipse(10, 4)[0], 1), (g.clothoid(20, 10)[0], 1),
                              (g.bezier([(0, 0), (5, 5), (9, 0)])[0], 1)):
            with self.subTest(type(seg).__name__, distance=distance), self.assertRaises(ValueError):
                g.offset_segment(seg, distance)


def _distance(p, line):
    (x0, y0), (x1, y1) = line.endpoints()
    return abs((x1 - x0) * (p[1] - y0) - (y1 - y0) * (p[0] - x0)) / math.dist((x0, y0), (x1, y1))


class TestBisector(unittest.TestCase):

    def test_at_equal_distance_inside_the_angle(self):
        # strokes that start `gap` from the corner, at every angle and either way round
        for deg, gap, flip in itertools.product((5, 60, 90, 135, 179), (0, 3), (False, True)):
            t = math.radians(deg)
            a = LineSeg((100 + gap, 50), (120, 50))
            b = LineSeg((100 + gap * math.cos(t), 50 + gap * math.sin(t)), (100 + 9 * math.cos(t), 50 + 9 * math.sin(t)))
            got = g.bisector(a, b.reversed() if flip else b, 10)
            with self.subTest(deg=deg, gap=gap, flip=flip):
                self.assertLess(math.dist(got.start, (100, 50)), 1e-9)
                self.assertAlmostEqual(math.dist(*got.endpoints()), 10)
                self.assertAlmostEqual(math.atan2(got.end[1] - 50, got.end[0] - 100), t / 2, places=9)
                self.assertAlmostEqual(_distance(got.end, a), _distance(got.end, b), places=9)

    def test_parallels_give_the_middle_line_where_they_face(self):
        a, b = LineSeg((0, 0), (10, 0)), LineSeg((14, 4), (6, 4))
        for angle in (0.0, 0.8, 2.5):
            got = g.bisector(a.rotated(angle), b.rotated(angle))
            wanted = LineSeg((6, 2), (10, 2)).rotated(angle)
            self.assertLess(math.dist(got.start, wanted.start), 1e-9)
            self.assertLess(math.dist(got.end, wanted.end), 1e-9)

    def test_parallel_within_the_same_point(self):
        a, b = LineSeg((0, 0), (100, 0)), LineSeg((0, 4), (100, 4.0009))
        got = g.bisector(a, b)
        for p in got.endpoints():
            self.assertAlmostEqual(_distance(p, a), _distance(p, b), places=6)

    def test_refused(self):
        base = LineSeg((0, 0), (10, 0))
        for name, other, length in (("no length", LineSeg((0, 1), (0, 9)), None),
                                    ("length 0", LineSeg((0, 1), (0, 9)), 0),
                                    ("through the crossing", LineSeg((5, 1), (5, 9)), 4),
                                    ("length on parallels", LineSeg((0, 4), (10, 4)), 4),
                                    ("not facing", LineSeg((10, 4), (20, 4)), None),
                                    ("one line", LineSeg((3, 0), (20, 0)), None),
                                    ("an arc", CircleSeg((0, 0), 4, 0, 1), 4)):
            with self.subTest(name), self.assertRaises(ValueError):
                g.bisector(base, other, length)


if __name__ == "__main__":
    unittest.main()
