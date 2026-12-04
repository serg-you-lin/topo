"""
topo/core/geometry/distance.py
-------------------------------
The distance between two boundaries, or within one: the nearest pair (`gap`)
and every local minimum below a threshold (`gaps`), on the true curves.

A local minimum is a pair of points the distance cannot shrink from by moving
either one along its curve: the chord perpendicular to both tangents, or a
corner, an end, where it stops. Two points of one curve with less than
SAME_POINT of curve between them are one point (a joint, a tip, a cusp), never
a minimum.

How: the boundaries are cut into small pieces with a proved enclosure
(`pieces.py`); the pairs of pieces whose boxes are within the threshold are the
candidates; on each a damped Newton descent on the true curves finds the
minimum. On one curve, two pieces with less than 90° of turn between them are
skipped: a chord perpendicular to the tangent at both ends needs the tangent to
turn by 90° at least.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np
import shapely

from ...precision import FLOAT_NOISE, SAME_POINT
from ..primitives.mathseg import MathSeg
from .nearest import nearest_in
from .pieces import Chain, ChainPieces, Piece, chain_pieces, chains

Point = Tuple[float, float]

_QUARTER = math.pi / 2
_STEP_TOL = 1e-13        # a step smaller than this (in spans) is no progress
_ITERATIONS = 200
_WALK = 1 / 16           # step of the walk along a stretch, in spans


@dataclass(frozen=True)
class Gap:
    """The minimum distance between two boundaries and the closest pair of
    points, one on each (`on_a` on the first, `on_b` on the second).
    `index_a`, `t_a`: the primitive of `a` that `on_a` falls on (the first one,
    at a vertex) and its parameter there (the `t` of `point_at`); the same for
    `b`."""
    distance: float
    on_a:     Point
    on_b:     Point
    index_a:  int
    t_a:      float
    index_b:  int
    t_b:      float


def _primitives(x) -> list:
    if isinstance(x, MathSeg):
        return [x]
    return list(getattr(x, "segments", x))


def refine_gap(a: Sequence, b: Sequence, on_a: Point, on_b: Point) -> Gap:
    """The nearest pair between the primitives `a` and `b` (rings or open pieces),
    starting from `on_a`, `on_b` taken on the discretizations: alternating
    projections with `nearest_in` until they stop."""
    at_a = at_b = (0, math.nan)
    for _ in range(20):
        i, s, new_a = nearest_in(a, on_b)
        j, t, new_b = nearest_in(b, new_a)
        moved = math.dist(new_a, on_a) + math.dist(new_b, on_b)
        on_a, on_b, at_a, at_b = new_a, new_b, (i, s), (j, t)
        if moved < 1e-12:
            break
    return Gap(math.dist(on_a, on_b), on_a, on_b, at_a[0], at_a[1], at_b[0], at_b[1])


# --- One boundary, cut ---

class _Side:
    def __init__(self, segments: list, size: float):
        self.segments = segments
        self.chains: List[Chain] = [ch for _, ch in chains(segments)]
        self.cut: List[ChainPieces] = [chain_pieces(i, ch, size) for i, ch in enumerate(self.chains)]
        self.pieces = [p for c in self.cut for p in c.pieces]

    def wrap(self, c: int, u: float) -> float:
        ch = self.chains[c]
        if ch.closed:
            return u % ch.n
        return min(max(u, 0.0), float(ch.n))

    def gap_at(self, c: int, u: float) -> Tuple[int, float, Point]:
        """(index, t, point) of the position `u` on chain `c`: at a border the
        primitive before it (the first one at a vertex)."""
        ch = self.chains[c]
        u = self.wrap(c, u)
        if ch.closed and u == ch.n:
            u = 0.0
        k = math.floor(u)
        if u == k and k >= 1:
            span, t = ch.spans[k - 1], ch.spans[k - 1].t1
        else:
            j, t = ch.locate(u)
            span = ch.spans[j]
        p = span.point(t)
        if not span.t:
            return span.index, math.nan, p
        seg = self.segments[span.index]
        for end in sorted(seg.t_range, key=lambda e: abs(e - t), reverse=True):
            if math.dist(seg.point_at(end), p) <= FLOAT_NOISE:
                t = end
        return span.index, t, p


# --- The descent ---

def _evaluate(A: _Side, ca: int, u: float, B: _Side, cb: int, v: float,
              box_u: Tuple[float, float], box_v: Tuple[float, float]):
    """Points and derivatives at (u, v), each on the span its box lies on."""
    P, P1, P2 = A.chains[ca].at(u, left=u == box_u[1])
    Q, Q1, Q2 = B.chains[cb].at(v, left=v == box_v[1])
    r = (P[0] - Q[0], P[1] - Q[1])
    return P, P1, P2, Q, Q1, Q2, r, 0.5 * (r[0] * r[0] + r[1] * r[1])


def _descend(A: _Side, ca: int, u: float, box_u: Tuple[float, float],
             B: _Side, cb: int, v: float, box_v: Tuple[float, float]) -> Tuple[float, float]:
    """Damped Newton (Levenberg-Marquardt) on ½|A(u) − B(v)|², u in `box_u`,
    v in `box_v`; only steps that lower it are taken."""
    lam = 1e-9
    (u0, u1), (v0, v1) = box_u, box_v
    P, P1, P2, Q, Q1, Q2, r, f = _evaluate(A, ca, u, B, cb, v, box_u, box_v)
    for _ in range(_ITERATIONS):
        g1 = r[0] * P1[0] + r[1] * P1[1]
        g2 = -(r[0] * Q1[0] + r[1] * Q1[1])
        h11 = P1[0] ** 2 + P1[1] ** 2 + r[0] * P2[0] + r[1] * P2[1]
        h22 = Q1[0] ** 2 + Q1[1] ** 2 - r[0] * Q2[0] - r[1] * Q2[1]
        h12 = -(P1[0] * Q1[0] + P1[1] * Q1[1])
        # a coordinate on its border, pushed outwards, stays there: Newton on the other
        stop_u = (u == u0 and g1 > 0) or (u == u1 and g1 < 0)
        stop_v = (v == v0 and g2 > 0) or (v == v1 and g2 < 0)
        if stop_u and stop_v:
            break
        if stop_u:
            g1, h11, h12 = 0.0, 1.0, 0.0
        if stop_v:
            g2, h22, h12 = 0.0, 1.0, 0.0
        moved = False
        while lam < 1e14:
            a11, a22 = h11 + lam * (abs(h11) + 1.0), h22 + lam * (abs(h22) + 1.0)
            det = a11 * a22 - h12 * h12
            if det > 0 and a11 > 0:
                nu = min(max(u + (-g1 * a22 + g2 * h12) / det, u0), u1)
                nv = min(max(v + (-g2 * a11 + g1 * h12) / det, v0), v1)
                cand = _evaluate(A, ca, nu, B, cb, nv, box_u, box_v)
                if cand[-1] <= f:
                    step = abs(nu - u) + abs(nv - v)
                    u, v = nu, nv
                    P, P1, P2, Q, Q1, Q2, r, f = cand
                    lam = max(lam / 10, 1e-12)
                    moved = step > _STEP_TOL
                    break
            lam *= 10
        if not moved:
            break
    return u, v


def _holds(r: Point, ch: Chain, u: float, sign: float) -> bool:
    """At the border of spans `u`, neither way along the curve brings the two
    closer (one way at an open end). `sign`: +1 for the point of `a`, −1 for
    that of `b`."""
    for after, way in ((True, 1.0), (False, -1.0)):
        side = ch.side(round(u), after)
        if side is not None and way * sign * (r[0] * side[0][0] + r[1] * side[0][1]) < 0:
            return False
    return True


@dataclass
class _Min:
    d: float
    ca: int
    u: float
    cb: int
    v: float


def _wider(box: Tuple[float, float]) -> Tuple[float, float]:
    """The piece and one as long on each side, inside its span."""
    lo, hi = box
    span = math.floor(lo)
    return max(float(span), lo - (hi - lo)), min(span + 1.0, hi + (hi - lo))


def _minimum(A: _Side, p: Piece, u: float, B: _Side, q: Piece, v: float) -> Optional[_Min]:
    """The local minimum the descent from (u, v) reaches, or None. The descent
    starts inside the pieces `p` and `q`; stopped on the border between two
    pieces of one span, it goes on one piece further (a minimum on the border
    is found by neither pair alone)."""
    ca, cb = p.chain, q.chain
    box_u, box_v = (p.u0, p.u1), (q.u0, q.u1)
    held: Optional[_Min] = None
    widened = False
    for _ in range(5):
        u, v = _descend(A, ca, u, box_u, B, cb, v, box_v)
        P, P1, P2, Q, Q1, Q2, r, f = _evaluate(A, ca, u, B, cb, v, box_u, box_v)
        d = math.sqrt(2 * f)
        if held is not None and d >= held.d - FLOAT_NOISE:
            return held          # pushed off, the descent found nothing lower: it was a minimum
        if d <= FLOAT_NOISE:
            return _Min(d, ca, u, cb, v)
        # stopped inside both pieces: no step goes lower, a minimum; on the border of
        # a piece inside a span: the neighbouring pair's; on a border of spans: judged there
        inner = [pos in box and pos != round(pos) for pos, box in ((u, box_u), (v, box_v))]
        if any(inner):
            if widened:
                return None      # past the neighbouring piece too: another pair's
            widened = True
            if inner[0]:
                box_u = _wider(box_u)
            if inner[1]:
                box_v = _wider(box_v)
            continue
        border = False
        for pos, box, ch, sign in ((u, box_u, A.chains[ca], 1.0), (v, box_v, B.chains[cb], -1.0)):
            if pos in box:
                if not _holds(r, ch, pos, sign):
                    return None
                border = True
        if border:
            return _Min(d, ca, u, cb, v)
        h11 = P1[0] ** 2 + P1[1] ** 2 + r[0] * P2[0] + r[1] * P2[1]
        h22 = Q1[0] ** 2 + Q1[1] ** 2 - r[0] * Q2[0] - r[1] * Q2[1]
        h12 = -(P1[0] * Q1[0] + P1[1] * Q1[1])
        small = (h11 + h22) / 2 - math.hypot((h11 - h22) / 2, h12)
        if small >= 0:
            return _Min(d, ca, u, cb, v)
        # maybe a saddle: leave it along the direction that goes down
        held = _Min(d, ca, u, cb, v)
        e = (h12, small - h11) if abs(h12) > abs(small - h22) else (small - h22, h12)
        n = math.hypot(*e) or 1.0
        u = min(max(u + 1e-3 * (box_u[1] - box_u[0]) * e[0] / n, box_u[0]), box_u[1])
        v = min(max(v + 1e-3 * (box_v[1] - box_v[0]) * e[1] / n, box_v[0]), box_v[1])
    return None


# --- A stretch at constant distance ---

def _foot(B: _Side, cb: int, v: float, X: Point) -> Tuple[float, float]:
    """(v, distance) of the point of chain `cb` nearest `X`, descending from `v`."""
    ch = B.chains[cb]
    for _ in range(_ITERATIONS):
        Q, Q1, Q2 = ch.at(v)
        r = (X[0] - Q[0], X[1] - Q[1])
        g = -(r[0] * Q1[0] + r[1] * Q1[1])
        h = Q1[0] ** 2 + Q1[1] ** 2 - r[0] * Q2[0] - r[1] * Q2[1]
        step = -g / h if h > 0 else -math.copysign(0.01, g)
        step = max(-0.5, min(0.5, step))
        nv = B.wrap(cb, v + step)
        while math.dist(X, ch.at(nv)[0]) > math.hypot(*r) and abs(nv - v) > _STEP_TOL:
            step /= 2
            nv = B.wrap(cb, v + step)
        if abs(nv - v) <= _STEP_TOL:
            break
        v = nv
    return v, math.dist(X, ch.at(v)[0])


def _stretch(A: _Side, B: _Side, m: _Min) -> Tuple[float, float, float, float]:
    """(u_lo, u_hi, v at u_lo, v at u_hi): how far the distance stays `m.d`
    within FLOAT_NOISE along chain `m.ca` around `m.u`; u_hi − u_lo = n when it
    goes all the way round."""
    ch = A.chains[m.ca]
    ends = []
    for direction in (1.0, -1.0):
        pos, foot, travelled = m.u, m.v, 0.0
        while True:
            nxt = pos + direction * _WALK
            if not ch.closed:
                nxt = min(max(nxt, 0.0), float(ch.n))
                if nxt == pos:
                    break
            nv, nd = _foot(B, m.cb, foot, ch.at(A.wrap(m.ca, nxt))[0])
            if abs(nd - m.d) <= FLOAT_NOISE:
                pos, foot = nxt, nv
                travelled += _WALK
                if ch.closed and travelled >= ch.n:
                    return 0.0, float(ch.n), m.v, m.v
                continue
            good, bad = pos, nxt
            for _ in range(50):
                mid = (good + bad) / 2
                mv, md = _foot(B, m.cb, foot, ch.at(A.wrap(m.ca, mid))[0])
                if abs(md - m.d) <= FLOAT_NOISE:
                    good, foot = mid, mv
                else:
                    bad = mid
            pos = good
            break
        k = round(pos)
        if math.dist(ch.at(A.wrap(m.ca, pos))[0], ch.at(A.wrap(m.ca, k))[0]) <= FLOAT_NOISE:
            pos = float(k)         # the stretch ends on a vertex
        ends.append((pos, foot))
    (hi, v_hi), (lo, v_lo) = ends
    if ch.closed and hi - lo >= ch.n:
        return 0.0, float(ch.n), m.v, m.v
    if lo < 0:
        lo, hi = lo + ch.n, hi + ch.n
    return lo, hi, v_lo, v_hi


def _middle(ch: Chain, lo: float, hi: float) -> float:
    """The position halfway along the curve from `lo` to `hi`."""
    half = ch.length(lo, hi) / 2
    a, b = lo, hi
    for _ in range(60):
        m = (a + b) / 2
        if ch.length(lo, m) < half:
            a = m
        else:
            b = m
    return (a + b) / 2


def _inside(ch: Chain, lo: float, hi: float, u: float) -> bool:
    if not ch.closed:
        return lo - 1e-9 <= u <= hi + 1e-9
    if hi - lo >= ch.n:
        return True
    return (u - lo) % ch.n <= (hi - lo) + 1e-9


# --- The search ---

def _same_point(ch: Chain, u: float, v: float) -> bool:
    """Less than SAME_POINT of curve between `u` and `v`, either way round."""
    u, v = min(u, v), max(u, v)
    if ch.length(u, v, cap=SAME_POINT) < SAME_POINT:
        return True
    return ch.closed and ch.length(v, u + ch.n, cap=SAME_POINT) < SAME_POINT


def _box_distance(a: tuple, b: tuple) -> float:
    return math.hypot(max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3]))


def _candidates(A: _Side, B: _Side, same: bool, within: float) -> List[Tuple[float, int, int]]:
    """(box distance, i, j) of the pairs of pieces whose boxes are within
    `within`; on one boundary each pair once, skipping two pieces of one chain
    with less than 90° of turn between them, either way round."""
    boxes_a = np.array([p.box for p in A.pieces])
    boxes_b = boxes_a if same else np.array([p.box for p in B.pieces])
    tree = shapely.STRtree(shapely.box(*boxes_b.T))
    left, right = tree.query(shapely.box(*boxes_a.T), predicate="dwithin", distance=within)
    out = []
    for i, j in zip(left.tolist(), right.tolist()):
        if same and i >= j:
            continue
        p, q = A.pieces[i], B.pieces[j]
        if same and p.chain == q.chain:
            cut = A.cut[p.chain]
            a, b = sorted((p.order, q.order))
            if cut.turn(a, b) < _QUARTER:
                continue
            if cut.chain.closed and cut.turn(b, a + len(cut.pieces)) < _QUARTER:
                continue
        out.append((_box_distance(p.box, q.box), i, j))
    out.sort()
    return out


def _seeds(A: _Side, p, B: _Side, q) -> List[Tuple[float, float]]:
    """The middles of the two pieces, and the nearest pair of their ends and middles."""
    us = [p.u0, (p.u0 + p.u1) / 2, p.u1]
    vs = [q.u0, (q.u0 + q.u1) / 2, q.u1]
    pa = [A.chains[p.chain].at(A.wrap(p.chain, u))[0] for u in us]
    pb = [B.chains[q.chain].at(B.wrap(q.chain, v))[0] for v in vs]
    best = min(((i, j) for i in range(3) for j in range(3)), key=lambda ij: math.dist(pa[ij[0]], pb[ij[1]]))
    seeds = [(us[1], vs[1])]
    if best != (1, 1):
        seeds.append((us[best[0]], vs[best[1]]))
    return seeds


def _search(A: _Side, B: _Side, same: bool, within: float, nearest: bool) -> List[_Min]:
    found: List[_Min] = []
    best = math.inf
    for box_d, i, j in _candidates(A, B, same, within):
        if nearest and box_d > best + FLOAT_NOISE:
            break
        p, q = A.pieces[i], B.pieces[j]
        for u, v in _seeds(A, p, B, q):
            m = _minimum(A, p, u, B, q, v)
            if m is None or m.d > within:
                continue
            if same and m.ca == m.cb and _same_point(A.chains[m.ca], m.u, m.v):
                continue
            if same and (m.cb, m.v) < (m.ca, m.u):
                m = _Min(m.d, m.cb, m.v, m.ca, m.u)
            found.append(m)
            best = min(best, m.d)
    return found


def _point(side: _Side, c: int, u: float) -> Point:
    return side.chains[c].at(side.wrap(c, u))[0]


def _distinct(A: _Side, B: _Side, same: bool, found: List[_Min]) -> List[Gap]:
    """One Gap per minimum: the same pair of points (within SAME_POINT) once,
    a stretch at constant distance once, at its middle."""
    found.sort(key=lambda m: (m.d, m.ca, m.u, m.cb, m.v))
    kept: List[Tuple[_Min, Point, Point]] = []
    stretches: List[Tuple[_Min, float, float]] = []
    out: List[Gap] = []
    for m in found:
        pa, pb = _point(A, m.ca, m.u), _point(B, m.cb, m.v)
        if any(math.dist(pa, ka) <= SAME_POINT and math.dist(pb, kb) <= SAME_POINT
               or same and math.dist(pa, kb) <= SAME_POINT and math.dist(pb, ka) <= SAME_POINT
               for _, ka, kb in kept):
            continue
        if any(abs(m.d - s.d) <= FLOAT_NOISE
               and ((m.ca, m.cb) == (s.ca, s.cb) and _inside(A.chains[s.ca], lo, hi, m.u)
                    or same and (m.cb, m.ca) == (s.ca, s.cb) and _inside(A.chains[s.ca], lo, hi, m.v))
               for s, lo, hi in stretches):
            continue
        lo, hi, _, _ = _stretch(A, B, m)
        ch = A.chains[m.ca]
        whole = ch.closed and hi - lo >= ch.n
        if whole or ch.length(lo, hi, cap=SAME_POINT) >= SAME_POINT:
            stretches.append((m, lo, hi))
            u = 0.0 if whole else _middle(ch, lo, hi)
            v, d = _foot(B, m.cb, m.v, _point(A, m.ca, u))
            m = _Min(d, m.ca, u, m.cb, v)
            pa, pb = _point(A, m.ca, m.u), _point(B, m.cb, m.v)
        kept.append((m, pa, pb))
        ia, ta, pa = A.gap_at(m.ca, m.u)
        ib, tb, pb = B.gap_at(m.cb, m.v)
        out.append(Gap(math.dist(pa, pb), pa, pb, ia, ta, ib, tb))
    out.sort(key=lambda g: (g.distance, g.index_a, g.t_a, g.index_b, g.t_b))
    return out


def _within(value: float) -> float:
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"gaps(): `within` must be a finite number >= 0, got {value!r}")
    return float(value)


def gaps(a, b=None, *, within: float) -> List[Gap]:
    """
    Every local minimum of the distance between the boundaries `a` and `b`
    that is at most `within`, nearest first; without `b`, the minima of `a`
    with itself (between its primitives, inside one curve, between its rings).
    Each boundary is a `Contour`, any object with `.segments`, a list of
    primitives, or one primitive. A minimum is a pair of points facing each
    other (the chord perpendicular to both curves), or a corner or an end that
    no move along either curve brings closer; a crossing is a minimum at 0.
    Within one curve a joint, a tip or a cusp is not a minimum. Two stretches
    at constant distance (parallel lines, concentric arcs) give one Gap,
    halfway along the stretch of `a` (at the start of `a` if it goes all the
    way round). Raises `ValueError` if a boundary is empty or `within` is not
    a finite number >= 0.
    """
    within = _within(within)
    a = _primitives(a)
    same = b is None
    b = a if same else _primitives(b)
    if not a or not b:
        raise ValueError("gaps(): empty boundary")
    size = within / 2 if within > 0 else math.inf
    A = _Side(a, size)
    B = A if same else _Side(b, size)
    return _distinct(A, B, same, _search(A, B, same, within, nearest=False))


def _upper_bound(a: list, b: list) -> float:
    """The distance between the nearest two ends of primitives, one on each."""
    pa = np.array([q for seg in a for q in seg.endpoints()])
    pb = np.array([q for seg in b for q in seg.endpoints()])
    tree = shapely.STRtree(shapely.points(pb))
    _, dist = tree.query_nearest(shapely.points(pa), return_distance=True)
    return float(dist.min())


def gap(a, b) -> Gap:
    """
    The minimum distance between the boundaries `a` and `b` and the closest
    pair of points. Each is a `Contour`, any object with `.segments`, a list
    of primitives (a ring, or open pieces), or one primitive. Boundaries that
    touch or cross give 0 within float noise (compare with a small threshold,
    1e-6 mm, never with `== 0`); one inside the other gives the distance between the two
    boundaries, not 0. The nearest of the minima of `gaps(a, b, within=...)`,
    on the true curves.
    """
    a, b = _primitives(a), _primitives(b)
    if not a or not b:
        raise ValueError("gap(): empty boundary")
    within = _upper_bound(a, b)
    size = within / 2 if within > 0 else math.inf
    A, B = _Side(a, size), _Side(b, size)
    found = _distinct(A, B, False, _search(A, B, False, within + FLOAT_NOISE, nearest=True))
    if found:
        return found[0]
    ends = [(math.dist(p, q), p, q) for p in (e for s in a for e in s.endpoints())
            for q in (e for s in b for e in s.endpoints())]
    _, p, q = min(ends)
    return refine_gap(a, b, p, q)
