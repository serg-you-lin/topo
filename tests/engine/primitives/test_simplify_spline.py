"""
tests/engine/primitives/test_simplify_spline.py
-----------------------------------------------
`simplify_spline`: knot removal. Knots inserted into a spline come out again;
the result is within `tolerance` of the original at every parameter
(polynomial and rational); open ends stay exactly, a closed seam keeps point
and direction.
"""

import math
import random
import unittest

import topo
from topo.core.geometry.knot_removal import simplify_spline
from topo.core.geometry.spline_fit import interpolate_bspline
from topo.core.primitives.spline import BSplineSeg, _insert_to_degree


def _wave(count=60, noise=0.0, seed=1, closed=False) -> BSplineSeg:
    """Cubic through `count` points of a wave (or a lobed ring), each moved up to `noise`."""
    rng = random.Random(seed)
    pts = []
    for k in range(count):
        s = k / (count - 1)
        if closed:
            a = 2 * math.pi * s
            r = 20 + 3 * math.cos(3 * a)
            x, y = r * math.cos(a), r * math.sin(a)
        else:
            x, y = 100 * s, 10 * math.sin(4 * s)
        pts.append((x + rng.uniform(-noise, noise), y + rng.uniform(-noise, noise)))
    if closed:
        pts[-1] = pts[0]
    control, knots = interpolate_bspline(pts, 3)
    return BSplineSeg(degree=3, control_points=control, knots=knots)


def _refined(spline: BSplineSeg, ts) -> BSplineSeg:
    """The same curve with each of `ts` inserted `degree` times (exact: same curve)."""
    w = spline.weights or [1.0] * len(spline.control_points)
    cpw = [(x * wi, y * wi, wi) for (x, y), wi in zip(spline.control_points, w)]
    knots = list(spline.knots)
    for t in ts:
        knots, cpw = _insert_to_degree(spline.degree, knots, cpw, t)
    weights = [c[2] for c in cpw] if spline.weights else None
    return BSplineSeg(spline.degree, [(c[0] / c[2], c[1] / c[2]) for c in cpw], knots, weights)


def _deviation(a: BSplineSeg, b: BSplineSeg, samples=4000) -> float:
    t0, t1 = a.t_range
    return max(math.dist(a.point_at(t0 + (t1 - t0) * k / samples), b.point_at(t0 + (t1 - t0) * k / samples))
               for k in range(samples + 1))


class TestRedundantKnots(unittest.TestCase):

    def test_inserted_knots_come_out(self):
        base = _wave(8)
        refined = _refined(base, [0.13, 0.5, 0.77])
        self.assertGreater(len(refined.control_points), len(base.control_points))
        out = simplify_spline(refined, tolerance=1e-9)
        self.assertEqual(len(out.control_points), len(base.control_points))
        self.assertLess(_deviation(out, base), 1e-9)

    def test_inserted_knots_come_out_of_a_rational_arc(self):
        # the quarter circle of radius 7 as the exact rational quadratic
        arc = BSplineSeg(2, [(7.0, 0.0), (7.0, 7.0), (0.0, 7.0)], [0.0, 0.0, 0.0, 1.0, 1.0, 1.0],
                         [1.0, math.sqrt(0.5), 1.0])
        self.assertEqual(arc.algebra, "rational")
        self.assertAlmostEqual(math.hypot(*arc.point_at(0.37)), 7.0, places=12)
        t0, t1 = arc.t_range
        refined = _refined(arc, [t0 + (t1 - t0) * f for f in (0.21, 0.6, 0.83)])
        out = simplify_spline(refined, tolerance=1e-9)
        self.assertEqual(len(out.control_points), len(arc.control_points))
        self.assertLess(_deviation(out, arc), 1e-9)


class TestGuaranteedDeviation(unittest.TestCase):

    def test_noisy_wave_within_tolerance_with_fewer_points(self):
        for seed in range(4):
            with self.subTest(seed=seed):
                spline = _wave(80, noise=0.01, seed=seed)
                out = simplify_spline(spline, tolerance=0.02)
                self.assertLess(len(out.control_points), len(spline.control_points))
                self.assertLessEqual(_deviation(spline, out), 0.02)

    def test_rational_within_tolerance(self):
        rng = random.Random(7)
        base = _wave(40, noise=0.01)
        spline = BSplineSeg(3, base.control_points, base.knots,
                            [rng.uniform(0.5, 2.0) for _ in base.control_points])
        for tolerance in (0.02, 0.2, 1.0):
            with self.subTest(tolerance=tolerance):
                out = simplify_spline(spline, tolerance=tolerance)
                self.assertLessEqual(_deviation(spline, out), tolerance)
                self.assertTrue(all(w > 0 for w in out.weights))

    def test_open_ends_do_not_move(self):
        spline = _wave(80, noise=0.01)
        out = simplify_spline(spline, tolerance=0.5)
        self.assertEqual(out.endpoints(), spline.endpoints())

    def test_closed_seam_keeps_point_and_direction(self):
        spline = _wave(90, noise=0.01, closed=True)
        self.assertTrue(spline.closed)
        out = simplify_spline(spline, tolerance=0.05)
        self.assertLess(len(out.control_points), len(spline.control_points))
        self.assertEqual(out.endpoints(), spline.endpoints())
        for t_old, t_new in zip(spline.t_range, out.t_range):
            for a, b in zip(spline.derivative_at(t_old), out.derivative_at(t_new)):
                self.assertAlmostEqual(a, b, places=9)


class TestInput(unittest.TestCase):

    def test_negative_tolerance_raises(self):
        with self.assertRaises(ValueError):
            simplify_spline(_wave(8), tolerance=-1.0)

    def test_non_positive_weight_raises(self):
        base = _wave(8)
        weights = [1.0] * len(base.control_points)
        weights[2] = 0.0
        with self.assertRaises(ValueError):
            simplify_spline(BSplineSeg(3, base.control_points, base.knots, weights))

    def test_public_name_with_the_points_noise_default(self):
        from topo.precision import POINTS_NOISE
        spline = _wave(80, noise=0.01)
        self.assertEqual(topo.geometry.simplify_spline(spline), simplify_spline(spline, tolerance=POINTS_NOISE))


if __name__ == "__main__":
    unittest.main(verbosity=2)
