"""
topo/core/geometry/regions.py
------------------------------
A closed contour and a region: where a point falls on the contour (mid-side,
on a corner, on a fillet), a stretch cut by a region, a contour minus a
region; the union of two contours, even with a shared edge; which outer
contour wholly contains a trace.

Contour and region are head-to-tail rings of primitives (`contour.segments`,
`topo.geometry.circle`, `topo.geometry.rectangle`, ...): a region is any
closed contour, not a named shape. Cuts fall on the exact points of
`intersections`; the pieces stay primitives of the same type (a cut arc is an
arc). Shapely is used only to say whether the midpoint of a piece is inside
or outside.

Pure: primitives only, no format.
"""

from __future__ import annotations

from ...precision import FLOAT_NOISE, SAME_POINT
import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from shapely.geometry import LineString, Point as SPoint, Polygon
from shapely.prepared import prep

from .measure import SAME_POINT, segment_length
from .shapely_polygons import build_polygon
from ..primitives.line import LineSeg
from ..primitives.mathseg import DEFAULT_TOLERANCE, segment_endpoints
from ..primitives.conics import CircleSeg, is_full_circle
from ..primitives.trim import sub_segment
from .integrals import ring_moments
from .intersections import meeting_points
from .nearest import CURVE_TOLERANCE, _at, _param, _polyline, _span, nearest_in, nearest_on
from .rings import ring_jumps
from .shape import merge_runs

Point = Tuple[float, float]

_JOIN = SAME_POINT               # ends closer than this are the same node
_MIN_PIECE = SAME_POINT          # pieces shorter than this do not exist
_POLYGON_TOLERANCE = SAME_POINT  # sagitta of the discretization for the inside/outside tests
_ON_BORDER = SAME_POINT          # a midpoint closer than this to the border runs along it
_ONTO_STEPS = 8                  # Newton steps at most, in `translation_meeting`


def _piece_length(seg, s0: float, s1: float) -> float:
    if isinstance(seg, LineSeg):
        return math.dist(seg.start, seg.end) * (s1 - s0)
    if isinstance(seg, CircleSeg):
        return seg.radius * (s1 - s0)
    return s1 - s0


def _ends(seg) -> Tuple[Point, Point]:
    return _at(seg, 0.0), _at(seg, _span(seg))


def _middle(seg) -> Point:
    return _at(seg, _span(seg) / 2)


def _piece(seg, s0: float, s1: float):
    """The stretch of `seg` between the parameters `s0` < `s1`, same primitive."""
    if isinstance(seg, LineSeg):
        return LineSeg(start=seg.start if s0 == 0.0 else _at(seg, s0),
                       end=seg.end if s1 == 1.0 else _at(seg, s1))
    if isinstance(seg, CircleSeg):
        sign = 1.0 if seg.ccw else -1.0
        return CircleSeg(center=seg.center, radius=seg.radius, start_angle=seg.start_angle + sign * s0,
                         end_angle=seg.start_angle + sign * s1, ccw=seg.ccw)
    piece = sub_segment(seg, _at(seg, s0), _at(seg, s1), _at(seg, (s0 + s1) / 2))
    if piece is None:
        raise ValueError(f"{type(seg).__name__} cannot be cut exactly")
    return piece


def _split(seg, points: Sequence[Point]) -> list:
    """`seg` split at the `points` lying on it, in its direction."""
    span = _span(seg)
    params = []
    for p in points:
        s = max(0.0, min(span, _param(seg, p)))
        if math.dist(_at(seg, s), p) <= _JOIN:      # only the points lying on it
            params.append(s)
    params.sort()
    if is_full_circle(seg):
        cuts = []
        for s in params:
            if not cuts or _piece_length(seg, cuts[-1], s) > _MIN_PIECE:
                cuts.append(s)
        if len(cuts) > 1 and _piece_length(seg, cuts[-1], cuts[0] + span) <= _MIN_PIECE:
            cuts.pop()
        if len(cuts) < 2:
            return [seg]
        return [_piece(seg, a, b) for a, b in zip(cuts, cuts[1:] + [cuts[0] + span])]
    bounds = [0.0]
    for s in params:
        if _piece_length(seg, bounds[-1], s) > _MIN_PIECE and _piece_length(seg, s, span) > _MIN_PIECE:
            bounds.append(s)
    bounds.append(span)
    return [_piece(seg, a, b) for a, b in zip(bounds, bounds[1:])]


def end_tangent(seg, at_end: bool) -> Tuple[float, float]:
    """Direction of travel of `seg` at its start or end: the exact derivative of
    the curve. A spline with doubled control points at the end has a null
    derivative there: then the first chord."""
    t0, t1 = seg.t_range
    dx, dy = seg.derivative_at(t1 if at_end else t0)
    if math.hypot(dx, dy) <= FLOAT_NOISE:
        pts = _polyline(seg)
        (ax, ay), (bx, by) = (pts[-2], pts[-1]) if at_end else (pts[0], pts[1])
        dx, dy = bx - ax, by - ay
    n = math.hypot(dx, dy) or 1.0
    return dx / n, dy / n


def _tangent_on(seg, t: float, foot: Point) -> Point:
    """Unit direction of travel of `seg` at `foot`, its point of parameter `t`.
    Where the curve stands still (a cusp, a doubled control point) the direction
    it leaves along, at its end the one it arrives along. A spline whose knots
    do not define it (`t` is nan) has only its polyline: the direction of that."""
    if math.isnan(t):
        s = _param(seg, foot)
        p, q = _at(seg, max(0.0, s - _JOIN)), _at(seg, min(_span(seg), s + _JOIN))
        n = math.dist(p, q) or 1.0
        return (q[0] - p[0]) / n, (q[1] - p[1]) / n
    t0, t1 = seg.t_range
    d = seg.derivative_at(t)
    if math.hypot(*d) * (t1 - t0) <= FLOAT_NOISE * segment_length(seg):
        step = 10 * FLOAT_NOISE * (t1 - t0)   # past the still point, still on it to the eye
        d = seg.derivative_at(t + step if t + step <= t1 else t1 - step)
    n = math.hypot(*d)
    return d[0] / n, d[1] / n


def tangent_at(segment, point: Point) -> Point:
    """
    The unit direction of travel of the primitive `segment` at its point
    nearest `point`, from the curve's own derivative. Turned by 90 degrees,
    `(-y, x)`, it is the normal to the left. At a cusp, the direction the
    curve leaves along.
    """
    return _tangent_on(segment, *nearest_on(segment, point))


def _signed_area(ring: Sequence) -> float:
    """Signed area on the primitives (Green): positive counter-clockwise."""
    return ring_moments(ring).area


def _closed_ring(segments: Sequence, function: str) -> list:
    ring = list(segments)
    if not ring or any(math.dist(end, start) > SAME_POINT for end, start in ring_jumps(ring)):
        raise ValueError(f"{function}(): the segments do not close a ring, head to tail")
    return ring


def _area_from_its_start(ring: Sequence) -> float:
    """`_signed_area` with the ring moved to its own start: far from the origin the
    products lose the digits of a small area."""
    x, y = segment_endpoints(ring[0])[0]
    return _signed_area([s.translated(-x, -y) for s in ring])


def is_ccw(segments: Sequence) -> bool:
    """
    The ring `segments` (head to tail) is walked counter-clockwise, its
    interior on the left. Exact on the primitives (Green), not on a polyline.
    A ring that crosses itself answers for the larger area. Raises
    `ValueError` if the segments do not close, or enclose no area: then
    there is no inside to turn around.
    """
    ring = _closed_ring(segments, "is_ccw")
    area = _area_from_its_start(ring)
    if abs(area) <= FLOAT_NOISE * sum(segment_length(s) for s in ring):
        raise ValueError("is_ccw(): the ring encloses no area")
    return area > 0


def _reversed(ring: Sequence) -> list:
    return [s.reversed() for s in reversed(ring)]


def _polygon(ring: Sequence):
    polygon = build_polygon(list(ring), _POLYGON_TOLERANCE)
    if polygon is None:
        raise ValueError("the segments do not close a valid polygon")
    return polygon


def _side(polygon, pt: Point) -> int:
    """+1 inside, -1 outside, 0 on the border."""
    p = SPoint(pt)
    if polygon.exterior.distance(p) <= _ON_BORDER:
        return 0
    return 1 if polygon.contains(p) else -1


def _piece_side(polygon, piece) -> int:
    """Which side of `polygon` a piece is on (it does not change between two cuts):
    the midpoint, and if that falls on the border (a touch right there) the
    points at a third and two thirds. 0 only if it runs along it."""
    span = _span(piece)
    for f in (0.5, 1 / 3, 2 / 3):
        side = _side(polygon, _at(piece, span * f))
        if side:
            return side
    return 0


# --- A point on the contour ---

@dataclass(frozen=True)
class ContourPoint:
    """
    Where a point falls on a contour.

    kind:      "vertex" (two sides meet at an angle), "smooth" (they meet
               continuing one into the other: a blend), "edge" (in the
               middle of a side)
    segments:  indices into `segments`: two for a vertex (incoming,
               outgoing), one for a point in the middle of a side
    turn_deg:  how much the contour turns at the point, 0 if it does not turn
    concave:   True if the interior occupies more than half a turn around
               the point
    """
    point:    Point
    kind:     str
    segments: Tuple[int, ...]
    turn_deg: float
    concave:  bool


def _joint(segs: list, k: int, point: Point, area: float) -> ContourPoint:
    """The joint at the start of `segs[k]`, in a ring of signed area `area`."""
    t_in, t_out = end_tangent(segs[k - 1], at_end=True), end_tangent(segs[k], at_end=False)
    cross = t_in[0] * t_out[1] - t_in[1] * t_out[0]
    turn = abs(math.atan2(cross, t_in[0] * t_out[0] + t_in[1] * t_out[1]))
    side = max(segment_length(segs[k - 1]), segment_length(segs[k]))
    where = ((k - 1) % len(segs), k)
    if turn < math.pi / 2 and side * math.sin(turn) <= SAME_POINT:
        return ContourPoint(point, "smooth", where, math.degrees(turn), False)
    return ContourPoint(point, "vertex", where, math.degrees(turn), cross * area < 0)


def contour_corners(segments: Sequence) -> List[ContourPoint]:
    """
    Every corner of the ring `segments` (head to tail), in its order: the
    joints where the contour turns, each a `ContourPoint` of kind "vertex", with
    how much it turns and whether it is concave. The joints that continue
    smoothly are left out; a corner inside one primitive (a spline with a
    kink) is no joint and is not seen. `[]` on a circle. Raises `ValueError`
    if the segments do not close.
    """
    ring = _closed_ring(segments, "contour_corners")
    area = _area_from_its_start(ring)
    joints = [_joint(ring, k, segment_endpoints(seg)[0], area) for k, seg in enumerate(ring)]
    return [j for j in joints if j.kind == "vertex"]


def point_on_contour(segments: Sequence, point: Point, *,
                     tolerance: float = DEFAULT_TOLERANCE) -> Optional[ContourPoint]:
    """
    Where `point` falls on the ring `segments` (head to tail): on a vertex,
    on a blend, in the middle of a side. None if it is farther than
    `tolerance` from the contour. A vertex is a blend if, along the longer of
    its two sides, one side strays less than `SAME_POINT` from the other's
    direction; concave or convex is told by the ring's direction, not
    by an inside/outside test.
    """
    segs = list(segments)
    n = len(segs)
    if n > 1:
        for k in range(n):
            if math.dist(_ends(segs[k])[0], point) <= tolerance:
                return _joint(segs, k, point, _signed_area(segs))
    for i, seg in enumerate(segs):
        s = max(0.0, min(_span(seg), _param(seg, point)))
        if math.dist(_at(seg, s), point) <= tolerance:
            return ContourPoint(point, "edge", (i,), 0.0, False)
    return None


def nearest_point(segments: Sequence, point: Point) -> Point:
    """
    The point of the primitives `segments` nearest to `point`: also in the
    middle of a side, not only on a vertex. Exact on lines, arcs and circles;
    on every other curve refined on the true curve, to float precision.
    To know where it falls on the contour (vertex, blend, side) pass it to
    `point_on_contour`.
    """
    return nearest_in(segments, point)[2]


def translation_meeting(constraints: Sequence[Tuple[Point, object, int]]) -> Optional[Point]:
    """(dx, dy) satisfying all the constraints `(point, curve, direction)` together,
    the one nearest zero: direction +1, the moved point falls on the fixed curve;
    −1, the fixed point falls on the moved curve. None if the translation is not
    unique (all constraints parallel) or none satisfies them all. Exact on lines,
    arcs and circles; on other curves within `CURVE_TOLERANCE`."""
    t = (0.0, 0.0)
    for _ in range(_ONTO_STEPS):
        rows, worst = [], 0.0
        for point, curve, sign in constraints:
            x = (point[0] + sign * t[0], point[1] + sign * t[1])
            at, foot = nearest_on(curve, x)
            worst = max(worst, math.dist(x, foot))
            u = _tangent_on(curve, at, foot)
            n = (-u[1], u[0])
            rows.append((sign * n[0], sign * n[1], n[0] * (foot[0] - x[0]) + n[1] * (foot[1] - x[1])))
        if worst <= FLOAT_NOISE:
            return t
        mxx = sum(a * a for a, _, _ in rows)
        mxy = sum(a * b for a, b, _ in rows)
        myy = sum(b * b for _, b, _ in rows)
        vx = sum(a * r for a, _, r in rows)
        vy = sum(b * r for _, b, r in rows)
        det = mxx * myy - mxy * mxy
        if det <= (FLOAT_NOISE / SAME_POINT) ** 2:
            return None
        t = (t[0] + (vx * myy - vy * mxy) / det, t[1] + (mxx * vy - mxy * vx) / det)
    return None


# --- A stretch cut by a region ---

def cut_by(segment, region: Sequence, *, keep: str = "outside") -> list:
    """
    The pieces of `segment` outside (`keep="outside"`) or inside
    (`keep="inside"`) the closed region `region`, in the direction of
    `segment`. A piece running along the region's border → ValueError:
    neither inside nor outside.
    """
    if keep not in ("outside", "inside"):
        raise ValueError(f"keep must be 'outside' or 'inside', got {keep!r}")
    polygon = _polygon(region)
    points = [p for r in region for p in meeting_points(segment, r)]
    want = -1 if keep == "outside" else 1
    out = []
    for piece in _split(segment, points):
        side = _piece_side(polygon, piece)
        if side == 0:
            raise ValueError("a piece runs along the border of the region")
        if side == want:
            out.append(piece)
    return out


# --- Contour minus region ---

def _chain(pieces: list, inside_left: Optional[bool] = None) -> List[list]:
    """Oriented pieces chained head-to-tail into closed rings. With `inside_left`
    (the region is to the left of the pieces, or to the right if False), at a
    node from which several pieces restart the one that narrows the region most
    is taken: two rings touching at a point stay two rings, not a figure eight."""
    left = list(pieces)
    rings = []
    while left:
        ring = [left.pop(0)]
        start = _ends(ring[0])[0]
        while math.dist(_ends(ring[-1])[1], start) > _JOIN:
            tail = _ends(ring[-1])[1]
            nexts = [i for i, p in enumerate(left) if math.dist(_ends(p)[0], tail) <= _JOIN]
            if not nexts:
                raise ValueError("the pieces do not close into a ring")
            k = nexts[0]
            if inside_left is not None and len(nexts) > 1:
                # angle from the direction of arrival, turned, to the outgoing one: the region
                # lies in that wedge, the narrowest wins
                tx, ty = end_tangent(ring[-1], at_end=True)
                back = math.atan2(-ty, -tx)
                sign = 1.0 if inside_left else -1.0

                def wedge(i):
                    ox, oy = end_tangent(left[i], at_end=False)
                    w = (sign * (back - math.atan2(oy, ox))) % (2 * math.pi)
                    # restarts tangent backwards (two curves touching): its region turns all the
                    # way round, the wedge is the full turn
                    turns_back = w < math.pi / 2 and segment_length(left[i]) * math.sin(w) <= SAME_POINT
                    return 2 * math.pi if turns_back else w
                k = min(nexts, key=wedge)
            ring.append(left.pop(k))
        rings.append(ring)
    return rings


def contour_minus(contour: Sequence, region: Sequence) -> List[list]:
    """
    The ring `contour` minus the closed region `region` (both rings of
    head-to-tail primitives): the rings of the border that remains. Each ring
    has the direction of `contour` if it is an outer contour, the opposite if
    it is a hole (the region entirely inside the contour). Empty list if the
    region covers the whole contour.

    As many rings as come out: a cut that detaches a piece gives two. Which
    to keep is the caller's decision. Borders running on top of each other →
    ValueError: there the result is not a cut point but a shared stretch.
    """
    contour, region = list(contour), list(region)
    # the region's border enters the result reversed relative to the contour:
    # `same` says whether the region, as it is, turns like the contour
    same = _signed_area(region) * _signed_area(contour) > 0
    contour_polygon, region_polygon = _polygon(contour), _polygon(region)
    points = []
    for c in contour:
        for r in region:
            for p in meeting_points(c, r):
                if all(math.dist(p, q) > _JOIN for q in points):
                    points.append(p)
    if len(points) < 2:
        # no crossing (a single touch does not change the shape)
        if _piece_side(region_polygon, contour[0]) == 1:
            return []
        if _piece_side(contour_polygon, region[0]) == 1:
            return [contour, _reversed(region) if same else list(region)]
        return [contour]
    kept = []
    for c in contour:
        for piece in _split(c, points):
            side = _piece_side(region_polygon, piece)
            if side == 0:
                raise ValueError("the contour runs along the border of the region")
            if side == -1:
                kept.append(piece)
    for r in region:
        for piece in _split(r, points):
            side = _piece_side(contour_polygon, piece)
            if side == 0:
                raise ValueError("the region runs along the border of the contour")
            if side == 1:
                kept.append(piece.reversed() if same else piece)
    return _chain(kept)


# --- Union of two contours ---

def _twin(piece, pieces: list) -> Tuple[Optional[int], bool]:
    """The index of the piece of `pieces` that covers `piece` (same ends, same
    midpoint) and whether it runs the same way; (None, False) if none."""
    a, b = _ends(piece)
    mid = _middle(piece)
    for i, q in enumerate(pieces):
        if math.dist(_middle(q), mid) > _ON_BORDER:
            continue
        qa, qb = _ends(q)
        if math.dist(qa, a) <= _JOIN and math.dist(qb, b) <= _JOIN:
            return i, True
        if math.dist(qa, b) <= _JOIN and math.dist(qb, a) <= _JOIN:
            return i, False
    return None, False


def _same_curve(a, b) -> bool:
    """`a` and `b` are the same spline or ellipse (even reversed): crossed on their
    discretizations they would give a point at every vertex. Overlapping lines
    and arcs give no points on their own."""
    if isinstance(a, (LineSeg, CircleSeg)) or isinstance(b, (LineSeg, CircleSeg)):
        return False
    return _twin(a, [b])[0] is not None


def contour_union(contour: Sequence, other: Sequence) -> List[list]:
    """
    The union of the rings `contour` and `other` (head-to-tail primitives):
    the rings of the resulting border, the largest first. An outer contour
    has the direction of `contour`, a hole (enclosed between the two) the
    opposite; two distant contours stay two rings.

    A shared border is the case that matters: where the two sit side by side
    the common stretch disappears, where they overlap it remains once. The
    common stretch must coincide piece by piece (same line, same circle, same
    curve between the same ends); a border running along the other without
    coinciding → ValueError. Where the border continues on the same line or
    the same circle there is no corner: the pieces become one again.
    """
    contour, other = list(contour), list(other)
    ccw = _signed_area(contour) > 0
    if (_signed_area(other) > 0) != ccw:
        other = _reversed(other)
    contour_polygon, other_polygon = _polygon(contour), _polygon(other)
    # cuts: the crossings, plus the ends of the other ring's sides, because two
    # overlapping stretches do not cross at a point (their own ends do not: the end
    # of a circle is a convention, not a node)
    crossings = [p for c in contour for o in other if not _same_curve(c, o)
                 for p in meeting_points(c, o)]
    cuts = [crossings + [q for o in other for q in _ends(o)],
            crossings + [q for c in contour for q in _ends(c)]]
    pieces = [(piece, _piece_side(other_polygon, piece))
              for c in contour for piece in _split(c, cuts[0])]
    other_pieces = [(piece, _piece_side(contour_polygon, piece))
                    for o in other for piece in _split(o, cuts[1])]
    on_border = [piece for piece, side in other_pieces if side == 0]
    kept = []
    for piece, side in pieces:
        if side == 0:
            k, same = _twin(piece, on_border)
            if k is None:
                raise ValueError("the contour runs along the other without coinciding")
            on_border.pop(k)
            if same:             # overlapping: the interior is on the same side
                kept.append(piece)
            continue             # side by side: the common stretch disappears
        if side == -1:
            kept.append(piece)
    if on_border:
        raise ValueError("the other contour runs along the first without coinciding")
    kept += [piece for piece, side in other_pieces if side == -1]
    rings = [merge_runs(ring, [None] * len(ring))[0] for ring in _chain(kept, inside_left=ccw)]
    return sorted(rings, key=lambda ring: -abs(_signed_area(ring)))


# --- Which contour contains a trace ---

def enclosing(tracks: Sequence[Sequence[Point]], outers: Sequence, tolerance: float) -> List[Optional[int]]:
    """For each trace (a sequence of points), the index in `outers` of the smallest
    polygon that wholly contains it, `None` if none. Only the outer border
    counts: a trace inside a void is inside the figure (a cross in the middle of a
    ring). The border is inside, within `tolerance`: a line from side to side
    belongs to the piece it crosses."""
    regions = []
    for i, outer in enumerate(outers):
        if outer is None or outer.is_empty:
            continue
        filled = Polygon(outer.exterior).buffer(tolerance)
        regions.append((filled.area, i, filled.bounds, prep(filled)))
    regions.sort(key=lambda r: r[0])
    found: List[Optional[int]] = []
    for pts in tracks:
        pts = list(pts)
        if not pts:
            found.append(None)
            continue
        shape = LineString(pts) if len(pts) > 1 else SPoint(pts[0])
        x0, y0, x1, y1 = shape.bounds
        found.append(next(
            (i for _, i, (a, b, c, d), region in regions
             if a <= x0 and b <= y0 and x1 <= c and y1 <= d and region.covers(shape)),
            None,
        ))
    return found
