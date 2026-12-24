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

from ...precision import FLOAT_NOISE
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


def repeated(polygons: list, around: List[List[int]]) -> Iterator[Tuple[int, int]]:
    """The pairs (earlier, later) that are one contour given twice, `around` being
    what `containing` gives. Two contours a reading keeps apart, however near, are
    not a pair."""
    for later, found in enumerate(around):
        for earlier in found:
            a, b = polygons[earlier], polygons[later]
            if a.area - b.area <= FLOAT_NOISE * a.length and a.hausdorff_distance(b) <= FLOAT_NOISE:
                yield earlier, later
