"""
tests/engine/readings/test_repeated_contour.py
----------------------------------------------
The same contour given twice, under roles `heal()` does not merge: a contour does
not lie in itself, so the reading keeps one and leaves the copy in loose. Nested
in itself it turned the void solid.
"""

import math
import random

import pytest

import topo
from topo.model import ContourRole, Edge
from topo.primitives import CircleSeg, LineSeg

g = topo.geometry
OUTER = g.rectangle(200, 200)
HALVES = [CircleSeg((0, 0), 10.0, 0, math.pi), CircleSeg((0, 0), 10.0, math.pi, 2 * math.pi)]


def read(*drawn, shuffle=None):
    """`faces()` of the (segments, role) given, every role a contour."""
    doc = topo.load_segments(OUTER)
    doc.edges = [Edge.of(s, role) for segments, role in drawn for s in segments]
    if shuffle is not None:
        random.Random(shuffle).shuffle(doc.edges)
    return topo.heal(doc, is_structural=lambda role: True).faces()


def codes(result):
    return [w.code for w in result.warnings]


@pytest.mark.parametrize("first, second, area", [
    (g.circle(10), g.circle(10), 100 * math.pi),
    (g.circle(10), HALVES, 100 * math.pi),
    (g.circle(10), g.circle(10.0005), 100 * math.pi),
    (g.circle(10), g.circle(10, center=(0.0005, 0)), 100 * math.pi),
    (g.rectangle(30, 20), [s.reversed() for s in g.rectangle(30, 20)[::-1]], 600),
    (g.ellipse(30, 20), g.ellipse(30, 20), 150 * math.pi),
    (g.stadium(30, 20), g.stadium(30, 20), 200 + 100 * math.pi),
], ids=["circle", "circle and halves", "0.0005 larger", "0.0005 aside", "rectangle reversed", "ellipse", "stadium"])
@pytest.mark.parametrize("roles", [("unknown", "hole"), ("hole", "hole"), ("slot", "hole")], ids="+".join)
def test_an_inner_given_twice_is_one_void(first, second, area, roles):
    result = read((OUTER, "unknown"), (first, roles[0]), (second, roles[1]))
    (cluster,) = result.clusters
    assert [(c.role, c.depth) for c in cluster.inners] == [("hole", 1)]
    assert cluster.area == pytest.approx(40000 - area, abs=0.05)
    assert [(c.role, c.cluster_ref) for c in result.loose] == [(roles[0], 0)]
    assert codes(result).count("repeated-contour") == 1
    before = [(c.depth, c.parent) for c in cluster.inners]
    cluster.update_tree()
    assert [(c.depth, c.parent) for c in cluster.inners] == before


def test_an_outer_given_twice_keeps_its_area_and_the_role_in_loose():
    result = read((OUTER, "hole"), (OUTER, "unknown"))
    (cluster,) = result.clusters
    assert (cluster.area, cluster.inners, cluster.outer.role) == (40000, [], ContourRole.OUTER)
    assert [c.role for c in result.loose] == ["hole"]


def test_what_lies_in_a_contour_given_three_times_goes_down_one_level():
    window = g.circle(60)
    result = read((OUTER, "unknown"), (window, "a"), (window, "b"), (window, "c"), (g.rectangle(40, 40), "island"))
    (cluster,) = result.clusters
    assert sorted((c.role, c.depth) for c in cluster.inners) == [("a", 1), ("island", 2)]
    assert cluster.area == pytest.approx(40000 - math.pi * 3600 + 1600)
    assert sorted(c.role for c in result.loose) == ["b", "c"]


def test_sides_drawn_three_times_are_all_kept():
    # between three equal sides the faces are slivers: the copies come back side by side, not as contours
    window = g.rectangle(120, 120)
    result = read((OUTER, "unknown"), (window, "a"), (window, "b"), (window, "c"))
    assert result.clusters[0].area == pytest.approx(40000 - 14400)
    assert sum(len(c.segments) for c in result.loose) == 8


@pytest.mark.parametrize("role", ["unknown", "inner", "outer", "hole"])
def test_an_open_curve_goes_to_loose_whatever_its_role(role):
    result = read((OUTER, "unknown"), ([LineSeg((-20, 0), (20, 0))], role))
    assert [(c.role, c.cluster_ref) for c in result.loose] == [(role, 0)]


def test_the_order_of_the_input_does_not_choose():
    for seed in range(6):
        result = read((OUTER, "unknown"), (g.circle(10), "slot"), (g.circle(10), "hole"), shuffle=seed)
        assert [c.role for c in result.clusters[0].inners] == ["hole"]


def test_two_contours_a_little_further_apart_are_two():
    result = read((OUTER, "unknown"), (g.circle(10), "hole"), (g.circle(10.002), "slot"))
    assert [c.depth for c in result.clusters[0].inners] == [1, 2]
    assert "repeated-contour" not in codes(result)
