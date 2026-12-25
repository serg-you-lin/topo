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
from fractions import Fraction
from typing import List, Optional, Sequence, Tuple

import numpy as np
from numpy.polynomial import Polynomial

from ...precision import FLOAT_NOISE, SAME_POINT
from ..primitives.clothoid import ClothoidSeg
from ..primitives.conics import CircleSeg, EllipseSeg, HyperbolaSeg, ParabolaSeg
from ..primitives.involute import InvoluteSeg
from ..primitives.formula import FormulaSeg
from ..primitives.line import LineSeg
from ..primitives.mathseg import MathSeg, Point
from ..primitives.spline import BSplineSeg
from .curve_tests import within_chord, within_conic_through
from .fitting import _chord_in_order, _hyperbola_radius_on, _one_pass, _stretches_within, conic_of_spline
from .nearest import nearest_on
from .numeric import golden_min

_NAMES = {LineSeg: "line", CircleSeg: "circle", ParabolaSeg: "parabola", EllipseSeg: "ellipse",
          HyperbolaSeg: "hyperbola", InvoluteSeg: "involute", ClothoidSeg: "clothoid"}

_FIT_SAGITTA = SAME_POINT / 10      # mm: the points a spiral is fitted on are this close to one another's chord


@dataclass(frozen=True)
class Recognition:
    """
    The curve a primitive is, within the tolerance asked.

    family:     "line", "circle", "parabola", "ellipse", "hyperbola",
                "involute" or "clothoid"
    segment:    that curve over the same stretch, in the same direction: its
                fields are the parameters (`center`, `radius`, `vertex`, `focus`, ...)
    deviation:  the farthest a point of the primitive lies from `segment`, in mm
    """
    family:    str
    segment:   MathSeg
    deviation: float


def recognize(segment: MathSeg, *, tolerance: float = SAME_POINT) -> Optional[Recognition]:
    """
    The line, conic, involute or clothoid that the primitive `segment` is within
    `tolerance`, or None.

    The family with the fewest parameters wins: line, circle, parabola, ellipse,
    hyperbola; then the nearer of the involute of a circle and the clothoid. One
    with more always comes at least as near, so the distance alone would never
    pick the simpler. For the same reason a short stretch of any curve is an arc:
    it takes a stretch long enough for the families to part by more than
    `tolerance` (`fit_involute` and `fit_clothoid` ask for theirs however short).
    Every point of each curve is within `tolerance` of the other, and `segment`
    is walked once.

    Raises `ValueError` if `tolerance` is not a positive finite number.
    """
    if not (math.isfinite(tolerance) and tolerance > 0):
        raise ValueError(f"recognize(): tolerance must be a finite number of mm, greater than zero; got {tolerance}")
    found = _simplest(segment, tolerance)
    if found is None:
        return None
    if isinstance(found, Recognition):
        return found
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
    hyperbola = _refined(segment, tolerance, _hyperbola_on)
    if hyperbola is not None:
        return hyperbola
    spirals = [f for f in (fit_involute(segment), fit_clothoid(segment)) if f is not None and f.deviation <= tolerance]
    return min(spirals, key=lambda f: f.deviation, default=None)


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


# --- The involute of a circle ---

def fit_involute(curve, *, center: Optional[Point] = None) -> Optional[Recognition]:
    """
    The involute of a circle nearest `curve` (a primitive, or a list head to tail: one
    curve broken in several pieces, or written as strokes), by least squares, whatever its distance: `deviation`
    says how far the curve strays from it, so whether it is that involute is for the
    caller to judge, with `segment.base_radius` against the one expected.

    `center`: the centre of the base circle when it is known. On a short stretch it
    is worth giving: centre and radius trade one for the other, and an error of a
    thousandth in the curve becomes tenths in both; with the centre fixed it stays a
    thousandth in the radius.

    None if no involute is there to fit: a line, a circle, a curve that turns back
    or passes the cusp. Raises `ValueError` if `curve` is empty or not head to tail.
    """
    points, tangents = _walked_points(_head_to_tail(curve, "fit_involute"))
    if len(points) < 5:
        return None
    # around their middle: large coordinates cancel digits
    origin = points.mean(axis=0)
    p, fixed = points - origin, None if center is None else np.asarray(center, dtype=np.float64) - origin
    first = _base_circle(p, tangents, fixed)
    if first is None:
        return None
    c, r = first
    inward = r < 0                  # walked towards the base circle
    if inward:
        p, tangents, r = p[::-1], -tangents[::-1], -r
    q = p - c
    left = float(np.sum(tangents[:, 0] * q[:, 1] - tangents[:, 1] * q[:, 0])) < 0
    flip = np.array([1.0, 1.0 if left else -1.0])
    fitted = _least_squares_involute(p * flip, c * flip, r, fixed is not None)
    if fitted is None:
        return None
    c, r, theta, offsets, params = fitted
    if params[0] < -FLOAT_NOISE or np.any(np.diff(params) * r < -SAME_POINT) or not params[-1] > params[0]:
        return None
    start, end = max(float(params[0]), 0.0), float(params[-1])
    where = c * flip + origin
    found = InvoluteSeg((float(where[0]), float(where[1])), theta if left else -theta, r,
                        end if inward else start, start if inward else end, left=left)
    return Recognition("involute", found, float(np.abs(offsets).max()))


def _head_to_tail(curve, caller: str) -> List:
    """`curve`, a primitive or a list of them, as a list; an error if it is empty or broken."""
    segments = [curve] if isinstance(curve, MathSeg) else list(curve)
    if not segments:
        raise ValueError(f"{caller}(): no curve")
    for k, (a, b) in enumerate(zip(segments, segments[1:])):
        if math.dist(a.endpoints()[1], b.endpoints()[0]) > SAME_POINT:
            raise ValueError(f"{caller}(): segments {k} and {k + 1} are not head to tail")
    return segments


def _walked_points(segments: Sequence) -> Tuple[np.ndarray, np.ndarray]:
    """Points along the curves, with the unit tangent of travel at each."""
    points, tangents = [], []
    for seg in segments:
        # as many as the curve needs, evenly spread; a few more inside a stroke, its middle strays too
        count = max(len(seg.discretize(tolerance=_FIT_SAGITTA)) - 1, 4)
        t0, t1 = seg.t_range
        for k in range(count + 1):
            t = t0 + (t1 - t0) * k / count
            dx, dy = seg.derivative_at(t)
            if math.hypot(dx, dy) <= FLOAT_NOISE:       # a cusp at an end: the direction just inside
                dx, dy = seg.derivative_at(t + (t1 - t0) / (100 * count) * (1 if 2 * k < count else -1))
            speed = math.hypot(dx, dy)
            if speed > 0:
                points.append(seg.point_at(t))
                tangents.append((dx / speed, dy / speed))
    return np.array(points, dtype=np.float64).reshape(-1, 2), np.array(tangents, dtype=np.float64).reshape(-1, 2)


def _base_circle(p: np.ndarray, tangents: np.ndarray, center: Optional[np.ndarray]):
    """(centre, radius) of the circle every normal of the curve is tangent to:
    p·T = centre·T + radius, linear in all three. The radius is negative if the
    curve is walked inwards. None if the normals are parallel (a line) or meet in
    a point (a circle)."""
    along = np.sum(p * tangents, axis=1)
    if center is not None:
        r = float(np.mean(along - tangents @ center))
    else:
        rows = np.column_stack([tangents, np.ones(len(p))])
        solution, _, rank, _ = np.linalg.lstsq(rows, along, rcond=FLOAT_NOISE ** 2)
        if rank < 3:
            return None
        center, r = solution[:2], float(solution[2])
    return (center, r) if abs(r) > SAME_POINT else None


def _least_squares_involute(p: np.ndarray, c: np.ndarray, r: float, fixed: bool):
    """(centre, radius, angle, offset of each point, unwinding angle of each foot)
    of the left involute nearest the points, from the base circle (`c`, `r`).

    The normal at a point of an involute is tangent to the base circle, so the
    offset of a point is exact: L − r·(α − θ), L the length of the tangent from the
    point to the circle, α the angle where it touches, θ the angle of the involute.
    Gauss-Newton on it, until a step no longer lowers the sum of squares."""
    def offsets(c, r, theta):
        qx, qy = (p - c).T
        length = np.sqrt(np.maximum(qx * qx + qy * qy - r * r, 0.0))
        touch = np.unwrap(np.arctan2(qy, qx) + np.arctan2(length, r))
        if theta is None:
            theta = float(np.mean(touch - length / r))
        touch = touch - 2 * math.pi * round(float(np.mean(touch - length / r) - theta) / (2 * math.pi))
        return length - r * (touch - theta), touch, theta

    d, touch, theta = offsets(c, r, None)
    total = float(d @ d)
    while True:
        rows = np.column_stack([-np.sin(touch), np.cos(touch), theta - touch, np.full(len(p), r)])
        step = np.linalg.lstsq(rows[:, 2:] if fixed else rows, -d, rcond=None)[0]
        c1 = c if fixed else c + step[:2]
        r1, theta1 = r + float(step[-2]), theta + float(step[-1])
        if not (math.isfinite(r1) and r1 > SAME_POINT):
            return None
        d1, touch1, theta1 = offsets(c1, r1, theta1)
        total1 = float(d1 @ d1)
        if not total1 < total:
            return c, r, theta, d, touch - theta
        c, r, theta, d, touch, total = c1, r1, theta1, d1, touch1, total1


# --- The clothoid ---

_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(8)


def fit_clothoid(curve) -> Optional[Recognition]:
    """
    The clothoid (Euler spiral) nearest `curve` (a primitive, or a list head to tail:
    one curve broken in several pieces, or written as strokes), by least squares,
    whatever its distance: `deviation` says how far the curve strays from it, so
    whether it is that clothoid is for the caller to judge, with `segment.a` against
    the one expected. `segment.origin` is where the curvature is zero, and the
    parameters are arc lengths from there: a transition that leaves a straight line
    has one of them at 0.

    None if no clothoid is there to fit: a line, a circle, a curve that turns back.
    Raises `ValueError` if `curve` is empty or not head to tail.
    """
    points, tangents = _walked_points(_head_to_tail(curve, "fit_clothoid"))
    if len(points) < 6:
        return None
    walked = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))])
    half = float(walked[-1]) / 2
    if half <= SAME_POINT:
        return None
    # around their middle and with half length 1: position, heading and curvature there do not
    # run away when the curve is nearly a circle, as the origin of the spiral does
    middle = points.mean(axis=0)
    p = (points - middle) @ np.array([1.0, 1.0j]) / half
    fitted = _least_squares_clothoid(p, tangents, walked / half - 1)
    if fitted is None:
        return None
    place, (heading, bend, rate), feet = fitted
    if abs(rate) * half <= FLOAT_NOISE or np.any(np.diff(feet) * half < -SAME_POINT) or not feet[-1] > feet[0]:
        return None

    left, a = rate > 0, half / math.sqrt(abs(rate))
    at_middle = bend / rate * half                      # arc length from the origin to the middle
    start, end = at_middle + half * float(feet[0]), at_middle + half * float(feet[-1])
    angle = heading - math.copysign(at_middle * at_middle / (2 * a * a), rate)
    # the spiral is its own half turn about the origin: the arm with s > 0 is the one given
    back = start + end < 0
    if back:
        start, end, at_middle, angle = -start, -end, -at_middle, angle + math.pi
    angle = math.remainder(angle, 2 * math.pi)
    x, y = ClothoidSeg((0.0, 0.0), angle, a, 0.0, 1.0, left=left)._at(at_middle)
    where = place * half
    found = ClothoidSeg((float(middle[0] + where.real - x), float(middle[1] + where.imag - y)), angle, a, start, end, left=left)
    # on the segment itself: far from its origin the Fresnel integrals lose digits
    sign = -1.0 if back else 1.0
    deviation = max(math.dist(found._at(at_middle + sign * half * float(s)), q) for s, q in zip(feet, points))
    return Recognition("clothoid", found, deviation)


def _least_squares_clothoid(p: np.ndarray, tangents: np.ndarray, s: np.ndarray):
    """(position, (heading, curvature, its rate), arc length of each foot) at s = 0 of
    the clothoid nearest the points `p` (complex), found at about `s` along it.

    The heading is a quadratic of the arc length: that is the start, with no guess.
    Then Gauss-Newton on the distances, until a step no longer lowers the sum of
    their squares."""
    turn = np.unwrap(np.arctan2(tangents[:, 1], tangents[:, 0]))
    shape = np.linalg.lstsq(np.column_stack([np.ones_like(s), s, s * s / 2]), turn, rcond=None)[0]
    place = complex(np.mean(p - _spiral(shape, s)[0]))

    def feet(place, shape, s):
        """Feet, offsets to the left, sum of squares: Newton until no foot comes nearer."""
        best = None
        while True:
            at, *_ = _spiral(shape, s)
            ahead = (p - place - at) * np.exp(-1j * _heading(shape, s))
            total = float(np.sum(np.abs(ahead) ** 2))
            if best is not None and not total < best[2]:
                return best
            best = (s, ahead.imag, total)
            slope = 1 - (shape[1] + shape[2] * s) * ahead.imag
            if np.any(slope <= 0):          # beyond the centre of curvature: no foot there
                return best
            s = s + ahead.real / slope

    s, d, total = feet(place, shape, s)
    while True:
        _, by_heading, by_bend, by_rate = _spiral(shape, s)
        normal = 1j * np.exp(1j * _heading(shape, s))
        rows = np.column_stack([normal.real, normal.imag] + [(v * normal.conj()).real for v in (by_heading, by_bend, by_rate)])
        step = np.linalg.lstsq(rows, d, rcond=None)[0]
        place1, shape1 = place + complex(step[0], step[1]), shape + step[2:]
        if not np.all(np.isfinite(step)):
            return None
        s1, d1, total1 = feet(place1, shape1, s)
        if not total1 < total:
            return place, tuple(float(v) for v in shape), s
        place, shape, s, d, total = place1, shape1, s1, d1, total1


def _heading(shape, s):
    return shape[0] + s * (shape[1] + s * shape[2] / 2)


def _spiral(shape, s: np.ndarray):
    """The points (complex) at arc lengths `s` of the clothoid through 0 at s = 0, and
    their derivatives by heading, curvature and rate: integrals of the unit tangent
    summed from one arc length to the next."""
    ends = np.concatenate([[0.0], s])
    # a stretch turns little: eight nodes reach the last digits
    half, middle = np.diff(ends)[:, None] / 2, (ends[1:] + ends[:-1])[:, None] / 2
    u = middle + half * _NODES
    unit = np.exp(1j * _heading(shape, u)) * half * _WEIGHTS

    def summed(f):
        return np.cumsum(np.sum(f, axis=1))

    at = summed(unit)
    return at, 1j * at, summed(1j * u * unit), summed(1j * u * u / 2 * unit)


# --- The graph of a polynomial ---

def polynomial_coefficients(segment: MathSeg) -> Optional[Tuple[float, ...]]:
    """
    (c0, c1, c2, ...) of y = c0 + c1·x + c2·x² + … if the primitive `segment`
    is the graph of a polynomial, else None: the inverse of `polynomial`. It
    holds for a line that is not vertical, a parabola with a vertical axis, a
    spline or a formula whose x runs evenly while y is a polynomial (inner
    knots too, when both sides are the same one). The graph lies on the curve
    within `FLOAT_NOISE`; a last term that moves no point by more is left
    out. Coefficients belong to x = 0: of a curve far from it the graph is
    right, but the low ones carry the rounding of the far points, magnified.
    Raises `ValueError` on a formula with a power above 100.
    """
    found = _power_form(segment)
    if found is None:
        return None
    x, y = found
    if len(x) < 2 or abs(x[1]) <= FLOAT_NOISE or sum(map(abs, x[2:])) > FLOAT_NOISE:
        return None
    spare = FLOAT_NOISE
    while len(y) > 1 and abs(y[-1]) <= spare:
        spare -= abs(y.pop())
    # y(v) with v = (x − x0) / x1, multiplied out without rounding
    shift, scale = -x[0] / x[1], 1 / x[1]
    out = [Fraction(0)] * len(y)
    for c in reversed(y):
        out = [(out[k] * shift) + (out[k - 1] * scale if k else c) for k in range(len(y))]
    return tuple(float(c) for c in out)


def _power_form(segment: MathSeg) -> Optional[Tuple[List[Fraction], List[Fraction]]]:
    """The coefficients of x and y as polynomials in v, which runs from -1 to 1 along
    the curve; None if they are not. In fractions: moving a polynomial to x = 0
    magnifies the last digit of a double."""
    if segment.algebra != "polynomial":
        return None
    if isinstance(segment, LineSeg):
        ends = [[Fraction(c) for c in p] for p in (segment.start, segment.end)]
        x, y = ([(a + b) / 2, (b - a) / 2] for a, b in zip(*ends))
        return x, y
    if isinstance(segment, BSplineSeg):
        return _spline_power_form(segment)
    if not isinstance(segment, (ParabolaSeg, FormulaSeg)):
        return None
    a, b = segment.start_param, segment.end_param
    s = Polynomial([(a + b) / 2, (b - a) / 2])
    try:
        found = segment._point(s) if isinstance(segment, ParabolaSeg) else segment._at(s)
    except ValueError as exc:       # numpy's own limit on a power
        raise ValueError("polynomial_coefficients(): a formula of degree above 100") from exc
    x, y = ([Fraction(float(c)) for c in (Polynomial([0.0]) + p).coef] for p in found)
    return x, y


def _spline_power_form(spline: BSplineSeg) -> Optional[Tuple[List[Fraction], List[Fraction]]]:
    """The polynomials of the widest span between two knots, if they are the whole
    spline. A polynomial's own control points are known (its polar form at
    `degree` knots in a row), and a spline is never farther from another on the
    same knots than their control points are."""
    if not spline._defined():
        return None
    p, (t0, t1) = spline.degree, map(Fraction, spline.t_range)
    knots = [(2 * Fraction(k) - t0 - t1) / (t1 - t0) for k in spline.knots]
    controls = [[Fraction(c) for c in q] for q in spline.control_points]
    rows = [_polar_powers(knots[i + 1:i + p + 1]) for i in range(len(controls))]
    # the control points that shape a span are the degree + 1 up to it
    last = max(range(p, len(controls)), key=lambda i: knots[i + 1] - knots[i])
    x, y = _solve(rows[last - p:last + 1], controls[last - p:last + 1])
    for row, control in zip(rows, controls):
        own = [float(sum(r * c for r, c in zip(row, side))) for side in (x, y)]
        if math.dist(own, control) > FLOAT_NOISE:
            return None
    return x, y


def _polar_powers(knots: List[Fraction]) -> List[Fraction]:
    """The polar form of 1, v, v², … at `knots`: the mean of the products of j of them."""
    sums = [Fraction(1)]
    for k in knots:
        sums = [a + k * b for a, b in zip(sums + [Fraction(0)], [Fraction(0)] + sums)]
    return [c / math.comb(len(knots), j) for j, c in enumerate(sums)]


def _solve(rows: List[List[Fraction]], values: List[List[Fraction]]) -> Tuple[List[Fraction], List[Fraction]]:
    """The x and y columns solving `rows` · columns = `values`, exactly."""
    table = [row + value for row, value in zip(rows, values)]
    n = len(table)
    for k in range(n):
        pivot = next(i for i in range(k, n) if table[i][k] != 0)
        table[k], table[pivot] = table[pivot], table[k]
        table[k] = [c / table[k][k] for c in table[k]]
        for i in range(n):
            if i != k and table[i][k] != 0:
                factor = table[i][k]
                table[i] = [a - factor * b for a, b in zip(table[i], table[k])]
    return [row[n] for row in table], [row[n + 1] for row in table]
