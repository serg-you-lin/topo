"""
io/view_model.py
----------------
`to_view_model(result)` — serializes a `Result` into a **rendering-oriented**
JSON dictionary: coordinates of EVERY feature (outer, inner, a consumer's
overlay, loose curves) + role + colour, ready to draw.
Outside the stable 1.0: the viewer is `topo.experimental`.

It is the counterpart of `to_json` (which gives only facts, no coordinates).
An external front-end consumes it (a JS dashboard that renders with
SVG/Canvas). `to_svg` does not: it draws the primitives themselves.

Every curve travels as itself, never as points: `curves` is the list of an
entry's primitives, each with its `type`, its own numbers, and what a page needs
to draw it. A line, an arc, a circle and an ellipse are drawn from their numbers;
the others carry `beziers` too, exact or within the tolerance
(`topo.geometry.bezier_pieces`), because no drawing surface has them.

Coordinate system: the model's = the source file's (Y up). An SVG renderer
must flip Y (`to_svg` does).
"""

from __future__ import annotations

from ..precision import SAME_POINT
import math
from typing import TYPE_CHECKING, Mapping, Optional, Sequence, Union

from ..model import Result, RoleStyle, as_result, feature_closed, role_style
from ..model.overlay import _feature_contours
from ..model.role import ContourRole, feature_role, role_str as _role_str
from ..core.geometry.beziers import bezier_pieces
from ..core.geometry.rings import ring_bbox
from ..core.primitives.clothoid import ClothoidSeg
from ..core.primitives.conics import CircleSeg, EllipseSeg, HyperbolaSeg, ParabolaSeg
from ..core.primitives.involute import InvoluteSeg
from ..core.primitives.line import LineSeg
from ..core.primitives.spline import BSplineSeg

if TYPE_CHECKING:
    from ..core.primitives.mathseg import MathSeg
    from ..core.readings.network import Network
    from ..model import Cluster, Curve, Document, Edge


def _color(role, role_styles: Mapping[str, RoleStyle]) -> str:
    """CSS hex of a role: topo's palette with the caller's map on top
    (`role_style`) — only translated here."""
    r, g, b = role_style(role, role_styles=role_styles).color
    return f"#{r:02x}{g:02x}{b:02x}"


def _decimals(tolerance: float) -> int:
    """How many decimals a coordinate needs: rounding moves it by at most a tenth of `tolerance`."""
    if not tolerance > 0:
        raise ValueError(f"tolerance must be positive, got {tolerance}")
    return max(0, 1 + math.ceil(round(-math.log10(tolerance), 6)))


def _curve_entry(segment, tolerance: float) -> dict:
    """A line, an arc, a circle or an ellipse with the words of `load_geometry` (an arc's
    angles in degrees), a spline by its Béziers, the other kinds with their own fields. Lengths are rounded,
    the numbers without a unit are not."""
    decimals = _decimals(tolerance)

    def at(p) -> list:
        return [round(p[0], decimals), round(p[1], decimals)]

    if isinstance(segment, LineSeg):
        return {"type": "line", "start": at(segment.start), "end": at(segment.end)}
    if isinstance(segment, CircleSeg):
        entry = {"type": "circle", "center": at(segment.center), "radius": round(segment.radius, decimals)}
        if not segment.full:
            entry.update(type="arc", start_angle=math.degrees(segment.start_angle),
                         end_angle=math.degrees(segment.end_angle), ccw=segment.ccw)
        return entry
    span = {} if isinstance(segment, BSplineSeg) else {"start_param": segment.start_param, "end_param": segment.end_param}
    if isinstance(segment, EllipseSeg):
        return {"type": "ellipse", "center": at(segment.center), "major_axis": at(segment.major_axis),
                "ratio": segment.ratio, **span, "ccw": segment.ccw}
    if isinstance(segment, BSplineSeg):
        # its points and knots beside the Béziers would be the same curve twice
        entry = {"type": "spline", "degree": segment.degree, "control_point_count": len(segment.control_points),
                 "rational": segment.algebra == "rational"}
    elif isinstance(segment, ParabolaSeg):
        entry = {"type": "parabola", "vertex": at(segment.vertex), "focus": at(segment.focus)}
    elif isinstance(segment, HyperbolaSeg):
        entry = {"type": "hyperbola", "center": at(segment.center), "major_axis": at(segment.major_axis), "ratio": segment.ratio}
    elif isinstance(segment, ClothoidSeg):
        entry = {"type": "clothoid", "origin": at(segment.origin), "angle": segment.angle, "a": segment.a, "left": segment.left}
    elif isinstance(segment, InvoluteSeg):
        entry = {"type": "involute", "center": at(segment.center), "angle": segment.angle,
                 "base_radius": segment.base_radius, "left": segment.left}
    else:
        entry = {"type": "formula", "x": segment.x, "y": segment.y, "params": dict(segment.params), "affine": list(segment.affine)}
    fit = tolerance - math.sqrt(0.5) * 10.0 ** -decimals        # the rounding has its share
    return {**entry, **span, "beziers": [[at(p) for p in piece] for piece in bezier_pieces(segment, tolerance=fit)]}


def _contour_entry(curve, tolerance: float, role_styles: Mapping[str, RoleStyle], *, item=None) -> dict:
    """`item`: the overlay element the curve belongs to, if any."""
    role = feature_role(curve, getattr(item, "role", None)) or ContourRole.UNKNOWN
    return {"role": _role_str(role), "color": _color(role, role_styles),
            "curves": [_curve_entry(s, tolerance) for s in getattr(curve, "segments", None) or []],
            "closed": feature_closed(curve, item)}


def _scalar_fields(item) -> dict:
    """The scalars, texts and points of an overlay element's `to_dict()`, if it has one."""
    out = {}
    if callable(getattr(item, "to_dict", None)):
        for key, value in item.to_dict().items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                out[key] = value
            elif isinstance(value, (tuple, list)) and all(isinstance(v, (int, float)) for v in value):
                out[key] = [round(v, 4) for v in value]
    return out


def _feature_entries(item, tolerance: float, role_styles: Mapping[str, RoleStyle]) -> list:
    """An overlay element → one entry per contour, plus the scalar fields of its
    `to_dict()` if it has one."""
    extra = _scalar_fields(item)
    return [{**extra, **_contour_entry(contour, tolerance, role_styles, item=item)} for contour in _feature_contours(item)]


def _features(cluster, tolerance: float, role_styles: Mapping[str, RoleStyle]) -> dict:
    """`cluster.overlay` by name → list of drawable entries."""
    if cluster.overlay is None:
        return {}
    return {
        name: [e for item in items for e in _feature_entries(item, tolerance, role_styles)]
        for name, items in cluster.overlay.items()
    }


def _text_entry(text) -> dict:
    return {
        "position":    [round(text.position[0], 4), round(text.position[1], 4)],
        "halign":      text.halign,
        "valign":      text.valign,
        "text":        text.text,
        "height":      text.height or 2.5,
        "rotation":    text.rotation or 0.0,
    }


def _bbox_of(clusters, curves=()) -> Optional[list]:
    boxes = [p.outer.bbox for p in clusters if p.outer is not None and p.outer.segments]
    boxes += [ring_bbox(c.segments) for c in curves if c.segments]
    if not boxes:
        return None
    return [
        round(min(b[0] for b in boxes), 4),
        round(min(b[1] for b in boxes), 4),
        round(max(b[2] for b in boxes), 4),
        round(max(b[3] for b in boxes), 4),
    ]


def to_view_model(
    result: Union[Result, Document, Network, Cluster, Curve, Edge, MathSeg, Sequence],
    tolerance: float = SAME_POINT,
    include_loose: bool = True,
    include_texts: bool = True,
    role_styles: Optional[Mapping[str, RoleStyle]] = None,
) -> dict:
    """`Result` → JSON-ready dictionary with the geometry of every feature.

    Args:
        result:              the `Result` to serialize, or bare geometry, with no
                             reading in between: a `Document`, the `Network` of
                             `heal()`, primitives, edges, curves, a `Cluster`
                             (`topo.model.as_result`). It comes out in `loose`,
                             and `bbox` is the box of all of it.
        tolerance:           how far a drawn curve may be from topo's, rounding
                             included: it sets the decimals (4 at 0.001) and the
                             `beziers` of the curves no page can draw.
        include_loose:       include `result.loose`.
        include_texts: include `result.texts`.
        role_styles:         the caller's `{role: RoleStyle}`, on top of topo's
                             palette: it reads its colour.

    It does not mutate `result`. It does not raise on an invalid `result` — it
    returns the dictionary anyway with `is_valid=False` and the parts that exist
    (useful for debugging a file that does not heal)."""
    role_styles = dict(role_styles or {})
    bare = not isinstance(result, Result)
    result = as_result(result)
    parts_out = []
    for cluster in result.clusters:
        parts_out.append({
            "label":  cluster.label,
            "bbox":   list(cluster.bbox),
            "area":   round(cluster.area, 4),
            "outer":  _contour_entry(cluster.outer, tolerance, role_styles),
            "inners": [_contour_entry(i, tolerance, role_styles) for i in cluster.inners],
            # a consumer's overlay, by name
            "features": _features(cluster, tolerance, role_styles),
            "summary": cluster.summary,
        })

    vm = {
        "source_file": result.source_file,
        "is_valid":    result.is_valid,
        "cluster_count":  len(result.clusters),
        "bbox":        _bbox_of(result.clusters, result.loose if bare and include_loose else ()),
        "warnings":    list(result.warnings),
        "errors":      list(result.errors),
        "clusters":       parts_out,
        "palette":     _palette_dict(role_styles),
    }
    if include_loose:
        vm["loose"] = [_contour_entry(t, tolerance, role_styles) for t in result.loose]
    if include_texts:
        vm["texts"] = [_text_entry(t) for t in result.texts]
    return vm


def _palette_dict(role_styles: Mapping[str, RoleStyle]) -> dict:
    """role (string) → hex colour, for a renderer's legend: the three engine roles
    and every role to which the caller gives a colour."""
    engine = [r.value for r in ContourRole]
    roles = engine + [r for r in role_styles if r not in engine]
    return {role: _color(role, role_styles) for role in roles}
