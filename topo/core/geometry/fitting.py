"""
topo/core/geometry/fitting.py
------------------------------
From an ordered, dense sequence of points (a contour traced from a raster, a
curve written as points by a source) to clean primitives: lines where it is
straight, arcs where the radius is constant, splines only for the rest,
sharp corners where it turns — the inverse of discretization.

    simplify_points — the only entry

Four guarantees, all geometric: every given point is within `tolerance` of
the primitives, which run the short way between two consecutive points; the
primitives are a head-to-tail chain (an open sequence starts and ends exactly
at its ends, a closed one closes); a primitive is a line or an arc only if its
points are one within `tolerance`; where the points have no corner,
consecutive primitives meet with one direction. Thresholds are always the
caller's.

The maths on points (Douglas-Peucker, corners by turn, circle through three
points, approximating b-spline) lives in `points.py`, `corners.py`,
`curve_tests.py` and `spline_fit.py` alongside; here is the orchestration:
split on corners, decide line, arc or spline.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

from ..primitives.line import LineSeg, distance_to_segment
from ..primitives.spline import BSplineSeg
from ..primitives.mathseg import MathSeg, Point
from ..primitives.conics import CircleSeg, EllipseSeg, HyperbolaSeg, is_arc
from .measure import FLOAT_NOISE, SAME_POINT, segment_length, track_length, unit_vector
from .regions import end_tangent
from .points import (
    DEFAULT_DUPLICATE_TOLERANCE, circle_through, douglas_peucker, drop_duplicate_points,
    even_spacing, fit_circle_kasa, offset_from_line,
)
from .rings import _arc_distance
from .spline_fit import approximate_bspline, approximate_bspline_directed
from .curve_tests import within_chord, within_circle_through, within_conic_through, within_smooth_curve
from .corners import turn_corners
from ...precision import POINTS_NOISE

Primitive = MathSeg

DEFAULT_SPLINE_DEGREE = 3


@dataclass
class _Part:
    """A piece of the sequence: `kind` "line" or "curve", with the points it covers (ends shared with the neighbours).
    `corner_after`: the joint with the next piece is a corner."""
    kind: str
    points: List[Point]
    corner_after: bool = False


def _signed_turn(a: Point, b: Point, c: Point) -> float:
    """Signed turn (degrees) at `b` going from `a` to `c`: positive to the left.
    0 if `b` is on the line `a`-`c` within the noise: the sign there is the last bit's."""
    if abs(offset_from_line(b, a, c)) <= FLOAT_NOISE:
        return 0.0
    v1, v2 = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
    return math.degrees(math.atan2(v1[0] * v2[1] - v1[1] * v2[0], v1[0] * v2[0] + v1[1] * v2[1]))


def _split_stretch(points: List[Point], tolerance: float, scale: float, corner_turn_deg: Optional[float],
                   arcs: bool) -> List[_Part]:
    """A stretch with no corners: all within `tolerance` of the chord -> a line;
    all within `tolerance` of an arc through its ends (with `arcs`) -> an arc.
    Otherwise the Douglas-Peucker sides at least `scale` long become lines,
    except those INSIDE a curve — small turn and in the same direction at the
    ends that have a neighbour, and not much longer than the neighbours: they
    are facets of a curve, not a straight side (the straight side of a squared O
    is more than twice as long as its neighbours). Small turn: below
    `corner_turn_deg`, or with `None` the side, with `scale` on each side, within
    `tolerance` of a smooth curve."""
    if within_chord(points, tolerance) and _chord_in_order(points, tolerance):
        return [_Part("line", points)]
    if arcs and len(points) >= 4 and (_arc_through_ends(points, tolerance) is not None
                                      or _ellipse_fits(points, tolerance)):
        return [_Part("curve", points)]
    dp = douglas_peucker(points, tolerance)
    sides = list(zip(dp, dp[1:]))
    lengths = [math.dist(points[i], points[j]) for i, j in sides]

    def is_line(e: int) -> bool:
        if lengths[e] < scale:
            return False
        turns, neighbours = [], []
        i, j = sides[e]
        if e > 0:
            turns.append(_signed_turn(points[sides[e - 1][0]], points[i], points[j]))
            neighbours.append(lengths[e - 1])
        if e < len(sides) - 1:
            turns.append(_signed_turn(points[i], points[j], points[sides[e + 1][1]]))
            neighbours.append(lengths[e + 1])
        if not turns:
            return True
        same_way = all(t > 0 for t in turns) or all(t < 0 for t in turns)
        if corner_turn_deg is None:
            # the side plus `scale` on each side: a long straight neighbour does not count
            first, last = i, j
            while first > 0 and math.dist(points[first - 1], points[i]) <= scale:
                first -= 1
            while last < len(points) - 1 and math.dist(points[last + 1], points[j]) <= scale:
                last += 1
            inside_curve = same_way and within_smooth_curve(points[first: last + 1], tolerance)
        else:
            inside_curve = same_way and max(abs(t) for t in turns) < corner_turn_deg
        return not inside_curve or lengths[e] >= 2 * max(neighbours)

    parts: List[_Part] = []
    curve_from = 0
    for e, (i, j) in enumerate(sides):
        if is_line(e):
            if i > curve_from:
                parts.append(_Part("curve", points[curve_from: i + 1]))
            parts.append(_Part("line", points[i: j + 1]))
            curve_from = j
    if curve_from < len(points) - 1:
        parts.append(_Part("curve", points[curve_from:]))
    return parts


def _arc_through_ends(points: List[Point], tolerance: float) -> Optional[CircleSeg]:
    """The arc passing exactly through the first and last point (and the middle
    one), if all points are within `tolerance` of its circle. It goes through
    the ends rather than by least squares: an arc that moves them leaves a gap
    with the adjacent primitive."""
    a, m, b = points[0], points[len(points) // 2], points[-1]
    circle = within_circle_through(points, tolerance)
    if circle is None:
        return None
    center, radius = circle
    # from a to b through m: counter-clockwise if m is to the right of the chord a->b
    ccw = offset_from_line(m, a, b) < 0
    sign, start = (1.0 if ccw else -1.0), math.atan2(a[1] - center[1], a[0] - center[0])
    walked = _walked([math.atan2(p[1] - center[1], p[0] - center[0]) for p in points], ccw, False)

    def foot(w: float) -> Point:
        return center[0] + radius * math.cos(start + sign * w), center[1] + radius * math.sin(start + sign * w)

    walk = _one_pass(points, walked, foot, walked[-1], tolerance)
    if walk is None or not _stretches_within(points, walk, foot, _circle_radius_on(radius), None, tolerance):
        return None
    return CircleSeg(center=center, radius=radius, start_angle=start,
                  end_angle=math.atan2(b[1] - center[1], b[0] - center[0]), ccw=ccw)


def _ellipse_fits(points: List[Point], tolerance: float) -> bool:
    """The whole stretch lies on an ellipse through its ends. Not a hyperbola: its
    branches stay close to their asymptotes, and a narrow one passes within
    `tolerance` of two lines that meet. The straight sides separate first; the
    hyperbola is tried afterwards on the curved piece that remains (`_fit_curve`)."""
    return isinstance(_conic_through_ends(points, tolerance), EllipseSeg)


def _conic_through_ends(points: List[Point], tolerance: float):
    """The ellipse or hyperbola arc through the first and last point, in the
    direction that passes through the others, if all are within `tolerance` of
    it (like `_arc_through_ends`); which of the two is told by the conic."""
    fit = within_conic_through(points, tolerance)
    if fit is None:
        return None
    kind, center, major_axis, ratio, params = fit
    ta, tm, tb = params[0], params[len(params) // 2], params[-1]
    a = math.hypot(*major_axis)
    if kind == "hyperbola":
        # on a branch the parameter runs straight from one end to the other: the middle point lies between them
        if not min(ta, tb) < tm < max(ta, tb):
            return None
        seg = HyperbolaSeg(center=center, major_axis=major_axis, ratio=ratio, start_param=ta, end_param=tb)
        sign = 1.0 if tb > ta else -1.0
        walked = [sign * (t - ta) for t in params]
        at = seg._point
        radius_on = lambda w0, w1: _hyperbola_radius_on(a, a * ratio, ta + sign * w0, ta + sign * w1)
    else:
        ccw = (tm - ta) % (2 * math.pi) < (tb - ta) % (2 * math.pi)
        seg = EllipseSeg(center=center, major_axis=major_axis, ratio=ratio, start_param=ta, end_param=tb, ccw=ccw)
        sign = 1.0 if ccw else -1.0
        walked = _walked(params, ccw, False)
        at = seg._point_at
        radius_on = lambda w0, w1: _ellipse_radius_on(a, a * ratio, ta + sign * w0, ta + sign * w1)
    foot = lambda w: at(ta + sign * w)
    walk = _one_pass(points, walked, foot, walked[-1], tolerance)
    if walk is None or not _stretches_within(points, walk, foot, radius_on, None, tolerance):
        return None
    return seg


def _one_pass(points: List[Point], walked: List[float], foot, total: float,
              tolerance: float) -> Optional[List[float]]:
    """The points walk the piece once, in order, like the sequence that gave it.
    `walked[k]`: the parameter of the foot of point k counted from the first in
    the piece's direction, `total` that of the last, `foot(w)` the point of the
    piece there. A foot outside the piece is a point beyond an end: fine within
    `tolerance` of that end. A step back is noise only if the two feet are
    within `tolerance`; longer, the piece would pass again where it has been, or
    go round the other way. Where the ends meet (a closed piece) a point there
    is at the end the walk is nearer to. The one check for every fitted piece,
    sampled points and an exact curve's polygon alike.
    Returns the walk read that way (a point beyond an end at that end), None if
    the points do not walk the piece once."""
    start, end = foot(0.0), foot(total)
    reached = 0.0
    walk: List[float] = []
    for p, w in zip(points, walked):
        near_start, near_end = math.dist(p, start), math.dist(p, end)
        if not 0.0 <= w <= total:
            if min(near_start, near_end) > tolerance:
                return None
            w = 0.0 if near_start <= near_end else total
        elif near_start <= tolerance and near_end <= tolerance:
            w = 0.0 if reached <= total / 2 else total
        if w < reached and math.dist(foot(w), foot(reached)) > tolerance:
            return None
        walk.append(w)
        reached = max(reached, w)
    return walk


def _stretches_within(points: List[Point], walk: List[float], foot, radius_on, polygon: Optional[float],
                      tolerance: float) -> bool:
    """Where the walk moves on, the stretch of the piece between the two feet goes
    the short way: within the circle of its smallest curvature radius on the
    chord of the feet (`radius_on(w0, w1)`, 0 when it turns half a turn or more),
    so at most half that chord off it. A walk that leaps forward between two
    near points — onto the other side of a piece narrower than `tolerance`, or
    across the vertex of a hyperbola that is a corner — fails here.
    `polygon`: the points are a polygon within `polygon` of a known curve (an
    exact spline's), and the curve between two of them must also be within
    `tolerance` of the piece: foot gap + sagitta + `polygon`. None: the points
    are samples, nothing is known between two of them. The one check for every
    fitted piece, sampled points and an exact curve's polygon alike."""
    reached, k_reached = walk[0], 0
    for k in range(1, len(points)):
        w = walk[k]
        if w < reached:
            continue
        f0, f1 = foot(reached), foot(w)
        half = math.dist(f0, f1) / 2
        rho = radius_on(reached, w)
        if half > rho:
            return False
        if polygon is not None:
            sagitta = 0.0 if math.isinf(rho) else half * half / (rho + math.sqrt(rho * rho - half * half))
            gap = max(math.dist(points[k_reached], f0), math.dist(points[k], f1))
            if gap + sagitta + polygon > tolerance:
                return False
        reached, k_reached = w, k
    return True


def _circle_radius_on(radius: float):
    """`radius_on` of a circle: its radius on less than half a turn."""
    return lambda w0, w1: radius if w1 - w0 < math.pi else 0.0


def _ellipse_radius_on(a: float, b: float, t0: float, t1: float) -> float:
    """Smallest curvature radius of the ellipse on the parameters between `t0` and
    `t1`, 0 on half a turn or more: (a²sin²t + b²cos²t)^(3/2)/(ab) grows with
    sin²t, minimal at a multiple of π if the span holds one, otherwise at an end."""
    lo, hi = min(t0, t1), max(t0, t1)
    if hi - lo >= math.pi:
        return 0.0
    s2 = 0.0 if math.floor(hi / math.pi) >= math.ceil(lo / math.pi) else min(math.sin(lo) ** 2, math.sin(hi) ** 2)
    return (a * a * s2 + b * b * (1 - s2)) ** 1.5 / (a * b)


def _hyperbola_radius_on(a: float, b: float, s0: float, s1: float) -> float:
    """Smallest curvature radius of the hyperbola branch on the parameters between
    `s0` and `s1`: (a²sinh²s + b²cosh²s)^(3/2)/(ab) grows with |s|, minimal at
    the vertex (s = 0) if the span holds it, otherwise at the end nearer to it.
    A branch turns less than half a turn."""
    s = 0.0 if min(s0, s1) <= 0.0 <= max(s0, s1) else min(abs(s0), abs(s1))
    return (a * a * math.sinh(s) ** 2 + b * b * math.cosh(s) ** 2) ** 1.5 / (a * b)


def _chord_in_order(points: List[Point], tolerance: float) -> bool:
    """The first-last chord walked once by the points (`_one_pass`)."""
    a, b = points[0], points[-1]
    length = math.dist(a, b)
    if length == 0:
        return True
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    walked = [(p[0] - a[0]) * ux + (p[1] - a[1]) * uy for p in points]
    return _one_pass(points, walked, lambda w: (a[0] + w * ux, a[1] + w * uy), length, tolerance)


def _walked(params: Sequence[float], ccw: bool, closed: bool) -> List[float]:
    """The parameter (angle) walked from the first point, the `ccw` way, as
    `_one_pass` reads it; a closed curve ends at a full turn."""
    sign = 1.0 if ccw else -1.0
    walked = [(sign * (p - params[0])) % (2 * math.pi) for p in params]
    walked[0] = 0.0
    if closed:
        walked[-1] = 2 * math.pi
    return walked


def conic_of_spline(spline: BSplineSeg, tolerance: float) -> Optional[EllipseSeg]:
    """The arc (or circle) or ellipse arc (or ellipse) that the spline is: through
    its exact ends, every point of the true curve within `tolerance` of it,
    proved on the chords of its polygon (`_stretches_within`), walked once in the
    spline's direction (`_one_pass`).
    The circle first, simpler; never the hyperbola. None if neither. The polygon
    is refined tenfold at a time, down to FLOAT_NOISE, only while the answer can
    still change: vertices within `tolerance` and chords not yet proved, or too
    few points."""
    polygon = tolerance / 10
    while True:
        conic, finer = _conic_on(spline, polygon, tolerance)
        if conic is not None or not finer or polygon <= FLOAT_NOISE:
            return conic
        polygon /= 10


def _conic_on(spline: BSplineSeg, polygon: float, tolerance: float) -> Tuple[Optional[EllipseSeg], bool]:
    """(conic, whether a finer polygon can change the answer) on the spline's
    polygon within `polygon`."""
    pts = spline.discretize(tolerance=polygon)
    start, end = spline.endpoints()
    pts[0], pts[-1] = start, end
    closed = math.dist(start, end) <= FLOAT_NOISE
    if closed:
        pts[-1] = start
        # the direction the curve turns: the signed area of its polygon
        ccw = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:])) > 0
        n = len(pts)
        circle = circle_through(start, pts[n // 3], pts[2 * n // 3])
    else:
        ccw = offset_from_line(pts[len(pts) // 2], start, end) < 0
        circle = circle_through(start, pts[len(pts) // 2], end)
    sign = 1.0 if ccw else -1.0
    if circle is not None:
        center, radius = circle
        if all(abs(math.dist(center, p) - radius) <= tolerance for p in pts):
            angles = [math.atan2(p[1] - center[1], p[0] - center[0]) for p in pts]
            walked, a0 = _walked(angles, ccw, closed), angles[0]

            def foot(w: float) -> Point:
                return center[0] + radius * math.cos(a0 + sign * w), center[1] + radius * math.sin(a0 + sign * w)

            walk = _one_pass(pts, walked, foot, walked[-1], tolerance)
            if walk is not None:
                if not _stretches_within(pts, walk, foot, _circle_radius_on(radius), polygon, tolerance):
                    # the vertices are on the circle, the chords not yet: finer, not the ellipse
                    return None, True
                a1 = a0 + (2 * math.pi if ccw else -2 * math.pi) if closed else angles[-1]
                return CircleSeg(center=center, radius=radius, start_angle=a0, end_angle=a1, ccw=ccw), False
    # a conic is fixed by 5 points: with fewer than 6 the test says nothing
    if len(pts) < 6:
        return None, True
    fit = within_conic_through(pts, tolerance)
    if fit is None or fit[0] != "ellipse":
        return None, False
    _, center, major_axis, ratio, params = fit
    p0 = params[0]
    p1 = p0 + (2 * math.pi if ccw else -2 * math.pi) if closed else params[-1]
    ellipse = EllipseSeg(center=center, major_axis=major_axis, ratio=ratio, start_param=p0, end_param=p1, ccw=ccw)
    walked = _walked(params, ccw, closed)
    foot = lambda w: ellipse._point_at(p0 + sign * w)
    walk = _one_pass(pts, walked, foot, walked[-1], tolerance)
    if walk is None:
        return None, False
    a = math.hypot(*major_axis)
    radius_on = lambda w0, w1: _ellipse_radius_on(a, a * ratio, p0 + sign * w0, p0 + sign * w1)
    if not _stretches_within(pts, walk, foot, radius_on, polygon, tolerance):
        return None, True
    return ellipse, False


def _fit_curve(points: List[Point], tolerance: float, arcs: bool, degree: int) -> List[Primitive]:
    """A curved piece: the simplest family within `tolerance` for the ends — arc,
    ellipse or hyperbola arc (with `arcs`), spline. Points on a line within the
    noise are that line, before any curve."""
    if len(points) <= degree:
        return [LineSeg(start=a, end=b) for a, b in zip(points, points[1:])]
    # the noise, not `tolerance`: a flat arc must stay an arc. Points on a line do
    # not fix a conic: one of any size passes through them
    if within_chord(points, FLOAT_NOISE) and _chord_in_order(points, FLOAT_NOISE):
        return [LineSeg(start=points[0], end=points[-1])]
    if arcs and len(points) >= 4:
        arc = _arc_through_ends(points, tolerance)
        if arc is not None:
            return [arc]
        conic = _conic_through_ends(points, tolerance)
        if conic is not None:
            return [conic]
    control, knots = approximate_bspline(points, degree, tolerance)
    if len(control) >= len(points):
        # the spline through all the points has not been tested by anyone: it always
        # passes, even on a corner. The sides remain
        return [LineSeg(start=a, end=b) for a, b in zip(points, points[1:])]
    return [BSplineSeg(degree=degree, control_points=control, knots=knots)]


def _line_fit(points: List[Point]) -> Tuple[Point, Point]:
    """Least-squares line on the points: (point, unit direction)."""
    n = len(points)
    cx, cy = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    sxx = sum((p[0] - cx) ** 2 for p in points)
    syy = sum((p[1] - cy) ** 2 for p in points)
    sxy = sum((p[0] - cx) * (p[1] - cy) for p in points)
    angle = 0.5 * math.atan2(2 * sxy, sxx - syy)
    return (cx, cy), (math.cos(angle), math.sin(angle))


def _crossing(l1, l2) -> Optional[Point]:
    (p, d), (q, e) = l1, l2
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 1e-9:
        return None
    t = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / den
    return (p[0] + t * d[0], p[1] + t * d[1])




def _line_turn(a: _Part, b: _Part) -> float:
    """By how many degrees one turns going from line `a` to line `b`."""
    (ax, ay), (bx, by) = a.points[0], a.points[-1]
    (cx, cy), (dx, dy) = b.points[0], b.points[-1]
    u, v = (bx - ax, by - ay), (dx - cx, dy - cy)
    return abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])))


def _is_rounding(part: _Part, before: _Part, after: _Part, tolerance: float,
                 corner_turn_deg: Optional[float]) -> bool:
    """The curved piece between the lines `before` and `after` is the blunting of a corner."""
    if corner_turn_deg is not None and _line_turn(before, after) < corner_turn_deg:
        return False
    lines = [(before.points[0], before.points[-1]), (after.points[0], after.points[-1])]
    return all(min(abs(offset_from_line(q, a, b)) for a, b in lines) <= tolerance for q in part.points)


def _corner(a: _Part, b: _Part, between: List[Point], tolerance: float, scale: float) -> Optional[Point]:
    """Where the lines `a` and `b` meet (least-squares lines), if within `scale`
    of their joint and every point (theirs and the `between` ones of a rounding
    they replace) stays within `tolerance` of the two sides through it."""
    joint_a, joint_b = a.points[-1], b.points[0]
    corner = _crossing(_line_fit(a.points), _line_fit(b.points))
    if corner is None or math.dist(corner, joint_a) > scale + math.dist(joint_a, joint_b):
        return None
    side_a, side_b = (a.points[0], corner), (corner, b.points[-1])
    if not (within_chord(a.points[:-1] + [corner], tolerance) and within_chord([corner] + b.points[1:], tolerance)):
        return None
    if any(min(distance_to_segment(q, *side_a), distance_to_segment(q, *side_b)) > tolerance for q in between):
        return None
    return corner


def _restore_corners(parts: List[_Part], closed: bool, tolerance: float, scale: float,
                     corner_turn_deg: Optional[float]) -> List[_Part]:
    """The sharp corners that sampling blunted. A curved piece shorter than `scale`
    between two lines that turn by at least `corner_turn_deg` (with `None`: whose
    points are within `tolerance` of one line or the other) is the rounding of a
    corner: it disappears if the corner of the two lines keeps it within
    `tolerance`. Then between two consecutive lines the common vertex goes to
    the least-squares intersection of the two lines, where the true corner is,
    if it falls within `scale` of the sampled vertex and every point stays
    within `tolerance`. An end of an open sequence never moves."""
    kept: List[_Part] = []
    n = len(parts)
    for k, part in enumerate(parts):
        before, after = parts[k - 1] if (closed or k > 0) else None, parts[(k + 1) % n] if (closed or k < n - 1) else None
        if (part.kind == "curve" and before is not None and after is not None and n > 2
                and before.kind == "line" and after.kind == "line" and before is not after
                and track_length(part.points) < scale and _is_rounding(part, before, after, tolerance, corner_turn_deg)
                and _corner(before, after, part.points, tolerance, scale) is not None):
            before.corner_after = True
            continue
        kept.append(part)
    parts = kept

    count = len(parts)
    for i in (range(count) if closed else range(count - 1)):
        a, b = parts[i], parts[(i + 1) % count]
        if a.kind != "line" or b.kind != "line" or a is b:
            continue
        joint_a, joint_b = a.points[-1], b.points[0]
        corner = _corner(a, b, [], tolerance, scale)
        if corner is not None:
            a.points, b.points = a.points[:-1] + [corner], [corner] + b.points[1:]
        elif joint_a != joint_b:   # a gap is left where the rounding was: the midpoint closes it
            mid = ((joint_a[0] + joint_b[0]) / 2, (joint_a[1] + joint_b[1]) / 2)
            a.points, b.points = a.points[:-1] + [mid], [mid] + b.points[1:]
    return parts


def _join_seam(prims: List[Primitive], tolerance: float) -> List[Primitive]:
    """A contour without corners opens at any point: if the first and last piece
    are the same arc or the same line, the seam is not a point of the contour
    and the two become one."""
    if len(prims) < 2:
        return prims
    last, first = prims[-1], prims[0]
    if is_arc(last) and is_arc(first) and last.ccw == first.ccw             and math.dist(last.center, first.center) <= tolerance and abs(last.radius - first.radius) <= tolerance:
        merged = CircleSeg(center=last.center, radius=last.radius, start_angle=last.start_angle,
                        end_angle=first.end_angle, ccw=last.ccw)
        return [merged] + prims[1:-1]
    if isinstance(last, LineSeg) and isinstance(first, LineSeg)             and abs(offset_from_line(last.end, last.start, first.end)) <= tolerance:
        return [LineSeg(start=last.start, end=first.end)] + prims[1:-1]
    return prims


def _without_seam(parts: List[_Part]) -> List[_Part]:
    """A contour without corners, opened at one of its points: when the first
    and the last piece are both curves, the opening is no point of the contour
    and the two become one curve."""
    if len(parts) > 2 and parts[0].kind == "curve" and parts[-1].kind == "curve":
        merged = _Part("curve", parts[-1].points + parts[0].points[1:], parts[0].corner_after)
        return parts[1:-1] + [merged]
    return parts


def _tangent_arc(points: List[Point], direction: Point, at_start: bool, tolerance: float) -> Optional[CircleSeg]:
    """The arc leaving the first point along `direction` (`at_start`), or
    arriving at the last one along it, through the other end, if every point
    is within `tolerance` of it."""
    a, e = (points[0], points[-1]) if at_start else (points[-1], points[0])
    d = direction if at_start else (-direction[0], -direction[1])
    normal = (-d[1], d[0])
    w = (e[0] - a[0], e[1] - a[1])
    den = 2 * (w[0] * normal[0] + w[1] * normal[1])
    if abs(den) <= FLOAT_NOISE:
        return None
    signed = (w[0] ** 2 + w[1] ** 2) / den          # the radius, signed along the normal
    center, radius, ccw = (a[0] + signed * normal[0], a[1] + signed * normal[1]), abs(signed), signed > 0
    t_a = math.atan2(a[1] - center[1], a[0] - center[0])
    t_e = math.atan2(e[1] - center[1], e[0] - center[0])
    sweep = ((t_e - t_a) if ccw else (t_a - t_e)) % (2 * math.pi)
    t_end = t_a + sweep if ccw else t_a - sweep
    if any(_arc_distance(q, center, radius, t_a, t_end) > tolerance for q in points):
        return None
    if at_start:
        return CircleSeg(center=center, radius=radius, start_angle=t_a, end_angle=t_e, ccw=ccw)
    return CircleSeg(center=center, radius=radius, start_angle=t_e, end_angle=t_a, ccw=not ccw)


def _segment_distances(xs: np.ndarray, ys: np.ndarray, a: Point, b: Point) -> np.ndarray:
    """`distance_to_segment` of every point (`xs`, `ys`) from `a`-`b`, same arithmetic."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return np.hypot(xs - a[0], ys - a[1])
    t = np.clip(((xs - a[0]) * dx + (ys - a[1]) * dy) / length_sq, 0.0, 1.0)
    return np.hypot(xs - (a[0] + t * dx), ys - (a[1] + t * dy))


def _arc_distances(xs: np.ndarray, ys: np.ndarray, center: Point, r: float, t0: float, t1: float) -> np.ndarray:
    """`_arc_distance` of every point (`xs`, `ys`) from the arc t0 → t1, same arithmetic."""
    ox, oy = xs - center[0], ys - center[1]
    radial = np.abs(np.hypot(ox, oy) - r)
    lo, hi = min(t0, t1), max(t0, t1)
    if hi - lo >= 2 * math.pi:
        return radial
    ends = [(center[0] + r * math.cos(t), center[1] + r * math.sin(t)) for t in (t0, t1)]
    to_end = np.minimum(np.hypot(xs - ends[0][0], ys - ends[0][1]), np.hypot(xs - ends[1][0], ys - ends[1][1]))
    return np.where(np.mod(np.arctan2(oy, ox) - lo, 2 * math.pi) <= hi - lo, radial, to_end)


def _fillet(a_start: Point, vertex: Point, b_end: Point, points: List[Point], tolerance: float,
            arcs: bool) -> Optional[Tuple[Point, Point, Primitive]]:
    """The round tangent to the line `a_start`->`vertex` and to `vertex`->`b_end`,
    its ends sliding along the two lines (never past their far ends), the radius
    by least squares on `points`: `(end on a, end on b, arc)` — the cubic of the
    arc without `arcs` — if every point is within `tolerance` of the line,
    round, line path, and the round is nearer the points than the sharp corner."""
    da = unit_vector((vertex[0] - a_start[0], vertex[1] - a_start[1]))
    db = unit_vector((b_end[0] - vertex[0], b_end[1] - vertex[1]))
    if da is None or db is None:
        return None
    theta = math.atan2(da[0] * db[1] - da[1] * db[0], da[0] * db[0] + da[1] * db[1])
    if abs(theta) <= FLOAT_NOISE or abs(theta) >= math.pi - FLOAT_NOISE:
        return None
    half = math.tan(abs(theta) / 2)
    reach = min(math.dist(a_start, vertex), math.dist(vertex, b_end))
    normal = (-da[1], da[0]) if theta > 0 else (da[1], -da[0])

    def round_at(back: float):
        """(end on a, end on b, centre, radius, start angle) of the round whose ends are `back` from the vertex."""
        radius = back / half
        ta, tb = (vertex[0] - back * da[0], vertex[1] - back * da[1]), (vertex[0] + back * db[0], vertex[1] + back * db[1])
        center = (ta[0] + radius * normal[0], ta[1] + radius * normal[1])
        return ta, tb, center, radius, math.atan2(ta[1] - center[1], ta[0] - center[0])

    xs = np.array([q[0] for q in points], dtype=float)
    ys = np.array([q[1] for q in points], dtype=float)
    measured = {}

    def distances(back: float) -> Tuple[float, float]:
        """(farthest distance, sum of squared distances) of the points from the
        line, round, line path; each `back` is measured once."""
        if back not in measured:
            ta, tb, center, radius, t0 = round_at(back)
            d = np.minimum(np.minimum(_segment_distances(xs, ys, a_start, ta), _segment_distances(xs, ys, tb, b_end)),
                           _arc_distances(xs, ys, center, radius, t0, t0 + theta))
            measured[back] = (float(d.max()), sum((d * d).tolist()))
        return measured[back]

    def farthest(back: float) -> float:
        return distances(back)[0]

    def squares(back: float) -> float:
        """Sum of squared distances, infinite where a point leaves `tolerance`."""
        far, total = distances(back)
        return total if far <= tolerance else math.inf

    def valley(objective, backs: List[float]) -> float:
        """A coarse scan finds the valley, a ternary search refines it."""
        best = min(range(len(backs)), key=lambda i: objective(backs[i]))
        lo, hi = backs[max(best - 1, 0)], backs[min(best + 1, len(backs) - 1)]
        for _ in range(30):
            m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
            if objective(m1) <= objective(m2):
                hi = m2
            else:
                lo = m1
        return (lo + hi) / 2

    backs = [reach * f for f in np.geomspace(1e-3, 1.0, 40)]
    # whether a round within tolerance exists: the smallest farthest distance (its
    # value is stable, the radius reaching it may not be: the farthest point is
    # often one the round does not move); which one: least squares among them
    tightest = valley(farthest, backs)
    if farthest(tightest) > tolerance:
        return None
    back = valley(squares, sorted(backs + [tightest]))
    if squares(back) == math.inf:
        back = tightest
    elif squares(back) >= squares(0.0):
        # the sharp corner is nearer the points than any round: its least-squares
        # radius shrinks towards 0, a round of no length that no reading can use
        return None
    ta, tb, center, radius, t0 = round_at(back)
    if arcs:
        return ta, tb, CircleSeg(center=center, radius=radius, start_angle=t0,
                                 end_angle=math.atan2(tb[1] - center[1], tb[0] - center[0]), ccw=theta > 0)
    handle = 4.0 / 3.0 * math.tan(abs(theta) / 4) * radius
    control = [ta, (ta[0] + handle * da[0], ta[1] + handle * da[1]), (tb[0] - handle * db[0], tb[1] - handle * db[1]), tb]
    return ta, tb, BSplineSeg(degree=3, control_points=control, knots=[0.0] * 4 + [1.0] * 4)


def _directed_curve(points: List[Point], tolerance: float, arcs: bool, degree: int,
                    start_direction: Optional[Point], end_direction: Optional[Point]) -> Optional[Primitive]:
    """A curved piece that leaves along `start_direction` and arrives along
    `end_direction` (None: free): with `arcs` and one direction the tangent
    arc through the other end, else a spline; None if nothing is within `tolerance`."""
    if arcs and (start_direction is None) != (end_direction is None):
        arc = _tangent_arc(points, start_direction or end_direction, start_direction is not None, tolerance)
        if arc is not None:
            return arc
    fit = approximate_bspline_directed(points, degree, tolerance, start_direction=start_direction,
                                       end_direction=end_direction)
    if fit is None or len(fit[0]) >= len(points):
        # as in `_fit_curve`: a spline with as many controls as points passes
        # through them all and is tested nowhere between them
        return None
    return BSplineSeg(degree=degree, control_points=fit[0], knots=fit[1])


def _leaves_along(piece: Primitive, direction: Point, at_end: bool) -> bool:
    """`piece` already runs along `direction` at that end: over its length it
    would stray from it by less than `SAME_POINT`."""
    u = end_tangent(piece, at_end)
    sine = abs(u[0] * direction[1] - u[1] * direction[0])
    return u[0] * direction[0] + u[1] * direction[1] > 0 and segment_length(piece) * sine <= SAME_POINT


def _lines_corner(a: _Part, b: _Part, tolerance: float, corner_turn_deg: Optional[float]) -> bool:
    """The two consecutive lines make a corner, by the caller's rule as in
    `turn_corners`: they turn by at least `corner_turn_deg`, or with None no
    smooth curve passes within `tolerance` of the points of both — judged
    over the two lines, not over `scale`: a sharp angle between two long
    sides looks smooth through a window shorter than them."""
    if corner_turn_deg is not None:
        return _line_turn(a, b) >= corner_turn_deg
    return not within_smooth_curve(a.points + b.points[1:], tolerance)


def _covered(points: List[Point], start: Point, end: Point) -> List[Point]:
    """The points of a line's piece that the line still covers after a round
    shortened it: those whose foot falls between `start` and `end`."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length2 = dx * dx + dy * dy
    return [q for q in points if 0.0 <= ((q[0] - start[0]) * dx + (q[1] - start[1]) * dy) <= length2]


def _same_line(a: List[Point], b: List[Point]) -> bool:
    """Two lines (start, end) that are one: each end within `SAME_POINT` of the other's line."""
    return (all(abs(offset_from_line(q, *a)) <= SAME_POINT for q in b)
            and all(abs(offset_from_line(q, *b)) <= SAME_POINT for q in a))


def _to_primitives(parts: List[_Part], tolerance: float, corner_turn_deg: Optional[float], arcs: bool, degree: int,
                   closed: bool) -> List[Primitive]:
    """The primitives of the pieces, meeting tangent at every joint that is no
    corner: a line stays on its own line, its ends may only slide along it; a
    curve between two lines is the round tangent to both, else a spline leaving
    along one and arriving along the other; a curve beside one line leaves along
    it; two lines meet through a round unless they make a corner (`_lines_corner`).
    `closed`: the last piece joins the first."""
    n = len(parts)
    if closed and n == 1 and parts[0].kind == "curve":
        fitted = _fit_curve(parts[0].points, tolerance, arcs, degree)
        if (len(fitted) == 1 and isinstance(fitted[0], BSplineSeg)
                and not _leaves_along(fitted[0], end_tangent(fitted[0], True), False)):
            fit = approximate_bspline_directed(parts[0].points, degree, tolerance, closed=True)
            if fit is not None:
                return [BSplineSeg(degree=degree, control_points=fit[0], knots=fit[1])]
        return fitted

    def next_of(k: int) -> Optional[int]:
        """The piece after `k` across a joint that is no corner."""
        if parts[k].corner_after or (k == n - 1 and not closed):
            return None
        after = (k + 1) % n
        return after if after != k else None

    previous = {after: k for k in range(n) if (after := next_of(k)) is not None}
    lines = {k: [p.points[0], p.points[-1]] for k, p in enumerate(parts) if p.kind == "line"}
    sides = {k: (start, end) for k, (start, end) in lines.items()}

    def direction(k: int) -> Point:
        return unit_vector((sides[k][1][0] - sides[k][0][0], sides[k][1][1] - sides[k][0][1]))

    def bound(k: int, at_end: bool) -> Optional[Point]:
        """How far back a round at that end of line `k` may slide: up to its
        other end, or with a joint to round there too up to its middle — each
        round its own half, whatever the order — always leaving a line of at
        least `SAME_POINT`; None if the line has no room for it."""
        start, end = sides[k] if at_end else sides[k][::-1]
        length = math.dist(start, end)
        shared = (previous.get(k) if at_end else next_of(k)) is not None
        keep = length / 2 + SAME_POINT / 2 if shared else SAME_POINT
        if length - keep <= SAME_POINT:
            return None
        f = keep / length
        return (start[0] + (end[0] - start[0]) * f, start[1] + (end[1] - start[1]) * f)

    curves: dict = {}
    for k, part in enumerate(parts):
        if part.kind != "curve":
            continue
        before = previous.get(k) if previous.get(k) in lines else None
        after = next_of(k) if next_of(k) in lines else None
        fitted = _fit_curve(part.points, tolerance, arcs, degree)
        if (before is None and after is None) or (
                len(fitted) == 1 and (before is None or _leaves_along(fitted[0], direction(before), False))
                and (after is None or _leaves_along(fitted[0], direction(after), True))):
            curves[k] = fitted
            continue
        if before is not None and after is not None:
            vertex = _crossing((sides[before][0], direction(before)), (sides[after][0], direction(after)))
            a_start, b_end = bound(before, True), bound(after, False)
            if (vertex is not None and a_start is not None and b_end is not None
                    and math.dist(sides[before][0], vertex) > math.dist(*sides[before]) / 2):
                points = (_covered(parts[before].points, a_start, sides[before][1]) + part.points[1:-1]
                          + _covered(parts[after].points, sides[after][0], b_end))
                rounded = _fillet(a_start, vertex, b_end, points, tolerance, arcs)
                if rounded is not None:
                    lines[before][1], lines[after][0], piece = rounded
                    curves[k] = [piece]
                    continue
        piece = _directed_curve(part.points, tolerance, arcs, degree,
                                direction(before) if before is not None else None,
                                direction(after) if after is not None else None)
        curves[k] = [piece] if piece is not None else fitted

    rounds: dict = {}
    for k in lines:
        after = next_of(k)
        if (after not in lines or _same_line(lines[k], lines[after])
                or _lines_corner(parts[k], parts[after], tolerance, corner_turn_deg)):
            continue
        vertex = _crossing((sides[k][0], direction(k)), (sides[after][0], direction(after)))
        a_start, b_end = bound(k, True), bound(after, False)
        if vertex is None or a_start is None or b_end is None:
            continue
        points = _covered(parts[k].points, a_start, sides[k][1]) + _covered(parts[after].points, sides[after][0], b_end)
        rounded = _fillet(a_start, vertex, b_end, points, tolerance, arcs)
        if rounded is not None:
            lines[k][1], lines[after][0], rounds[k] = rounded

    out: List[Primitive] = []
    for k in range(n):
        if k in lines:
            start, end = lines[k]
            if math.dist(start, end) > 0:
                out.append(LineSeg(start=start, end=end))
            if k in rounds:
                out.append(rounds[k])
        else:
            out.extend(curves[k])
    return out


def simplify_points(
    points: Sequence[Point],
    *,
    tolerance: float = POINTS_NOISE,
    scale: float,
    closed: bool = True,
    corner_turn_deg: Optional[float],
    arcs: bool = True,
    spline_degree: int = DEFAULT_SPLINE_DEGREE,
) -> List[Primitive]:
    """Primitives (lines, arcs, circles, ellipses, splines) for the sequence of
    points `points`, as a head-to-tail chain, every point within `tolerance` of
    them — except the one sample on each side of a corner that comes back
    sharp here, where sampling had cut the vertex off. Where the points have no
    corner, consecutive primitives meet with one direction.

    Args:
        points:           ordered points; `closed=True` a contour (the last
                          returns to the first), `closed=False` an open stretch
                          whose ends stay exactly where they are
        tolerance:        maximum deviation from the points (units of the points);
                          default `POINTS_NOISE`, how far points written by a CAD stray
        scale:            the length over which the turn of a corner is measured:
                          a shorter straight stretch stays part of a curve, a
                          curve shorter than two sides is a blunted corner
        corner_turn_deg:  minimum turn (degrees) over `scale` for a corner,
                          chosen by the caller: lower, more corners. None:
                          a corner where no line or arc is within `tolerance`
                          over `scale`; only for dense points, like the refit of
                          `heal()`
        arcs:             False: no arcs, circles or conics, only lines and splines
        spline_degree:    degree of the splines"""
    pts = [(float(p[0]), float(p[1])) for p in drop_duplicate_points(list(points), DEFAULT_DUPLICATE_TOLERANCE)]
    if closed and len(pts) > 1 and math.dist(pts[0], pts[-1]) <= DEFAULT_DUPLICATE_TOLERANCE:
        pts.pop()
    if len(pts) < 2:
        return []
    if len(pts) == 2:
        return [] if closed else [LineSeg(start=pts[0], end=pts[1])]
    pts = even_spacing(pts, closed)
    corners = turn_corners(pts, closed, corner_turn_deg, scale, tolerance)

    if closed and not corners:
        if arcs:
            fit = fit_circle_kasa(pts)
            if fit is not None and fit[2] <= tolerance:
                return [CircleSeg(center=fit[0], radius=fit[1])]
            ring = within_conic_through(pts + [pts[0]], tolerance)
            if ring is not None and ring[0] == "ellipse":      # a closed ring: a hyperbola does not close
                return [EllipseSeg(center=ring[1], major_axis=ring[2], ratio=ring[3],
                                   start_param=0.0, end_param=2 * math.pi)]
        # no corner: the loop opens at the point farthest from the first
        #
        far = max(range(len(pts)), key=lambda k: math.dist(pts[0], pts[k]))
        loop = pts[far:] + pts[:far] + [pts[far]]
        parts = _split_stretch(loop, tolerance, scale, corner_turn_deg, arcs)
        parts = _restore_corners(parts, False, tolerance, scale, corner_turn_deg)
        return _join_seam(_to_primitives(_without_seam(parts), tolerance, corner_turn_deg, arcs, spline_degree, True),
                          tolerance)

    if closed:
        start = corners[0]
        ordered = pts[start:] + pts[:start] + [pts[start]]
        bounds = [k - start for k in corners] + [len(pts)]
    else:
        ordered = pts
        bounds = [0] + corners + [len(pts) - 1]

    parts: List[_Part] = []
    for i, j in zip(bounds, bounds[1:]):
        parts.extend(_split_stretch(ordered[i: j + 1], tolerance, scale, corner_turn_deg, arcs))
        parts[-1].corner_after = True
    parts = _restore_corners(parts, closed, tolerance, scale, corner_turn_deg)
    return _to_primitives(parts, tolerance, corner_turn_deg, arcs, spline_degree, closed)
