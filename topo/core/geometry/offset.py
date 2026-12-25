"""
topo/core/geometry/offset.py
-----------------------------
The parallel of a primitive at a distance, where it is a primitive of the
same kind: exact, never a polyline.

Pure: primitives only, no format.
"""

from __future__ import annotations

import math
from typing import Union

from ...precision import FLOAT_NOISE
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
