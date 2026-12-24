"""
topo/core/primitives/involute.py
--------------------------------
`InvoluteSeg`: the involute of a circle, the path of the end of a string
unwound from it. It is a formula curve whose formula is fixed, as a circle is
an ellipse with equal semi-axes: whatever holds for a `FormulaSeg` holds here,
and the base circle, the length and the curvature are read in closed form.
"""

from __future__ import annotations

import math

from .formula import FormulaSeg
from .mathseg import Point, _plain, _real

_X, _Y = "r*(cos(t) + t*sin(t))", "r*(sin(t) - t*cos(t))"


class InvoluteSeg(FormulaSeg):
    """
    A piece of the involute of the circle (`center`, `base_radius`). `s` is
    the unwinding angle in radians, from `start_param` to `end_param` (either
    way round): at 0 the curve is on the circle, at `angle` (radians), where it
    has a cusp; negative it is on the other branch. For growing s it turns
    counter-clockwise when `left`. At s it is base_radius·sqrt(1 + s²) from the
    centre. `t` is the unwinding angle walked from the start, t in
    [0, |end_param − start_param|].
    """

    def __init__(self, center: Point, angle: float, base_radius: float, start_param: float, end_param: float, *,
                 left: bool = True):
        center, angle, base_radius = _plain(center), _real(angle), _real(base_radius)
        if not base_radius > 0:
            raise ValueError(f"the base radius must be positive, got {base_radius}")
        c, s = math.cos(angle), math.sin(angle)
        side = 1.0 if left else -1.0
        super().__init__(_X, _Y, start_param, end_param, params={"r": base_radius},
                         affine=(c, -side * s, s, side * c, *center))

    @property
    def center(self) -> Point:
        return self.affine[4], self.affine[5]

    @property
    def angle(self) -> float:
        return math.atan2(self.affine[2], self.affine[0])

    @property
    def base_radius(self) -> float:
        return self.params[0][1]

    @property
    def left(self) -> bool:
        a, b, c, d, _, _ = self.affine
        return a * d - b * c > 0

    def __repr__(self) -> str:
        return (f"InvoluteSeg(center={self.center!r}, angle={self.angle!r}, base_radius={self.base_radius!r}, "
                f"start_param={self.start_param!r}, end_param={self.end_param!r}, left={self.left!r})")

    def _length(self) -> float:
        """|P'(s)| = r·|s|, so the length from 0 to s is r·s² / 2."""
        s0, s1 = self.start_param, self.end_param
        return self.base_radius / 2 * abs(s1 * abs(s1) - s0 * abs(s0))

    def curvature_at(self, t: float) -> float:
        """Signed curvature at `t`, positive turning left as walked: the radius
        is the string unwound, base_radius·|s|. Infinite at the cusp, s = 0."""
        s = self.start_param + self._sign() * t
        turn = self._sign() * (1.0 if self.left else -1.0)
        return turn / (self.base_radius * abs(s)) if s else math.copysign(math.inf, turn)

    def _over(self, start_param: float, end_param: float) -> "InvoluteSeg":
        return InvoluteSeg(self.center, self.angle, self.base_radius, start_param, end_param, left=self.left)

    def _moved(self, a: float, b: float, c: float, d: float, e: float, f: float) -> "InvoluteSeg":
        """Every motion is a similarity: the circle stays a circle, `scaled` included."""
        (x, y), (ux, uy) = self.center, (self.affine[0], self.affine[2])
        return InvoluteSeg((a * x + b * y + e, c * x + d * y + f), math.atan2(c * ux + d * uy, a * ux + b * uy),
                           self.base_radius * math.hypot(a, c), self.start_param, self.end_param,
                           left=self.left == (a * d - b * c > 0))

    def reversed(self) -> "InvoluteSeg":
        return self._over(self.end_param, self.start_param)
