"""
test_hausdorff.py
-----------------
`hausdorff`: how far two sets of primitives stray from each other, and where.
"""

import math
import random
import unittest

import topo
from topo.core.primitives import CircleSeg, LineSeg

g = topo.geometry


def _sampled(a, b, n=40):
    """The largest distance of a sample of either from the other: never above the true one."""
    worst = 0.0
    for own, other in ((a, b), (b, a)):
        for seg in own:
            t0, t1 = seg.t_range
            for k in range(n + 1):
                p = seg.point_at(t0 + (t1 - t0) * k / n)
                worst = max(worst, math.dist(p, g.nearest_point(other, p)))
    return worst


class TestHausdorff(unittest.TestCase):

    def assertStray(self, a, b, wanted, delta=1e-6):
        for one, two in ((a, b), (b, a)):
            got = g.hausdorff(one, two)
            self.assertAlmostEqual(got.distance, wanted, delta=delta)
            # the distance is between the two points, and each lies where it says
            self.assertAlmostEqual(math.dist(got.on_a, got.on_b), got.distance, places=9)
            for side, index, t, point in ((one, got.index_a, got.t_a, got.on_a), (two, got.index_b, got.t_b, got.on_b)):
                self.assertLess(math.dist(side[index].point_at(t) if not isinstance(side[index], LineSeg)
                                          else g.nearest_point([side[index]], point), point), 1e-9)

    def test_known_distances(self):
        square = g.rectangle(10, 10)
        self.assertStray(square, g.circle(5), 5 * math.sqrt(2) - 5)
        self.assertStray(g.circle(5), g.circle(7), 2)
        self.assertStray(g.circle(5), g.circle(5, center=(3, 0)), 3, delta=1e-3)
        self.assertStray(square, [s.translated(0, 0.25) for s in square], 0.25)

    def test_the_farthest_point_in_the_middle_of_a_stroke(self):
        walls = [LineSeg((0, 0), (0, 10)), LineSeg((10, 0), (10, 10))]
        got = g.hausdorff([LineSeg((0, 5), (10, 5))], walls)
        self.assertAlmostEqual(got.distance, 5)
        self.assertLess(math.dist(got.on_a, (5, 5)), 1e-5)

    def test_cuts_and_direction_do_not_count(self):
        pieces = [CircleSeg((0, 0), 5, k, min(k + 1, 2 * math.pi)).reversed() for k in range(7)]
        self.assertStray(g.circle(5), pieces, 0)
        side = [LineSeg((0, 0), (10, 0))]
        self.assertStray(side, [LineSeg((10, 0), (3, 0)), LineSeg((0, 0), (3, 0))], 0)

    def test_the_parallel_strays_by_its_distance(self):
        for seg in (LineSeg((0, 0), (9, 4)), CircleSeg((1, 2), 8, 0.2, 3), g.involute(10, 2, start=1)[0]):
            self.assertAlmostEqual(g.hausdorff(seg, g.offset_segment(seg, 0.7)).distance, 0.7, delta=1e-3)

    def test_never_below_a_sample_by_more_than_the_tolerance(self):
        rng = random.Random(7)
        pairs = [(g.ellipse(60, 20), g.superellipse(60, 20, 2.5)),
                 (g.bezier([(0, 0), (10, 30), (40, -20), (50, 10)]), [LineSeg((0, 0), (50, 10))]),
                 (g.clothoid(20, 40), g.circle(9))]
        pairs += [tuple(g.polygon([(rng.gauss(0, 9), rng.gauss(0, 9)) for _ in range(6)]) for _ in "ab")
                  for _ in range(8)]
        for a, b in pairs:
            sampled = _sampled(a, b)
            for tolerance in (0.05, 0.001):
                self.assertGreaterEqual(g.hausdorff(a, b, tolerance=tolerance).distance, sampled - tolerance)

    def test_far_from_the_origin(self):
        a, b = ([s.translated(1e6, -1e6) for s in side] for side in (g.rectangle(10, 10), g.circle(5)))
        got = g.hausdorff(a, b)
        self.assertAlmostEqual(got.distance, 5 * math.sqrt(2) - 5, places=6)
        self.assertAlmostEqual(abs(got.on_a[0] - 1e6), 5, places=6)

    def test_what_it_takes_and_refuses(self):
        contour = topo.heal(topo.load_segments(g.rectangle(10, 10))).faces().clusters[0].outer
        self.assertAlmostEqual(g.hausdorff(contour, g.rectangle(10, 10)).distance, 0)
        for a, b, tolerance in (([], g.circle(1), 0.1), (g.circle(1), [], 0.1), (g.circle(1), g.circle(2), 0)):
            with self.assertRaises(ValueError):
                g.hausdorff(a, b, tolerance=tolerance)


if __name__ == "__main__":
    unittest.main()
