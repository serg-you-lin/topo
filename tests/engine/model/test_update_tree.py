"""
tests/engine/model/test_update_tree.py
--------------------------------------
`Cluster.update_tree`: depth and parent written again from the containment,
after a caller has changed the contours.
"""

import dataclasses
import math
import random

import pytest

import topo
from topo.model import Cluster, Contour, ContourRole, Overlay

g = topo.geometry


def contour(segments, role=ContourRole.INNER):
    return Contour.from_segments(segments, role)


def square(side, center=(0, 0), role=ContourRole.INNER):
    return contour(g.rectangle(side, side, center=center), role)


class _Void:
    is_void, role = True, "cut"

    def __init__(self, segments):
        self.segments = segments


@pytest.fixture
def nested():
    """A 200 plate, a 120 window, an 80 island in it, a 40 hole in the island."""
    cluster = Cluster(square(200, role=ContourRole.OUTER), inners=[square(120), square(80), square(40)])
    cluster.update_tree()
    return cluster


def check(cluster, depths, area):
    assert [c.depth for c in cluster.inners] == depths
    assert cluster.outer.depth == 0 and cluster.outer.parent is None
    assert all(any(c.parent is m for m in [cluster.outer, *cluster.inners]) for c in cluster.inners)
    assert cluster.area == pytest.approx(area)
    assert topo.to_shapely(cluster).area == pytest.approx(area)


def test_the_tree_from_nothing(nested):
    window, island, hole = nested.inners
    check(nested, [1, 2, 3], 30400)
    assert (window.parent, island.parent, hole.parent) == (nested.outer, window, island)


def test_replace_an_inner_and_the_outer(nested):
    window, island, _ = nested.inners
    nested.inners[0] = dataclasses.replace(window, segments=g.rectangle(130, 130))
    nested.outer = square(210, role=ContourRole.OUTER)
    nested.update_tree()
    check(nested, [1, 2, 3], 210 ** 2 - 130 ** 2 + 6400 - 1600)
    assert island.parent is nested.inners[0] and nested.inners[0].parent is nested.outer


def test_remove_lifts_what_was_inside(nested):
    del nested.inners[0]
    nested.update_tree()
    check(nested, [1, 2], 40000 - 6400 + 1600)


def test_add_at_any_depth(nested):
    nested.inners += [square(10), square(10, center=(80, 80))]
    nested.update_tree()
    check(nested, [1, 2, 3, 4, 1], 30400 + 100 - 100)


def test_split_an_island_off_and_merge_it_back(nested):
    window, island, hole = nested.inners
    nested.inners = [window]
    alone = Cluster(island, inners=[hole])
    nested.update_tree()
    alone.update_tree()
    check(nested, [1], 25600)
    check(alone, [1], 4800)
    nested.inners += [alone.outer, *alone.inners]
    nested.update_tree()
    check(nested, [1, 2, 3], 30400)


def test_an_overlay_void_counts_and_is_no_parent(nested):
    window, island, hole = nested.inners
    nested.inners = [island, hole]
    nested.overlay = Overlay()
    nested.overlay.add("cut", _Void(window.segments))
    nested.update_tree()
    check(nested, [2, 3], 30400)
    assert island.parent is nested.outer and hole.parent is island


def test_segments_changed_in_place(nested):
    window, island, hole = nested.inners
    window.segments = g.rectangle(60, 60)
    nested.update_tree()
    check(nested, [2, 1, 3], 40000 - 6400 + 3600 - 1600)


def test_roles_objects_and_order_are_kept(nested):
    before = list(nested.inners)
    nested.inners[1].role = "mark"
    nested.update_tree()
    assert all(a is b for a, b in zip(before, nested.inners))
    assert [c.role for c in nested.inners] == [ContourRole.INNER, "mark", ContourRole.INNER]


@pytest.mark.parametrize("inners", [
    [square(20, (-10, 0)), square(20, (10, 0))],
    [square(20, (-10, -10)), square(20, (10, 10))],
    [square(20, (90, 0)), square(20)],
    [square(20, (-10, 0)), square(20, (9.9995, 0))],
], ids=["a side", "a corner", "the outer", "overlap under the tolerance"])
def test_touching_is_allowed(inners):
    cluster = Cluster(square(200, role=ContourRole.OUTER), inners=inners)
    cluster.update_tree()
    assert [c.depth for c in inners] == [1, 1]


@pytest.mark.parametrize("degrees", range(0, 360, 20))
def test_arcs_that_touch_at_any_angle(degrees):
    a = math.radians(degrees + 0.37)
    at = lambda d: (d * math.cos(a), d * math.sin(a))
    inners = [contour(g.circle(10)), contour(g.circle(4, center=at(6))), contour(g.circle(5, center=at(-15)))]
    Cluster(square(200, role=ContourRole.OUTER), inners=inners).update_tree()
    assert [c.depth for c in inners] == [1, 2, 1]


CIRCLE = g.circle(20)


@pytest.mark.parametrize("shapes, depths", [
    ([CIRCLE, g.circle(20, center=(25, 0))], [1, 1]),
    ([CIRCLE, g.circle(20, center=(0.02, 0))], [1, 1]),
    ([CIRCLE, g.circle(20, center=(0.0015, 0))], [1, 2]),
    ([CIRCLE, g.circle(20.0015)], [1, 2]),
    ([g.rectangle(80, 80), g.circle(20, center=(40, 0))], [1, 1]),
    ([g.rectangle(120, 120), CIRCLE, g.circle(20, center=(25, 0))], [1, 2, 2]),
    ([CIRCLE, g.circle(20, center=(25, 0)), g.circle(2, center=(12.5, 0))], [1, 1, 2]),
], ids=["crossing", "drawn twice 0.02 apart", "drawn twice 0.0015 apart", "concentric 0.0015 apart",
        "across a window", "crossing in a window", "one in the common part"])
def test_a_cluster_just_read_keeps_its_tree(shapes, depths):
    cluster = topo.heal(topo.load_segments([g.rectangle(200, 200), *shapes])).faces().clusters[0]
    before = [(c.depth, c.parent) for c in cluster.inners]
    cluster.update_tree()
    assert sorted(c.depth for c in cluster.inners) == depths
    assert all(c.depth == d and c.parent is p for c, (d, p) in zip(cluster.inners, before))


def test_an_added_contour_that_crosses_is_beside(nested):
    nested.inners.append(square(20, (60, 0)))
    nested.update_tree()
    assert [c.depth for c in nested.inners] == [1, 2, 3, 1]


def test_an_overlay_void_across_an_inner_does_not_count(nested):
    nested.overlay = Overlay()
    nested.overlay.add("cut", _Void(g.rectangle(20, 20, center=(60, 0))))
    nested.update_tree()
    assert [c.depth for c in nested.inners] == [1, 2, 3]


@pytest.mark.parametrize("extra, message", [
    (square(20, (100, 0)), r"inners\[3\] is not inside the outer"),
    (square(20, (150, 0)), r"inners\[3\] is not inside the outer"),
    (square(80), r"inners\[1\] and inners\[3\] are the same contour"),
    (square(200), r"outer and inners\[3\] are the same contour"),
], ids=["across the outer", "outside", "twice", "the outer twice"])
def test_no_tree_nothing_written(nested, extra, message):
    nested.inners[2].depth = 7
    before = [(c.depth, c.parent) for c in nested.inners]
    nested.inners.append(extra)
    with pytest.raises(ValueError, match=message):
        nested.update_tree()
    assert [(c.depth, c.parent) for c in nested.inners[:3]] == before


def test_an_inner_that_is_also_an_overlay_void(nested):
    nested.overlay = Overlay()
    nested.overlay.add("cut", _Void(nested.inners[2].segments))
    with pytest.raises(ValueError, match=r"inners\[2\] and an overlay void are the same contour"):
        nested.update_tree()


def test_a_random_forest_in_any_order():
    """Squares split in four again and again, shuffled and turned: the depth and
    the parent are the ones they were built with."""
    rng = random.Random(4)
    for _ in range(10):
        angle, made = rng.uniform(0, 90), []
        turn = math.radians(angle)

        def grow(x, y, side, depth, parent):
            center = (x * math.cos(turn) - y * math.sin(turn), x * math.sin(turn) + y * math.cos(turn))
            node = contour(g.rectangle(side, side, center=center, angle=angle))
            made.append((node, depth, parent))
            for dx, dy in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
                if depth < 5 and rng.random() < 0.6:
                    grow(x + dx * side / 4, y + dy * side / 4, side * rng.choice([0.5, 0.4]), depth + 1, node)

        grow(0, 0, 1000, 0, None)
        inners = [node for node, _, _ in made[1:]]
        rng.shuffle(inners)
        Cluster(made[0][0], inners=inners).update_tree()
        assert [(n.depth, n.parent is p) for n, _, p in made] == [(d, True) for _, d, _ in made]
