"""test_view_model_svg.py — to_view_model() + to_svg()

Fixtures tracked in the repo:
    golden_faces/example_4_polylines.dxf  — 4 parts, an inner circle each

The overlay is tested with a test element attached by hand: topo draws it from
its role and its geometry, without knowing what it is. Real holes, bends,
engravings: snapbend tests/flat/test_view_model_svg.py.
"""

import json
import math
import re
import unittest
import xml.etree.ElementTree as ET

import topo
import topo_dxf
from topo.model import Overlay
from topo import to_shapely
from topo.primitives import (BSplineSeg, CircleSeg, ClothoidSeg, EllipseSeg, FormulaSeg, HyperbolaSeg, LineSeg,
                             ParabolaSeg)
from tests.paths import DATA
from tests.svg_reader import drawn_curves

EXAMPLES = DATA
MULTI_PART   = EXAMPLES / "golden_faces" / "example_4_polylines.dxf"


class _Mark:
    """Test overlay element: an inner circle re-read by a consumer."""
    role = "my_circle"

    def __init__(self, contour, center, diameter):
        self.segments = contour.segments
        self._center, self._diameter = center, diameter

    def to_dict(self):
        return {"center": self._center, "diameter": self._diameter, "kind": "test"}


def _result(path):
    doc = topo_dxf.load_dxf(str(path))
    result = topo.heal(doc).faces()
    for cluster in result.clusters:
        marks = []
        for inner in cluster.inners:
            c = to_shapely(inner).centroid
            marks.append(_Mark(inner, (c.x, c.y), 2 * (to_shapely(inner).area / 3.141592653589793) ** 0.5))
        cluster.inners = []
        cluster.overlay = Overlay()
        cluster.overlay.attach("my_circles", marks)
    return result


class TestFrame(unittest.TestCase):
    """Whatever is drawn is inside the image."""

    @staticmethod
    def _frame(item, **options):
        """(xmin, ymin, xmax, ymax) of the image, Y down."""
        root = ET.fromstring(topo.experimental.to_svg(item, padding=0, **options))
        x, y, w, h = map(float, root.get("viewBox").split())
        return x, y, x + w, y + h

    def setUp(self):
        line = topo.primitives.LineSeg((50, 0), (80, 0))
        self.result = topo.heal(topo.load_segments(topo.geometry.rectangle(20, 10) + [line])).faces()

    def test_a_loose_curve_beside_the_clusters(self):
        self.assertEqual(len(self.result.loose), 1)
        self.assertEqual(self._frame(self.result), (-10, -5, 80, 5))
        self.assertEqual(self._frame(self.result, include_loose=False), (-10, -5, 10, 5))
        self.assertEqual(self._frame(self.result, units="mm"), (-10, -5, 80, 5))
        # the view model's box is still the clusters'
        self.assertEqual(topo.experimental.to_view_model(self.result)["bbox"], [-10, -5, 10, 5])

    def test_a_text_beside_the_clusters(self):
        self.result.texts.append(topo.Text((0, 30), "ABCDE", height=4))
        xmin, ymin, xmax, ymax = self._frame(self.result, include_loose=False)
        self.assertEqual((xmin, xmax, ymax - ymin), (-10, 12, 39))      # 5 letters, from Y -5 to 34
        self.assertEqual(self._frame(self.result, include_loose=False, include_texts=False), (-10, -5, 10, 5))

    def test_a_turned_text(self):
        self.result.texts.append(topo.Text((0, 0), "ABCDE", height=4, rotation=90))
        xmin, ymin, xmax, ymax = self._frame(self.result, include_loose=False)
        self.assertAlmostEqual(ymax - ymin, 17)                         # upwards, from Y -5 to 12

    def test_an_overlay_element_beside_the_clusters(self):
        (cluster,) = self.result.clusters
        self.result.promote(self.result.loose[0], cluster, "marks")
        cluster.overlay.get("marks")[0].role = "mark"
        self.assertEqual(self._frame(self.result), (-10, -5, 80, 5))


class TestBareGeometry(unittest.TestCase):
    """The same things `to_dxf` takes, with no reading in between."""

    SHAPE = topo.geometry.rectangle(20, 10) + topo.geometry.circle(3, center=(40, 0))

    def _items(self):
        doc = topo.load_segments(self.SHAPE, role="axis")
        return {"segments": self.SHAPE, "document": doc, "network": topo.heal(doc, is_structural=lambda role: True),
                "edges": doc.edges, "curve": topo.model.ClosedCurve("axis", self.SHAPE[4:])}

    def test_every_curve_is_drawn_and_in_the_frame(self):
        for name, item in self._items().items():
            with self.subTest(name):
                vm = topo.experimental.to_view_model(item)
                count = 1 if name == "curve" else 5
                self.assertEqual((vm["clusters"], len(vm["loose"]), vm["is_valid"]), ([], count, True))
                self.assertEqual({e["role"] for e in vm["loose"]}, {"unknown" if name == "segments" else "axis"})
                self.assertEqual(vm["bbox"], [37, -3, 43, 3] if name == "curve" else [-10, -5, 43, 5])
                root = ET.fromstring(topo.experimental.to_svg(item))
                drawn = [e for e in root.iter() if e.tag.rsplit("}")[-1] in ("path", "circle")]
                self.assertEqual(len(drawn), count)

    def test_a_curve_beside_a_cluster_is_in_the_frame(self):
        (cluster,) = topo.heal(topo.load_segments(topo.geometry.rectangle(20, 10))).faces().clusters
        vm = topo.experimental.to_view_model([cluster, topo.geometry.circle(3, center=(40, 0))])
        self.assertEqual((len(vm["clusters"]), len(vm["loose"]), vm["bbox"]), (1, 1, [-10, -5, 43, 5]))

    def test_refused_like_a_result(self):
        with self.assertRaises(ValueError):
            topo.experimental.to_svg(topo.heal(topo.load_segments([])), allow_invalid=False)
        with self.assertRaises(TypeError):
            topo.experimental.to_svg("part.dxf")


class TestViewModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = _result(MULTI_PART)
        cls.vm = topo.experimental.to_view_model(cls.result)

    def test_json_serializable(self):
        json.dumps(self.vm)

    def test_top_level_shape(self):
        for key in ("source_file", "is_valid", "cluster_count", "bbox",
                    "clusters", "palette", "loose", "texts"):
            self.assertIn(key, self.vm)
        self.assertEqual(self.vm["cluster_count"], len(self.vm["clusters"]))
        self.assertEqual(self.vm["cluster_count"], 4)
        self.assertEqual(len(self.vm["bbox"]), 4)

    def test_part_outer_geometry(self):
        cluster = self.vm["clusters"][0]
        self.assertGreaterEqual(len(cluster["outer"]["curves"]), 1)
        self.assertNotIn("points", cluster["outer"])
        self.assertTrue(cluster["outer"]["closed"])
        self.assertEqual(cluster["outer"]["color"], "#00ff00")  # green = outer

    def test_overlay_entry_carries_to_dict_fields(self):
        marks = [m for p in self.vm["clusters"] for m in p["features"]["my_circles"]]
        self.assertTrue(marks)
        m = marks[0]
        self.assertEqual(m["role"], "my_circle")
        self.assertEqual(m["kind"], "test")
        self.assertTrue(m["closed"])
        self.assertGreater(m["diameter"], 0)
        self.assertEqual(len(m["center"]), 2)

    def test_toggles_drop_sections(self):
        vm = topo.experimental.to_view_model(self.result, include_loose=False,
                                 include_texts=False)
        self.assertNotIn("loose", vm)
        self.assertNotIn("annotations", vm)

    def test_invalid_result_does_not_raise(self):
        empty = topo.Result(clusters=[], errors=["boom"])
        vm = topo.experimental.to_view_model(empty)
        self.assertFalse(vm["is_valid"])
        self.assertEqual(vm["clusters"], [])
        self.assertIsNone(vm["bbox"])


class TestViewModelCurves(unittest.TestCase):
    """Each primitive travels with its type and numbers, and can be drawn from them."""

    @staticmethod
    def _entry(segment, **options):
        (entry,) = topo.experimental.to_view_model(segment, **options)["loose"]
        (curve,) = json.loads(json.dumps(entry))["curves"]
        return curve

    def test_the_words_of_load_geometry(self):
        for name in ("line", "arc", "clockwise arc", "ellipse", "axis given as the short one"):
            segment = TestCurvesAreCurves.CURVES[name][0]
            with self.subTest(name):
                (edge,) = topo.load_geometry([self._entry(segment)]).edges
                self.assertIs(type(edge.segment), type(segment))
                self.assertLessEqual(topo.geometry.hausdorff(segment, edge.segment, tolerance=1e-4).distance, 1e-3)

    def test_the_others_name_themselves_and_carry_beziers(self):
        for name, numbers in (("parabola", {"vertex": [0, 0], "focus": [0, 5]}),
                              ("hyperbola", {"center": [0, 0], "major_axis": [10, 0], "ratio": 0.7}),
                              ("clothoid", {"origin": [0, 0], "angle": 0.3, "a": 50, "left": True}),
                              ("involute", {"center": [0, 0], "base_radius": 20}),
                              ("formula", {"x": "t", "y": "10 * sin(t)"}),
                              ("cubic spline", {"degree": 3, "control_point_count": 5, "rational": False}),
                              ("rational spline", {"degree": 3, "control_point_count": 5, "rational": True})):
            segment = TestCurvesAreCurves.CURVES[name][0]
            for tolerance in (0.1, 0.001):
                with self.subTest(name, tolerance=tolerance):
                    curve = self._entry(segment, tolerance=tolerance)
                    self.assertEqual(curve["type"], name.split()[-1])
                    self.assertEqual({k: curve[k] for k in numbers}, numbers)
                    drawn = [s for piece in curve["beziers"] for s in topo.geometry.bezier(piece)]
                    self.assertLessEqual(
                        topo.geometry.hausdorff(segment, drawn, tolerance=tolerance / 5).distance, tolerance)

    def test_tolerance_is_positive(self):
        with self.assertRaises(ValueError):
            topo.experimental.to_view_model(LineSeg((0, 0), (1, 0)), tolerance=0)


class TestToSvg(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = _result(MULTI_PART)
        cls.svg = topo.experimental.to_svg(cls.result)

    def test_is_well_formed_xml(self):
        root = ET.fromstring(self.svg)
        self.assertTrue(root.tag.endswith("svg"))

    def test_has_viewbox_and_geometry(self):
        self.assertIn("viewBox=", self.svg)
        self.assertRegex(self.svg, r"<(path|circle)\b")

    def test_overlay_circles_render_as_circles_by_default(self):
        self.assertIn("<circle", self.svg)

    def test_the_circle_an_element_declares_or_its_own_segments(self):
        (cluster,) = topo.heal(topo.load_segments(topo.geometry.rectangle(20, 10))).faces().clusters
        hexagon = topo.model.ClosedCurve("my_circle", topo.geometry.regular_polygon(6, 2))
        cluster.overlay = Overlay()
        cluster.overlay.attach("my_circles", [_Mark(hexagon, (0, 0), 4)])
        declared = drawn_curves(topo.experimental.to_svg(cluster))[1]
        self.assertEqual([type(s).__name__ for s in declared], ["CircleSeg"])
        own = drawn_curves(topo.experimental.to_svg(cluster, true_circles=False))[1]
        self.assertEqual([type(s).__name__ for s in own], ["LineSeg"] * 6)

    def test_one_group_per_part(self):
        self.assertEqual(len(re.findall(r'data-cluster="', self.svg)), 4)

    def test_transparent_background(self):
        svg = topo.experimental.to_svg(self.result, background=None)
        self.assertNotIn("<rect", svg.split("<g")[0])

    def test_empty_result_returns_valid_svg(self):
        empty = topo.Result(clusters=[], errors=["boom"])
        ET.fromstring(topo.experimental.to_svg(empty))


class TestCurvesAreCurves(unittest.TestCase):
    """The image read back (`svg_reader`) is topo's geometry within the tolerance,
    with no polyline in it."""

    POINTS = [(0, 0), (10, 30), (30, -20), (40, 10), (60, 0)]
    KNOTS = [0, 0, 0, 0, 0.5, 1, 1, 1, 1]
    CURVES = {      # primitive, the commands that draw it
        "line": (LineSeg((1, 2), (30.123456, -4)), "L"),
        "arc": (CircleSeg((5, 5), 30, 0.3, 2.0), "A"),
        "clockwise arc": (CircleSeg((5, 5), 30, 1.0, -2.5, ccw=False), "A"),
        "almost half a turn": (CircleSeg((0, 0), 1000, 0.1, 0.1 + math.pi - 1e-7), "A"),
        "almost a whole turn": (CircleSeg((0, 0), 1000, 0.1, 0.1 - 1e-4), "A"),
        "flat arc": (CircleSeg((0, -1e6), 1e6, 1.5707, 1.5709), "A"),
        "ellipse": (EllipseSeg((3, 4), (20, 10), 0.4, 0, 2 * math.pi), "A"),
        "thin ellipse round its tip": (EllipseSeg((3, 4), (200, 100), 0.001, -0.8, 0.7), "A"),
        "axis given as the short one": (EllipseSeg((3, 4), (2, 1), 9.0, 2.0, -1.0, ccw=False), "A"),
        "cubic spline": (BSplineSeg(3, POINTS, KNOTS), "C"),
        "quadratic spline": (BSplineSeg(2, POINTS, [0, 0, 0, 1, 2, 3, 3, 3]), "Q"),
        "parabola": (ParabolaSeg((0, 0), (0, 5), -20, 13), "Q"),
        "rational spline": (BSplineSeg(3, POINTS, KNOTS, [1, 5, 0.3, 2, 1]), "C"),
        "hyperbola": (HyperbolaSeg((0, 0), (10, 0), 0.7, -2, 1.5), "C"),
        "clothoid": (ClothoidSeg((0, 0), 0.3, 50, -90, 120), "C"),
        "involute": (topo.geometry.involute(20, 3)[0], "C"),
        "formula": (FormulaSeg("t", "10 * sin(t)", 0, 9), "C"),
    }

    def _stray(self, segments, drawn, tolerance):
        return topo.geometry.hausdorff(segments, drawn, tolerance=tolerance / 20).distance

    def test_every_primitive(self):
        for name, (segment, command) in self.CURVES.items():
            for tolerance in (0.1, 0.001):
                with self.subTest(name, tolerance=tolerance):
                    svg = topo.experimental.to_svg(segment, tolerance=tolerance)
                    (d,) = re.findall(r'd="([^"]*)"', svg)
                    self.assertEqual(set(re.findall("[A-Y]", d)), {"M", command})
                    (drawn,) = drawn_curves(svg)
                    self.assertLessEqual(self._stray(segment, drawn, tolerance), tolerance)

    def test_a_circle_is_a_circle(self):
        svg = topo.experimental.to_svg(topo.geometry.circle(3, center=(40, 0.5)))
        self.assertIn('<circle cx="40" cy="0.5" r="3"', svg)
        self.assertNotIn("<path", svg)

    def test_drawings(self):
        for name in ("golden_faces/quadro_fori_spline.DXF", "golden_faces/poly_spline_part.DXF",
                     "golden_faces/flangia_scantonata.DXF"):
            doc = topo_dxf.load_dxf(str(DATA / name))
            drawn = drawn_curves(topo.experimental.to_svg(doc))
            self.assertEqual(len(drawn), len(doc.edges))
            for edge, curves in zip(doc.edges, drawn):
                self.assertLessEqual(self._stray(edge.segment, curves, 0.001), 0.001, name)

    def test_a_contour_is_one_closed_path(self):
        shape = topo.geometry.rounded_rectangle(40, 20, 5)
        (cluster,) = topo.heal(topo.load_segments(shape)).faces().clusters
        svg = topo.experimental.to_svg(cluster)
        (d,) = re.findall(r'd="([^"]*)"', svg)
        self.assertEqual((d.count("M"), d.count("L"), d.count("A"), d[-1]), (1, 4, 4, "Z"))
        self.assertLessEqual(self._stray(shape, drawn_curves(svg)[0], 0.001), 0.001)

    def test_a_jump_is_not_drawn_over(self):
        broken = [LineSeg((0, 0), (10, 0)), LineSeg((10, 0.5), (10, 10)), LineSeg((10, 10), (0, 0))]
        svg = topo.experimental.to_svg(topo.model.ClosedCurve("unknown", broken))
        self.assertIn('d="M0 0L10 0M10 0.5L10 10L0 0"', svg)

    def test_the_tolerance_sets_the_decimals(self):
        line = LineSeg((0, 0), (1 / 3, 1))
        for tolerance, x in ((0.1, "0.33"), (0.001, "0.3333"), (1e-5, "0.333333")):
            self.assertIn(f"L{x} 1", topo.experimental.to_svg(line, tolerance=tolerance))
        with self.assertRaises(ValueError):
            topo.experimental.to_svg(line, tolerance=0)


if __name__ == "__main__":
    unittest.main()
