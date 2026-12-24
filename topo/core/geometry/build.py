"""
topo/core/geometry/build.py
----------------------------
Build shapes and curves as topo segments. Shapes are a closed loop, ready
for `topo.load_segments`, with the arguments `contour_shape` returns (centre,
length, width, angle): building and reading use the same measures, so
`contour_shape(rectangle(...))` gives back the numbers passed. Curves are
open pieces: an arc, a Bézier curve, an arch of parabola or hyperbola, the
blend between two ends, the transitions that take the place of a corner, the graph of a polynomial, the involute, the path of
a point of a rolling circle, the spirals, the clothoid. True curves, not
polygonal; position angles in degrees, as for shapes, the parameter of a
formula in radians.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ...precision import FLOAT_NOISE
from ..primitives.spline import BSplineSeg
from ..primitives.line import LineSeg
from ..primitives.conics import CircleSeg, EllipseSeg, HyperbolaSeg, ParabolaSeg
from ..primitives.clothoid import ClothoidSeg
from ..primitives.formula import FormulaSeg
from ..primitives.involute import InvoluteSeg
from .measure import unit_vector
from .numeric import golden_min

Point = Tuple[float, float]


def _place(points: Sequence[Point], center: Point, angle: float) -> List[Point]:
    """Rotate by `angle` degrees about the origin and translate to `center`."""
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [(center[0] + x * c - y * s, center[1] + x * s + y * c) for x, y in points]


def _positive(function: str, **measures: float) -> None:
    for name, value in measures.items():
        if not (value > 0 and math.isfinite(value)):
            raise ValueError(f"{function}(): {name} must be positive, got {value}")


def _bezier_segment(control: Sequence[Point]) -> BSplineSeg:
    """The Bézier curve on `control` as a spline of one piece."""
    n = len(control) - 1
    return BSplineSeg(degree=n, control_points=list(control), knots=[0.0] * (n + 1) + [1.0] * (n + 1))


def polygon(points: Sequence[Point]) -> List[LineSeg]:
    """The polygon through the given `points`, closed: the last side returns to the first point. At least 3 points."""
    pts = [tuple(p) for p in points]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 3:
        raise ValueError(f"polygon(): needs at least 3 distinct points, got {len(pts)}")
    return [LineSeg(start=pts[i], end=pts[(i + 1) % len(pts)]) for i in range(len(pts))]


def rectangle(length: float, width: float, *, center: Point = (0.0, 0.0), angle: float = 0.0) -> List[LineSeg]:
    """Rectangle of `length` × `width` centered at `center`, with the long side at `angle` degrees."""
    h, w = length / 2, width / 2
    return polygon(_place([(-h, -w), (h, -w), (h, w), (-h, w)], center, angle))


def rounded_rectangle(length: float, width: float, radius: float, *, center: Point = (0.0, 0.0),
                      angle: float = 0.0) -> list:
    """
    Rectangle of overall `length` × `width` with its four corners rounded by
    arcs of `radius`, long side at `angle` degrees. Twice the radius is less
    than both sides: at the limit the shape is a `stadium` or a `circle`.
    """
    _positive("rounded_rectangle", length=length, width=width, radius=radius)
    if not 2 * radius < min(length, width):
        raise ValueError(f"rounded_rectangle(): twice the radius ({radius}) must be less than both sides "
                         f"({length} x {width}); at the limit use stadium() or circle()")
    h, w, r, a = length / 2, width / 2, radius, math.radians(angle)
    ends = _place([(-h + r, -w), (h - r, -w), (h, -w + r), (h, w - r),
                   (h - r, w), (-h + r, w), (-h, w - r), (-h, -w + r)], center, angle)
    centers = _place([(h - r, -w + r), (h - r, w - r), (-h + r, w - r), (-h + r, -w + r)], center, angle)
    out: list = []
    for k in range(4):
        a0 = a + (k - 1) * math.pi / 2
        out += [LineSeg(start=ends[2 * k], end=ends[2 * k + 1]),
                CircleSeg(center=centers[k], radius=r, start_angle=a0, end_angle=a0 + math.pi / 2, ccw=True)]
    return out


def regular_polygon(sides: int, radius: float, *, center: Point = (0.0, 0.0), angle: float = 0.0) -> List[LineSeg]:
    """Regular polygon with `sides` sides inscribed in the circle of radius `radius`; first vertex at `angle` degrees."""
    if sides < 3:
        raise ValueError(f"regular_polygon(): needs at least 3 sides, got {sides}")
    step = 2 * math.pi / sides
    return polygon(_place([(radius * math.cos(k * step), radius * math.sin(k * step)) for k in range(sides)],
                          center, angle))


def circle(radius: float, *, center: Point = (0.0, 0.0)) -> List[CircleSeg]:
    """The circle of radius `radius` at `center`."""
    return [CircleSeg(center=tuple(center), radius=radius)]


def ellipse(length: float, width: float, *, center: Point = (0.0, 0.0), angle: float = 0.0) -> List[EllipseSeg]:
    """
    The ellipse with axes `length` × `width` centered at `center`, long axis
    at `angle` degrees. `length` >= `width` > 0.
    """
    if not length >= width > 0:
        raise ValueError(f"ellipse(): needs length >= width > 0, got {length} x {width}")
    a = math.radians(angle)
    major = (length / 2 * math.cos(a), length / 2 * math.sin(a))
    return [EllipseSeg(center=tuple(center), major_axis=major, ratio=width / length,
                       start_param=0.0, end_param=2 * math.pi)]


def superellipse(length: float, width: float, exponent: float, *, center: Point = (0.0, 0.0),
                 angle: float = 0.0) -> List[FormulaSeg]:
    """
    The superellipse (Lamé curve) |2x / length|^n + |2y / width|^n = 1 centered
    at `center`, `length` at `angle` degrees, n = `exponent`: between the
    ellipse, n = 2, and the rectangle, to which it tends as n grows. Eight
    pieces, each half a quadrant, tangent at the joints. `exponent` > 2: below,
    the curvature on the axes is infinite.
    """
    _positive("superellipse", length=length, width=width, exponent=exponent)
    if not exponent > 2:
        raise ValueError(f"superellipse(): the exponent must be greater than 2 (2 is ellipse()), got {exponent}")
    # where both terms of the equation are 1/2: up to here one coordinate is the parameter, beyond it the other
    joint = 2 ** (-1 / exponent)
    if (1 - joint) * math.hypot(length, width) / 2 <= FLOAT_NOISE:
        raise ValueError(f"superellipse(): with exponent {exponent} it is a rectangle, use rectangle()")
    out: List[FormulaSeg] = []
    for quadrant in range(4):
        a, b = (length / 2, width / 2) if quadrant % 2 == 0 else (width / 2, length / 2)
        params = {"a": a, "b": b, "n": exponent}
        for x, y, start, end in (("a*(1 - t**n)**(1/n)", "b*t", 0.0, joint), ("a*t", "b*(1 - t**n)**(1/n)", joint, 0.0)):
            out += _formula("superellipse", x, y, start, end, params, center, angle + 90 * quadrant)
    return out


def stadium(length: float, width: float, *, center: Point = (0.0, 0.0), angle: float = 0.0) -> list:
    """
    Stadium of overall `length` × `width` (two semicircles of radius
    `width / 2` joined by two parallel sides), long axis at `angle` degrees.
    `length` > `width`.
    """
    if length <= width:
        raise ValueError(f"stadium(): length ({length}) must exceed width ({width})")
    r, half = width / 2, (length - width) / 2
    a = math.radians(angle)
    (p1, p2, p3, p4) = _place([(-half, -r), (half, -r), (half, r), (-half, r)], center, angle)
    (c1, c2) = _place([(-half, 0.0), (half, 0.0)], center, angle)
    return [
        LineSeg(start=p1, end=p2),
        CircleSeg(center=c2, radius=r, start_angle=a - math.pi / 2, end_angle=a + math.pi / 2, ccw=True),
        LineSeg(start=p3, end=p4),
        CircleSeg(center=c1, radius=r, start_angle=a + math.pi / 2, end_angle=a + 3 * math.pi / 2, ccw=True),
    ]


def triangle(a: float, b: float, c: float, *, start: Point = (0.0, 0.0), angle: float = 0.0) -> List[LineSeg]:
    """
    The triangle with sides `a`, `b`, `c`: side `a` from `start` at `angle`
    degrees, then `b`, then `c` back to `start`, counter-clockwise. Each side
    shorter than the other two together.
    """
    if not (a > 0 and b > 0 and c > 0 and a < b + c and b < a + c and c < a + b):
        raise ValueError(f"triangle(): sides {a}, {b}, {c} do not close a triangle")
    # the third vertex from the law of cosines, in the angle between `a` and `c`
    x = (a * a + c * c - b * b) / (2 * a)
    y = math.sqrt(max(c * c - x * x, 0.0))
    return polygon([tuple(start)] + _place([(a, 0.0), (x, y)], start, angle))


def right_triangle(leg_a: float, leg_b: float, *, start: Point = (0.0, 0.0), angle: float = 0.0) -> List[LineSeg]:
    """
    The right triangle with legs `leg_a` and `leg_b` and the right angle at
    `start`: `leg_a` leaves at `angle` degrees, `leg_b` at `angle` + 90°,
    counter-clockwise. The hypotenuse is √(leg_a² + leg_b²).
    """
    if not (leg_a > 0 and leg_b > 0):
        raise ValueError(f"right_triangle(): legs must be positive, got {leg_a}, {leg_b}")
    return polygon([tuple(start)] + _place([(leg_a, 0.0), (0.0, leg_b)], start, angle))


def arc_through(start: Point, middle: Point, end: Point) -> List[CircleSeg]:
    """The arc from `start` to `end` that passes through `middle`. The three
    points distinct and not aligned."""
    ux, uy = middle[0] - start[0], middle[1] - start[1]
    vx, vy = end[0] - middle[0], end[1] - middle[1]
    cross = ux * vy - uy * vx
    # cross / chord is the distance of `middle` from the line through the ends
    if not abs(cross) > FLOAT_NOISE * math.dist(start, end):
        raise ValueError("arc_through(): the three points are aligned or two coincide, no circle passes through them")
    # the turn at `middle` is half the sweep: inscribed angle
    return [CircleSeg.from_ends(tuple(start), tuple(end), 2 * math.atan2(cross, ux * vx + uy * vy))]


def arc_from_bulge(start: Point, end: Point, bulge: float) -> List[CircleSeg]:
    """
    The arc from `start` to `end` with the given `bulge`: its height over half
    its chord, which is the tangent of a quarter of its sweep. Positive
    counter-clockwise, negative clockwise; ±1 is half a turn. 0 is a straight
    line, not an arc: refused.
    """
    if not math.isfinite(bulge):
        raise ValueError(f"arc_from_bulge(): the bulge must be a finite number, got {bulge}")
    if not abs(bulge) * math.dist(start, end) / 2 > FLOAT_NOISE:
        raise ValueError("arc_from_bulge(): the ends coincide or the bulge is 0: no arc")
    return [CircleSeg.from_ends(tuple(start), tuple(end), 4 * math.atan(bulge))]


def bezier(control_points: Sequence[Point]) -> list:
    """The Bézier curve on `control_points`, from the first to the last: a
    `BSplineSeg` of degree one less than their number, a `LineSeg` on two."""
    control = [tuple(p) for p in control_points]
    if len(control) < 2 or all(p == control[0] for p in control):
        raise ValueError("bezier(): needs at least 2 control points, not all coincident")
    if len(control) == 2:
        return [LineSeg(start=control[0], end=control[1])]
    return [_bezier_segment(control)]


def parabola(length: float, width: float, *, vertex: Point = (0.0, 0.0), angle: float = 0.0) -> List[ParabolaSeg]:
    """
    The arch of parabola `length` deep along its axis and `width` wide at the
    opening, symmetric about the axis, which leaves `vertex` at `angle` degrees
    towards the opening.
    """
    _positive("parabola", length=length, width=width)
    (focus,) = _place([(width * width / (16 * length), 0.0)], vertex, angle)
    return [ParabolaSeg(tuple(vertex), focus, -width / 2, width / 2)]


def hyperbola(length: float, width: float, semi_axis: float, *, vertex: Point = (0.0, 0.0),
              angle: float = 0.0) -> List[HyperbolaSeg]:
    """
    The arch of one branch of hyperbola, measured as `parabola`: `length` deep,
    `width` wide at the opening, the axis from `vertex` at `angle` degrees.
    `semi_axis` is the distance from the centre to the vertex: the larger it
    is, the nearer the arch is to the parabola.
    """
    _positive("hyperbola", length=length, width=width, semi_axis=semi_axis)
    # cosh(s) = 1 + length / semi_axis, written so that a small ratio keeps its digits
    s = 2 * math.asinh(math.sqrt(length / (2 * semi_axis)))
    (center,) = _place([(-semi_axis, 0.0)], vertex, angle)
    axis = (vertex[0] - center[0], vertex[1] - center[1])
    return [HyperbolaSeg(center, axis, width / 2 / math.sinh(s) / semi_axis, -s, s)]


def _direction_argument(v: Point, name: str, function: str = "blend") -> Point:
    u = unit_vector(v)
    if u is None:
        raise ValueError(f"{function}(): {name} must be a non-zero vector")
    return u


def blend(start: Point, start_direction: Point, end: Point, end_direction: Point, *,
          continuity: int = 1) -> List[BSplineSeg]:
    """The smooth curve from `start`, leaving along `start_direction`, to `end`,
    arriving along `end_direction` (vectors, any length): a polynomial, so an
    exact B-spline. `continuity=1`: a cubic, tangent to both directions (G1).
    `continuity=2`: a quintic that also starts and ends with zero curvature,
    so it joins two straight lines with continuous curvature (G2). The
    handles are a fraction of the chord: a third (cubic), a fifth (quintic)."""
    (ux, uy), (vx, vy) = _direction_argument(start_direction, "start_direction"), _direction_argument(end_direction, "end_direction")
    p0, p1 = tuple(start), tuple(end)
    chord = math.dist(p0, p1)
    if not chord > 0:
        raise ValueError("blend(): start and end coincide")
    if continuity == 1:
        h = chord / 3
        control = [p0, (p0[0] + h * ux, p0[1] + h * uy), (p1[0] - h * vx, p1[1] - h * vy), p1]
    elif continuity == 2:
        # zero second derivative at the ends: P2 − 2·P1 + P0 = 0, and the same at the other end
        h = chord / 5
        control = [p0, (p0[0] + h * ux, p0[1] + h * uy), (p0[0] + 2 * h * ux, p0[1] + 2 * h * uy),
                   (p1[0] - 2 * h * vx, p1[1] - 2 * h * vy), (p1[0] - h * vx, p1[1] - h * vy), p1]
    else:
        raise ValueError(f"blend(): continuity is 1 (tangent) or 2 (curvature), got {continuity}")
    return [_bezier_segment(control)]


def polynomial(coefficients: Sequence[float], x_from: float, x_to: float) -> list:
    """
    The graph of y = c0 + c1·x + c2·x² + … for x from `x_from` to `x_to`, with
    `coefficients` = (c0, c1, c2, …): exactly a Bézier curve (Bernstein basis),
    a `BSplineSeg` of the polynomial's degree; a straight `LineSeg` up to degree 1.
    """
    c = [float(v) for v in coefficients]
    while len(c) > 1 and c[-1] == 0:
        c.pop()
    if not c or x_from == x_to:
        raise ValueError("polynomial(): needs coefficients and x_from != x_to")
    w = x_to - x_from
    n = len(c) - 1
    # y in the parameter u ∈ [0, 1] with x = x_from + w·u: b_j = Σ_k c_k · C(k, j) · x_from^(k − j) · w^j
    b = [sum(c[k] * math.comb(k, j) * x_from ** (k - j) * w ** j for k in range(j, n + 1)) for j in range(n + 1)]
    if n <= 1:
        slope = b[1] if n == 1 else 0.0
        return [LineSeg(start=(x_from, b[0]), end=(x_to, b[0] + slope))]
    # from the power basis to the Bernstein one: y_i = Σ_{j ≤ i} C(i, j) / C(n, j) · b_j
    ys = [sum(math.comb(i, j) / math.comb(n, j) * b[j] for j in range(i + 1)) for i in range(n + 1)]
    control = [(x_from + w * i / n, ys[i]) for i in range(n + 1)]
    return [_bezier_segment(control)]


def involute(base_radius: float, end: float, *, start: float = 0.0, center: Point = (0.0, 0.0),
             angle: float = 0.0) -> List[InvoluteSeg]:
    """
    The involute of the circle of radius `base_radius` at `center`: the path
    of the end of a string unwound from it, from unwinding angle `start` to
    `end` (radians, the formula's own parameter), starting on the circle at
    `angle` degrees. x = r·(cos t + t·sin t), y = r·(sin t − t·cos t).
    """
    if not base_radius > 0:
        raise ValueError(f"involute(): base_radius must be positive, got {base_radius}")
    return [InvoluteSeg(center, math.radians(angle), base_radius, start, end)]


def _formula(function: str, x: str, y: str, start: float, end: float, params: Dict[str, float], at: Point,
             angle: float) -> List[FormulaSeg]:
    if not (math.isfinite(start) and math.isfinite(end) and start != end):
        raise ValueError(f"{function}(): needs two different finite parameters, got {start} and {end}")
    try:
        seg = FormulaSeg(x, y, start, end, params=params)
    except OverflowError as exc:
        raise ValueError(f"{function}(): the curve is too large at the ends of [{start}, {end}]") from exc
    return [seg.rotated(math.radians(angle)).translated(*at)]


def trochoid(radius: float, distance: float, end: float, *, start: float = 0.0, origin: Point = (0.0, 0.0),
             angle: float = 0.0) -> List[FormulaSeg]:
    """
    The path of a point at `distance` from the centre of a circle of `radius`
    that rolls on a line, for the rolling angle from `start` to `end`
    (radians). The line passes through `origin` at `angle` degrees, the circle
    on its left; at rolling angle 0 it touches it in `origin`, the point on the
    side of the contact. `distance` = `radius` is the cycloid; greater, the
    path loops. x = r·t − d·sin t, y = r − d·cos t.
    """
    _positive("trochoid", radius=radius, distance=distance)
    return _formula("trochoid", "r*t - d*sin(t)", "r - d*cos(t)", start, end, {"r": radius, "d": distance},
                    origin, angle)


def epitrochoid(fixed_radius: float, rolling_radius: float, distance: float, end: float, *, start: float = 0.0,
                center: Point = (0.0, 0.0), angle: float = 0.0) -> List[FormulaSeg]:
    """
    The path of a point at `distance` from the centre of a circle of
    `rolling_radius` that rolls outside the circle of `fixed_radius` at
    `center`, while the line of the two centres turns from `start` to `end`
    (radians). At 0 the circles touch at `angle` degrees, the point on the side
    of the contact. `distance` = `rolling_radius` is the epicycloid. It closes
    after as many turns as the denominator of fixed / rolling in lowest terms.
    x = (R + r)·cos t − d·cos((R + r)/r·t), y = (R + r)·sin t − d·sin((R + r)/r·t).
    """
    _positive("epitrochoid", fixed_radius=fixed_radius, rolling_radius=rolling_radius, distance=distance)
    return _formula("epitrochoid", "(R + r)*cos(t) - d*cos((R + r)/r*t)", "(R + r)*sin(t) - d*sin((R + r)/r*t)",
                    start, end, {"R": fixed_radius, "r": rolling_radius, "d": distance}, center, angle)


def hypotrochoid(fixed_radius: float, rolling_radius: float, distance: float, end: float, *, start: float = 0.0,
                 center: Point = (0.0, 0.0), angle: float = 0.0) -> List[FormulaSeg]:
    """
    As `epitrochoid`, with the circle rolling inside the fixed one, so smaller
    than it. `distance` = `rolling_radius` is the hypocycloid; with the fixed
    radius twice the rolling one that is a diameter, a straight line: refused.
    x = (R − r)·cos t + d·cos((R − r)/r·t), y = (R − r)·sin t − d·sin((R − r)/r·t).
    """
    _positive("hypotrochoid", fixed_radius=fixed_radius, rolling_radius=rolling_radius, distance=distance)
    if not rolling_radius < fixed_radius:
        raise ValueError(f"hypotrochoid(): the rolling circle ({rolling_radius}) must be smaller than "
                         f"the fixed one ({fixed_radius})")
    if fixed_radius == 2 * rolling_radius and distance == rolling_radius:
        raise ValueError("hypotrochoid(): a point of the rim, rolling in a circle of twice its radius, runs back "
                         "and forth on a diameter: a straight line")
    return _formula("hypotrochoid", "(R - r)*cos(t) + d*cos((R - r)/r*t)", "(R - r)*sin(t) - d*sin((R - r)/r*t)",
                    start, end, {"R": fixed_radius, "r": rolling_radius, "d": distance}, center, angle)


def archimedean_spiral(pitch: float, end: float, *, start: float = 0.0, center: Point = (0.0, 0.0),
                       angle: float = 0.0) -> List[FormulaSeg]:
    """
    The spiral around `center` whose radius grows by `pitch` every turn,
    counter-clockwise from the turning angle `start` to `end` (radians, >= 0),
    measured from the direction at `angle` degrees. radius = pitch·t / 2π.
    """
    _positive("archimedean_spiral", pitch=pitch)
    if start < 0 or end < 0:
        raise ValueError(f"archimedean_spiral(): start and end must be >= 0, got {start} and {end}")
    return _formula("archimedean_spiral", "p*t/(2*pi)*cos(t)", "p*t/(2*pi)*sin(t)", start, end, {"p": pitch},
                    center, angle)


def logarithmic_spiral(radius: float, growth: float, end: float, *, start: float = 0.0,
                       center: Point = (0.0, 0.0), angle: float = 0.0) -> List[FormulaSeg]:
    """
    The spiral around `center` whose radius is multiplied by `growth` every
    turn (less than 1, it winds inwards; 1 is a circle, refused),
    counter-clockwise from the turning angle `start` to `end` (radians). At
    turning angle 0 it is at `radius`, in the direction at `angle` degrees.
    """
    _positive("logarithmic_spiral", radius=radius, growth=growth)
    if growth == 1:
        raise ValueError("logarithmic_spiral(): growth 1 is a circle")
    return _formula("logarithmic_spiral", "r*exp(k*t)*cos(t)", "r*exp(k*t)*sin(t)", start, end,
                    {"r": radius, "k": math.log(growth) / (2 * math.pi)}, center, angle)


def clothoid(a: float, length: float, *, start: Point = (0.0, 0.0), angle: float = 0.0,
             left: bool = True) -> List[ClothoidSeg]:
    """
    The clothoid (Euler spiral) with parameter `a` (a² = radius · arc length),
    from zero curvature at `start`, leaving at `angle` degrees, for `length`
    along the curve, turning left (counter-clockwise) when `left`. At the end
    the radius is a² / `length`.
    """
    if not length > 0:
        raise ValueError(f"clothoid(): length must be positive, got {length}")
    return [ClothoidSeg(origin=tuple(start), angle=math.radians(angle), a=a, start_param=0.0, end_param=length,
                        left=left)]


# --- In place of a corner: the same corner, the same measures, another curve ---

def _corner_turn(function: str, direction_in: Point, direction_out: Point) -> Tuple[Point, Point, float]:
    """The two unit directions and the deflection between them (radians, positive to the left)."""
    u_in = _direction_argument(direction_in, "direction_in", function)
    u_out = _direction_argument(direction_out, "direction_out", function)
    deflection = math.atan2(u_in[0] * u_out[1] - u_in[1] * u_out[0], u_in[0] * u_out[0] + u_in[1] * u_out[1])
    if not abs(math.sin(deflection)) > FLOAT_NOISE:
        raise ValueError(f"{function}(): the two directions are parallel, there is no corner to round")
    return u_in, u_out, deflection


def _corner_size(function: str, radius: Optional[float], distance: Optional[float],
                 distance_at: Callable[[], float]) -> Tuple[float, float]:
    """(smallest radius, distance of the ends from the corner) from the one given: every
    transition only changes scale, `distance_at` is its distance for a radius of 1."""
    if (radius is None) == (distance is None):
        raise ValueError(f"{function}(): give either radius or distance")
    if distance is None:
        _positive(function, radius=radius)
        return radius, radius * distance_at()
    _positive(function, distance=distance)
    return distance / distance_at(), distance


def _on_the_lines(corner: Point, u_in: Point, u_out: Point, distance: float) -> Tuple[Point, Point]:
    return ((corner[0] - distance * u_in[0], corner[1] - distance * u_in[1]),
            (corner[0] + distance * u_out[0], corner[1] + distance * u_out[1]))


def arc_corner(corner: Point, direction_in: Point, direction_out: Point, radius: Optional[float] = None, *,
               distance: Optional[float] = None) -> List[CircleSeg]:
    """
    The arc in place of the corner where a line arriving at `corner` along
    `direction_in` meets the one leaving it along `direction_out` (vectors, any
    length), tangent to both. Its size is either its `radius` or the `distance`
    of its ends from `corner`, along the lines: trim the lines there.
    """
    u_in, u_out, deflection = _corner_turn("arc_corner", direction_in, direction_out)
    radius, distance = _corner_size("arc_corner", radius, distance, lambda: math.tan(abs(deflection) / 2))
    start, _ = _on_the_lines(corner, u_in, u_out, distance)
    side = 1.0 if deflection > 0 else -1.0
    center = (start[0] - side * radius * u_in[1], start[1] + side * radius * u_in[0])
    begin = math.atan2(start[1] - center[1], start[0] - center[0])
    return [CircleSeg(center=center, radius=radius, start_angle=begin, end_angle=begin + deflection, ccw=deflection > 0)]


def blend_corner(corner: Point, direction_in: Point, direction_out: Point, radius: Optional[float] = None, *,
                 distance: Optional[float] = None, continuity: int = 1) -> List[BSplineSeg]:
    """
    The `blend` in place of the corner where a line arriving at `corner` along
    `direction_in` meets the one leaving it along `direction_out` (vectors, any
    length): `continuity=1` a cubic tangent to both lines, `continuity=2` a
    quintic whose curvature is also 0 at both ends. Its size is either its
    smallest `radius` or the `distance` of its ends from `corner`, along the
    lines: trim the lines there.
    """
    u_in, u_out, _ = _corner_turn("blend_corner", direction_in, direction_out)

    def blend_at(size: float, at: Point) -> List[BSplineSeg]:
        start, end = _on_the_lines(at, u_in, u_out, size)
        return blend(start, u_in, end, u_out, continuity=continuity)

    _, distance = _corner_size("blend_corner", radius, distance,
                               lambda: 1 / _smallest_radius(blend_at(1.0, (0.0, 0.0))[0].control_points))
    return blend_at(distance, corner)


def _smallest_radius(control: Sequence[Point]) -> float:
    """The smallest radius of curvature of the symmetric Bézier curve on `control`."""
    def at(points: Sequence[Point], t: float) -> Point:
        n = len(points) - 1
        weights = [math.comb(n, i) * t ** i * (1 - t) ** (n - i) for i in range(n + 1)]
        return sum(w * p[0] for w, p in zip(weights, points)), sum(w * p[1] for w, p in zip(weights, points))

    def differences(points: Sequence[Point]) -> List[Point]:
        n = len(points) - 1
        return [(n * (q[0] - p[0]), n * (q[1] - p[1])) for p, q in zip(points, points[1:])]

    first = differences(control)
    second = differences(first)

    def sharpness(t: float) -> float:
        (dx, dy), (ax, ay) = at(first, t), at(second, t)
        return -abs(dx * ay - dy * ax) / math.hypot(dx, dy) ** 3

    # half of it is enough, the other is its mirror image
    steps = 64
    k = min(range(steps + 1), key=lambda k: sharpness(k / (2 * steps)))
    _, best = golden_min(sharpness, max(k - 1, 0) / (2 * steps), min(k + 1, steps) / (2 * steps))
    return -1 / best


def clothoid_corner(corner: Point, direction_in: Point, direction_out: Point, radius: Optional[float] = None, *,
                    distance: Optional[float] = None) -> List[ClothoidSeg]:
    """
    The transition that rounds the corner where a straight line arriving at
    `corner` along `direction_in` meets the one leaving it along `direction_out`
    (vectors, any length): two equal clothoids, head to tail. The curvature is 0
    where the chain leaves the first line and where it joins the second (G2 with
    both), and grows linearly with the arc length up to the joint. Its size is
    either its smallest `radius`, at the joint, or the `distance` of its ends from
    `corner`, along the lines: trim the lines there (`chain[0].endpoints()[0]`,
    `chain[-1].endpoints()[1]`). For a deflection D each piece is `radius`·D long
    (clothoid parameter a = `radius`·sqrt(D)). It turns left or right as the
    corner does.
    """
    u_in, u_out, deflection = _corner_turn("clothoid_corner", direction_in, direction_out)
    left, sweep = deflection > 0, abs(deflection)

    def distance_at() -> float:
        # one piece from the origin along +x: its end (xe, ye); the corner lies on the axis of symmetry of the chain
        piece = ClothoidSeg(origin=(0.0, 0.0), angle=0.0, a=math.sqrt(sweep), start_param=0.0, end_param=sweep, left=True)
        (_, _), (xe, ye) = piece.endpoints()
        return xe + ye * math.tan(sweep / 2)

    radius, distance = _corner_size("clothoid_corner", radius, distance, distance_at)
    a, length = radius * math.sqrt(sweep), radius * sweep
    p_in, p_out = _on_the_lines(corner, u_in, u_out, distance)
    heading_in, heading_out = math.atan2(u_in[1], u_in[0]), math.atan2(u_out[1], u_out[0])
    first = ClothoidSeg(origin=p_in, angle=heading_in, a=a, start_param=0.0, end_param=length, left=left)
    # the second piece is the first seen from the outgoing line: from `p_out` backwards, turning the other way
    second = ClothoidSeg(origin=p_out, angle=heading_out + math.pi, a=a, start_param=0.0, end_param=length,
                         left=not left)
    return [first, second.reversed()]
