"""
topo/core/geometry/beziers.py
------------------------------
Any primitive as polynomial Bézier curves of degree 1 to 3, the curves every
drawing surface has: exact where the primitive is one, within a tolerance
elsewhere, by proof.

An approximated piece is the cubic with the same ends and the same derivatives
there (Hermite), halved until its error is proved small:

- a spline that is rational or of degree over 3 (a hyperbola is one): the
  difference between the two curves, times the weight, is a polynomial, and no
  polynomial exceeds its largest Bernstein coefficient;
- the others: the error is at most h⁴/384 · max|P⁗| over a piece of length h.
  |P⁗| is known in closed form for an ellipse and a clothoid, and enclosed by
  interval arithmetic for a formula.

Pure: primitives only, no format.
"""

from __future__ import annotations

import ast
import copy
import math
from typing import Callable, List, Optional, Sequence, Tuple

from ...precision import FLOAT_NOISE, SAME_POINT
from ..primitives.clothoid import ClothoidSeg
from ..primitives.conics import EllipseSeg, HyperbolaSeg, ParabolaSeg
from ..primitives.formula import _MAX_DEPTH, FormulaSeg, _diff, _enclose, _Substitute
from ..primitives.line import LineSeg
from ..primitives.mathseg import MathSeg
from ..primitives.spline import BSplineSeg, _halves

Point = Tuple[float, float]
Bezier = List[Point]


def bezier_pieces(segment: MathSeg, *, tolerance: float = SAME_POINT) -> List[Bezier]:
    """
    `segment` as Bézier curves head to tail, each the list of its control
    points: 2 a line, 3 a quadratic, 4 a cubic, never weights. Exact for a
    line, a parabola and a spline of degree up to 3 without weights (one piece
    per knot span); every other curve comes as cubics within `tolerance` of it,
    tangent to it where they meet. The first point and the last are the ends of
    the segment. A spline whose knots do not define it gives the lines of its
    polygon. Raises `ValueError` if `tolerance` is not positive.
    """
    if not tolerance > 0:
        raise ValueError(f"bezier_pieces(): tolerance must be positive, got {tolerance}")
    if isinstance(segment, LineSeg):
        return [[segment.start, segment.end]]
    if isinstance(segment, (ParabolaSeg, HyperbolaSeg)):
        segment = segment.to_bspline()
    if isinstance(segment, BSplineSeg):
        return _of_spline(segment, tolerance)
    if isinstance(segment, EllipseSeg):
        a = math.hypot(*segment.major_axis) * max(1.0, segment.ratio)
        return _hermite(segment, lambda t0, t1: a, tolerance)
    if isinstance(segment, ClothoidSeg):
        return _hermite(segment, _clothoid_bound(segment), tolerance)
    if isinstance(segment, FormulaSeg):
        return _hermite(segment, _formula_bound(segment), tolerance, segment._box)
    raise TypeError(f"bezier_pieces(): not a primitive: {type(segment).__name__}")


# --- Splines ---

def _of_spline(spline: BSplineSeg, tolerance: float) -> List[Bezier]:
    if not spline._defined():
        pts = spline.discretize(tolerance=tolerance)
        return [[a, b] for a, b in zip(pts, pts[1:])]
    pieces = [c for _, _, c in spline._pieces()]
    if spline.degree <= 3 and spline.algebra == "polynomial":
        out = [[_flat(q) for q in c] for c in pieces]
    else:
        out = []
        stack = pieces[::-1]
        while stack:
            c = stack.pop()
            cubic = _tangent_cubic(c)
            if _size([_flat(q) for q in c]) <= max(tolerance, FLOAT_NOISE) or _strays(c, cubic) <= tolerance:
                out.append(cubic)
            else:
                stack.extend(reversed(_halves(c)))
    out[0][0], out[-1][-1] = spline.endpoints()
    return out


def _flat(q: tuple) -> Point:
    return q[0] / q[2], q[1] / q[2]


def _size(points: Sequence[Point]) -> float:
    """Diagonal of the box of the points."""
    xs, ys = zip(*points)
    return math.hypot(max(xs) - min(xs), max(ys) - min(ys))


def _tangent_cubic(c: Sequence[tuple]) -> Bezier:
    """The cubic with the ends of the homogeneous Bézier `c` and its derivatives there."""
    p = len(c) - 1
    a, b, near_a, near_b = _flat(c[0]), _flat(c[-1]), _flat(c[1]), _flat(c[-2])
    ka, kb = p * c[1][2] / (3 * c[0][2]), p * c[-2][2] / (3 * c[-1][2])
    return [a, (a[0] + ka * (near_a[0] - a[0]), a[1] + ka * (near_a[1] - a[1])),
            (b[0] + kb * (near_b[0] - b[0]), b[1] + kb * (near_b[1] - b[1])), b]


def _strays(c: Sequence[tuple], cubic: Bezier) -> float:
    """No point of `cubic` is farther than this from the point of `c` at the same
    parameter: (cubic · w − A) in the Bernstein basis of degree p + 3, over the
    smallest weight."""
    p = len(c) - 1
    ox, oy = cubic[0]       # around the start: far from the origin the difference loses its digits
    far = 0.0
    for k in range(p + 4):
        dx = dy = 0.0
        for i in range(max(0, k - p), min(3, k) + 1):
            x, y, w = c[k - i]
            share = math.comb(3, i) * math.comb(p, k - i)
            dx += share * ((cubic[i][0] - ox) * w - (x - ox * w))
            dy += share * ((cubic[i][1] - oy) * w - (y - oy * w))
        far = max(far, math.hypot(dx, dy) / math.comb(p + 3, k))
    return far / min(w for _, _, w in c)


# --- Curves given by point and derivative ---

def _hermite(segment, bound: Callable[[float, float], float], tolerance: float,
             box: Optional[Callable[[float, float], List[Point]]] = None) -> List[Bezier]:
    """Cubics on equal halvings of the parameter; `bound(t0, t1)` is at least
    |P⁗| there. Where a formula has no bound (the root of zero) the piece is
    halved until its whole `box` is within `tolerance`: then its chord is too."""
    t0, t1 = segment.t_range
    start, end = segment.endpoints()
    out: List[Bezier] = []
    stack = [(t0, t1, start, end, 0)]
    while stack:
        a, b, pa, pb, depth = stack.pop()
        h = b - a
        if h ** 4 / 384 * bound(a, b) <= tolerance:
            da, db = segment.derivative_at(a), segment.derivative_at(b)
            out.append([pa, (pa[0] + h / 3 * da[0], pa[1] + h / 3 * da[1]),
                        (pb[0] - h / 3 * db[0], pb[1] - h / 3 * db[1]), pb])
            continue
        corners = box(a, b) if box else []
        if depth >= _MAX_DEPTH or (corners and _size(corners) <= tolerance):
            out.append([pa, pb])
            continue
        m = (a + b) / 2
        pm = segment.point_at(m)
        stack += [(m, b, pm, pb, depth + 1), (a, m, pa, pm, depth + 1)]
    return out


def _clothoid_bound(segment: ClothoidSeg) -> Callable[[float, float], float]:
    """P' = e^{iθ} with θ' = κ and κ' = σ constant, so P⁗ = −(3κσ + iκ³)·e^{iθ}: it grows with |κ|."""
    sigma = 1 / (segment.a * segment.a)

    def bound(t0: float, t1: float) -> float:
        k = max(abs(segment.curvature_at(t0)), abs(segment.curvature_at(t1)))
        return math.hypot(3 * k * sigma, k ** 3)
    return bound


def _formula_bound(segment: FormulaSeg) -> Callable[[float, float], float]:
    trees = []
    params = _Substitute({k: ast.Constant(v) for k, v in segment.params})
    for tree in segment._trees:
        tree = params.visit(copy.deepcopy(tree))
        for _ in range(4):
            tree = _folded(_diff(tree))
        trees.append(tree)
    steps = _Steps()
    x, y = (steps.name(tree) for tree in trees)

    def bound(t0: float, t1: float) -> float:
        s = sorted(segment.start_param + segment._sign() * t for t in (t0, t1))
        env = {"t": tuple(s)}
        for name, step in steps.program:
            env[name] = _enclose(step, env)
        (xa, xb), (ya, yb) = _enclose(x, env), _enclose(y, env)
        if not all(map(math.isfinite, (xa, xb, ya, yb))):
            return math.inf
        return max(math.hypot(*segment._map((a, b), translate=False)) for a in (xa, xb) for b in (ya, yb))
    return bound


class _Steps:
    """A formula's tree as a list of single operations, equal subtrees once: a
    fourth derivative repeats the same few hundreds of times."""

    def __init__(self):
        self.program: List[Tuple[str, ast.expr]] = []       # (name, operation on earlier names)
        self._names: dict = {}

    def name(self, node: ast.expr) -> ast.expr:
        """The variable (or number) that holds the value of `node`."""
        if isinstance(node, (ast.Name, ast.Constant)):
            return node
        if isinstance(node, ast.UnaryOp):
            step = ast.UnaryOp(node.op, self.name(node.operand))
        elif isinstance(node, ast.Call):
            step = ast.Call(node.func, [self.name(node.args[0])], [])
        else:
            step = ast.BinOp(self.name(node.left), node.op, self.name(node.right))
        key = ast.dump(step)
        if key not in self._names:
            # no parameter of a formula can have this name: it is not an identifier
            self._names[key] = ast.Name(f"#{len(self.program)}", ast.Load())
            self.program.append((self._names[key].id, step))
        return self._names[key]


def _folded(node: ast.expr) -> ast.expr:
    """The same formula with the numbers a derivative leaves worked out: constant sums and
    products, sums with 0, products by 0 and 1, powers of 0 and 1. A power whose
    factor has become 0 would otherwise have no bound at the zero of its base."""
    if isinstance(node, ast.UnaryOp):
        inner = _folded(node.operand)
        return inner if _is(inner, 0) else ast.UnaryOp(node.op, inner)
    if isinstance(node, ast.Call):
        return ast.Call(node.func, [_folded(node.args[0])], [])
    if not isinstance(node, ast.BinOp):
        return node
    a, b = _folded(node.left), _folded(node.right)
    if isinstance(a, ast.Constant) and isinstance(b, ast.Constant):
        if isinstance(node.op, ast.Mult):
            return ast.Constant(a.value * b.value)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            return ast.Constant(a.value + b.value if isinstance(node.op, ast.Add) else a.value - b.value)
    if isinstance(node.op, ast.Mult):
        if _is(a, 0) or _is(b, 0):
            return ast.Constant(0)
        if _is(a, 1) or _is(b, 1):
            return b if _is(a, 1) else a
    elif isinstance(node.op, (ast.Add, ast.Sub)) and _is(b, 0):
        return a
    elif isinstance(node.op, ast.Add) and _is(a, 0):
        return b
    elif isinstance(node.op, ast.Div) and _is(a, 0):
        return a
    elif isinstance(node.op, ast.Pow) and (_is(b, 0) or _is(b, 1)):
        return ast.Constant(1) if _is(b, 0) else a
    return ast.BinOp(a, node.op, b)


def _is(node: ast.expr, value: float) -> bool:
    return isinstance(node, ast.Constant) and node.value == value
