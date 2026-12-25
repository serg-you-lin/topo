"""
test_bare_geometry.py
---------------------
`to_dxf` on what has not been read: a `Document`, primitives, edges, curves.
"""

import math
import unittest
import warnings
from collections import Counter

import topo
import topo_dxf
from topo.model import ClosedCurve, Edge, EdgeStyle, OpenCurve, as_result
from topo.primitives import CircleSeg, LineSeg

g = topo.geometry
LINE = LineSeg((0, 0), (30, 10))


def written(item, **options):
    """(type, layer) of every entity; a warning is an error."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        return Counter((e.dxftype(), e.dxf.layer) for e in topo_dxf.to_dxf(item, **options).modelspace())


class TestBareGeometry(unittest.TestCase):

    def test_whatever_carries_a_line(self):
        for name, item, layer in (("primitive", LINE, "unknown"), ("list", [LINE], "unknown"), ("nested", ([LINE],), "unknown"),
                                  ("edge", Edge.of(LINE, "axis"), "axis"),
                                  ("curve", OpenCurve("mark", [LINE]), "mark"),
                                  ("document", topo.load_segments([LINE], role="axis"), "axis")):
            with self.subTest(name):
                self.assertEqual(written(item), {("LWPOLYLINE", layer): 1})

    def test_the_constructors_go_straight_to_a_file(self):
        self.assertEqual(written(g.rectangle(20, 10) + g.circle(3)), {("LWPOLYLINE", "unknown"): 4, ("CIRCLE", "unknown"): 1})
        self.assertEqual(written(g.bezier([(0, 0), (5, 9), (9, 0)])), {("SPLINE", "unknown"): 1})
        self.assertEqual(sum(written(g.involute(20, 1.5)).values()), 1)
        self.assertEqual(written([]), {})

    def test_the_same_curves_come_back(self):
        given = g.stadium(40, 10) + g.ellipse(9, 4) + [CircleSeg((3, 3), 2, 0.1, 2.0)]
        back = topo_dxf.document_from_msp(topo_dxf.to_dxf(given).modelspace())
        self.assertEqual(len(back.edges), len(given))
        for seg in given:
            self.assertLess(min(topo.geometry.hausdorff(seg, e.segment).distance for e in back.edges), 1e-6)

    def test_a_document_as_it_was_read(self):
        # a gap of 1 and a line drawn twice: nothing is healed
        doc = topo.load_segments([LINE, LINE, LineSeg((31, 10), (50, 0))])
        doc.texts.append(topo.Text((5, 5), "A"))
        self.assertEqual(written(doc), {("LWPOLYLINE", "unknown"): 3, ("TEXT", "Annotation"): 1})
        self.assertEqual(len(doc.edges), 3)

    def test_a_network_as_it_was_repaired(self):
        doc = topo.load_segments([LINE, LINE, LineSeg((31, 10), (50, 0))])
        doc.edges.append(Edge.of(LineSeg((0, 20), (9, 20)), "axis"))
        doc.texts.append(topo.Text((5, 5), "A"))
        network = topo.heal(doc, max_gap=2)
        # the copy is gone, the gap is closed, what heal() set aside is there
        got = written(network)
        self.assertEqual(got[("LWPOLYLINE", "axis")], 1)
        self.assertEqual(got[("TEXT", "Annotation")], 1)
        self.assertEqual(sum(got.values()), len(network.edges) + len(network.set_aside) + 1)
        self.assertLess(len(network.edges), 3 + 1)

    def test_a_network_with_errors_is_refused_on_request(self):
        network = topo.heal(topo.load_segments([]))
        self.assertFalse(network.is_valid)
        self.assertEqual(written(network), {})
        with self.assertRaises(ValueError):
            topo_dxf.to_dxf(network, allow_invalid=False)

    def test_the_dashes_of_the_source_are_kept(self):
        dashed = Edge.of(LINE, "unknown", style=EdgeStyle(linetype="DASHED"))
        (entity,) = topo_dxf.to_dxf([dashed]).modelspace()
        self.assertEqual(entity.dxf.linetype, "DASHED")

    def test_contours_and_clusters_of_a_reading(self):
        result = topo.heal(topo.load_segments(g.rectangle(20, 10) + g.circle(2))).faces()
        (cluster,) = result.clusters
        wanted = {("LWPOLYLINE", "outer"): 1, ("CIRCLE", "inner"): 1}
        self.assertEqual(written([cluster.outer] + cluster.inners), wanted)
        self.assertEqual(written(cluster), wanted)
        self.assertEqual(written([cluster, LINE]), {**wanted, ("LWPOLYLINE", "unknown"): 1})

    def test_the_caller_still_chooses_the_layers(self):
        self.assertEqual(written([LINE], layers={"unknown": "Mine"}), {("LWPOLYLINE", "Mine"): 1})

    def test_validity_is_a_question_about_a_reading(self):
        self.assertEqual(sum(written([LINE], allow_invalid=False).values()), 1)
        open_line = topo.heal(topo.load_segments([LINE])).faces()
        self.assertFalse(open_line.is_valid)
        with self.assertRaises(ValueError):
            topo_dxf.to_dxf(open_line, allow_invalid=False)

    def test_a_result_is_written_as_before(self):
        result = topo.heal(topo.load_segments(g.rectangle(20, 10))).faces()
        self.assertIs(as_result(result), result)
        with self.assertWarns(FutureWarning):
            (entity,) = topo_dxf.to_dxf(result).modelspace()
        self.assertEqual(entity.dxf.layer, "OuterContour")

    def test_nothing_to_draw(self):
        result = topo.heal(topo.load_segments([LINE])).faces()
        for item in ("part.dxf", None, 3, [LINE, "x"], [result], (0.0, 1.0)):
            with self.subTest(repr(item)[:20]), self.assertRaises(TypeError):
                topo_dxf.to_dxf(item)

    def test_the_caller_s_objects_are_not_touched(self):
        ring = ClosedCurve("mark", g.circle(4), cluster_ref=7)
        written([ring, LINE])
        self.assertEqual((ring.role, ring.cluster_ref, math.isclose(ring.area, 16 * math.pi)), ("mark", 7, True))


if __name__ == "__main__":
    unittest.main()
