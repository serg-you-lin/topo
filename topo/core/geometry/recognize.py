"""
topo/core/geometry/recognize.py
--------------------------------
Which curve a primitive is: a file keeps lines, arcs, ellipses and splines, so a
parabola comes back as a spline, and its vertex and focus are to be found again.
A question: the geometry asked about is never replaced.

Pure: primitives only, no format.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np

from ...precision import FLOAT_NOISE, SAME_POINT
from ..primitives.conics import CircleSeg, EllipseSeg, HyperbolaSeg, ParabolaSeg
from ..primitives.line import LineSeg
from ..primitives.mathseg import MathSeg, Point
from .curve_tests import within_chord, within_conic_through
from .fitting import _chord_in_order, _hyperbola_radius_on, _one_pass, _stretches_within, conic_of_spline
from .nearest import nearest_on
from .numeric import golden_min

_NAMES = {LineSeg: "line", CircleSeg: "circle", ParabolaSeg: "parabola", EllipseSeg: "ellipse",
          HyperbolaSeg: "hyperbola"}


@dataclass(frozen=True)
class Recognition:
    """
    The curve a primitive is, within the tolerance asked.

    family:     "line", "circle", "parabola", "ellipse" or "hyperbola"
    segment:    that curve over the same stretch, in the same direction: its
                fields are the parameters (`center`, `radius`, `vertex`, `focus`, ...)
    deviation:  the farthest a point of the primitive lies from `segment`, in mm
    """
    family:    str
    segment:   MathSeg
    deviation: float


def recognize(segment: MathSeg, *, tolerance: float = SAME_POINT) -> Optional[Recognition]:
    """
    The line or conic that the primitive `segment` is within `tolerance`, or None.

    The family with the fewest parameters wins: line, circle, parabola, ellipse,
    hyperbola. One with more always comes at least as near, so the distance alone
    would never pick the simpler. For the same reason a short stretch of any curve
    is an arc: it takes a stretch long enough for the families to part by more
    than `tolerance`. Every point of each curve is within `tolerance` of the
    other, and `segment` is walked once.

    Raises `ValueError` if `tolerance` is not a positive finite number.
    """
    if not (math.isfinite(tolerance) and tolerance > 0):
        raise ValueError(f"recognize(): tolerance must be a finite number of mm, greater than zero; got {tolerance}")
    found = _simplest(segment, tolerance)
    if found is None:
        return None
    points = segment.discretize(tolerance=tolerance / 10)
    deviation = max(math.dist(p, nearest_on(found, p)[1]) for p in points)
    return Recognition(_NAMES[type(found)], found, deviation)


def _simplest(segment, tolerance: float):
    if isinstance(segment, LineSeg):
        return segment
    start, end = segment.endpoints()
    points = segment.discretize(tolerance=tolerance / 10)
    # the polygon is a tenth of the tolerance off the curve: what it leaves is for the points
    if math.dist(start, end) > FLOAT_NOISE and within_chord(points, tolerance * 0.9) and _chord_in_order(points, tolerance):
        return LineSeg(start=start, end=end)
    if isinstance(segment, CircleSeg):
        return segment
    conic = conic_of_spline(segment, tolerance)      # it asks only for a polygon and the two ends
    if isinstance(conic, CircleSeg):
        return conic
    if isinstance(segment, ParabolaSeg):
        return segment
    parabola = _refined(segment, tolerance, _parabola_on)
    if parabola is not None:
        return parabola
    if isinstance(segment, (EllipseSeg, HyperbolaSeg)):
        return segment
    if conic is not None:
        return conic
    return _refined(segment, tolerance, _hyperbola_on)


def _refined(segment, tolerance: float, fit_on):
    """`fit_on` on a finer and finer polygon, as `conic_of_spline`, while a finer
    one can change the answer."""
    if math.dist(*segment.endpoints()) <= FLOAT_NOISE:      # neither family closes
        return None
    polygon = tolerance / 10
    while True:
        found, finer = fit_on(segment.discretize(tolerance=polygon), polygon, tolerance)
        if found is not None or not finer or polygon <= FLOAT_NOISE:
            return found
        polygon /= 10


def _proved(points: List[Point], params: List[float], at, radius_on, polygon: float,
            tolerance: float) -> Tuple[bool, bool]:
    """(proved, whether a finer polygon can prove it): the points walk the curve
    `at` once by `params`, and no stretch between two leaves `tolerance`."""
    sign, first = (1.0 if params[-1] > params[0] else -1.0), params[0]

    def foot(w: float) -> Point:
        return at(first + sign * w)

    if max(math.dist(at(t), p) for t, p in zip(params, points)) > tolerance:
        return False, False
    walked = [sign * (t - first) for t in params]
    walk = _one_pass(points, walked, foot, walked[-1], tolerance)
    if walk is None:
        return False, False
    return _stretches_within(points, walk, foot, lambda a, b: radius_on(first + sign * a, first + sign * b),
                             polygon, tolerance), True


def _hyperbola_on(points: List[Point], polygon: float, tolerance: float):
    if len(points) < 6:         # five points fix a conic: fewer than six test nothing
        return None, True
    fit = within_conic_through(points, tolerance)
    if fit is None or fit[0] != "hyperbola":
        return None, False
    _, center, major_axis, ratio, params = fit
    seg = HyperbolaSeg(center, major_axis, ratio, params[0], params[-1])
    a = math.hypot(*major_axis)
    done, finer = _proved(points, params, seg._point, lambda s0, s1: _hyperbola_radius_on(a, a * ratio, s0, s1),
                          polygon, tolerance)
    return (seg if done else None), finer


def _parabola_on(points: List[Point], polygon: float, tolerance: float):
    if len(points) < 5:         # four parameters: fewer than five points test nothing
        return None, True
    seg = _parabola_near(points)
    if seg is None:
        return None, False
    f, u, n = seg._frame()
    params = [_foot((p[0] - seg.vertex[0]) * n[0] + (p[1] - seg.vertex[1]) * n[1],
                    (p[0] - seg.vertex[0]) * u[0] + (p[1] - seg.vertex[1]) * u[1], f) for p in points]
    if params[0] == params[-1]:
        return None, False
    seg = ParabolaSeg(seg.vertex, seg.focus, params[0], params[-1])

    def radius_on(s0: float, s1: float) -> float:
        # 2f·(1 + (s/2f)²)^(3/2), smallest at the vertex; the curve turns less than half a turn
        s = 0.0 if min(s0, s1) <= 0.0 <= max(s0, s1) else min(abs(s0), abs(s1))
        return 2 * f * (1 + (s / (2 * f)) ** 2) ** 1.5

    done, finer = _proved(points, params, seg._point, radius_on, polygon, tolerance)
    return (seg if done else None), finer


def _foot(x: float, y: float, f: float) -> float:
    """Parameter of the point of the parabola (s, s²/4f) nearest (x, y), a point near
    it: Newton from the point straight above, until a step no longer comes nearer."""
    def gap(s: float) -> float:
        return math.hypot(s - x, s * s / (4 * f) - y)

    s = x
    while True:
        rise, slope = s * s / (4 * f) - y, s / (2 * f)
        bend = 1 + slope * slope + rise / (2 * f)
        if bend <= 0:
            return s
        after = s - (s - x + rise * slope) / bend
        if gap(after) >= gap(s):
            return s
        s = after


def _parabola_near(points: List[Point]) -> Optional[ParabolaSeg]:
    """The parabola that fits the points: for a direction of the axis the rest is a
    quadratic by least squares, weighted to measure across the curve, so only the
    direction is searched. None for points on a line."""
    pts = np.asarray(points, dtype=np.float64)
    origin = pts.mean(axis=0)
    size = float(np.ptp(pts, axis=0).max())
    if size <= 0:
        return None
    x, y = ((pts - origin) / size).T

    def fit(theta: float):
        """(residual, coefficients of v = a·h² + b·h + c) with the axis at `theta`."""
        c, s = math.cos(theta), math.sin(theta)
        h, v = -s * x + c * y, c * x + s * y
        rows, weight = np.column_stack([h * h, h, np.ones_like(h)]), np.ones_like(h)
        for _ in range(3):
            coeff = np.linalg.lstsq(rows * weight[:, None], v * weight, rcond=None)[0]
            weight = 1 / np.sqrt(1 + (2 * coeff[0] * h + coeff[1]) ** 2)
        return float(np.sqrt(np.mean(((rows @ coeff - v) * weight) ** 2))), coeff

    step = math.pi / 180
    best = min((k * step for k in range(180)), key=lambda t: fit(t)[0])
    theta, _ = golden_min(lambda t: fit(t)[0], best - step, best + step)
    a, b, c = fit(theta)[1]
    if abs(a) <= FLOAT_NOISE:
        return None
    cos, sin = math.cos(theta), math.sin(theta)

    def back(h: float, v: float) -> Point:
        return (float(origin[0] + size * (cos * v - sin * h)), float(origin[1] + size * (sin * v + cos * h)))

    h0, v0 = -b / (2 * a), c - b * b / (4 * a)
    return ParabolaSeg(back(h0, v0), back(h0, v0 + 1 / (4 * a)), 0.0, 1.0)
