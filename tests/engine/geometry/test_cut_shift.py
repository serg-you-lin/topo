"""
test_cut_shift.py
-----------------
`topo.geometry.cut_and_shift`: a chain cut along a line, one side translated,
a bridge at each crossing. Judged by its properties on every primitive: the
ring closes, does not cross itself, grows by chord times shift, and every cut
lies on the line.
"""

import math
import unittest

import topo
from topo.core.geometry.integrals import ring_moments
from topo.primitives import BSplineSeg, CircleSeg, LineSeg

g = topo.geometry
LEFT, RIGHT = (-1.0, 0.0), (1.0, 0.0)       # the line y = 0, beyond = above


def _segments(pieces):
    return [p.segment for p in pieces]


def _kinds(pieces):
    return [p.kind for p in pieces]


def _area(ring):
    return abs(ring_moments(ring).area)


def _box(segments):
    pts = [p for s in segments for p in s.discretize(tolerance=1e-4)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return tuple(round(v, 6) for v in (min(xs), min(ys), max(xs), max(ys)))


def _moved(ring, dx, dy):
    return [s.translated(dx, dy) for s in ring]


CLOSED_SPLINE = [BSplineSeg(degree=3, knots=[0, 0, 0, 0, 1, 2, 3, 4, 4, 4, 4],
                            control_points=[(0, -8), (14, -8), (12, 9), (0, 3), (-12, 9), (-14, -8), (0, -8)])]
RINGS = {
    "rectangle": g.rectangle(30, 20),
    "slanted rectangle": g.rectangle(30, 20, angle=0.4),
    "circle": g.circle(9),
    "circle off centre": g.circle(9, center=(2, 3.3)),
    "stadium": g.stadium(20, 8, angle=1.1),
    "ellipse": g.ellipse(30, 12),
    "slanted ellipse": g.ellipse(30, 12, center=(1, 2), angle=0.7),
    "spline": CLOSED_SPLINE,
    "U, four crossings": g.polygon([(0, -5), (9, -5), (9, 5), (6, 5), (6, -2), (3, -2), (3, 5), (0, 5)]),
}


class TestRings(unittest.TestCase):

    def test_ring_closes_and_stays_simple(self):
        for name, ring in RINGS.items():
            for shift in ((0, 2), (3, 2), (-40, 0.5)):
                with self.subTest(name, shift=shift):
                    out = _segments(g.cut_and_shift(ring, LEFT, RIGHT, shift))
                    for a, b in zip(out, out[1:] + out[:1]):
                        self.assertLess(math.dist(a.endpoints()[1], b.endpoints()[0]), 1e-9)
                    self.assertTrue(topo.to_shapely(topo.model.Contour.from_segments(out, "outer")).is_valid)

    def test_area_grows_by_chord_times_shift(self):
        for name, ring in RINGS.items():
            with self.subTest(name):
                pieces = g.cut_and_shift(ring, LEFT, RIGHT, (5, 2))
                xs = sorted(p.segment.start[0] if p.segment.start[1] < 1 else p.segment.end[0]
                            for p in pieces if p.kind == "bridge")
                chord = sum(b - a for a, b in zip(xs[::2], xs[1::2]))
                self.assertGreater(chord, 0)
                self.assertAlmostEqual(_area(_segments(pieces)) - _area(ring), 2 * chord, places=5)

    def test_every_cut_is_exactly_on_the_line(self):
        for name, ring in RINGS.items():
            with self.subTest(name):
                for p in g.cut_and_shift(ring, LEFT, RIGHT, (0, 2)):
                    if p.kind == "bridge":
                        self.assertEqual({round(q[1], 9) for q in p.segment.endpoints()}, {0.0, 2.0})

    def test_a_cut_arc_is_an_arc(self):
        pieces = g.cut_and_shift(g.circle(9), LEFT, RIGHT, (0, 2))
        self.assertEqual(sorted(_kinds(pieces)), ["bridge", "bridge", "fixed", "moved"])
        self.assertEqual({p.segment.radius for p in pieces if isinstance(p.segment, CircleSeg)}, {9})

    def test_rectangle_and_slot_of_the_request(self):
        plate = g.rectangle(300, 200, center=(150, 100))
        slot = g.rectangle(20, 10, center=(150, 100))
        out = _segments(g.cut_and_shift(plate, (0, 100), (300, 100), (0, 2)))
        self.assertEqual(_box(out), (0, 0, 300, 202))
        self.assertAlmostEqual(_area(out), 60600, places=6)
        out = _segments(g.cut_and_shift(slot, (0, 100), (300, 100), (0, 2)))
        self.assertEqual(_box(out), (140, 95, 160, 107))

    def test_the_other_way_round_moves_the_other_side(self):
        ring = RINGS["slanted ellipse"]
        up = _segments(g.cut_and_shift(ring, LEFT, RIGHT, (0, 2)))
        down = _segments(g.cut_and_shift(ring, RIGHT, LEFT, (0, -2)))
        self.assertEqual(_box(up), _box(_moved(down, 0, 2)))


class TestNoCrossing(unittest.TestCase):

    def test_wholly_on_one_side(self):
        for y, kind in ((50, "moved"), (-50, "fixed")):
            for name, ring in RINGS.items():
                with self.subTest(name, kind=kind):
                    pieces = g.cut_and_shift(_moved(ring, 0, y), LEFT, RIGHT, (0, 2))
                    self.assertEqual(set(_kinds(pieces)), {kind})
                    self.assertEqual(len(pieces), len(ring))

    def test_a_side_resting_on_the_line_goes_with_the_contour(self):
        for y, kind in ((10, "moved"), (-10, "fixed")):
            pieces = g.cut_and_shift(g.rectangle(30, 20, center=(0, y)), LEFT, RIGHT, (0, 2))
            self.assertEqual(_kinds(pieces), [kind] * 4)

    def test_a_touch_is_not_cut(self):
        for name, ring in (("circle", g.circle(9, center=(0, 9))), ("ellipse", g.ellipse(30, 12, center=(0, 6))),
                           ("corner", g.polygon([(0, 0), (5, 5), (-5, 5)]))):
            with self.subTest(name):
                pieces = g.cut_and_shift(ring, LEFT, RIGHT, (0, 2))
                self.assertEqual(_kinds(pieces), ["moved"] * len(ring))

    def test_the_step_stays(self):
        ring = g.polygon([(0, -5), (10, -5), (10, 0), (5, 0), (5, 5), (0, 5)])
        pieces = g.cut_and_shift(ring, LEFT, RIGHT, (0, 2))
        step = next(p for p in pieces if p.index == 2)
        self.assertEqual((step.kind, step.segment), ("fixed", ring[2]))
        self.assertEqual(_box(_segments(pieces)), (0, -5, 10, 7))
        self.assertEqual(_kinds(pieces).count("bridge"), 2)
        self.assertTrue(topo.to_shapely(topo.model.Contour.from_segments(_segments(pieces), "outer")).is_valid)


class TestOpenChains(unittest.TestCase):

    def test_line_across(self):
        pieces = g.cut_and_shift([LineSeg((3, -5), (3, 5))], LEFT, RIGHT, (0, 2))
        self.assertEqual([(p.kind, p.index) for p in pieces], [("fixed", 0), ("bridge", 0), ("moved", 0)])
        self.assertEqual(pieces[-1].segment.end, (3, 7))

    def test_chain_on_the_line_is_said_and_stays(self):
        chain = [LineSeg((0, 0), (4, 0)), LineSeg((4, 0), (9, 0))]
        pieces = g.cut_and_shift(chain, LEFT, RIGHT, (0, 2))
        self.assertEqual(_kinds(pieces), ["on_line", "on_line"])
        self.assertEqual(_segments(pieces), chain)

    def test_formula_curves_and_open_conics(self):
        for name, chain in (("clothoid", g.clothoid(20, 40, start=(0, -5), angle=0.3)),
                            ("involute", g.involute(5, 4, center=(0, -3))), ("parabola", g.polynomial([-4, 0, 1], -3, 5)),
                            ("cubic", g.polynomial([0, -4, 0, 1], -3, 3))):
            with self.subTest(name):
                pieces = g.cut_and_shift(chain, LEFT, RIGHT, (1, 2))
                self.assertIn("bridge", _kinds(pieces))
                out = _segments(pieces)
                for a, b in zip(out, out[1:]):
                    self.assertLess(math.dist(a.endpoints()[1], b.endpoints()[0]), 1e-9)
                self.assertLess(math.dist(out[0].endpoints()[0], chain[0].endpoints()[0]), 2.3)
                bridged = sum(math.sqrt(5) for p in pieces if p.kind == "bridge")
                self.assertAlmostEqual(sum(map(g.segment_length, out)), sum(map(g.segment_length, chain)) + bridged,
                                       places=4)

    def test_index_names_the_source(self):
        ring = g.rectangle(30, 20)
        for p in g.cut_and_shift(ring, LEFT, RIGHT, (0, 2)):
            self.assertIn(p.index, range(4))
        self.assertEqual({p.index for p in g.cut_and_shift(ring, LEFT, RIGHT, (0, 2)) if p.kind == "bridge"}, {1, 3})


class TestRefused(unittest.TestCase):

    def test_shift_that_does_not_lead_away(self):
        for shift in ((0, -2), (5, 0), (0, 0), (0, math.inf), (math.nan, 1)):
            with self.subTest(shift), self.assertRaises(ValueError):
                g.cut_and_shift(g.circle(9), LEFT, RIGHT, shift)

    def test_no_line_and_loose_segments(self):
        with self.assertRaises(ValueError):
            g.cut_and_shift(g.circle(9), (1, 1), (1, 1), (0, 2))
        with self.assertRaises(ValueError):
            g.cut_and_shift([LineSeg((0, 0), (1, 1)), LineSeg((5, 5), (6, 6))], LEFT, RIGHT, (0, 2))

    def test_input_is_not_mutated(self):
        ring = g.rectangle(30, 20)
        before = list(ring)
        g.cut_and_shift(ring, LEFT, RIGHT, (0, 2))
        self.assertEqual(ring, before)


if __name__ == "__main__":
    unittest.main()
