"""
topo/core/geometry/containment.py
---------------------------------
Which closed contours lie inside which, asked on their polygons: the one rule
behind the tree of a reading and the one `Cluster.update_tree` writes.
"""

from __future__ import annotations

import math
from typing import Iterator, List, Tuple

import numpy as np
import shapely
from shapely import STRtree

from ...precision import FLOAT_NOISE, SAME_POINT
from .nearest import nearest_in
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


def repeated(polygons: list, segments: List[list], around: List[List[int]]) -> Iterator[Tuple[int, int]]:
    """The pairs (earlier, later) that are one contour given twice: every point of
    each is within `SAME_POINT` of the other, on the true curves `segments`.
    `around` is what `containing` gives for `polygons`."""
    for later, found in enumerate(around):
        for earlier in found:
            if _same_contour(polygons[earlier], polygons[later], segments[earlier], segments[later]):
                yield earlier, later


def _same_contour(a, b, segments_a: list, segments_b: list) -> bool:
    # each polygon may be a sagitta away from its own curve
    reach = 2 * SAME_POINT + FLOAT_NOISE
    if a.area - b.area > reach * a.length:
        return False
    apart = a.hausdorff_distance(b)
    if apart <= FLOAT_NOISE or apart > reach:
        return apart <= FLOAT_NOISE
    return _on(a, segments_b) and _on(b, segments_a)


def _on(polygon, segments: list) -> bool:
    """The vertices of the polygon, points of its curve, lie on `segments` within `SAME_POINT`."""
    return all(math.dist(p, nearest_in(segments, p)[2]) <= SAME_POINT + FLOAT_NOISE for p in polygon.exterior.coords)
