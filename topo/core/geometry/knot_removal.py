"""
topo/core/geometry/knot_removal.py
-----------------------------------
Fewer control points for a B-spline within a guaranteed deviation: knot
removal ("The NURBS Book", 5.4), each removed knot one control point less.

Removing one copy of the knot `u` gives a spline Q on the shorter knot vector;
inserting `u` back into Q (Boehm) is linear and touches only the `p - m` rows
around `u`, so the new control points there are the least-squares solution of
those rows. The residual of the rows are the control points of the difference
between the two curves on the old knot vector: the largest bounds the
deviation at every parameter (convex hull), not only at samples. A rational
spline is reduced in homogeneous coordinates, its bound below.
"""

import bisect
import math
from typing import List, Optional, Tuple

import numpy as np

from ..primitives.spline import BSplineSeg
from ...precision import POINTS_NOISE


def _remove_one(p: int, knots: List[float], ctrl: np.ndarray, r: int, copies: int
                ) -> Optional[Tuple[List[float], np.ndarray, float]]:
    """One copy of `knots[r]` (the last of its `copies`) removed:
    (knots, control points, largest residual) or None if it cannot be."""
    u = knots[r]
    shorter = knots[:r] + knots[r + 1:]
    k, m = r - 1, copies - 1                  # span of u in the shorter vector, copies left there
    rows = range(k - p + 1, k - m + 1)        # reinserting u rebuilds these rows; the others are copies
    lo, hi = k - p + 1, k - m - 1             # unknown new control points
    unknowns = hi - lo + 1
    a_matrix = np.zeros((len(rows), unknowns))
    b_matrix = np.array(ctrl[rows.start:rows.stop], dtype=float)
    for e, i in enumerate(rows):
        alpha = (u - shorter[i]) / (shorter[i + p] - shorter[i])
        for j, weight in ((i, alpha), (i - 1, 1.0 - alpha)):
            if lo <= j <= hi:
                a_matrix[e, j - lo] += weight
            else:                             # known: ctrl[j] left of the unknowns, ctrl[j + 1] right of them
                b_matrix[e] -= weight * ctrl[j if j < lo else j + 1]
    if unknowns:
        solved = np.linalg.lstsq(a_matrix, b_matrix, rcond=None)[0]
        residual = a_matrix @ solved - b_matrix
    else:
        solved = np.zeros((0, ctrl.shape[1]))
        residual = -b_matrix
    if not np.all(np.isfinite(solved)):
        return None
    new_ctrl = np.vstack([ctrl[:lo], solved, ctrl[k - m + 1:]])
    return shorter, new_ctrl, float(np.max(np.linalg.norm(residual, axis=1)))


def simplify_spline(spline: BSplineSeg, *, tolerance: float = POINTS_NOISE) -> BSplineSeg:
    """The same spline with fewer control points, removing knots while the curve
    stays within `tolerance` of the original at every parameter. The ends of the
    domain do not move; on a closed spline the stretches next to the seam are
    untouched, so the seam keeps its point and direction.

    Args:
        spline:     polynomial or rational (positive weights)
        tolerance:  maximum deviation from the original (units of the control
                    points); default `POINTS_NOISE`

    Raises:
        ValueError: negative `tolerance`, knots that do not match the control
                    points, a weight not positive"""
    if tolerance < 0:
        raise ValueError(f"tolerance must be >= 0, got {tolerance}")
    p = spline.degree
    knots = list(spline.knots)
    if len(knots) != len(spline.control_points) + p + 1:
        raise ValueError(f"{len(knots)} knots for {len(spline.control_points)} control points "
                         f"of degree {p}: expected {len(spline.control_points) + p + 1}")
    if spline.weights is not None and min(spline.weights) <= 0:
        raise ValueError("simplify_spline needs positive weights")
    points = np.array(spline.control_points, dtype=float)
    rational = spline.algebra == "rational"
    if rational:
        # Homogeneous (w·(P − c), w·L), with c the box centre and L the radius
        # around it, so the three coordinates share one unit. With D the
        # difference of the homogeneous curves and C the curve:
        # |C − C'| = |D_xy − (C/L)·D_w| / w' <= sqrt(1 + |C|²/L²)·|D| / w'.
        centre = (points.min(axis=0) + points.max(axis=0)) / 2.0
        reach = float(np.max(np.linalg.norm(points - centre, axis=1))) or 1.0
        w = np.array(spline.weights, dtype=float)
        ctrl = np.column_stack([(points - centre) * w[:, None], w * reach])
    else:
        ctrl = points
    domain = sorted(set(knots[p:len(knots) - p]))
    spent = [0.0] * (len(domain) - 1)         # deviation used so far on each span of the original
    closed = spline.closed
    changed = True
    while changed:
        changed = False
        r = p + 1
        while r < len(knots) - p - 1:
            start, end = knots[p], knots[len(knots) - p - 1]
            u = knots[r]
            if not start < u < end or knots[r + 1] == u:
                r += 1
                continue
            copies = sum(1 for k in knots if k == u)
            # the difference lives on [knots[r - p], knots[r + p - copies + 1]]:
            # zero at the ends of the domain; zero on a stretch at each end of a closed one
            lo, hi = knots[r - p], knots[r + p - copies + 1]
            inside = (start < lo and hi < end) if closed else (start <= lo and hi <= end)
            removed = _remove_one(p, knots, ctrl, r, copies) if copies <= p and inside else None
            if removed is not None:
                shorter, new_ctrl, residual = removed
                bound = residual
                if rational:
                    new_w = new_ctrl[:, 2] / reach
                    if np.min(new_w) <= 0:
                        removed = None
                    else:
                        far = float(np.max(np.linalg.norm(ctrl[:, :2] / ctrl[:, 2:3] * reach, axis=1)))
                        bound = residual * math.sqrt(1.0 + (far / reach) ** 2) / float(np.min(new_w))
            if removed is not None:
                a = bisect.bisect_right(domain, lo) - 1
                b = bisect.bisect_left(domain, hi)
                a, b = max(a, 0), min(b, len(spent))
                if max(spent[a:b], default=0.0) + bound <= tolerance:
                    for i in range(a, b):
                        spent[i] += bound
                    knots, ctrl = shorter, new_ctrl
                    changed = True
                    continue
            r += 1
    if rational:
        new_w = ctrl[:, 2] / reach
        new_points = ctrl[:, :2] / ctrl[:, 2:3] * reach + centre
        return BSplineSeg(p, [tuple(q) for q in new_points], knots, [float(x) for x in new_w])
    weights = None if spline.weights is None else [spline.weights[0]] * len(ctrl)
    return BSplineSeg(p, [tuple(q) for q in ctrl], knots, weights)
