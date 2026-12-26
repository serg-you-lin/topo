"""
topo/core/geometry/rejoin.py
------------------------------
Consecutive curves of one ring that nearly continue one another, made one: a
side drawn in two pieces with a step of a few hundredths between them.

A row of such curves is judged whole, from the longest: a row that keeps
turning is a curve written as points, one that keeps climbing a staircase, and
neither is a side drawn in pieces. At a step the side turns and comes back; at
a corner it only turns, however small the angle, and the corner stays.

Pure: primitives only, no format.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from shapely.geometry import LinearRing

from ...precision import FLOAT_NOISE, SAME_POINT
from ..primitives.conics import CircleSeg, EllipseSeg
from ..primitives.extend import extended
from ..primitives.line import LineSeg
from ..primitives.trim import sub_segment
from .intersections import intersections
from .measure import segment_length, unit_vector
from .nearest import nearest_on
from .rings import ring_points

Point = Tuple[float, float]

_ROOM = 10      # distances: a side at 6 degrees or more from the row is reached


@dataclass(frozen=True)
class SideRow:
    """
    A row of consecutive curves that nearly continue one another.

    at:      where to look: the joint with the largest step
    offset:  the farthest a curve of the row lies from the one that stays
    count:   how many curves the row has, short sides between them excluded
    """
    at:     Point
    offset: float
    count:  int


@dataclass
class RejoinedRing:
    """The ring after `rejoin_ring`: `rejoined` the rows that became one
    curve, `left` those that stay as drawn."""
    segments: list
    styles:   list
    rejoined: List[SideRow] = field(default_factory=list)
    left:     List[SideRow] = field(default_factory=list)


@dataclass
class _Row:
    """Indices of a row in the ring: `members` the curves, `span` with the short sides too."""
    members: List[int]
    span:    List[int]


def rejoin_ring(segments: Sequence, styles: Sequence, distance: float) -> RejoinedRing:
    """
    The ring `segments` (head to tail) with every row of nearly aligned curves
    made one within `distance`. Two curves are in a row when they are the same
    primitive with the same style, touch or are joined by one side no longer
    than `distance`, and the shorter goes on where the longer would, within
    `distance`. The longest stays and is carried on; curves of equal length give
    the middle one. The corner beside is where the two meet; a round tangent to
    the row slides along the side after it, its shape untouched.

    A row stays as drawn (`left`) if not all of it is within `distance` of the
    curve that stays, if it turns without coming back, or if the corner beside it
    cannot be closed; every row does if the ring would cross itself.
    """
    segs = list(segments)
    looks = list(styles) + [None] * (len(segs) - len(styles))
    rows = _rows(segs, looks, distance)
    out = RejoinedRing(segs, list(styles))
    if not rows:
        return out
    ring = _Ring(segs)
    for row in rows:
        kept, offset, at = _kept(segs, row, distance)
        found = SideRow(at, offset, len(row.members))
        if kept is not None and ring.put(row, *kept, distance):
            out.rejoined.append(found)
        else:
            out.left.append(found)
    if not out.rejoined:
        return out
    alive = [k for k in range(len(segs)) if ring.at[k] is not None]
    result = [ring.at[k] for k in alive]
    if _simple(segs) and not _simple(result):
        return RejoinedRing(segs, list(styles), [], out.rejoined + out.left)
    out.segments = result
    out.styles = [looks[k] for k in alive] if styles else []
    return out


def drawn_steps(segments: Sequence, styles: Sequence, distance: float) -> List[Tuple[Point, float]]:
    """(where, the smallest `distance` that merges it) of every step up to
    `distance` that `rejoin_ring` would take away: two curves that
    continue one another, a short side between them."""
    segs = list(segments)
    if not any(segment_length(s) <= distance + FLOAT_NOISE for s in segs):
        return []
    looks = list(styles) + [None] * (len(segs) - len(styles))
    out = []
    for row in _rows(segs, looks, distance):
        sides = [segment_length(segs[k]) for k in row.span if k not in row.members]
        if not sides:
            continue
        kept, offset, at = _kept(segs, row, distance)
        if kept is not None and offset > SAME_POINT:
            out.append((at, max(offset, *sides)))
    return out


def _simple(segs: list) -> bool:
    points: List[Point] = []
    for p in ring_points(segs, SAME_POINT):
        # a joint written twice, float noise apart, would read as a crossing
        if not points or math.dist(p, points[-1]) > FLOAT_NOISE:
            points.append(p)
    if len(points) > 1 and math.dist(points[0], points[-1]) <= FLOAT_NOISE:
        points.pop()
    return len(points) >= 3 and LinearRing(points).is_simple


def _between(curve, start: Point, end: Point, via: Point):
    """`sub_segment`, a line with exactly the two ends given."""
    return LineSeg(start=start, end=end) if isinstance(curve, LineSeg) else sub_segment(curve, start, end, via)


# --- The rows ---

def _rows(segs: list, looks: list, distance: float) -> List[_Row]:
    """The longest rows of the ring, each curve in at most one."""
    n = len(segs)
    if n < 2:
        return []
    lengths = [segment_length(s) for s in segs]
    short = [length <= distance + FLOAT_NOISE for length in lengths]
    follows: dict = {}          # curve -> the next of its row
    for k in range(n):
        if short[k]:
            continue
        after = (k + 1) % n
        if short[after]:
            after = (k + 2) % n
        if (after != k and not short[after] and looks[k] == looks[after]
                and _continues(segs[k], segs[after], lengths[k], lengths[after], distance)):
            follows[k] = after
    if not follows:
        return []
    heads = [k for k in follows if k not in set(follows.values())]
    whole = not heads           # the row goes round and closes on itself
    rows = []
    for head in heads or [min(follows)]:
        members = [head]
        while members[-1] in follows and follows[members[-1]] != head:
            members.append(follows[members[-1]])
        steps = n if whole else (members[-1] - head) % n + 1
        rows.append(_Row(members, [(head + i) % n for i in range(steps)]))
    return rows


def _samples(seg) -> List[Point]:
    return list(seg.endpoints()) if isinstance(seg, LineSeg) else seg.discretize(tolerance=SAME_POINT)


def _farthest(seg, carrier) -> float:
    return max(math.dist(p, nearest_on(carrier, p)[1]) for p in _samples(seg))


def _middle(seg) -> Tuple[Point, Point]:
    """The point at the middle of the parameter, and the direction of travel there."""
    t = sum(seg.t_range) / 2
    return seg.point_at(t), seg.derivative_at(t)


def _continues(a, b, length_a: float, length_b: float, distance: float) -> bool:
    """`b`, after `a`, goes on where `a` would (or `a` comes from where `b` would):
    judged on the longer of the two carried on over the shorter."""
    if type(a) is not type(b):
        return False
    if length_b > length_a:
        a, b, length_a, length_b = b.reversed(), a.reversed(), length_b, length_a
    # twice the length: past the end the speed of the curve is only the one at the end
    carrier = extended(a, 0.0, 2 * (length_b + distance))
    if carrier is None:
        return False
    middle, direction = _middle(b)
    t, _ = nearest_on(carrier, middle)
    ahead = carrier.derivative_at(t)
    if ahead[0] * direction[0] + ahead[1] * direction[1] <= 0:       # it comes back
        return False
    if t <= nearest_on(carrier, a.endpoints()[1])[0]:                # beside `a`, not after it
        return False
    return _farthest(b, carrier) <= distance + FLOAT_NOISE


# --- The curve that stays ---

def _kept(segs: list, row: _Row, distance: float):
    """((curve, carrier), offset, at) of `row`: `carrier` is the curve that stays
    carried on over the whole row. The first is None if the row is not within
    `distance` of it, or turns without coming back."""
    lengths = {k: segment_length(segs[k]) for k in row.members}
    longest = max(lengths.values())
    tied = [k for k in row.members if longest - lengths[k] <= FLOAT_NOISE]
    # which of the tied stands for the others must not depend on where the ring starts
    keep = min(tied, key=lambda k: _middle(segs[k])[0])
    place = row.members.index(keep)
    curve = segs[keep]
    before = 2 * sum(lengths[k] + distance for k in row.members[:place])
    after = 2 * sum(lengths[k] + distance for k in row.members[place + 1:])
    if len(row.span) == len(segs):
        before = after = 2 * sum(lengths.values())      # it must come back to its start
    carrier = extended(curve, before, after)
    others = [k for k in row.members if k != keep]
    if carrier is None:
        return None, math.inf, segs[others[0]].endpoints()[0]
    offsets = {k: _farthest(segs[k], carrier) for k in others}
    worst = max(others, key=offsets.get)
    ends = segs[worst].endpoints()
    at = min(ends, key=lambda p: math.dist(p, nearest_on(curve, p)[1]))
    offset = offsets[worst]
    if offset > distance + FLOAT_NOISE:
        return None, offset, at
    if offset > SAME_POINT and len(row.span) < len(segs) and not _comes_back([segs[k] for k in row.span], carrier):
        return None, offset, at
    moved = len(tied) > 1 and offset > FLOAT_NOISE
    if moved:
        curve = _mean([segs[k] for k in tied], curve, carrier)
        # its own ends moved too: room to reach the corner beside
        carrier = extended(curve, before + _ROOM * distance, after + _ROOM * distance)
        if carrier is None:
            return None, offset, at
    return (None if moved else keep, curve, carrier), offset, at


def _comes_back(span: list, carrier) -> bool:
    """The row runs along `carrier` at both ends and turns away only between them:
    the greater part of the largest turn is taken back."""
    turns = [_turned(seg, carrier) for seg in span]
    return len(turns) > 2 and 2 * max(turns[0], turns[-1]) <= max(turns[1:-1])


def _turned(seg, carrier) -> float:
    """Angle (radians, no sign) between `seg` at its middle and `carrier` beside it."""
    middle, (x, y) = _middle(seg)
    ux, uy = carrier.derivative_at(nearest_on(carrier, middle)[0])
    return abs(math.atan2(ux * y - uy * x, ux * x + uy * y))


def _mean(tied: list, curve, carrier):
    """The middle of curves of equal length: mean direction and place of the
    lines, mean centre and radius of the arcs; any other curve is `curve` moved
    to the mean of the steps."""
    n = len(tied)
    if isinstance(curve, LineSeg):
        middles = [_middle(s)[0] for s in tied]
        units = [unit_vector(_middle(s)[1]) for s in tied]
        ux, uy = unit_vector((sum(u[0] for u in units), sum(u[1] for u in units)))
        ox, oy = sum(m[0] for m in middles) / n, sum(m[1] for m in middles) / n
        (ax, ay), (bx, by) = curve.endpoints()
        a, b = ((x - ox) * ux + (y - oy) * uy for x, y in ((ax, ay), (bx, by)))
        return LineSeg(start=(ox + a * ux, oy + a * uy), end=(ox + b * ux, oy + b * uy))
    if isinstance(curve, CircleSeg):
        center = (sum(s.center[0] for s in tied) / n, sum(s.center[1] for s in tied) / n)
        return CircleSeg(center=center, radius=sum(s.radius for s in tied) / n, start_angle=curve.start_angle,
                         end_angle=curve.end_angle, ccw=curve.ccw)
    steps = []
    for s in tied:
        (x, y) = _middle(s)[0]
        qx, qy = nearest_on(carrier, (x, y))[1]
        steps.append((x - qx, y - qy))
    return curve.translated(sum(d[0] for d in steps) / n, sum(d[1] for d in steps) / n)


# --- The ring while the rows go in ---

class _Ring:
    """The ring by index: a piece taken away is None."""

    def __init__(self, segs: list):
        self.at = list(segs)

    def _next(self, k: int, step: int) -> int:
        n = len(self.at)
        k = (k + step) % n
        while self.at[k] is None:
            k = (k + step) % n
        return k

    def put(self, row: _Row, keep: Optional[int], curve, carrier, distance: float) -> bool:
        """The carrier in the place of `row`, trimmed at the two corners beside it.
        False, touching nothing, if a corner cannot be closed."""
        home = row.members[0] if keep is None else keep
        if len(row.span) == len(self.at):
            if not isinstance(curve, (CircleSeg, EllipseSeg)) or carrier._sweep() != 2 * math.pi:
                return False
            changes = {k: None for k in row.span}
            changes[home] = carrier
        else:
            changes = {k: None for k in row.span}
            corners = []
            for last, step in ((row.span[0], -1), (row.span[-1], 1)):
                if last == keep:        # it stays whole at this end: the corner is as drawn
                    corners.append(curve.endpoints()[0 if step < 0 else 1])
                    continue
                found = self._corner(last, step, carrier, changes, distance)
                if found is None:
                    return False
                corners.append(found)
            piece = _between(carrier, *corners, _middle(curve)[0])
            if piece is None or segment_length(piece) <= SAME_POINT:
                return False
            changes[home] = piece
        for k, seg in changes.items():
            self.at[k] = seg
        return True

    def _corner(self, last: int, step: int, carrier, changes: dict, distance: float) -> Optional[Point]:
        """Where the carrier meets what stands beside the row on the side `step`;
        what stands there is trimmed, carried on or moved to it in `changes`."""
        def walked(seg):
            return seg if step > 0 else seg.reversed()

        beside = self._next(last, step)
        if beside in changes and changes[beside] is None:
            return None
        far = self._next(beside, step)
        now = {k: walked(changes.get(k) or self.at[k]) for k in (beside, far)}
        n, m, row_end = now[beside], now[far], walked(self.at[last])
        slid = None
        if not isinstance(n, LineSeg) and isinstance(m, LineSeg) and far not in changes and far != beside:
            if _smooth(row_end, n, distance):
                slid = _slid(carrier, n, m)
        if slid is not None:
            changes[beside], changes[far] = walked(slid[0]), walked(slid[1])
            return slid[0].endpoints()[0]
        trimmed = _trimmed(carrier, n)
        if trimmed is None:
            return None
        changes[beside] = walked(trimmed)
        return trimmed.endpoints()[0]


def _smooth(a, b, distance: float) -> bool:
    """`b` leaves in the direction `a` arrives: over the shorter of the two they
    part by less than `distance`."""
    u, v = unit_vector(a.derivative_at(a.t_range[1])), unit_vector(b.derivative_at(b.t_range[0]))
    if u is None or v is None or u[0] * v[0] + u[1] * v[1] <= 0:
        return False
    return abs(u[0] * v[1] - u[1] * v[0]) * min(segment_length(a), segment_length(b)) <= distance


def _nearest_hit(carrier, other, point: Point) -> Optional[Tuple[Point, float]]:
    """(point, parameter on `other`) of the meeting nearest `point`, on the true
    curves; None if there is none, or where they graze and it is not found exactly."""
    hits = [h for h in intersections(carrier, other) if not (math.isnan(h.t_a) or math.isnan(h.t_b))]
    if not hits:
        return None
    hit = min(hits, key=lambda h: math.dist(h, point))
    if isinstance(carrier, (LineSeg, CircleSeg)) and isinstance(other, (LineSeg, CircleSeg)):
        return tuple(hit), hit.t_b
    return _met(carrier, other, hit.t_a, hit.t_b)


def _met(a, b, u: float, v: float) -> Optional[Tuple[Point, float]]:
    """Newton on a(u) = b(v) from a meeting that `intersections` gives only within
    `SAME_POINT`; it stops when a step no longer brings the two closer. None if
    the two are still apart there: a contour closed on it would be open."""
    p, q = a.point_at(u), b.point_at(v)
    while True:
        (ax, ay), (bx, by) = a.derivative_at(u), b.derivative_at(v)
        dx, dy, det = q[0] - p[0], q[1] - p[1], ay * bx - ax * by
        if det == 0:
            break
        nu = min(max(u + (dy * bx - dx * by) / det, a.t_range[0]), a.t_range[1])
        nv = min(max(v + (ax * dy - ay * dx) / det, b.t_range[0]), b.t_range[1])
        np, nq = a.point_at(nu), b.point_at(nv)
        if math.dist(np, nq) >= math.dist(p, q) / 2:
            break
        u, v, p, q = nu, nv, np, nq
    return (q, v) if math.dist(p, q) <= FLOAT_NOISE else None


def _slid(carrier, n, m: LineSeg):
    """The round `n` moved along the side `m` after it until it starts on the
    carrier, and `m` from its new end: the round keeps its shape and both its tangents."""
    direction, reach = unit_vector(m.derivative_at(0.0)), segment_length(m)
    if direction is None:
        return None
    (x, y), (ux, uy) = n.endpoints()[0], direction
    track = LineSeg(start=(x - reach * ux, y - reach * uy), end=(x + reach * ux, y + reach * uy))
    hit = _nearest_hit(carrier, track, (x, y))
    if hit is None:
        return None
    moved = n.translated(hit[0][0] - x, hit[0][1] - y)
    start = moved.endpoints()[1]
    left = (m.end[0] - start[0]) * ux + (m.end[1] - start[1]) * uy
    return (moved, LineSeg(start=start, end=m.end)) if left > SAME_POINT else None


def _trimmed(carrier, n):
    """`n` from where it meets the carrier, shortened or carried on backwards."""
    length = segment_length(n)
    whole = extended(n, length, 0.0) or n
    start, end = n.endpoints()
    hit = _nearest_hit(carrier, whole, start)
    if hit is None:
        return None
    met, t = hit
    t_end = nearest_on(whole, end)[0]
    if t_end <= t:
        return None
    piece = _between(whole, met, end, whole.point_at((t + t_end) / 2))
    return piece if piece is not None and segment_length(piece) > SAME_POINT else None
