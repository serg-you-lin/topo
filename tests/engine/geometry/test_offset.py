"""
test_offset.py
--------------
The parallel of a primitive: `offset_segment`.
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


if __name__ == "__main__":
    unittest.main()
