"""
topo/core/geometry/offset.py
-----------------------------
The parallel of a primitive at a distance, where it is a primitive of the
same kind: exact, never a polyline. The line at equal distance from two
lines.

Pure: primitives only, no format.
"""

from __future__ import annotations

import math
from typing import Optional, Union

from ...precision import FLOAT_NOISE, SAME_POINT
from .intersections import line_intersection
from .measure import unit_vector
from ..primitives.conics import CircleSeg
from ..primitives.involute import InvoluteSeg
from ..primitives.line import LineSeg


def offset_segment(segment: Union[LineSeg, CircleSeg, InvoluteSeg],
                   distance: float) -> Union[LineSeg, CircleSeg, InvoluteSeg]:
    """
    The parallel of `segment` at `distance`, positive to the left of its
    direction of travel, walked the same way: every point moved along the
    normal. A line gives a line, an arc or a circle one with the same centre, an
    involute one of the same base circle. Raises `ValueError` for any other
    curve, whose parallel is not a curve of its kind, and where the parallel
    would reach the centre of curvature: it folds there, or vanishes.
    """
    if isinstance(segment, LineSeg):
        u = unit_vector((segment.end[0] - segment.start[0], segment.end[1] - segment.start[1]))
        if u is None:
            raise ValueError("offset_segment(): a line of no length has no left")
        return segment.translated(-u[1] * distance, u[0] * distance)
    if isinstance(segment, CircleSeg):
        # the centre is on the left of a counter-clockwise arc
        radius = segment.radius - distance if segment.ccw else segment.radius + distance
        if radius <= FLOAT_NOISE:
            raise ValueError(f"offset_segment(): at {distance} the arc of radius {segment.radius} vanishes")
        return CircleSeg(segment.center, radius, segment.start_angle, segment.end_angle, segment.ccw)
    if isinstance(segment, InvoluteSeg):
        return _offset_involute(segment, distance)
    raise ValueError(f"offset_segment(): the parallel of a {type(segment).__name__} is not one: "
                     "only lines, arcs, circles and involutes")


def _offset_involute(segment: InvoluteSeg, distance: float) -> InvoluteSeg:
    """The normal is the string itself, tangent to the base circle: a string longer
    or shorter by `distance` is the same involute unwound from another angle."""
    s0, s1 = segment.start_param, segment.end_param
    if min(s0, s1) < 0 < max(s0, s1):
        raise ValueError("offset_segment(): the involute passes through its cusp, where left and right swap")
    branch = 1.0 if max(s0, s1) > 0 else -1.0
    travel = 1.0 if s1 > s0 else -1.0
    hand = 1.0 if segment.left else -1.0
    shift = branch * travel * hand * distance / segment.base_radius
    a0, a1 = s0 - shift, s1 - shift
    if min(branch * a0, branch * a1) < 0:
        raise ValueError(f"offset_segment(): at {distance} the parallel of the involute reaches the base circle")
    return InvoluteSeg(segment.center, segment.angle + hand * shift, segment.base_radius, a0, a1, left=segment.left)


def bisector(a: LineSeg, b: LineSeg, length: Optional[float] = None) -> LineSeg:
    """
    The line at equal distance from the lines of `a` and `b`. Where the two
    lines cross it starts at the crossing, whether or not the strokes reach
    it, and runs for `length` inside the angle the two strokes are in. Where
    they are parallel (over the longer stroke they stray at most `SAME_POINT`)
    it is the middle line, along `a`, as long as the stretch where the two
    face each other: `length` is not given. Raises `ValueError` if `length`
    is missing or not wanted, if a stroke passes through the crossing (it is
    in two angles), if two parallels do not face each other or lie on one line.
    """
    if not (isinstance(a, LineSeg) and isinstance(b, LineSeg)):
        raise ValueError("bisector(): of two LineSeg")
    u, v = (unit_vector((s.end[0] - s.start[0], s.end[1] - s.start[1])) for s in (a, b))
    if u is None or v is None:
        raise ValueError("bisector(): a line of no length has no direction")
    longer = max(math.dist(*a.endpoints()), math.dist(*b.endpoints()))
    if abs(u[0] * v[1] - u[1] * v[0]) * longer <= SAME_POINT:
        if length is not None:
            raise ValueError("bisector(): the lines are parallel, the middle line has its own length")
        return _middle_line(a, b, u, v)
    if length is None or not length > 0:
        raise ValueError(f"bisector(): the lines cross, the length must be given and positive, got {length}")
    vertex = line_intersection(a.start, a.end, b.start, b.end)
    ways = []
    for stroke in (a, b):
        near, far = sorted(stroke.endpoints(), key=lambda p: math.dist(p, vertex))
        away = unit_vector((far[0] - vertex[0], far[1] - vertex[1]))
        if (near[0] - vertex[0]) * away[0] + (near[1] - vertex[1]) * away[1] < -SAME_POINT:
            raise ValueError("bisector(): a stroke passes through the crossing, it is in two angles")
        ways.append(away)
    (ax, ay), (bx, by) = ways
    way = unit_vector((ax + bx, ay + by))
    return LineSeg(vertex, (vertex[0] + length * way[0], vertex[1] + length * way[1]))


def _middle_line(a: LineSeg, b: LineSeg, u: tuple, v: tuple) -> LineSeg:
    same = 1.0 if u[0] * v[0] + u[1] * v[1] > 0 else -1.0
    ux, uy = unit_vector((u[0] + same * v[0], u[1] + same * v[1]))
    ox, oy = a.start

    def along(p):
        return (p[0] - ox) * ux + (p[1] - oy) * uy

    def across(stroke, at):
        """Offset of the stroke's line at the place `at` along the middle."""
        (s0, h0), (s1, h1) = ((along(p), (p[1] - oy) * ux - (p[0] - ox) * uy) for p in stroke.endpoints())
        return h0 + (h1 - h0) * (at - s0) / (s1 - s0)

    (a0, a1), (b0, b1) = (sorted(map(along, s.endpoints())) for s in (a, b))
    lo, hi = max(a0, b0), min(a1, b1)
    if hi - lo <= SAME_POINT:
        raise ValueError("bisector(): the two parallels do not face each other")
    ends = []
    for at in (lo, hi):
        h, k = across(a, at), across(b, at)
        if abs(h - k) <= SAME_POINT:
            raise ValueError("bisector(): the two strokes lie on one line")
        ends.append((ox + at * ux - (h + k) / 2 * uy, oy + at * uy + (h + k) / 2 * ux))
    return LineSeg(*ends)
