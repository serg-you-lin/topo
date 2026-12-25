# tests/engine/geometry/test_shape.py
"""`contour_shape`: shape facts of a closed contour."""

import math
import unittest

import topo
from topo.core.primitives.line import LineSeg
from topo.core.primitives.spline import BSplineSeg
from topo.core.primitives.conics import CircleSeg, EllipseSeg
from topo.core.geometry.shape import (
    CIRCLE, ELLIPSE, OTHER, POLYGON, RECTANGLE, STADIUM, ShapeKind, contour_shape, merge_runs,
)
from topo.core.topology.edge import Edge
from topo.model.document import Document

# max_gap has no default; island_gap no longer exists
MAX_GAP = 0.5


def _ring(*pts):
    return [LineSeg(start=pts[i], end=pts[(i + 1) % len(pts)]) for i in range(len(pts))]


def _stadium(c1, c2, r):
    """Horizontal stadium between the centres c1 and c2 (same y), walked counter-clockwise."""
    (x1, y), (x2, _) = c1, c2
    return [
        LineSeg(start=(x1, y - r), end=(x2, y - r)),
        CircleSeg(center=c2, radius=r, start_angle=-math.pi / 2, end_angle=math.pi / 2, ccw=True),
        LineSeg(start=(x2, y + r), end=(x1, y + r)),
        CircleSeg(center=c1, radius=r, start_angle=math.pi / 2, end_angle=3 * math.pi / 2, ccw=True),
    ]


class TestOrientedBbox(unittest.TestCase):
    """`oriented_bbox`: the rectangle of smallest area."""

    g = topo.geometry

    def assertBox(self, box, center, length, width, angle, delta=1e-9):
        self.assertLess(math.dist(box.center, center), delta)
        self.assertAlmostEqual(box.length, length, delta=delta)
        self.assertAlmostEqual(box.width, width, delta=delta)
        self.assertAlmostEqual(box.angle, angle, delta=1e-3)

    def test_a_shape_with_axes_gives_them_back(self):
        for name, build in (("rectangle", self.g.rectangle), ("ellipse", self.g.ellipse), ("stadium", self.g.stadium),
                            ("superellipse", lambda *a, **k: self.g.superellipse(*a, 4, **k))):
            for angle, center in ((0, (0, 0)), (33, (5, -7)), (170, (1e5, 1e5))):
                with self.subTest(name, angle=angle):
                    self.assertBox(self.g.oriented_bbox(build(30, 10, center=center, angle=angle)), center, 30, 10, angle)

    def test_an_l_has_the_centre_of_the_rectangle_not_the_centroid(self):
        ell = self.g.polygon([(0, 0), (100, 0), (100, 10), (10, 10), (10, 60), (0, 60)])
        self.assertBox(self.g.oriented_bbox(ell), (50, 30), 100, 60, 0)

    def test_equally_small_the_smallest_angle(self):
        self.assertBox(self.g.oriented_bbox(self.g.circle(4, center=(1, 2))), (1, 2), 8, 8, 0)
        self.assertAlmostEqual(self.g.oriented_bbox(self.g.regular_polygon(3, 10, angle=17)).angle, 47)
        self.assertAlmostEqual(self.g.oriented_bbox(self.g.rectangle(10, 10, angle=120)).angle, 30)

    def test_no_angle_gives_a_smaller_one_and_every_point_is_inside(self):
        shapes = {"arc": [CircleSeg((0, 0), 5, 0.3, 2.0)], "clothoid": self.g.clothoid(20, 50),
                  "spline": self.g.bezier([(0, 0), (10, 30), (40, -20), (50, 10)]),
                  "formula": self.g.epitrochoid(9, 3, 1, 2 * math.pi),
                  "loose": self.g.circle(2) + [LineSeg((9, 9), (12, 5))]}
        for name, segments in shapes.items():
            box = self.g.oriented_bbox(segments)
            points = [p for s in segments for p in s.discretize(tolerance=1e-4)]
            for k in range(180):
                c, s = math.cos(math.radians(k / 2)), math.sin(math.radians(k / 2))
                across, along = [x * c + y * s for x, y in points], [y * c - x * s for x, y in points]
                around = (max(across) - min(across) + 4e-4) * (max(along) - min(along) + 4e-4)
                self.assertLessEqual(box.length * box.width, around, (name, k))
            c, s = math.cos(math.radians(box.angle)), math.sin(math.radians(box.angle))
            for x, y in points:
                dx, dy = x - box.center[0], y - box.center[1]
                self.assertLessEqual(abs(dx * c + dy * s), box.length / 2 + 1e-6, name)
                self.assertLessEqual(abs(dy * c - dx * s), box.width / 2 + 1e-6, name)

    def test_a_line_and_nothing(self):
        self.assertBox(self.g.oriented_bbox([LineSeg((3, 4), (0, 0))]), (1.5, 2), 5, 0, math.degrees(math.atan2(4, 3)))
        with self.assertRaises(ValueError):
            self.g.oriented_bbox([])


class TestContourShape(unittest.TestCase):

    def test_circle(self):
        s = contour_shape([CircleSeg(center=(10, 20), radius=3)])
        self.assertEqual(s.kind, CIRCLE)
        self.assertAlmostEqual(s.diameter, 6)
        self.assertEqual(s.center, (10, 20))
        self.assertIsNone(s.angle)

    def test_circle_in_four_arcs(self):
        arcs = [CircleSeg(center=(0, 0), radius=5, start_angle=k * math.pi / 2,
                       end_angle=(k + 1) * math.pi / 2) for k in range(4)]
        s = contour_shape(arcs)
        self.assertEqual(s.kind, CIRCLE)
        self.assertAlmostEqual(s.diameter, 10)

    def test_stadium_shape(self):
        s = contour_shape(_stadium((0, 0), (20, 0), 4))
        self.assertEqual(s.kind, STADIUM)
        self.assertAlmostEqual(s.length, 28)
        self.assertAlmostEqual(s.width, 8)
        self.assertAlmostEqual(s.angle, 0)
        self.assertEqual(s.center, (10, 0))

    def test_rotated_rectangle(self):
        c, a = math.cos(math.radians(30)), math.sin(math.radians(30))
        pts = [(0, 0), (40 * c, 40 * a), (40 * c - 10 * a, 40 * a + 10 * c), (-10 * a, 10 * c)]
        s = contour_shape(_ring(*pts))
        self.assertEqual(s.kind, RECTANGLE)
        self.assertAlmostEqual(s.length, 40)
        self.assertAlmostEqual(s.width, 10)
        self.assertAlmostEqual(s.angle, 30)

    def test_broken_side_stays_rectangle(self):
        s = contour_shape(_ring((0, 0), (50, 0), (100, 0), (100, 30), (0, 30)))
        self.assertEqual(s.kind, RECTANGLE)
        self.assertEqual(s.sides, 4)

    def test_crooked_rectangle_beyond_same_point_is_a_polygon(self):
        # every measure within SAME_POINT, no similarity margin (with 1% it was a rectangle)
        self.assertEqual(contour_shape(_ring((0, 0), (100, 0), (100, 50.5), (0, 50))).kind, POLYGON)
        self.assertEqual(contour_shape(_ring((0, 0), (100, 0), (100, 50.0005), (0, 50))).kind, RECTANGLE)

    def test_polygon_plain(self):
        s = contour_shape(_ring((0, 0), (10, 0), (5, 8)))
        self.assertEqual(s.kind, POLYGON)
        self.assertEqual(s.sides, 3)

    def test_other(self):
        # rectangle with a filleted corner
        segs = [LineSeg(start=(0, 0), end=(20, 0)),
                LineSeg(start=(20, 0), end=(20, 5)),
                CircleSeg(center=(15, 5), radius=5, start_angle=0, end_angle=math.pi / 2),
                LineSeg(start=(15, 10), end=(0, 10)),
                LineSeg(start=(0, 10), end=(0, 0))]
        self.assertEqual(contour_shape(segs).kind, OTHER)

    def test_void(self):
        self.assertIsNone(contour_shape([]))


class TestShapeKindStable(unittest.TestCase):
    """the list of kinds is closed and a contour's kind does not change in 1.x. An
    extra kind, or a contour that changes kind, must break here."""

    def test_closed_list(self):
        self.assertEqual({k.value for k in ShapeKind},
                         {"circle", "ellipse", "stadium", "rectangle", "polygon", "other"})

    def test_the_kind_compares_and_prints_as_a_string(self):
        s = contour_shape([CircleSeg(center=(0, 0), radius=1)])
        self.assertEqual(s.kind, "circle")
        self.assertEqual(f"{s.kind}", "circle")
        self.assertEqual(s.to_dict()["kind"], "circle")

    def test_square_is_a_rectangle(self):
        s = contour_shape(_ring((0, 0), (10, 0), (10, 10), (0, 10)))
        self.assertEqual(s.kind, RECTANGLE)
        self.assertAlmostEqual(s.length, s.width)

    def test_ellipse(self):
        s = contour_shape([EllipseSeg(center=(1, 2), major_axis=(10, 0), ratio=0.5,
                                      start_param=0, end_param=2 * math.pi)])
        self.assertEqual(s.kind, ELLIPSE)
        self.assertAlmostEqual(s.length, 20)
        self.assertAlmostEqual(s.width, 10)
        self.assertAlmostEqual(s.angle, 0)
        self.assertEqual(s.center, (1, 2))

    def test_ellipse_with_equal_axes_is_a_circle(self):
        # the same points as a circle, exactly: not an approximation
        s = contour_shape([EllipseSeg(center=(0, 0), major_axis=(0, 4), ratio=1.0,
                                      start_param=0, end_param=2 * math.pi)])
        self.assertEqual(s.kind, CIRCLE)
        self.assertAlmostEqual(s.diameter, 8)

    def test_hole_in_isometry_in_two_halves(self):
        # a circle seen in isometry, split by two nodes: two halves of the same
        # ellipse, the second with the major axis turned by 180°
        top = EllipseSeg(center=(0, 0), major_axis=(10, 0), ratio=0.5, start_param=0, end_param=math.pi)
        bottom = EllipseSeg(center=(0, 0), major_axis=(-10, 0), ratio=0.5, start_param=0, end_param=math.pi)
        s = contour_shape([top, bottom])
        self.assertEqual(s.kind, ELLIPSE)
        self.assertAlmostEqual(s.length, 20)
        self.assertAlmostEqual(s.width, 10)
        self.assertEqual(s.sides, 2)

    def test_half_ellipse_is_not_an_ellipse(self):
        half = EllipseSeg(center=(0, 0), major_axis=(10, 0), ratio=0.5, start_param=0, end_param=math.pi)
        self.assertEqual(contour_shape([half, LineSeg(start=(-10, 0), end=(10, 0))]).kind, OTHER)

    def test_circle_made_of_splines_stays_other(self):
        # exact circle as a rational quadratic NURBS: the rule reads the primitives as
        # they are, the recognition is a step of the caller
        w = math.sqrt(2) / 2
        spline = BSplineSeg(
            degree=2,
            control_points=[(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1), (1, 0)],
            knots=[0, 0, 0, .25, .25, .5, .5, .75, .75, 1, 1, 1],
            weights=[1, w, 1, w, 1, w, 1, w, 1],
        )
        self.assertEqual(contour_shape([spline]).kind, OTHER)

    def test_filleted_rectangle_and_other(self):
        # four corners at radius 2: one more measure than the record is needed
        r = 2
        segs = [LineSeg(start=(r, 0), end=(20 - r, 0)),
                CircleSeg(center=(20 - r, r), radius=r, start_angle=-math.pi / 2, end_angle=0),
                LineSeg(start=(20, r), end=(20, 10 - r)),
                CircleSeg(center=(20 - r, 10 - r), radius=r, start_angle=0, end_angle=math.pi / 2),
                LineSeg(start=(20 - r, 10), end=(r, 10)),
                CircleSeg(center=(r, 10 - r), radius=r, start_angle=math.pi / 2, end_angle=math.pi),
                LineSeg(start=(0, 10 - r), end=(0, r)),
                CircleSeg(center=(r, r), radius=r, start_angle=math.pi, end_angle=3 * math.pi / 2)]
        self.assertEqual(contour_shape(segs).kind, OTHER)


class TestMeasuresOnThePrimitives(unittest.TestCase):
    """`length`/`width` of `other` measured on the curve, not on the inscribed polygon."""

    def test_d_rotated(self):
        # semicircle r 10 closed by the diameter, rotated by 20°: 20 × 10 exact, while
        # the inscribed polygon is shorter by up to 2·tol
        a = math.radians(20)
        arc = CircleSeg(center=(5, 7), radius=10, start_angle=a - math.pi / 2, end_angle=a + math.pi / 2)
        s = contour_shape([arc, LineSeg(start=arc._point_at(a + math.pi / 2),
                                        end=arc._point_at(a - math.pi / 2))])
        self.assertEqual(s.kind, OTHER)
        self.assertAlmostEqual(s.length, 20, places=9)
        self.assertAlmostEqual(s.width, 10, places=9)

    def test_large_d_beyond_the_tolerance(self):
        # the same D at r 500: the polyline at tol 0.01 falls short by nearly 0.01 on
        # the width (sagitta), the measure does not
        a = math.radians(20)
        arc = CircleSeg(center=(0, 0), radius=500, start_angle=a - math.pi / 2, end_angle=a + math.pi / 2)
        s = contour_shape([arc, LineSeg(start=arc._point_at(a + math.pi / 2),
                                        end=arc._point_at(a - math.pi / 2))])
        self.assertAlmostEqual(s.length, 1000, places=7)
        self.assertAlmostEqual(s.width, 500, places=7)

    def test_spline_measured_on_the_curve(self):
        from topo.core.geometry.measure import segment_reach
        from topo.core.geometry.spline_fit import interpolate_bspline
        pts = [(50 * math.cos(t), 50 * math.sin(t)) for t in (i * 2 * math.pi / 12 for i in range(13))]
        cp, kn = interpolate_bspline(pts, 3)
        spline = BSplineSeg(degree=3, control_points=cp, knots=kn)
        dense = spline.discretize(tolerance=1e-7)
        for d in ((1, 0), (0, 1), (1, 1), (-0.3, 1)):
            n = math.hypot(*d)
            proj = [(p[0] * d[0] + p[1] * d[1]) / n for p in dense]
            lo, hi = segment_reach(spline, d)
            # the true curve reaches at least where its points reach, and not beyond the dense tolerance
            self.assertLessEqual(lo, min(proj) + 1e-9)
            self.assertGreaterEqual(hi, max(proj) - 1e-9)
            self.assertAlmostEqual(lo, min(proj), delta=1e-6)
            self.assertAlmostEqual(hi, max(proj), delta=1e-6)

    def test_rotated_ellipse(self):
        from topo.core.geometry.measure import segment_reach
        a = math.radians(20)
        e = EllipseSeg(center=(3, 4), major_axis=(10 * math.cos(a), 10 * math.sin(a)),
                       ratio=0.4, start_param=0, end_param=2 * math.pi)
        half = math.hypot(10 * math.cos(a), 4 * math.sin(a))
        lo, hi = segment_reach(e, (1, 0))
        self.assertAlmostEqual(lo, 3 - half, places=12)
        self.assertAlmostEqual(hi, 3 + half, places=12)

    def test_arc_not_passing_through_the_end(self):
        from topo.core.geometry.measure import segment_reach
        # top-right quarter walked backwards: along x it goes from 0 to r, never to −r
        arc = CircleSeg(center=(0, 0), radius=4, start_angle=math.pi / 2, end_angle=0, ccw=False)
        lo, hi = segment_reach(arc, (1, 0))
        self.assertAlmostEqual(lo, 0, places=12)
        self.assertAlmostEqual(hi, 4, places=12)


def _edge(seg):
    pts = seg.discretize()
    return Edge(role="unknown", start=pts[0], end=pts[-1], segment=seg)


class TestContourShapeOnIslands(unittest.TestCase):
    """The same shape fact from the two readings."""

    def _doc(self):
        segs = (_ring((0, 0), (100, 0), (100, 50), (0, 50))
                + [CircleSeg(center=(15, 25), radius=4)]
                + _stadium((40, 25), (70, 25), 5))
        return Document(edges=[_edge(s) for s in segs], texts=[],
                             source_path="")

    def _kinds(self, cluster):
        return sorted(contour_shape(c).kind for c in cluster.inners)

    def test_outlines(self):
        # outlines() makes no inner; the pieces that close by themselves are in loose
        result = topo.heal(self._doc(), max_gap=MAX_GAP).outlines()
        self.assertEqual(contour_shape(result.clusters[0].outer).kind, RECTANGLE)
        kinds = sorted(s.kind for s in map(contour_shape, result.loose) if s is not None)
        self.assertEqual(kinds, [CIRCLE, STADIUM])

    def test_heal(self):
        cluster = topo.heal(self._doc()).faces().clusters[0]
        self.assertEqual(contour_shape(cluster.outer).kind, RECTANGLE)
        self.assertEqual(self._kinds(cluster), [CIRCLE, STADIUM])



class TestMergeRuns(unittest.TestCase):

    def test_arcs_across_angle_zero_add_their_sweeps(self):
        # from 3π/2 to 2π and from 0 to π/2: a single arc of π, not one of null sweep
        ring = [CircleSeg(center=(0, 0), radius=1, start_angle=3 * math.pi / 2, end_angle=2 * math.pi, ccw=True),
                CircleSeg(center=(0, 0), radius=1, start_angle=0.0, end_angle=math.pi / 2, ccw=True),
                LineSeg(start=(0, 1), end=(0, -1))]
        merged, _ = merge_runs(ring, [None] * 3)
        self.assertEqual(len(merged), 2)
        self.assertAlmostEqual(merged[0]._sweep(), math.pi)
        self.assertAlmostEqual(math.cos(merged[0].end_angle), 0)
        self.assertAlmostEqual(math.sin(merged[0].end_angle), 1)


if __name__ == "__main__":
    unittest.main()
