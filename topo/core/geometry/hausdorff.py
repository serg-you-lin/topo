"""
topo/core/geometry/hausdorff.py
--------------------------------
How far two sets of primitives stray from each other: the Hausdorff
distance, with the point where it is reached.

Each curve is taken as a polyline within a quarter of the tolerance. Between
two polylines the search is a proof, not a sampling: the distance from one
stroke of the other is convex along a straight piece, so its largest value is
at an end of the piece, and a piece that cannot beat the best point found is
dropped; the others are halved.

Pure: primitives only, no format.
"""

from __future__ import annotations

import math
from typing import Tuple

import numpy as np
import shapely

from ...precision import FLOAT_NOISE, SAME_POINT
from ..primitives.mathseg import segment_endpoints
from .distance import Gap, _primitives
from .nearest import nearest_in


def hausdorff(a, b, *, tolerance: float = SAME_POINT) -> Gap:
    """
    The Hausdorff distance between `a` and `b`: the farthest any point of one
    is from the other, both ways. Each is a `Contour`, any object with
    `.segments`, a list of primitives, or one primitive: how they are cut, and
    which way they run, does not count. The `Gap` says where: of its
    two points one is the point that strays most, the other the nearest to
    it on the other side. `distance` is measured between those two, on the
    true curves, and no point strays more than `tolerance` beyond it (so two
    curves that differ by less may give 0); between straight lines it is
    exact to float noise. Raises `ValueError` if one is
    empty or `tolerance` is not positive.
    """
    a, b = _primitives(a), _primitives(b)
    if not a or not b:
        raise ValueError("hausdorff(): empty set of primitives")
    if not tolerance > 0:
        raise ValueError(f"hausdorff(): tolerance must be positive, got {tolerance}")
    # around the start of `a`: far from the origin the distances lose their digits
    ox, oy = segment_endpoints(a[0])[0]
    a, b = ([s.translated(-ox, -oy) for s in side] for side in (a, b))
    strokes_a, strokes_b = _strokes(a, tolerance / 4), _strokes(b, tolerance / 4)
    from_a, from_b = _farthest(strokes_a, strokes_b), _farthest(strokes_b, strokes_a)
    ways = [_measured(a, b, from_a), _measured(b, a, from_b)]
    (d, i, t, p, j, u, q), swapped = max(((w, k) for k, w in enumerate(ways)), key=lambda c: c[0][0])
    if swapped:
        i, t, p, j, u, q = j, u, q, i, t, p
    return Gap(d, (p[0] + ox, p[1] + oy), (q[0] + ox, q[1] + oy), i, t, j, u)


def _measured(own: list, other: list, point: Tuple[float, float]) -> tuple:
    """The point of the polyline taken onto the true curve, and its distance from the other."""
    i, t, p = nearest_in(own, point)
    j, u, q = nearest_in(other, p)
    return math.dist(p, q), i, t, p, j, u, q


def _strokes(segments: list, tolerance: float) -> np.ndarray:
    """The straight strokes of the polylines, (n, 2 ends, 2)."""
    rows = [pair for s in segments for pts in (s.discretize(tolerance=tolerance),) for pair in zip(pts, pts[1:])]
    return np.array(rows, dtype=float).reshape(-1, 2, 2)


def _farthest(pieces: np.ndarray, others: np.ndarray) -> Tuple[float, float]:
    """The point of the strokes `pieces` farthest from the strokes `others`, within `FLOAT_NOISE`."""
    tree = shapely.STRtree(shapely.linestrings(others))
    best, where = -1.0, None
    ends = pieces.reshape(-1, 2)
    while len(pieces):
        found, near = _nearest(tree, ends)
        k = int(near.argmax())
        if near[k] > best:
            best, where = float(near[k]), (float(ends[k, 0]), float(ends[k, 1]))
        # over a piece, the distance from one stroke is at most that of its worse end
        most = np.full(len(pieces), np.inf)
        for stroke in (found[0::2], found[1::2]):
            worse = np.maximum(_from_stroke(pieces[:, 0], others[stroke]), _from_stroke(pieces[:, 1], others[stroke]))
            most = np.minimum(most, worse)
        pieces = pieces[most > best + FLOAT_NOISE]
        middle = pieces.mean(axis=1)
        pieces = np.concatenate([np.stack([pieces[:, 0], middle], axis=1), np.stack([middle, pieces[:, 1]], axis=1)])
        ends = pieces.reshape(-1, 2)
    return where


def _nearest(tree, points: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(index of the nearest stroke, distance) of every point."""
    (_, stroke), distance = tree.query_nearest(shapely.points(points), return_distance=True, all_matches=False)
    return stroke, distance


def _from_stroke(points: np.ndarray, strokes: np.ndarray) -> np.ndarray:
    start, way = strokes[:, 0], strokes[:, 1] - strokes[:, 0]
    square = np.maximum((way * way).sum(axis=1), np.finfo(float).tiny)
    t = np.clip(((points - start) * way).sum(axis=1) / square, 0.0, 1.0)
    return np.linalg.norm(points - start - t[:, None] * way, axis=1)
