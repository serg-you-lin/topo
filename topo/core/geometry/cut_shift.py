"""
topo/core/geometry/cut_shift.py
--------------------------------
A chain or a ring cut along an infinite line, what lies beyond the line
translated, a straight bridge wherever the chain passes from one side to the
other.

The cut is found on the signed distance from the line, one number along the
curve: its zero is exact on every primitive, not within a tolerance.

Pure: primitives only, no format.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from ...precision import FLOAT_NOISE, SAME_POINT
from ..primitives.conics import CircleSeg, EllipseSeg
from ..primitives.line import LineSeg
from ..primitives.trim import sub_segment
from .intersections import intersections
from .measure import unit_vector

Point = Tuple[float, float]

_BISECTIONS = 80        # halvings of a parameter interval: past the last bit of a double


@dataclass(frozen=True)
class ShiftedPiece:
    """
    One primitive of the result of `cut_and_shift`.

    kind:   "fixed" (behind the line, where it was), "moved" (beyond it,
            translated), "bridge" (the straight stretch joining the two),
            "on_line" (the whole chain lies on the line: left where it was)
    index:  the input primitive it comes from; for a bridge, the one it leaves
    """
    segment: object
    kind:    str
    index:   int


class _Line:
    """The infinite line through two points, positive on its left."""

    def __init__(self, start: Point, end: Point):
        direction = unit_vector((end[0] - start[0], end[1] - start[1]))
        if direction is None or math.dist(start, end) <= SAME_POINT:
            raise ValueError("cut_and_shift(): start and end are the same point, no line")
        self.origin, self.u = start, direction

    def along(self, p: Point) -> float:
        return (p[0] - self.origin[0]) * self.u[0] + (p[1] - self.origin[1]) * self.u[1]

    def beyond(self, p: Point) -> float:
        """Signed distance of `p`, positive on the left."""
        return (p[1] - self.origin[1]) * self.u[0] - (p[0] - self.origin[0]) * self.u[1]

    def across(self, points: Sequence[Point]) -> LineSeg:
        """The stretch of the line that covers `points` with room to spare."""
        at = [self.along(p) for p in points]
        room = 1.0 + max(at) - min(at)
        a, b = min(at) - room, max(at) + room
        (x, y), (ux, uy) = self.origin, self.u
        return LineSeg(start=(x + a * ux, y + a * uy), end=(x + b * ux, y + b * uy))


def _is_whole(seg) -> bool:
    """A full circle or ellipse: its start is a convention, not a node."""
    return isinstance(seg, (CircleSeg, EllipseSeg)) and math.dist(*seg.endpoints()) <= FLOAT_NOISE


def _farthest(seg, line: _Line, lo: float, hi: float, steps: int) -> Tuple[int, float]:
    """(side, t) of the stretch [lo, hi]: the side of its point farthest from
    the line, 0 if it never leaves the line by more than `SAME_POINT`."""
    ts = [lo + (hi - lo) * k / steps for k in range(steps + 1)]
    t = max(ts, key=lambda t: abs(line.beyond(seg.point_at(t))))
    d = line.beyond(seg.point_at(t))
    return (0 if abs(d) <= SAME_POINT else 1 if d > 0 else -1), t


def _zero(seg, line: _Line, lo: float, hi: float) -> float:
    """The parameter between `lo` and `hi`, on opposite sides, where `seg` meets the line."""
    positive = line.beyond(seg.point_at(lo)) > 0
    for _ in range(_BISECTIONS):
        mid = (lo + hi) / 2
        if (line.beyond(seg.point_at(mid)) > 0) == positive:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _cut(seg, line: _Line) -> List[Tuple[object, int]]:
    """(piece, side) of `seg` in its direction, cut only where it changes side:
    a touch is no cut. Side 0: the whole of it lies on the line."""
    t0, t1 = seg.t_range
    points = seg.discretize(tolerance=SAME_POINT)
    met = [p.t_a for p in intersections(seg, line.across(points))]
    if any(math.isnan(t) for t in met):
        raise ValueError(f"cut_and_shift(): {type(seg).__name__} without a parameter cannot be cut")
    bounds = [t0, *sorted(t for t in met if t0 < t < t1), t1]
    # as many steps as the curve itself needs to be followed within `SAME_POINT`
    found = [_farthest(seg, line, a, b, len(points) - 1) for a, b in zip(bounds, bounds[1:])]
    found = [(side, t) for side, t in found if side]
    if not found:
        return [(seg, 0)]
    cuts = [(_zero(seg, line, ta, tb), side)
            for (side, ta), (after, tb) in zip(found, found[1:]) if side != after]
    if _is_whole(seg):
        turn = t1 - t0
        if found[0][0] != found[-1][0]:       # it changes side across its own start
            cuts.append((_zero(seg, line, found[-1][1], found[0][1] + turn), found[-1][0]))
        if not cuts:
            return [(seg, found[0][0])]
        ends = [t for t, _ in cuts]
        spans = [(ends[k - 1] - (turn if k == 0 else 0.0), t, side) for k, (t, side) in enumerate(cuts)]
    else:
        if not cuts:
            return [(seg, found[0][0])]
        ends = [t0, *(t for t, _ in cuts), t1]
        sides = [side for _, side in cuts] + [found[-1][0]]
        spans = list(zip(ends, ends[1:], sides))
    out = []
    for a, b, side in spans:
        piece = sub_segment(seg, seg.point_at(a), seg.point_at(b), seg.point_at((a + b) / 2))
        if piece is None:
            raise ValueError(f"cut_and_shift(): {type(seg).__name__} cannot be cut exactly")
        out.append((piece, side))
    return out


def _settled(sides: Sequence[int], ring: bool) -> List[int]:
    """The sides with every 0 (a primitive lying on the line) resolved: it goes
    with its neighbours when they are on one side, it stays when it is the step
    from one side to the other. All 0: left as they are."""
    n = len(sides)

    def neighbour(k: int, step: int) -> Optional[int]:
        for j in range(1, n):
            i = k + step * j
            if not ring and not 0 <= i < n:
                return None
            if sides[i % n]:
                return sides[i % n]
        return None

    out = []
    for k, side in enumerate(sides):
        around = {s for s in (neighbour(k, -1), neighbour(k, 1)) if s} if side == 0 else {side}
        out.append(around.pop() if len(around) == 1 else -1 if around else 0)
    return out


def cut_and_shift(segments: Sequence, start: Point, end: Point, shift: Point) -> List[ShiftedPiece]:
    """
    The chain or ring `segments` (head to tail) cut along the infinite line
    through `start` and `end`: what lies on its left is translated by `shift`,
    and wherever the chain passes from one side to the other a straight bridge
    joins the two. A ring stays a ring, an open chain a chain; the pieces come
    in the direction of `segments`, each a `ShiftedPiece`.

    A bridge exists only where the chain changes side. A touch is not cut, and
    a primitive lying on the line goes with its neighbours when both are on one
    side: a contour resting on the line moves, or stays, whole. Where it is the
    step from one side to the other it stays, and the bridge is at its far end.

    `shift` must lead away from the line, to its left: the strip it opens is
    then empty and the bridges cross it parallel, so a ring that does not cross
    itself still does not. Its area grows by the length of the line inside it
    times how far `shift` leads away. `ValueError` for any other `shift`, for
    `start` equal to `end`, for segments that are not head to tail, for a curve
    that cannot be cut exactly (periodic spline, or without knots).
    """
    line = _Line(start, end)
    dx, dy = shift
    away = dy * line.u[0] - dx * line.u[1]
    if not (math.isfinite(dx) and math.isfinite(dy) and away > FLOAT_NOISE):
        raise ValueError(f"cut_and_shift(): shift must lead to the left of the line, got {shift!r}")
    segs = list(segments)
    if not segs:
        return []
    for k, (a, b) in enumerate(zip(segs, segs[1:])):
        if math.dist(a.endpoints()[1], b.endpoints()[0]) > SAME_POINT:
            raise ValueError(f"cut_and_shift(): segments {k} and {k + 1} are not head to tail")
    ring = math.dist(segs[-1].endpoints()[1], segs[0].endpoints()[0]) <= SAME_POINT

    parts = [(piece, side, k) for k, seg in enumerate(segs) for piece, side in _cut(seg, line)]
    sides = _settled([side for _, side, _ in parts], ring)
    if not any(sides):
        return [ShiftedPiece(seg, "on_line", k) for k, seg in enumerate(segs)]
    placed = [ShiftedPiece(piece.translated(dx, dy), "moved", k) if side > 0 else ShiftedPiece(piece, "fixed", k)
              for (piece, _, k), side in zip(parts, sides)]
    out: List[ShiftedPiece] = []
    for k, here in enumerate(placed):
        out.append(here)
        if k + 1 == len(placed) and not ring:
            break
        after = placed[(k + 1) % len(placed)]
        if after.kind != here.kind:
            out.append(ShiftedPiece(LineSeg(start=here.segment.endpoints()[1], end=after.segment.endpoints()[0]),
                                    "bridge", here.index))
    return out
