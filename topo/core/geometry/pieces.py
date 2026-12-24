"""
topo/core/geometry/pieces.py
-----------------------------
A boundary as chains of smooth spans, cut into small pieces that each carry a
proved enclosure (the curve lies in the hull of `hull`) and the range of its
tangent direction. What the search for the local minima of the distance stands
on (`distance.py`).

Span: a stretch on which the curve is smooth, with its point and first two
derivatives: a whole primitive, or one knot span of a spline (a spline may be
only C0 at a knot). Chain: spans that follow head to tail within SAME_POINT,
closed when the last ends on the first. A position on a chain is `u` in
[0, n]: span `floor(u)`, at the fraction `u - floor(u)` of its parameter.

Enclosures, by what each curve proves: a line is its chord; an arc, a conic
and a clothoid without an inflection are convex, so a piece turning less than
π lies in the triangle of its ends and the meeting of its end tangents; a
spline piece lies in the hull of its control points and its tangent in the
cone of the differences of consecutive ones (of every P_i − P_j, i > j, when
rational with positive weights); a formula piece in the box of interval
arithmetic, and its tangent in the box of its derivative's.
"""

from __future__ import annotations

import functools
import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from ...precision import SAME_POINT
from ..primitives.clothoid import ClothoidSeg
from ..primitives.conics import EllipseSeg, HyperbolaSeg, ParabolaSeg
from ..primitives.formula import FormulaSeg, _compile, _diff, _enclose
from ..primitives.line import LineSeg
from ..primitives.spline import BSplineSeg, _halves
from .integrals import arc_length
from .intersections import line_intersection

Point = Tuple[float, float]


def _wrap(a: float) -> float:
    """`a` brought into (−π, π]."""
    a = math.fmod(a, 2 * math.pi)
    if a <= -math.pi:
        a += 2 * math.pi
    elif a > math.pi:
        a -= 2 * math.pi
    return a


def _angle(v: Point) -> Optional[float]:
    return None if v[0] == 0.0 and v[1] == 0.0 else math.atan2(v[1], v[0])


# --- Spans ---

@functools.lru_cache(maxsize=None)
def _binomials(p: int) -> Tuple[float, ...]:
    return tuple(float(math.comb(p, i)) for i in range(p + 1))


def _powers(p: int, u: float) -> Tuple[List[float], List[float]]:
    """(u⁰ … uᵖ, (1 − u)⁰ … (1 − u)ᵖ): every Bernstein polynomial of degree
    up to `p` at `u` is a product of the two."""
    v = 1.0 - u
    up, vp = [1.0] * (p + 1), [1.0] * (p + 1)
    for i in range(1, p + 1):
        up[i] = up[i - 1] * u
        vp[i] = vp[i - 1] * v
    return up, vp


def _combine(c: Sequence[tuple], up: List[float], vp: List[float]) -> Tuple[float, float, float]:
    """The point of the homogeneous Bézier `c` at the `u` of `_powers`."""
    q = len(c) - 1
    x = y = w = 0.0
    for k, a, z, (cx, cy, cw) in zip(_binomials(q), up, vp[q::-1], c):
        b = k * a * z
        x += b * cx
        y += b * cy
        w += b * cw
    return x, y, w


def _hodograph(c: Sequence[tuple]) -> List[tuple]:
    p = len(c) - 1
    return [tuple(p * (b - a) for a, b in zip(q0, q1)) for q0, q1 in zip(c, c[1:])]


@dataclass
class Span:
    """A smooth stretch of the primitive `index` from `t0` to `t1`. `bezier`:
    the homogeneous Bézier of a spline's knot span (exact derivatives); `t`
    False on the lines that stand for a spline whose knots do not define it
    (its parameter does not exist)."""
    index: int
    seg: object
    t0: float
    t1: float
    bezier: Optional[list] = None
    t: bool = True
    _d1: list = field(default_factory=list, repr=False)
    _d2: list = field(default_factory=list, repr=False)

    def __post_init__(self):
        if self.bezier is not None:
            self._d1 = _hodograph(self.bezier)
            self._d2 = _hodograph(self._d1) if len(self._d1) > 1 else []

    def at(self, t: float) -> Tuple[Point, Point, Point]:
        """(point, first derivative, second derivative) at `t`, in `t`."""
        if self.bezier is not None:
            h = self.t1 - self.t0
            up, vp = _powers(len(self.bezier) - 1, (t - self.t0) / h)
            x, y, w = _combine(self.bezier, up, vp)
            dx, dy, dw = _combine(self._d1, up, vp)
            dx, dy, dw = dx / h, dy / h, dw / h
            if self._d2:
                ddx, ddy, ddw = _combine(self._d2, up, vp)
                ddx, ddy, ddw = ddx / h / h, ddy / h / h, ddw / h / h
            else:
                ddx, ddy, ddw = 0.0, 0.0, 0.0
            cx, cy = x / w, y / w
            d1 = ((dx - dw * cx) / w, (dy - dw * cy) / w)
            d2 = ((ddx - 2 * dw * d1[0] - ddw * cx) / w, (ddy - 2 * dw * d1[1] - ddw * cy) / w)
            return (cx, cy), d1, d2
        seg = self.seg
        p, d1 = seg.point_at(t), seg.derivative_at(t)
        return p, d1, _second_derivative(seg, t, p, d1)

    def point(self, t: float) -> Point:
        return self.at(t)[0]

    def length(self, t0: float, t1: float) -> float:
        """Length of the curve from `t0` to `t1`."""
        return arc_length(self.seg, t0, t1)


def _second_derivative(seg, t: float, p: Point, d1: Point) -> Point:
    """d²P/dt² at `t` (`p`, `d1`: the point and the first derivative there),
    exact for every primitive but a spline (whose spans use their Bézier):
    a line 0; an ellipse or a circle −(P − center), a hyperbola P − center (the
    walked sign squares away); a parabola constant; a clothoid, walked by arc
    length, κ times the tangent turned +90°; a formula its symbolic derivative
    taken twice."""
    if isinstance(seg, LineSeg):
        return 0.0, 0.0
    if isinstance(seg, EllipseSeg):
        return seg.center[0] - p[0], seg.center[1] - p[1]
    if isinstance(seg, HyperbolaSeg):
        return p[0] - seg.center[0], p[1] - seg.center[1]
    if isinstance(seg, ParabolaSeg):
        f, u, _ = seg._frame()
        return u[0] / (2 * f), u[1] / (2 * f)
    if isinstance(seg, ClothoidSeg):
        k = seg.curvature_at(t)
        return -k * d1[1], k * d1[0]
    if isinstance(seg, FormulaSeg):
        code = getattr(seg, "_second_code", None)
        if code is None:
            code = seg._second_code = tuple(_compile(_diff(_diff(tree))) for tree in seg._trees)
        env = seg._env(seg.start_param + seg._sign() * t)
        return seg._map((eval(code[0], env), eval(code[1], env)), translate=False)
    raise TypeError(f"no second derivative for {type(seg).__name__}")


def _spans(index: int, seg) -> List[Span]:
    if isinstance(seg, BSplineSeg):
        if not seg._defined():
            pts = seg.discretize()
            return [Span(index, LineSeg(a, b), 0.0, 1.0, t=False) for a, b in zip(pts, pts[1:]) if a != b]
        return [Span(index, seg, t0, t1, bezier=list(c)) for t0, t1, c in seg._pieces()]
    t0, t1 = seg.t_range
    return [Span(index, seg, t0, t1)]


@dataclass
class Chain:
    """Spans head to tail; `closed` when the last ends on the first."""
    spans: List[Span]
    closed: bool

    @property
    def n(self) -> int:
        return len(self.spans)

    def may_break(self, u: float) -> bool:
        """At the border `u` the curve may have a corner or end: an end of an
        open chain, a joint of two primitives, a closed chain's seam, a knot a
        spline repeats as often as its degree (no tangent continuity there). At
        any other border the curve goes on smoothly."""
        if u != round(u):
            return False
        k = int(round(u)) % self.n if self.closed else int(round(u))
        if k in (0, self.n):
            return True
        before, after = self.spans[k - 1], self.spans[k]
        if before.index != after.index:
            return True
        seg = after.seg
        return seg.knots.count(after.t0) >= seg.degree if isinstance(seg, BSplineSeg) else False

    def locate(self, u: float, left: bool = False) -> Tuple[int, float]:
        """(span, t) at the position `u`: at a border the span on the right, or
        on the left with `left`; the last one at the end."""
        j = min(int(math.floor(u)), self.n - 1)
        if left and u == j and j > 0:
            j -= 1
        s = self.spans[j]
        return j, s.t0 + (u - j) * (s.t1 - s.t0)

    def at(self, u: float, left: bool = False) -> Tuple[Point, Point, Point]:
        """(point, d/du, d²/du²) at `u` (at a border, of the span on the left with `left`)."""
        j, t = self.locate(u, left)
        s = self.spans[j]
        h = s.t1 - s.t0
        p, d1, d2 = s.at(t)
        return p, (d1[0] * h, d1[1] * h), (d2[0] * h * h, d2[1] * h * h)

    def side(self, u: int, after: bool) -> Optional[Tuple[Point, Point]]:
        """(d/du, d²/du²) just after (or before) the border `u`; None past an open end."""
        if self.closed:
            u %= self.n
        j = u if after else u - 1
        if j < 0 or j >= self.n:
            if not self.closed:
                return None
            j %= self.n
        s = self.spans[j]
        h = s.t1 - s.t0
        _, d1, d2 = s.at(s.t0 if after else s.t1)
        return (d1[0] * h, d1[1] * h), (d2[0] * h * h, d2[1] * h * h)

    def length(self, u0: float, u1: float, cap: float = math.inf) -> float:
        """Length of the curve from `u0` to `u1` (u0 <= u1, both in [0, 2n] on a
        closed chain). Past `cap` it stops and returns a value past `cap`: an
        inscribed polyline is no longer than its arc, so one past `cap` needs
        no integral (four sides: where the curve crosses itself the chord is 0)."""
        out, u = 0.0, u0
        while u < u1 and out <= cap:
            k = math.floor(u)
            end = min(u1, k + 1)
            s = self.spans[k % self.n]
            h = s.t1 - s.t0
            a, b = s.t0 + (u - k) * h, s.t0 + (end - k) * h
            inscribed = 0.0
            if cap < math.inf:
                pts = [s.point(a + (b - a) * i / 4) for i in range(4)] + [s.point(b)]
                inscribed = sum(map(math.dist, pts, pts[1:]))
            out += inscribed if out + inscribed > cap else s.length(a, b)
            u = end
        return out


def chains(segments: Sequence) -> List[Tuple[int, Chain]]:
    """(index of the first primitive, chain) for the primitives in order: one
    chain while each ends within SAME_POINT of where the next starts."""
    out: List[Tuple[int, Chain]] = []
    run: List[int] = []

    def close_run():
        if run:
            first, last = segments[run[0]].endpoints()[0], segments[run[-1]].endpoints()[1]
            spans = [s for k in run for s in _spans(k, segments[k])]
            out.append((run[0], Chain(spans, math.dist(first, last) <= SAME_POINT)))

    for k, seg in enumerate(segments):
        if run and math.dist(segments[run[-1]].endpoints()[1], seg.endpoints()[0]) > SAME_POINT:
            close_run()
            run = []
        run.append(k)
    close_run()
    return out


# --- Pieces ---

@dataclass
class Piece:
    """A piece of a chain from `u0` to `u1`: the curve lies in the hull of
    `hull`; its tangent direction lies in [lo, hi] (unwrapped along the chain;
    ±inf when not bounded)."""
    chain: int
    order: int
    u0: float
    u1: float
    hull: List[Point]
    lo: float
    hi: float

    @property
    def box(self) -> Tuple[float, float, float, float]:
        xs, ys = [q[0] for q in self.hull], [q[1] for q in self.hull]
        return min(xs), min(ys), max(xs), max(ys)


def _diagonal(hull: Sequence[Point]) -> float:
    if not hull:
        return math.inf
    xs, ys = [q[0] for q in hull], [q[1] for q in hull]
    return math.hypot(max(xs) - min(xs), max(ys) - min(ys))


def _cone(vectors: Sequence[Point]) -> Optional[Tuple[float, float]]:
    """(start, width) of the narrowest arc of directions holding every
    non-zero vector; None if it is π or wider."""
    angles = sorted(a for a in map(_angle, vectors) if a is not None)
    if not angles:
        return None
    gaps = [(angles[i + 1] - angles[i], i + 1) for i in range(len(angles) - 1)]
    gaps.append((angles[0] + 2 * math.pi - angles[-1], 0))
    widest, start = max(gaps)
    if widest <= math.pi:
        return None
    return angles[start], 2 * math.pi - widest


def _convex(seg) -> bool:
    return isinstance(seg, (EllipseSeg, ClothoidSeg, ParabolaSeg, HyperbolaSeg))


def _first_cuts(span: Span) -> List[float]:
    """Cuts of a convex span into stretches turning less than π (where the
    triangle holds): an ellipse every quarter of its parameter, a clothoid at
    its inflection and every quarter turn; a parabola or a hyperbola turns less
    than π whole."""
    seg, t0, t1 = span.seg, span.t0, span.t1
    cuts = {t0, t1}
    if isinstance(seg, EllipseSeg):
        n = max(1, math.ceil((t1 - t0) / (math.pi / 2)))
        cuts |= {t0 + (t1 - t0) * k / n for k in range(1, n)}
    elif isinstance(seg, ClothoidSeg):
        sign = seg._sign()
        s0, s1 = sorted((seg.start_param, seg.end_param))
        k, lim = 0, max(abs(s0), abs(s1))
        while True:
            s = seg.a * math.sqrt(k * math.pi)
            if s > lim:
                break
            for v in (s, -s):
                if s0 < v < s1:
                    cuts.add((v - seg.start_param) * sign)
            k += 1
    return sorted(c for c in cuts if t0 <= c <= t1)


def _convex_piece(span: Span, t0: float, t1: float):
    (p0, d0, _), (p1, d1, _) = span.at(t0), span.at(t1)
    a0, a1 = _angle(d0), _angle(d1)
    if a0 is None or a1 is None:
        return [p0, p1], None, None
    turn = _wrap(a1 - a0)
    apex = line_intersection(p0, (p0[0] + d0[0], p0[1] + d0[1]), p1, (p1[0] + d1[0], p1[1] + d1[1]))
    return ([p0, p1] if apex is None else [p0, apex, p1]), (min(0.0, turn), max(0.0, turn)), (a0, turn)


def _relative(hull: list, cone, d0: Optional[Point], d1: Optional[Point]):
    """(hull, cone relative to the start angle, (start angle, turn)) from the
    cone (start, width) and the tangents at the two ends."""
    a0, a1 = (None if d is None else _angle(d) for d in (d0, d1))
    if cone is None or a0 is None or a1 is None:
        return hull, None, None
    start = cone[0] + 2 * math.pi * round((a0 - cone[0] - cone[1] / 2) / (2 * math.pi))
    return hull, (start - a0, start + cone[1] - a0), (a0, _wrap(a1 - a0))


Interval = Tuple[float, float]


def _span_of(values) -> Interval:
    values = list(values)
    return min(values), max(values)


def _times(a: Interval, b: Interval) -> Interval:
    return _span_of(x * y for x in a for y in b)


def _plus(a: Interval, b: Interval) -> Interval:
    return a[0] + b[0], a[1] + b[1]


def _minus(a: Interval, b: Interval) -> Interval:
    return a[0] - b[1], a[1] - b[0]


def _cross(ax: Interval, ay: Interval, bx: Interval, by: Interval) -> Interval:
    return _minus(_times(ax, by), _times(ay, bx))


def _one_sign(v: Interval) -> bool:
    return v[0] >= 0 or v[1] <= 0


def _bends_one_way(c: list) -> bool:
    """The Bézier `c` bends one way only: its control polygon turns one way
    only (a Bézier crosses a line no more often than its control polygon does,
    rational too with positive weights)."""
    pts = [(x / w, y / w) for x, y, w in c]
    turns = [(b[0] - a[0]) * (c_[1] - b[1]) - (b[1] - a[1]) * (c_[0] - b[0])
             for a, b, c_ in zip(pts, pts[1:], pts[2:])]
    return all(x >= 0 for x in turns) or all(x <= 0 for x in turns)


def _spline_piece(c: list):
    pts = [(x / w, y / w) for x, y, w in c]
    if all(q[2] == c[0][2] for q in c):
        # polynomial: the derivative is a Bézier on the differences of consecutive points
        cone = _cone([(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])])
    else:
        cone = _cone([(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
                      for i in range(len(pts)) for j in range(i)])
    d0 = next(((b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]) if a != b), None)
    d1 = next(((b[0] - a[0], b[1] - a[1]) for a, b in zip(pts[-2::-1], pts[::-1]) if a != b), None)
    return _relative(pts, cone, d0, d1)


def _formula_piece(span: Span, derivatives: list, t0: float, t1: float):
    """The box of the piece and the cone of the box of its derivative, both
    from interval arithmetic, carried by the affine map; with whether it bends
    one way only (x'y'' − y'x'' keeps one sign: the affine map keeps or flips
    it everywhere at once)."""
    seg = span.seg
    hull = seg._box(t0, t1)
    s0, s1 = sorted((seg.start_param + seg._sign() * t0, seg.start_param + seg._sign() * t1))
    env = {"t": (s0, s1), **{k: (v, v) for k, v in seg.params}}
    (xa, xb), (ya, yb), xx, yy = (_enclose(tree, env) for tree in derivatives[:4])
    if not all(map(math.isfinite, (xa, xb, ya, yb) + xx + yy)):
        return hull, None, None, False
    one_way = _one_sign(_cross((xa, xb), (ya, yb), xx, yy)) or _one_way_centred(derivatives, env, xx, yy)
    corners = [seg._map((x, y), translate=False) for x in (xa, xb) for y in (ya, yb)]
    cone = _cone([(seg._sign() * x, seg._sign() * y) for x, y in corners])
    return _relative(hull, cone, span.at(t0)[1], span.at(t1)[1]) + (one_way,)


def _one_way_centred(derivatives: list, env: dict, xx: Interval, yy: Interval) -> bool:
    """x'y'' − y'x'' keeps one sign, by its value at the middle plus its
    derivative x'y''' − y'x''' over the piece. Near a cusp it falls as the square
    of the distance from it, and the plain enclosure is off by the width of the
    piece: that one alone needs pieces as short as the square, thousands of them."""
    s0, s1 = env["t"]
    m = (s0 + s1) / 2
    away = (s0 - m, s1 - m)
    middle = {**env, "t": (m, m)}
    x1, y1, x2, y2 = (_enclose(tree, middle) for tree in derivatives[:4])
    xxx, yyy = (_enclose(tree, env) for tree in derivatives[4:])
    if not all(map(math.isfinite, xxx + yyy)):
        return False
    x, y = _plus(x1, _times(xx, away)), _plus(y1, _times(yy, away))
    return _one_sign(_plus(_cross(x1, y1, x2, y2), _times(_cross(x, y, xxx, yyy), away)))


def _span_pieces(span: Span) -> List[tuple]:
    """(t0, t1, hull, cone relative to the start angle, (start angle, turn)) in
    order, each bending one way only and turning less than π (a convex arc:
    a wave cannot hide two troughs in it), down to SAME_POINT (a cusp turns at
    every scale), or until the doubles cannot halve the parameter any more. A line, an arc, a conic and a clothoid cut at its
    inflection bend one way as they come."""
    seg, out = span.seg, []

    def small(hull, cone, one_way: bool = True) -> bool:
        if _diagonal(hull) <= SAME_POINT:
            return True
        return one_way and cone is not None

    if span.bezier is not None:
        stack = [(span.t0, span.t1, span.bezier)]
        while stack:
            t0, t1, c = stack.pop()
            hull, cone, ends = _spline_piece(c)
            tm = (t0 + t1) / 2
            if t0 < tm < t1 and not small(hull, cone, _bends_one_way(c)):
                left, right = _halves(c)
                stack += [(tm, t1, right), (t0, tm, left)]
            else:
                out.append((t0, t1, hull, cone, ends))
        return out

    if isinstance(seg, LineSeg):
        p0, p1 = span.point(span.t0), span.point(span.t1)
        a = _angle((p1[0] - p0[0], p1[1] - p0[1]))
        cone, ends = ((0.0, 0.0), (a, 0.0)) if a is not None else (None, None)
        return [(span.t0, span.t1, [p0, p1], cone, ends)]

    if _convex(seg):
        def piece(t0, t1):
            return _convex_piece(span, t0, t1) + (True,)
        cuts = _first_cuts(span)
    else:
        derivatives = None
        if isinstance(seg, FormulaSeg):
            first = [_diff(tree) for tree in seg._trees]
            second = [_diff(tree) for tree in first]
            derivatives = first + second + [_diff(tree) for tree in second]

        def piece(t0, t1):
            if derivatives is None:
                return [], None, None, True
            return _formula_piece(span, derivatives, t0, t1)
        cuts = [span.t0, span.t1]
    stack = list(reversed(list(zip(cuts, cuts[1:]))))
    while stack:
        t0, t1 = stack.pop()
        hull, cone, ends, one_way = piece(t0, t1)
        tm = (t0 + t1) / 2
        if t0 < tm < t1 and not small(hull, cone, one_way):
            stack += [(tm, t1), (t0, tm)]
        else:
            out.append((t0, t1, hull or [span.point(t0), span.point(t1)], cone, ends))
    return out


@dataclass
class ChainPieces:
    """The pieces of one chain, in order, and the range of the tangent over any
    run of them (sparse tables over the pieces, twice round on a closed chain)."""
    chain: Chain
    pieces: List[Piece]
    _lo: list = field(default_factory=list, repr=False)
    _hi: list = field(default_factory=list, repr=False)

    def turn(self, a: int, b: int) -> float:
        """How far the tangent ranges over the pieces `a`..`b` (a <= b < a + count)."""
        size = b - a + 1
        lvl = size.bit_length() - 1
        lo = min(self._lo[lvl][a], self._lo[lvl][b - (1 << lvl) + 1])
        hi = max(self._hi[lvl][a], self._hi[lvl][b - (1 << lvl) + 1])
        return hi - lo


def _sparse(values: list, op) -> list:
    table = [list(values)]
    j = 1
    while 2 * j <= len(values):
        prev = table[-1]
        table.append([op(prev[i], prev[i + j]) for i in range(len(values) - 2 * j + 1)])
        j *= 2
    return table


def chain_pieces(ci: int, chain: Chain) -> ChainPieces:
    """The pieces of `chain`, with the tangent
    unwrapped along the chain: a corner turns by less than π either way."""
    pieces: List[Piece] = []
    lo, hi = [], []
    ref: Optional[float] = None
    first: Optional[float] = None
    for j, span in enumerate(chain.spans):
        h = span.t1 - span.t0
        for t0, t1, hull, cone, ends in _span_pieces(span):
            u0, u1 = j + (t0 - span.t0) / h, j + (t1 - span.t0) / h
            if cone is None or ends is None:
                pieces.append(Piece(ci, len(pieces), u0, u1, hull, -math.inf, math.inf))
                lo.append(-math.inf)
                hi.append(math.inf)
                d = span.at(t1)[1]
                a = _angle(d)
                if a is not None:
                    ref = a if ref is None else ref + _wrap(a - ref)
                continue
            a0, turn = ends
            start = a0 if ref is None else ref + _wrap(a0 - ref)
            if first is None:
                first = start
            pieces.append(Piece(ci, len(pieces), u0, u1, hull, start + cone[0], start + cone[1]))
            lo.append(start + cone[0])
            hi.append(start + cone[1])
            ref = start + turn
    if chain.closed and ref is not None and first is not None:
        lap = ref + _wrap(first - ref) - first
        lo, hi = lo + [x + lap for x in lo], hi + [x + lap for x in hi]
    else:
        lo, hi = lo + lo, hi + hi
    out = ChainPieces(chain, pieces)
    out._lo, out._hi = _sparse(lo, min), _sparse(hi, max)
    return out
