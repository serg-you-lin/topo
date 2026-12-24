"""
topo/core/geometry/containment.py
---------------------------------
Which closed contours lie inside which, asked on their polygons: the one rule
behind the tree of a reading and the one `Cluster.update_tree` writes.
"""

from __future__ import annotations

from typing import Iterator, List, Tuple

import numpy as np
import shapely
from shapely import STRtree

from ..primitives.mathseg import DEFAULT_TOLERANCE
from .shapely_polygons import polygon_within


def containing(polygons: list) -> List[List[int]]:
    """For each polygon the indices of those before it in the list that contain
    it, in the order of the list: sorted from the largest, the last is the
    closest around it. A contour may touch the one it lies in."""
    around = [[] for _ in polygons]
    inner, outer = STRtree(polygons).query(polygons, predicate="intersects")
    earlier = outer < inner
    inner, outer = inner[earlier], outer[earlier]
    shapes = np.array(polygons, dtype=object)
    shapely.prepare(shapes)
    sure = shapely.contains(shapes[outer], shapes[inner])
    for i, o, inside in zip(inner.tolist(), outer.tolist(), sure.tolist()):
        if inside or polygon_within(polygons[i], polygons[o]):
            around[i].append(o)
    return [sorted(found) for found in around]


def clashes(polygons: list, around: List[List[int]]) -> Iterator[Tuple[int, int, str]]:
    """The pairs (earlier, later) that no tree can hold, `around` being what
    `containing` gives: "cross", each has a part of its own and one in common, or
    "coincide". An overlap no thicker than the discretization is a touch: each
    polygon is shrunk by a sagitta, and two that touch no longer meet."""
    cores = [p.buffer(-DEFAULT_TOLERANCE) for p in polygons]
    for later, earlier in zip(*STRtree(cores).query(cores, predicate="intersects").tolist()):
        if earlier >= later:
            continue
        if earlier not in around[later]:
            yield earlier, later, "cross"
        elif polygon_within(polygons[earlier], polygons[later]):
            yield earlier, later, "coincide"
