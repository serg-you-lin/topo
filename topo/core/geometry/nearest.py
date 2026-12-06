"""
topo/core/geometry/nearest.py
------------------------------
The point of a primitive nearest a given point, with its parameter `t` (the
one of `point_at`), and the parameter along a primitive used to cut it (line
0..1, arc 0..sweep, circle 0..2π, other curves length along their
discretization).

Pure: primitives only, no format.
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

from ...precision import SAME_POINT
from .numeric import golden_min
from ..primitives.spline import BSplineSeg
from ..primitives.line import LineSeg
from ..primitives.conics import angle_from_start, point_on_circle
from ..primitives.conics import CircleSeg, is_arc, is_full_circle

Point = Tuple[float, float]

CURVE_TOLERANCE = SAME_POINT  # curves without a closed form are discretized to cross them


# --- Parameter along a primitive: line 0..1, arc 0..sweep, circle 0..2π, other curves length along their discretization ---

def _polyline(seg) -> List[Point]:
    return [tuple(q[:2]) for q in seg.discretize(tolerance=CURVE_TOLERANCE)]


def _span(seg) -> float:
    if isinstance(seg, LineSeg):
        return 1.0
    if isinstance(seg, CircleSeg):
        return seg._sweep()
    pts = _polyline(seg)
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def _param(seg, pt: Point) -> float:
    if isinstance(seg, LineSeg):
        dx, dy = seg.end[0] - seg.start[0], seg.end[1] - seg.start[1]
        l2 = dx * dx + dy * dy
        return 0.0 if l2 == 0 else ((pt[0] - seg.start[0]) * dx + (pt[1] - seg.start[1]) * dy) / l2
    if is_full_circle(seg):
        return angle_from_start(seg.center, seg.start_angle, seg.ccw, pt)
    if is_arc(seg):
        s = angle_from_start(seg.center, seg.start_angle, seg.ccw, pt)
        return 0.0 if s > seg._sweep() + (2 * math.pi - seg._sweep()) / 2 else s
    pts, run, best = _polyline(seg), 0.0, (float("inf"), 0.0)
    for a, b in zip(pts, pts[1:]):
        L = math.dist(a, b)
        if L == 0:
            continue
        t = max(0.0, min(1.0, ((pt[0] - a[0]) * (b[0] - a[0]) + (pt[1] - a[1]) * (b[1] - a[1])) / L ** 2))
        d = math.dist(pt, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        if d < best[0]:
            best = (d, run + t * L)
        run += L
    return best[1]


def _at(seg, s: float) -> Point:
    if isinstance(seg, LineSeg):
        return (seg.start[0] + s * (seg.end[0] - seg.start[0]), seg.start[1] + s * (seg.end[1] - seg.start[1]))
    if isinstance(seg, CircleSeg):
        return point_on_circle(seg.center, seg.radius, seg.start_angle + (s if seg.ccw else -s))
    pts, run = _polyline(seg), 0.0
    for a, b in zip(pts, pts[1:]):
        L = math.dist(a, b)
        if L > 0 and run + L >= s:
            t = (s - run) / L
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        run += L
    return pts[-1]


# --- The nearest point, with its parameter ---

def _true_curve(seg):
    """(point at the parameter, start, end) of the true curve; None if the spline
    has no complete knot vector (the discretization remains)."""
    if not isinstance(seg, BSplineSeg):
        return (seg.point_at, *seg.t_range)
    if not seg._defined():
        return None
    return (seg._evaluate, *seg.t_range)


def _nearest_on_curve(seg, curve, point: Point) -> Tuple[float, Point]:
    """(t, q) of the point of the true curve nearest `point`: the parameter
    sampled as finely as the discretization, then golden section around the
    three nearest samples. The polyline alone is wrong by up to
    `CURVE_TOLERANCE`, and a contact is decided at 1e-6."""
    at, t0, t1 = curve
    n = max(len(_polyline(seg)) - 1, 1)
    ts = [t0 + (t1 - t0) * i / n for i in range(n + 1)]
    far = [math.dist(at(t), point) for t in ts]
    best: Optional[Tuple[float, Point]] = None
    for i in sorted(range(n + 1), key=far.__getitem__)[:3]:
        t, _ = golden_min(lambda s: math.dist(at(s), point), ts[max(i - 1, 0)], ts[min(i + 1, n)])
        q = at(t)
        if best is None or math.dist(q, point) < math.dist(best[1], point):
            best = (t, q)
    return best


def nearest_on(seg, point: Point) -> Tuple[float, Point]:
    """(t, q): the point `q` of the primitive `seg` nearest `point` and its
    parameter `t` in `seg.t_range`. Exact on lines, arcs and circles; on every
    other curve refined on the true curve. `t` is nan on a spline whose knots
    do not define it (only its discretization exists)."""
    if isinstance(seg, (LineSeg, CircleSeg)):
        s = max(0.0, min(_span(seg), _param(seg, point)))
        return s, _at(seg, s)
    curve = _true_curve(seg)
    if curve is None:
        return math.nan, _at(seg, max(0.0, min(_span(seg), _param(seg, point))))
    return _nearest_on_curve(seg, curve, point)


def nearest_in(segments: Sequence, point: Point) -> Tuple[int, float, Point]:
    """(index, t, q): the point `q` of the primitives `segments` nearest
    `point`, the index of the first primitive it falls on and its parameter
    there. Raises `ValueError` if `segments` is empty."""
    best: Optional[Tuple[int, float, Point]] = None
    for k, seg in enumerate(segments):
        t, q = nearest_on(seg, point)
        if best is None or math.dist(q, point) < math.dist(best[2], point):
            best = (k, t, q)
    if best is None:
        raise ValueError("nearest_point(): `segments` is empty")
    return best
