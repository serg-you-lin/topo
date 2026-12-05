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
    def __init__(self, segments: list):
        self.segments = segments
        self.chains: List[Chain] = [ch for _, ch in chains(segments)]
        self.cut: List[ChainPieces] = [chain_pieces(i, ch) for i, ch in enumerate(self.chains)]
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


def _bounded(x: float, box: Tuple[float, float]) -> float:
    return min(max(x, box[0]), box[1])


def _onto_border(A: _Side, ca: int, u: float, box_u: Tuple[float, float], du: float,
                 B: _Side, cb: int, v: float, box_v: Tuple[float, float], dv: float,
                 f: float) -> Tuple[float, float]:
    """Where the descent stops, the border each coordinate heads for, if the
    value there is not above the last bit of `f`: a descent stops a hair short
    of a border when the last step no longer changes the value."""
    for move_u, move_v in ((True, True), (True, False), (False, True)):
        nu = (box_u[1] if du > 0 else box_u[0]) if move_u and du else u
        nv = (box_v[1] if dv > 0 else box_v[0]) if move_v and dv else v
        if (nu, nv) != (u, v) and _evaluate(A, ca, nu, B, cb, nv, box_u, box_v)[-1] <= f + math.ulp(f):
            return nu, nv
    return u, v


def _model_step(u: float, box_u: Tuple[float, float], v: float, box_v: Tuple[float, float],
                g1: float, g2: float, h11: float, h22: float, h12: float) -> Tuple[float, float, float]:
    """(du, dv, decrease) to the lowest point of the model g·d + ½ dᵀHd with
    (u + du, v + dv) in the boxes: the stationary point if H is positive and
    it lies inside, else the best of the four sides (one coordinate on a
    border, the other its 1D best)."""
    lo1, hi1, lo2, hi2 = box_u[0] - u, box_u[1] - u, box_v[0] - v, box_v[1] - v

    def model(d1: float, d2: float) -> float:
        return g1 * d1 + g2 * d2 + 0.5 * (h11 * d1 * d1 + 2 * h12 * d1 * d2 + h22 * d2 * d2)

    def best_1d(g: float, h: float, lo: float, hi: float) -> List[float]:
        return [min(max(-g / h, lo), hi)] if h > 0 else [lo, hi]

    cands = [(0.0, 0.0)]
    det = h11 * h22 - h12 * h12
    if h11 > 0 and det > 0:
        d1, d2 = (-g1 * h22 + g2 * h12) / det, (-g2 * h11 + g1 * h12) / det
        if lo1 <= d1 <= hi1 and lo2 <= d2 <= hi2:
            cands.append((d1, d2))
    for d1 in (lo1, hi1):
        cands += [(d1, d2) for d2 in best_1d(g2 + h12 * d1, h22, lo2, hi2)]
    for d2 in (lo2, hi2):
        cands += [(d1, d2) for d1 in best_1d(g1 + h12 * d2, h11, lo1, hi1)]
    d1, d2 = min(cands, key=lambda d: model(*d))
    return d1, d2, -model(d1, d2)


def _descend(A: _Side, ca: int, u: float, box_u: Tuple[float, float],
             B: _Side, cb: int, v: float, box_v: Tuple[float, float]) -> Tuple[float, float]:
    """Newton on ½|A(u) − B(v)|², u in `box_u`, v in `box_v`: the step goes to
    the lowest point of the quadratic model in a box around the point (on its
    border where the model has no minimum inside), the box halved until the
    value drops. Stops when no step lowers it, down to the doubles: the step
    no longer moves the point, or the model promises less than the last bit
    of the value."""
    P, P1, P2, Q, Q1, Q2, r, f = _evaluate(A, ca, u, B, cb, v, box_u, box_v)
    while True:
        g1 = r[0] * P1[0] + r[1] * P1[1]
        g2 = -(r[0] * Q1[0] + r[1] * Q1[1])
        h11 = P1[0] ** 2 + P1[1] ** 2 + r[0] * P2[0] + r[1] * P2[1]
        h22 = Q1[0] ** 2 + Q1[1] ** 2 - r[0] * Q2[0] - r[1] * Q2[1]
        h12 = -(P1[0] * Q1[0] + P1[1] * Q1[1])
        reach_u, reach_v = box_u[1] - box_u[0], box_v[1] - box_v[0]
        while True:
            # the model trusted in a box around (u, v) halved until its lowest point is lower
            near_u = (max(box_u[0], u - reach_u), min(box_u[1], u + reach_u))
            near_v = (max(box_v[0], v - reach_v), min(box_v[1], v + reach_v))
            du, dv, gain = _model_step(u, near_u, v, near_v, g1, g2, h11, h22, h12)
            if gain <= math.ulp(f):
                return _onto_border(A, ca, u, box_u, du if du else -g1, B, cb, v, box_v, dv if dv else -g2, f)
            nu, nv = _bounded(u + du, near_u), _bounded(v + dv, near_v)
            if (nu, nv) == (u, v):
                return _onto_border(A, ca, u, box_u, -g1, B, cb, v, box_v, -g2, f)
            cand = _evaluate(A, ca, nu, B, cb, nv, box_u, box_v)
            if cand[-1] < f:
                break
            reach_u, reach_v = reach_u / 2, reach_v / 2
        u, v = nu, nv
        P, P1, P2, Q, Q1, Q2, r, f = cand


def _holds(r: Point, f: float, ch: Chain, u: float, sign: float) -> bool:
    """At the border of spans `u`, neither way along the curve brings the two
    closer (one way at an open end): going down, Newton on that side promises
    no more than the last bit of ½|A − B|² = `f`. `sign`: +1 for the point of
    `a`, −1 for that of `b`."""
    for after, way in ((True, 1.0), (False, -1.0)):
        side = ch.side(round(u), after)
        if side is None:
            continue
        (d1, d2) = side
        g = way * sign * (r[0] * d1[0] + r[1] * d1[1])
        if g >= 0:
            continue
        h = d1[0] ** 2 + d1[1] ** 2 + sign * (r[0] * d2[0] + r[1] * d2[1])
        if h <= 0 or g * g / h / 2 > math.ulp(f):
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
    widened = False
    while True:
        u, v = _descend(A, ca, u, box_u, B, cb, v, box_v)
        P, P1, P2, Q, Q1, Q2, r, f = _evaluate(A, ca, u, B, cb, v, box_u, box_v)
        d = math.sqrt(2 * f)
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
                if not _holds(r, f, ch, pos, sign):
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
        # maybe a saddle: along the direction of negative curvature, either way,
        # from the border of the box halved until the value drops; nothing lower
        # down to the doubles: the curvature was rounding, it is a minimum
        e = (h12, small - h11) if abs(h12) > abs(small - h22) else (small - h22, h12)
        lower = _downhill(A, ca, u, box_u, B, cb, v, box_v, e, f)
        if lower is None:
            return _Min(d, ca, u, cb, v)
        u, v = lower


def _downhill(A: _Side, ca: int, u: float, box_u: Tuple[float, float],
              B: _Side, cb: int, v: float, box_v: Tuple[float, float],
              e: Point, f: float) -> Optional[Tuple[float, float]]:
    """A point lower than `f` along `e` or −`e` from (u, v): the step starts at
    the border of the box and is halved until the value drops; None if it never
    does, down to the doubles."""
    for way in (1.0, -1.0):
        du, dv = way * e[0], way * e[1]
        room = [(box[1] - x if dx > 0 else x - box[0]) / abs(dx)
                for x, dx, box in ((u, du, box_u), (v, dv, box_v)) if dx]
        if not room:
            continue
        du, dv = du * min(room), dv * min(room)
        while True:
            nu, nv = _bounded(u + du, box_u), _bounded(v + dv, box_v)
            if (nu, nv) == (u, v):
                break
            if _evaluate(A, ca, nu, B, cb, nv, box_u, box_v)[-1] < f:
                return nu, nv
            du, dv = du / 2, dv / 2
    return None


# --- A stretch at constant distance ---

def _foot(B: _Side, cb: int, v: float, X: Point) -> Tuple[float, float]:
    """(v, distance) of the point of chain `cb` nearest `X`, descending from `v`:
    Newton inside the span it is on, a step halved until it lowers the value;
    stopped on the border of the span and pushed out, it goes on in the next
    one. Stops, as `_descend`, down to the doubles."""
    ch = B.chains[cb]

    def at(v: float, box: Tuple[float, float]):
        Q, Q1, Q2 = ch.at(v, left=v == box[1])
        r = (X[0] - Q[0], X[1] - Q[1])
        return -(r[0] * Q1[0] + r[1] * Q1[1]), Q1[0] ** 2 + Q1[1] ** 2 - r[0] * Q2[0] - r[1] * Q2[1], \
            (r[0] * r[0] + r[1] * r[1]) / 2

    while True:
        k = min(math.floor(v), ch.n - 1)
        box = (float(k), k + 1.0)
        g = at(v, box)[0]
        if v == box[1] and g < 0:              # it goes on forward
            if not ch.closed and k == ch.n - 1:
                break
            v = 0.0 if k == ch.n - 1 else v
            box = (v, v + 1.0)
        elif v == box[0] and g > 0:            # it goes on back
            if not ch.closed and k == 0:
                break
            v = float(ch.n) if k == 0 else v
            box = (v - 1.0, v)
        new = _span_foot(at, v, box)
        if new == v:
            break
        v = new
    return v, math.sqrt(2 * at(v, (v, v))[2])


def _span_foot(at, v: float, box: Tuple[float, float]) -> float:
    """The descent of `_foot` inside one span."""
    while True:
        g, h, f = at(v, box)
        if g == 0 or (v == box[0] and g > 0) or (v == box[1] and g < 0):
            return v
        if h > 0:
            step = -g / h
            if g * g / h / 2 <= math.ulp(f):
                break
        else:
            step = (box[1] if g < 0 else box[0]) - v
        while True:
            nv = _bounded(v + step, box)
            if nv == v or at(nv, box)[2] < f:
                break
            step /= 2
        if nv == v:
            break
        v = nv
    # a hair short of the border it heads for: onto it, if no higher than the last bit
    end = box[1] if g < 0 else box[0]
    if end != v and at(end, box)[2] <= f + math.ulp(f):
        return end
    return v


def _borders(A: _Side, c: int) -> List[float]:
    """The borders of the pieces of chain `c`, in order (a closed chain also
    one lap before and after)."""
    ch = A.chains[c]
    own = sorted({p.u0 for p in A.cut[c].pieces} | {float(ch.n)})
    if not ch.closed:
        return own
    return [b - ch.n for b in own] + own + [b + ch.n for b in own]


def _stretch(A: _Side, B: _Side, m: _Min) -> Tuple[float, float, float, float]:
    """(u_lo, u_hi, v at u_lo, v at u_hi): how far the distance stays `m.d`
    within FLOAT_NOISE along chain `m.ca` around `m.u`, walked piece by piece
    (checked at each border and halfway, a sample: a departure and return
    between two samples is not seen), the last piece bisected down to the doubles; u_hi − u_lo = n when it goes
    all the way round."""
    ch = A.chains[m.ca]
    borders = _borders(A, m.ca)
    ends = []

    def holds(u: float, near: float) -> Tuple[bool, float]:
        nv, nd = _foot(B, m.cb, near, ch.at(A.wrap(m.ca, u))[0])
        # within one chain the foot may slide onto the point itself: distance 0, no stretch
        if B is A and m.cb == m.ca and _same_point(ch, A.wrap(m.ca, u), nv):
            return False, nv
        return abs(nd - m.d) <= FLOAT_NOISE, nv

    for direction in (1.0, -1.0):
        pos, foot = m.u, m.v
        while True:
            ahead = [b for b in borders if (b - pos) * direction > 0]
            if not ahead:
                break
            nxt = min(ahead, key=lambda b: abs(b - pos))
            good, nv = holds(nxt, foot)
            good = good and holds((pos + nxt) / 2, foot)[0]
            if good:
                pos, foot = nxt, nv
                if ch.closed and abs(pos - m.u) >= ch.n:
                    return 0.0, float(ch.n), m.v, m.v
                continue
            good_u, bad_u = pos, nxt
            while True:
                mid = (good_u + bad_u) / 2
                if mid in (good_u, bad_u):
                    break
                ok, mv = holds(mid, foot)
                if ok:
                    good_u, foot = mid, mv
                else:
                    bad_u = mid
            pos = good_u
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
    """The position halfway along the curve from `lo` to `hi`, bisected down to the doubles."""
    half = ch.length(lo, hi) / 2
    a, b = lo, hi
    while True:
        m = (a + b) / 2
        if m in (a, b):
            return m
        if ch.length(lo, m) < half:
            a = m
        else:
            b = m


def _inside(ch: Chain, lo: float, hi: float, u: float) -> bool:
    if not ch.closed:
        return lo <= u <= hi
    if hi - lo >= ch.n:
        return True
    return (u - lo) % ch.n <= hi - lo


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
    """The middles of the two pieces; the nearest pair of their ends and
    middles; and every end where the curve may break (a corner, an open end)
    with the nearest of the other's three points: a minimum there is the
    border's own."""
    us = [p.u0, (p.u0 + p.u1) / 2, p.u1]
    vs = [q.u0, (q.u0 + q.u1) / 2, q.u1]
    pa = [A.chains[p.chain].at(A.wrap(p.chain, u))[0] for u in us]
    pb = [B.chains[q.chain].at(B.wrap(q.chain, v))[0] for v in vs]
    best = min(((i, j) for i in range(3) for j in range(3)), key=lambda ij: math.dist(pa[ij[0]], pb[ij[1]]))
    seeds = [(us[1], vs[1]), (us[best[0]], vs[best[1]])]
    for i in (0, 2):
        if A.chains[p.chain].may_break(us[i]):
            seeds.append((us[i], vs[min(range(3), key=lambda j: math.dist(pa[i], pb[j]))]))
    for j in (0, 2):
        if B.chains[q.chain].may_break(vs[j]):
            seeds.append((us[min(range(3), key=lambda i: math.dist(pa[i], pb[j]))], vs[j]))
    return list(dict.fromkeys(seeds))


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
    # minima inside both spans first: a stretch at constant distance is made of them,
    # and a minimum on a corner or an end that lies on it is the stretch's
    found.sort(key=lambda m: (m.u == round(m.u) or m.v == round(m.v), m.d, m.ca, m.u, m.cb, m.v))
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
        ch = A.chains[m.ca]
        lo = hi = m.u
        if m.u != round(m.u) and m.v != round(m.v):
            lo, hi, _, _ = _stretch(A, B, m)
        whole = ch.closed and hi - lo >= ch.n
        if whole or hi > lo and ch.length(lo, hi, cap=SAME_POINT) >= SAME_POINT:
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
    A = _Side(a)
    B = A if same else _Side(b)
    return _distinct(A, B, same, _search(A, B, same, within, nearest=False))


def _upper_bound(A: _Side, B: _Side) -> float:
    """The distance between the nearest two points where pieces start, one on
    each boundary: points of the curves, so the minimum is no farther."""
    pa = np.array([_point(A, p.chain, p.u0) for p in A.pieces])
    pb = np.array([_point(B, q.chain, q.u0) for q in B.pieces])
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
    A, B = _Side(a), _Side(b)
    within = _upper_bound(A, B)
    found = _distinct(A, B, False, _search(A, B, False, within + FLOAT_NOISE, nearest=True))
    if found:
        return found[0]
    ends = [(math.dist(p, q), p, q) for p in (e for s in a for e in s.endpoints())
            for q in (e for s in b for e in s.endpoints())]
    _, p, q = min(ends)
    return refine_gap(a, b, p, q)
