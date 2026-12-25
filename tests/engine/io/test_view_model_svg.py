"""test_view_model_svg.py — to_view_model() + to_svg()

Fixtures tracked in the repo:
    golden_faces/example_4_polylines.dxf  — 4 parts, an inner circle each

The overlay is tested with a test element attached by hand: topo draws it from
its role and its geometry, without knowing what it is. Real holes, bends,
engravings: snapbend tests/flat/test_view_model_svg.py.
"""

import json
import re
import unittest
import xml.etree.ElementTree as ET

import topo
import topo_dxf
from topo.model import Overlay
from topo import to_shapely
from tests.paths import DATA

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
                drawn = [e for e in root.iter() if e.tag.rsplit("}")[-1] in ("polyline", "polygon", "circle")]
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
        self.assertGreaterEqual(len(cluster["outer"]["points"]), 3)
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

    def test_every_point_is_xy_pair(self):
        for cluster in self.vm["clusters"]:
            for pt in cluster["outer"]["points"]:
                self.assertEqual(len(pt), 2)
                self.assertIsInstance(pt[0], (int, float))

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
        self.assertRegex(self.svg, r"<(polygon|polyline|circle)\b")

    def test_overlay_circles_render_as_circles_by_default(self):
        self.assertIn("<circle", self.svg)

    def test_overlay_circles_as_polygons_when_disabled(self):
        svg = topo.experimental.to_svg(self.result, true_circles=False)
        self.assertEqual(svg.count("<circle"), 0)

    def test_one_group_per_part(self):
        self.assertEqual(len(re.findall(r'data-cluster="', self.svg)), 4)

    def test_transparent_background(self):
        svg = topo.experimental.to_svg(self.result, background=None)
        self.assertNotIn("<rect", svg.split("<g")[0])

    def test_empty_result_returns_valid_svg(self):
        empty = topo.Result(clusters=[], errors=["boom"])
        ET.fromstring(topo.experimental.to_svg(empty))


if __name__ == "__main__":
    unittest.main()
