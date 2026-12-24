"""
topo/core/primitives/extend.py
-------------------------------
A primitive carried on beyond its ends on the curve it already is: the same
line, the same circle or conic, the same formula over a longer interval, the
end polynomial of a B-spline. The opposite of `sub_segment`.

Pure: primitives only, no format.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Optional

from .clothoid import ClothoidSeg
from .conics import CircleSeg, EllipseSeg, HyperbolaSeg, ParabolaSeg
from .formula import FormulaSeg
from .involute import InvoluteSeg
from .line import LineSeg
from .mathseg import Point
from .spline import BSplineSeg, _insert_to_degree
from .trim import _angular, _fields_before_params

_TWO_PI = 2 * math.pi


def extended(seg, before: float, after: float):
    """
    `seg` carried on by about `before` ahead of its start and `after` past its
    end: lengths, exact on a line and a circle, elsewhere at the speed the curve
    has at that end. A circle or an ellipse stops at the full turn. None if
    there is no curve beyond the ends: a formula not defined there, a periodic
    spline or one without knots, an end where the curve stands still.
    """
    if isinstance(seg, (CircleSeg, EllipseSeg)) and seg._sweep() == _TWO_PI:
        return seg
    if isinstance(seg, BSplineSeg) and (not seg._defined() or seg.periodic):
        return None
    speeds = [math.hypot(*seg.derivative_at(t)) for t in seg.t_range]
    if not all(math.isfinite(v) and v > 0 for v in speeds):
        return None
    back, ahead = before / speeds[0], after / speeds[1]
    if isinstance(seg, LineSeg):
        return LineSeg(start=_on_line_at(seg, -back), end=_on_line_at(seg, 1 + ahead))
    if isinstance(seg, (CircleSeg, EllipseSeg)):
        return _wider(seg, back, ahead)
    if isinstance(seg, BSplineSeg):
        longer = _past_end(seg, ahead)
        longer = _past_end(longer.reversed(), back) if longer else None
        return longer.reversed() if longer else None
    sign = 1.0 if seg.end_param >= seg.start_param else -1.0
    start, end = seg.start_param - sign * back, seg.end_param + sign * ahead
    if isinstance(seg, (ParabolaSeg, HyperbolaSeg)):
        return type(seg)(*_fields_before_params(seg), start, end)
    if isinstance(seg, InvoluteSeg):
        return seg._over(start, end)
    if isinstance(seg, (FormulaSeg, ClothoidSeg)):
        try:
            return replace(seg, start_param=start, end_param=end)
        except ValueError:      # the formula is not defined there
            return None
    return None


def _on_line_at(seg: LineSeg, t: float) -> Point:
    (ax, ay), (bx, by) = seg.start, seg.end
    return (ax + t * (bx - ax), ay + t * (by - ay))


def _wider(seg, back: float, ahead: float):
    """The arc (circle or ellipse) wider by the two angles, at most a full turn:
    past it both sides give way in proportion."""
    asked, room = back + ahead, _TWO_PI - seg._sweep()
    sign = 1.0 if seg.ccw else -1.0
    if asked < room:
        lo = seg.start_param - sign * back
        return _angular(seg, lo, lo + sign * (back + seg._sweep() + ahead), seg.ccw)
    lo = seg.start_param - sign * back * room / asked
    return _angular(seg, lo, lo + sign * _TWO_PI, seg.ccw)


def _past_end(seg: BSplineSeg, ahead: float) -> Optional[BSplineSeg]:
    """The spline with its last polynomial piece carried on by `ahead` in the
    parameter: de Casteljau outside [0, 1], in homogeneous coordinates."""
    if ahead <= 0:
        return seg
    p, knots = seg.degree, list(seg.knots)
    weights = seg.weights or [1.0] * len(seg.control_points)
    cpw = [(x * w, y * w, w) for (x, y), w in zip(seg.control_points, weights)]
    end = knots[-(p + 1)]
    last = max(k for k in knots if k < end)
    for t in (last, end):
        knots, cpw = _insert_to_degree(p, knots, cpw, t)
    first = max(i for i, k in enumerate(knots) if k == last) - p     # control point where the last piece starts
    u = (end + ahead - last) / (end - last)
    row, piece = cpw[first:first + p + 1], []
    while row:
        piece.append(row[0])
        row = [tuple((1 - u) * a + u * b for a, b in zip(q, r)) for q, r in zip(row, row[1:])]
    cpw = cpw[:first] + piece
    if any(w <= 0 for _, _, w in cpw):      # the curve goes through infinity
        return None
    return BSplineSeg(degree=p, control_points=[(x / w, y / w) for x, y, w in cpw],
                      knots=knots[:first + p + 1] + [end + ahead] * (p + 1),
                      weights=[w for _, _, w in cpw] if seg.weights else None)
