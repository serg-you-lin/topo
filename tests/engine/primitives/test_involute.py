"""
tests/engine/primitives/test_involute.py
----------------------------------------
`InvoluteSeg`: the involute of a circle, a formula curve that knows its base
circle. Its closed forms against the general ones, and its fields after every
motion and cut.
"""

import copy
import math
import pickle
import unittest

from topo.core.geometry.integrals import curve_length
from topo.core.geometry.measure import segment_length
from topo.core.primitives.formula import FormulaSeg
from topo.core.primitives.involute import InvoluteSeg
from topo.core.primitives.trim import sub_segment
from topo.inspect import _describe_segment

FLANK = InvoluteSeg((3.0, 4.0), 0.5, 10.0, 0.2, 1.4)


class TestInvolute(unittest.TestCase):

    def test_is_the_formula_curve_it_replaces(self):
        formula = FormulaSeg("r*(cos(t) + t*sin(t))", "r*(sin(t) - t*cos(t))", 0.2, 1.4, params={"r": 10.0})
        formula = formula.rotated(0.5).translated(3.0, 4.0)
        self.assertIsInstance(FLANK, FormulaSeg)
        for k in range(11):
            t = 1.2 * k / 10
            self.assertAlmostEqual(math.dist(FLANK.point_at(t), formula.point_at(t)), 0.0, delta=1e-13)

    def test_its_normal_is_tangent_to_the_base_circle(self):
        # what makes it an involute: the normal at every point passes at base_radius from the centre
        for t in (0.0, 0.3, 1.2):
            (x, y), (dx, dy) = FLANK.point_at(t), FLANK.derivative_at(t)
            along = ((x - 3.0) * dx + (y - 4.0) * dy) / math.hypot(dx, dy)
            self.assertAlmostEqual(abs(along), 10.0, delta=1e-12)

    def test_length_in_closed_form(self):
        for start, end in ((0.2, 1.4), (1.4, 0.2), (0.0, 3.0), (-1.0, 2.0), (-2.0, -0.5)):
            with self.subTest(start=start, end=end):
                seg = InvoluteSeg((0.0, 0.0), 0.0, 10.0, start, end)
                self.assertAlmostEqual(segment_length(seg), curve_length(seg), delta=1e-9)

    def test_curvature_is_that_of_the_derivative(self):
        h = 1e-6
        for seg in (FLANK, FLANK.reversed(), FLANK.mirrored(), InvoluteSeg((0, 0), 0, 2.0, -2.0, -0.5)):
            t = seg.t_range[1] / 3
            (ax, ay), (bx, by), (dx, dy) = (seg.derivative_at(u) for u in (t - h, t + h, t))
            numeric = (dx * (by - ay) - dy * (bx - ax)) / (2 * h) / math.hypot(dx, dy) ** 3
            self.assertAlmostEqual(seg.curvature_at(t), numeric, delta=1e-8)
        self.assertEqual(InvoluteSeg((0, 0), 0, 2.0, 0.0, 1.0).curvature_at(0.0), math.inf)

    def test_the_base_circle_is_readable_after_every_motion(self):
        moved = FLANK.scaled(2.0, origin=(1.0, 1.0)).rotated(0.25).translated(-3.0, 7.0)
        self.assertIsInstance(moved, InvoluteSeg)
        self.assertAlmostEqual(moved.base_radius, 20.0, delta=1e-12)
        self.assertAlmostEqual(moved.angle, 0.75, delta=1e-12)
        self.assertTrue(moved.left)
        mirror = FLANK.mirrored()
        self.assertEqual((mirror.center, mirror.base_radius, mirror.left), ((3.0, -4.0), 10.0, False))
        self.assertAlmostEqual(mirror.angle, -0.5, delta=1e-12)

    def test_a_cut_is_still_an_involute(self):
        piece = sub_segment(FLANK, FLANK.point_at(0.3), FLANK.point_at(0.9), FLANK.point_at(0.6))
        self.assertIsInstance(piece, InvoluteSeg)
        self.assertEqual((piece.center, piece.base_radius), (FLANK.center, FLANK.base_radius))
        self.assertAlmostEqual(piece.start_param, 0.5, delta=1e-7)
        self.assertAlmostEqual(piece.end_param, 1.1, delta=1e-7)

    def test_equal_copied_and_shown_as_itself(self):
        self.assertEqual(FLANK, InvoluteSeg((3.0, 4.0), 0.5, 10.0, 0.2, 1.4))
        self.assertEqual(pickle.loads(pickle.dumps(FLANK)), FLANK)
        self.assertEqual(copy.deepcopy(FLANK), FLANK)
        self.assertTrue(repr(FLANK).startswith("InvoluteSeg(center=(3.0, 4.0)"))
        self.assertTrue(_describe_segment(FLANK).startswith("involute"))

    def test_refuses_what_has_no_base_circle(self):
        for radius in (0.0, -1.0, math.nan):
            with self.subTest(radius=radius), self.assertRaises(ValueError):
                InvoluteSeg((0.0, 0.0), 0.0, radius, 0.0, 1.0)


if __name__ == "__main__":
    unittest.main()
