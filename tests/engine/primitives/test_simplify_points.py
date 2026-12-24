"""
test_simplify_points.py
------------------------
Unit tests for topo.core.geometry.fitting.simplify_points.

The three guarantees, on cases that come from a traced contour:
  - every given point is within `tolerance` of the primitives;
  - the primitives are a head-to-tail chain: an open stretch starts and ends
    exactly at its ends, a closed contour closes;
  - line where it is straight, arc where the radius is constant, sharp corner
    where it turns, even if the sampling blunted the angle.
"""

import math
import unittest

from shapely.geometry import LineString, Point as SPoint

from topo.core.primitives.line import LineSeg
from topo.core.primitives.spline import BSplineSeg
from topo.core.primitives.mathseg import segment_endpoints
from topo.core.primitives.conics import CircleSeg
from topo.core.geometry.fitting import simplify_points


def _side(a, b, n):
    """`n` points from `a` towards `b`, `b` excluded."""
    return [(a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n) for t in range(n)]


def _rounded_square(size=10.0, n=20):
    """Square sampled as from a raster: the vertex is missing, the angle is blunted over two samples."""
    corners = [(0, 0), (size, 0), (size, size), (0, size)]
    pts = []
    for k in range(4):
        pts += _side(corners[k], corners[(k + 1) % 4], n)[1:]
    return pts


def _max_distance(primitives, points):
    line = LineString([q for s in primitives for q in s.discretize(tolerance=1e-4)])
    return max(line.distance(SPoint(p)) for p in points)


def _is_chain(primitives, closed):
    ends = [segment_endpoints(s) for s in primitives]
    links = list(zip(ends, ends[1:] + (ends[:1] if closed else [])))
    return all(math.dist(a[1], b[0]) < 1e-9 for a, b in links)


class TestGuarantees(unittest.TestCase):

    def test_001_rounded_square_four_lines_sharp_corners(self):
        pts = _rounded_square()
        out = simplify_points(pts, tolerance=0.1, scale=2.0, corner_turn_deg=35)
        self.assertEqual([type(s) for s in out], [LineSeg] * 4)
        self.assertTrue(_is_chain(out, closed=True))
        # the corner comes back sharp: at the crossing of the two sides, not on the sample
        vertices = sorted((round(s.start[0], 6), round(s.start[1], 6)) for s in out)
        self.assertEqual(vertices, [(0, 0), (0, 10), (10, 0), (10, 10)])

    def test_002_circle_is_one_circle(self):
        pts = [(5 + 10 * math.cos(2 * math.pi * i / 90), 10 * math.sin(2 * math.pi * i / 90)) for i in range(90)]
        out = simplify_points(pts, tolerance=0.01, scale=2.0, corner_turn_deg=35)
        self.assertEqual(len(out), 1)
        self.assertIsInstance(out[0], CircleSeg)
        self.assertAlmostEqual(out[0].radius, 10.0, places=6)

    def test_003_stadium_lines_and_arcs_chained(self):
        # two straight sides and two semicircles, joined without a corner
        pts = _side((0, 0), (20, 0), 40)
        pts += [(20 + 5 * math.sin(math.pi * i / 30), 5 - 5 * math.cos(math.pi * i / 30)) for i in range(30)]
        pts += _side((20, 10), (0, 10), 40)
        pts += [(-5 * math.sin(math.pi * i / 30), 5 + 5 * math.cos(math.pi * i / 30)) for i in range(30)]
        out = simplify_points(pts, tolerance=0.01, scale=2.0, corner_turn_deg=35)
        self.assertEqual(sorted(type(s).__name__ for s in out), ["CircleSeg", "CircleSeg", "LineSeg", "LineSeg"])
        self.assertTrue(_is_chain(out, closed=True))
        self.assertLessEqual(_max_distance(out, pts), 0.01 + 1e-6)

    def test_004_open_stretch_keeps_its_ends(self):
        # an open stretch between two cuts: line and then quarter arc
        pts = _side((0, 0), (10, 0), 20) + [(10 + 5 * math.sin(a), 5 - 5 * math.cos(a))
                                           for a in (math.pi / 2 * i / 20 for i in range(21))]
        out = simplify_points(pts, tolerance=0.01, scale=2.0, closed=False, corner_turn_deg=35)
        # an arc gets its ends from the angles: exact up to floating point
        self.assertLess(math.dist(segment_endpoints(out[0])[0], pts[0]), 1e-9)
        self.assertLess(math.dist(segment_endpoints(out[-1])[1], pts[-1]), 1e-9)
        self.assertTrue(_is_chain(out, closed=False))
        self.assertEqual([type(s) for s in out], [LineSeg, CircleSeg])

    def test_005_noisy_free_curve_is_a_spline_within_tolerance(self):
        pts = [(x / 10, math.sin(x / 20) * 3 + 0.03 * math.sin(x * 1.7)) for x in range(200)]
        out = simplify_points(pts, tolerance=0.1, scale=2.0, closed=False, arcs=False, corner_turn_deg=35)
        self.assertTrue(all(isinstance(s, (BSplineSeg, LineSeg)) for s in out))
        self.assertTrue(_is_chain(out, closed=False))
        self.assertLessEqual(_max_distance(out, pts), 0.1 + 1e-6)
        spline = next(s for s in out if isinstance(s, BSplineSeg))
        self.assertLess(len(spline.control_points), 40)   # does not interpolate all 200 points

    def test_006_without_arcs_no_arc(self):
        pts = [(10 * math.cos(2 * math.pi * i / 90), 10 * math.sin(2 * math.pi * i / 90)) for i in range(90)]
        out = simplify_points(pts, tolerance=0.01, scale=2.0, arcs=False, corner_turn_deg=35)
        self.assertFalse(any(isinstance(s, CircleSeg) for s in out))
        self.assertTrue(_is_chain(out, closed=True))

    def test_007_lower_turn_more_corners(self):
        # octagon: turn of 45° at every vertex
        pts = []
        verts = [(10 * math.cos(math.pi / 4 * k), 10 * math.sin(math.pi / 4 * k)) for k in range(8)]
        for k in range(8):
            pts += _side(verts[k], verts[(k + 1) % 8], 15)
        self.assertEqual(len(simplify_points(pts, tolerance=0.05, scale=1.0, corner_turn_deg=40)), 8)
        self.assertTrue(all(isinstance(s, LineSeg) for s in simplify_points(pts, tolerance=0.05, scale=1.0,
                                                                             corner_turn_deg=40)))

    def test_008_degenerate_inputs(self):
        self.assertEqual(simplify_points([], tolerance=0.1, scale=1.0, corner_turn_deg=35), [])
        self.assertEqual(simplify_points([(0, 0), (0, 0)], tolerance=0.1, scale=1.0, corner_turn_deg=35), [])
        out = simplify_points([(0, 0), (3, 4)], tolerance=0.1, scale=1.0, closed=False, corner_turn_deg=35)
        self.assertEqual(out, [LineSeg(start=(0.0, 0.0), end=(3.0, 4.0))])


    def test_009_a_round_bend_is_not_a_corner(self):
        # two lines joined by an arc of radius 2.8 turning 40°, shorter than
        # `scale`, sampled every 0.05: a sharp corner there is 0.18 from the arc
        r, turn, step = 2.8, math.radians(40), 0.05
        pts = [(x * step - 10, 0.0) for x in range(200)]
        n = round(r * turn / step)
        pts += [(r * math.sin(turn * i / n), r - r * math.cos(turn * i / n)) for i in range(n)]
        end = (r * math.sin(turn), r - r * math.cos(turn))
        pts += [(end[0] + i * step * math.cos(turn), end[1] + i * step * math.sin(turn)) for i in range(201)]
        for corner_turn_deg in (35, None):
            with self.subTest(corner_turn_deg=corner_turn_deg):
                out = simplify_points(pts, tolerance=0.05, scale=2.0, closed=False, corner_turn_deg=corner_turn_deg)
                self.assertLessEqual(_max_distance(out, pts), 0.05 + 1e-6)

class TestFlatTopUnderMotion(unittest.TestCase):
    """a DP side is inside a curve if the turns at its ends all go the same way. A
    flat top parallel to the chord keeps all its points (tie in Douglas-Peucker):
    between two sides of the top the turn is exactly 0 at rest and noise of any
    sign under motion, and a side of the top became a curve facet or not
    depending on the motion (7 primitives or 8). Now a vertex on the line of its
    neighbours within FLOAT_NOISE does not turn."""

    MOTIONS = [(0.0, 0.0, 0.0), (1e-12, 0.0, 0.0), (-1e-12, 0.0, 0.0),
               (0.7, 3.1, -2.2), (2.4, -0.37, 0.61), (math.pi / 2, 0.0, 0.0)]

    @staticmethod
    def _bump():
        # a faceted bump (turns of 8°) with a flat top of 6 sides of 1
        pts, x, y, heading = [(0.0, 0.0)], 0.0, 0.0, 40.0
        for _ in range(5):
            x += math.cos(math.radians(heading))
            y += math.sin(math.radians(heading))
            pts.append((x, y))
            heading -= 8
        pts += [(x + k, y) for k in range(1, 7)]
        x += 6
        heading = -8
        for _ in range(5):
            x += math.cos(math.radians(heading))
            y += math.sin(math.radians(heading))
            pts.append((x, y))
            heading -= 8
        return pts

    def test_the_primitives_do_not_depend_on_the_motion(self):
        from tests.invariants import rigid
        kinds = set()
        for motion in self.MOTIONS:
            move_pt = rigid(*motion)[1]
            prims = simplify_points([move_pt(p) for p in self._bump()],
                                    tolerance=0.01, scale=0.5, closed=False, corner_turn_deg=35)
            kinds.add(tuple(type(p).__name__ for p in prims))
        # the arcs through the facets meet the flat top 4° off; a spline leaving along
        # it would need as many controls as the 6 points, and ran 0.25 off them
        self.assertEqual(kinds, {("CircleSeg",) + ("LineSeg",) * 6 + ("CircleSeg",)})



class TestOnePass(unittest.TestCase):
    """a curve written as points with a hook at the end, the last side going back by
    0.02. Before, the line and the conic were judged on the whole curve: at 0.02 a
    line left the hook's point at 0.021, at 0.005 an ellipse went round the other
    way and passed 0.15 from the points."""

    HOOK = [(0.0076, 0.0906), (0.0196, 0.0569), (0.0351, 0.0331), (0.0518, 0.0229), (0.0672, 0.0276), (0.0463, 0.0246)]

    def test_within_the_tolerance_both_ways(self):
        grey = LineString(self.HOOK)
        for tol in (0.02, 0.005, 0.001):
            prims = simplify_points(self.HOOK, tolerance=tol, scale=0.1, closed=False, corner_turn_deg=None)
            with self.subTest(tolerance=tol):
                self.assertLessEqual(_max_distance(prims, self.HOOK), tol + 1e-9)
                curve = [q for s_ in prims for q in s_.discretize(tolerance=1e-5)]
                self.assertLessEqual(max(grey.distance(SPoint(q)) for q in curve), tol + 1e-9)


def _corner(turn_deg, side, step=0.05):
    """Two straight sides of length `side` meeting at the origin, sampled every `step`."""
    th = math.radians(turn_deg)
    a = [(-side + i * step, 0.0) for i in range(int(round(side / step)) + 1)]
    b = [(math.cos(th) * i * step, math.sin(th) * i * step) for i in range(1, int(round(side / step)) + 1)]
    return a + b


class TestNoLeapForward(unittest.TestCase):
    """every point within tolerance of a piece, yet the piece far from them: the
    walk leaped forward between two near points. A side of a traced triangle
    whose ends rise into the corner roundings came back as an ellipse of ratio
    0.001 narrower than the tolerance, ends on one side, the other points on the
    other, running 51 mm round the far tip; an exact corner came back as a
    hyperbola with a = 1e-8, the walk crossing its vertex between two samples."""

    @staticmethod
    def _side_into_roundings():
        head = [(0.0, 0.137), (0.147, 0.036), (0.347, 0.005)]
        mid = [(0.547 + 0.2 * k, 0.0) for k in range(165)]
        length = mid[-1][0] + 0.547
        return head + mid + [(length - x, y) for x, y in reversed(head)]

    def _assert_near_the_points(self, prims, points, tolerance):
        grey = LineString(points)
        curve = [q for s in prims for q in s.discretize(tolerance=1e-4)]
        self.assertLessEqual(_max_distance(prims, points), tolerance + 1e-9)
        self.assertLessEqual(max(grey.distance(SPoint(q)) for q in curve), tolerance + 1e-9)

    def test_a_narrow_ellipse_does_not_run_round_its_tip(self):
        points = self._side_into_roundings()
        prims = simplify_points(points, tolerance=0.1, scale=2.0, closed=False, corner_turn_deg=35)
        self._assert_near_the_points(prims, points, 0.1)

    def test_a_corner_is_not_a_hyperbola(self):
        from topo.core.primitives.conics import HyperbolaSeg
        for turn in (30, 60, 90):
            points = _corner(turn, 1.0)
            prims = simplify_points(points, tolerance=0.05, scale=2.0, closed=False, corner_turn_deg=35)
            with self.subTest(turn=turn):
                self.assertFalse(any(isinstance(s, HyperbolaSeg) for s in prims))
                self._assert_near_the_points(prims, points, 0.05)


class TestStraightPiece(unittest.TestCase):
    """the line is the simplest family: points on a line are a line, whatever the
    split called the piece. It was never tried, and they came back as a spline or
    as a hyperbola of any size."""

    def test_points_on_a_line_are_a_line(self):
        from topo.core.geometry.fitting import _fit_curve
        for angle in (0, 17, 45, 90, 200):
            c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            for n in (4, 6, 16, 27):
                points = [(83.388 + 0.0183 * k * c, 207.061 + 0.0183 * k * s) for k in range(n)]
                for arcs in (True, False):
                    with self.subTest(angle=angle, n=n, arcs=arcs):
                        (line,) = _fit_curve(points, 0.02, arcs, 3)
                        self.assertIsInstance(line, LineSeg)
                        self.assertEqual((line.start, line.end), (points[0], points[-1]))

    def test_an_exact_vertical_is_not_a_huge_hyperbola(self):
        # semi-axis 1.3e11 mm: its polygon, walked from the vertex, never ended
        from topo.core.geometry.fitting import _fit_curve
        (line,) = _fit_curve([(83.388, 207.061 - 0.0183 * k) for k in range(16)], 0.02, True, 3)
        self.assertIsInstance(line, LineSeg)

    def test_a_flat_arc_is_not_a_line(self):
        # sagitta 0.001 on 0.3 mm: within the tolerance of a line, but curved
        from topo.core.geometry.fitting import _fit_curve
        r = 0.15 ** 2 / 2 / 0.001
        points = [(r * math.sin(a), r - r * math.cos(a)) for a in ((k - 10) * 0.015 / r for k in range(21))]
        (arc,) = _fit_curve(points, 0.02, True, 3)
        self.assertNotIsInstance(arc, LineSeg)


class TestPublicName(unittest.TestCase):

    def test_topo_geometry_has_it_with_the_points_noise_default(self):
        import topo
        from topo.precision import POINTS_NOISE
        pts = _rounded_square()
        self.assertEqual(topo.geometry.simplify_points(pts, scale=2.0, corner_turn_deg=35),
                         simplify_points(pts, tolerance=POINTS_NOISE, scale=2.0, corner_turn_deg=35))

    def test_the_experimental_name_warns_and_gives_the_same(self):
        import topo
        pts = _rounded_square()
        with self.assertWarns(FutureWarning):
            old = topo.experimental.simplify_points(pts, 0.1, 2.0, True, corner_turn_deg=35)
        self.assertEqual(old, topo.geometry.simplify_points(pts, tolerance=0.1, scale=2.0, corner_turn_deg=35))



def _turns_at_joints(primitives, closed):
    """Degrees the direction turns at each joint (the closing one too, if `closed`)."""
    from topo.core.geometry.regions import end_tangent
    pairs = list(zip(primitives, primitives[1:])) + ([(primitives[-1], primitives[0])] if closed else [])
    turns = []
    for a, b in pairs:
        u, v = end_tangent(a, True), end_tangent(b, False)
        turns.append(abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]))))
    return turns


class TestTangentJoints(unittest.TestCase):
    """where the points have no corner, consecutive primitives meet with one direction."""

    def test_smooth_wave_meets_tangent_everywhere(self):
        # before, lines, arcs and splines of this wave met up to several degrees off
        pts = [(x * 0.05, 0.3 * math.sin(x * 0.05 * math.pi)) for x in range(81)]
        out = simplify_points(pts, tolerance=0.02, scale=0.1, closed=False, corner_turn_deg=35)
        self.assertGreater(len(out), 1)
        self.assertLess(max(_turns_at_joints(out, closed=False)), 1e-6)
        self.assertLessEqual(_max_distance(out, pts), 0.02 + 1e-6)
        self.assertTrue(_is_chain(out, closed=False))

    def test_closed_contour_without_corners_has_no_seam(self):
        # a soft trefoil: no corner, no circle, no ellipse; before, one spline met
        # itself 1.7° off where the ring was opened
        pts = [((5 + 0.3 * math.cos(3 * a)) * math.cos(a), (5 + 0.3 * math.cos(3 * a)) * math.sin(a))
               for a in (2 * math.pi * i / 400 for i in range(400))]
        out = simplify_points(pts, tolerance=0.01, scale=2.0, corner_turn_deg=35)
        self.assertLess(max(_turns_at_joints(out, closed=True)), 1e-6)
        self.assertLessEqual(_max_distance(out, pts), 0.01 + 1e-6)
        self.assertTrue(_is_chain(out, closed=True))

    def test_a_tangent_spline_on_too_few_points_is_not_made(self):
        # traced raster: a cubic leaving a line along it through 3 points had one
        # control point too many; it passed through all three and ran 125 off them
        pts = [(831.4, -182.3), (832.3, -181.5), (833.3, -181.0), (834.3, -180.7), (835.3, -180.8), (836.3, -181.4),
               (836.9, -182.4), (837.9, -182.1), (838.0, -181.1), (837.4, -180.1), (837.0, -179.1), (837.5, -178.1)]
        out = simplify_points(pts, tolerance=0.3, scale=2.0, closed=False, corner_turn_deg=35)
        grey = LineString(pts)
        curve = [q for s in out for q in s.discretize(tolerance=1e-4)]
        self.assertLessEqual(max(grey.distance(SPoint(q)) for q in curve), 0.3 + 1e-9)
        self.assertLessEqual(_max_distance(out, pts), 0.3 + 1e-9)

    def test_no_round_where_the_sharp_corner_is_nearer_the_points(self):
        # traced raster: two lines turning less than corner_turn_deg met through a
        # round of radius 0.01, length 0.004, its least squares shrinking it to 0
        from topo.core.geometry.measure import segment_length
        pts = [(377.9, -96.1), (378.9, -96.6), (379.9, -97.2), (380.7, -98.1),
               (381.3, -99.1), (382.3, -99.9), (383.3, -100.4), (384.0, -101.4)]
        out = simplify_points(pts, tolerance=0.3, scale=2.0, closed=False, corner_turn_deg=35)
        self.assertGreater(min(segment_length(s) for s in out), 0.05)
        self.assertLessEqual(_max_distance(out, pts), 0.3 + 1e-9)
        self.assertTrue(_is_chain(out, closed=False))

    def test_a_line_between_two_rounds_is_not_eaten_whole(self):
        # traced raster: the round of a curve slid along the 2.6 line after it up
        # to its far end, leaving a line of length 0 and, at the next joint, a
        # round of radius 0
        from topo.core.geometry.measure import segment_length
        from topo.precision import SAME_POINT
        pts = [(395.825, -142.537), (396.0, -142.1), (396.1, -141.1), (396.1, -122.1), (396.0, -121.1),
               (395.5, -120.1), (395.3, -119.1), (395.3, -118.1), (395.2, -117.1), (394.2, -115.1),
               (393.8, -114.1), (393.7, -113.1), (393.5, -112.1), (393.1, -111.1), (392.8, -110.1),
               (392.0, -108.1), (391.5, -107.1), (390.9, -106.1), (390.4, -105.1), (389.8, -104.1),
               (389.1, -103.1), (388.5, -102.1), (386.7, -100.1), (386.2, -99.1), (385.4, -98.1),
               (384.4, -97.5), (383.5, -96.8)]
        for turn in (35, None):
            out = simplify_points(pts, tolerance=0.3, scale=2.0, closed=False, corner_turn_deg=turn)
            self.assertGreater(min(segment_length(s) for s in out), SAME_POINT)
            self.assertLessEqual(_max_distance(out, pts), 0.3 + 1e-9)
            self.assertTrue(_is_chain(out, closed=False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
