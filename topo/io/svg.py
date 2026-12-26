"""
io/svg.py
---------
`to_svg(result)` — SVG renderer of the topo model.
Outside the stable 1.0: the viewer is `topo.experimental`.

SVG **output only**: a visual representation of the `Result`, for a UI, a
report, a quick preview, or a machine that imports SVG. Every curve is written
as a curve, never as a polyline: lines, circles, arcs, ellipses, parabolas and
splines of degree up to 3 without weights as SVG's own, the same curve; the
others as cubic Béziers within `tolerance` (`topo.geometry.bezier_pieces`).

One colour per role: topo's palette, with the caller's `role_styles` on top.
Y is flipped (the model has Y up, SVG down).
"""

from __future__ import annotations

from ..precision import FLOAT_NOISE, SAME_POINT
import html
import math
from typing import TYPE_CHECKING, Mapping, NamedTuple, Optional, Sequence, Tuple, Union

from ..core.geometry.beziers import bezier_pieces
from ..core.geometry.rings import ring_bbox
from ..core.primitives.conics import EllipseSeg, is_full_circle
from ..model import Result, RoleStyle, as_result, feature_closed
from ..model.overlay import _feature_contours
from ..model.role import ContourRole, feature_role
from .view_model import _color, _scalar_fields, _text_entry

if TYPE_CHECKING:
    from ..core.primitives.mathseg import MathSeg
    from ..core.readings.network import Network
    from ..model import Cluster, Curve, Document, Edge


# Mean width of a sans-serif glyph, in text heights: it only sizes the frame
_GLYPH_WIDTH = 0.6


class _Pen:
    """The numbers of an image drawn within `tolerance`: a coordinate moves by at most
    a twentieth of it when written, and the curves get the rest."""

    def __init__(self, tolerance: float):
        if not tolerance > 0:
            raise ValueError(f"to_svg(): tolerance must be positive, got {tolerance}")
        self.decimals = max(0, 1 + math.ceil(round(-math.log10(tolerance), 6)))
        self.curve_tolerance = tolerance - math.sqrt(0.5) * 10.0 ** -self.decimals

    def number(self, value: float, more: int = 0) -> str:
        text = f"{value:.{self.decimals + more}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return "0" if text == "-0" else text

    def path(self, segments: Sequence, closed: bool) -> str:
        """The `d` of a `<path>`: one stroke per run of segments head to tail."""
        # a thin ellipse is a circle seen through a map that magnifies the rounding
        more = max((math.ceil(abs(math.log10(s.ratio))) for s in segments if isinstance(s, EllipseSeg)), default=0)

        def at(*points) -> str:
            return " ".join(f"{self.number(x, more)} {self.number(y, more)}" for x, y in points)

        out, first, last, runs = [], None, None, 0
        for segment in segments:
            start, end = segment.endpoints()
            if last is None or math.dist(last, start) > FLOAT_NOISE:
                # a jump stays a jump: a side over it would be a line topo does not have
                out.append("M" + at(start))
                first, runs = start, runs + 1
            if isinstance(segment, EllipseSeg):
                a = math.hypot(*segment.major_axis)
                turn = f"{math.degrees(math.atan2(segment.major_axis[1], segment.major_axis[0])):.9g}"
                radii = f"{self.number(a, more)} {self.number(a * segment.ratio, more)} {turn} 0 {int(segment.ccw)} "
                out += ["A" + radii + at(p) for p in _quarter_ends(segment)]
            else:
                out += ["_LQC"[len(piece) - 1] + at(*piece[1:])
                        for piece in bezier_pieces(segment, tolerance=self.curve_tolerance)]
            last = end
        if closed and runs == 1 and math.dist(last, first) <= FLOAT_NOISE:
            out.append("Z")
        return "".join(out)


def _quarter_ends(segment: EllipseSeg) -> list:
    """Where the arcs of `segment` end, cut at the ends of the two axes. SVG gives an
    arc by its ends and finds the centre: on more than a quarter turn the rounding
    of the ends would move it (near half a turn, by the root of the rounding)."""
    sweep = segment.t_range[1]
    way = 1.0 if segment.ccw else -1.0
    quarter = math.pi / 2
    radius = math.hypot(*segment.major_axis) * max(1.0, segment.ratio)
    first = quarter - (way * segment.start_param) % quarter
    cuts = [first + k * quarter for k in range(5)]
    return [segment.point_at(t) for t in cuts if FLOAT_NOISE < t * radius and (sweep - t) * radius > FLOAT_NOISE] \
        + [segment.endpoints()[1]]


class _Stroke(NamedTuple):
    """One curve to draw: its primitives, or the circle its overlay element declares."""
    segments: list
    closed: bool
    color: str
    circle: Optional[Tuple[Tuple[float, float], float]] = None      # (centre, radius)

    def bbox(self) -> Tuple[float, float, float, float]:
        if self.circle:
            (x, y), r = self.circle
            return x - r, y - r, x + r, y + r
        return ring_bbox(self.segments)

    def svg(self, pen: _Pen, stroke_width: float) -> str:
        look = f'fill="none" stroke="{self.color}" stroke-width="{stroke_width:.4f}"'
        circle = self.circle
        if circle is None and len(self.segments) == 1 and is_full_circle(self.segments[0]):
            circle = self.segments[0].center, self.segments[0].radius
        if circle:
            (x, y), r = circle
            return f'<circle cx="{pen.number(x)}" cy="{pen.number(y)}" r="{pen.number(r)}" {look}/>'
        return f'<path d="{pen.path(self.segments, self.closed)}" {look}/>'


def _curve_stroke(curve, role_styles: Mapping[str, RoleStyle]) -> _Stroke:
    segments = list(getattr(curve, "segments", None) or [])
    return _Stroke(segments, feature_closed(curve, curve), _color(getattr(curve, "role", ContourRole.UNKNOWN), role_styles))


def _overlay_strokes(item, role_styles: Mapping[str, RoleStyle], true_circles: bool) -> list:
    facts = _scalar_fields(item)
    circle = None
    if true_circles and (facts.get("diameter") or 0) > 0 and facts.get("center"):
        circle = tuple(facts["center"]), facts["diameter"] / 2.0
    return [_Stroke(list(getattr(contour, "segments", None) or []), feature_closed(contour, item),
                    _color(feature_role(contour, getattr(item, "role", None)) or ContourRole.UNKNOWN, role_styles), circle)
            for contour in _feature_contours(item)]


def to_svg(
    result: Union[Result, Document, Network, Cluster, Curve, Edge, MathSeg, Sequence],
    tolerance: float = SAME_POINT,
    include_loose: bool = True,
    include_texts: bool = True,
    padding: float = 0.03,
    background: Optional[str] = "#1e1e1e",
    true_circles: bool = True,
    stroke_width: Optional[float] = None,
    size: Optional[str] = None,
    units: Optional[str] = None,
    allow_invalid: bool = True,
    role_styles: Optional[Mapping[str, RoleStyle]] = None,
) -> str:
    """`Result` → complete SVG string (`<svg>…</svg>`). Bare geometry too, with no
    reading in between: a `Document`, the `Network` of `heal()`, primitives,
    edges, curves, a `Cluster`, or a list of the last four.

    Args:
        tolerance:           how far a drawn curve may be from topo's, the
                             rounding of the coordinates included: it sets how
                             many decimals are written (4 at 0.001).
        include_loose:       also draw `result.loose` (red).
        include_texts: draw the source's texts.
        padding:             margin around the image, fraction of the bbox side.
        background:          background colour (`None` = transparent).
        true_circles:        draw an overlay element that declares `center` and
                             `diameter` in its `to_dict()` as that circle;
                             `False` draws its own segments. A circle of topo is
                             a `<circle>` either way.
        stroke_width:        line width in the units of the input; `None` = auto
                             (bbox diagonal / 400).
        size:                `width`/`height` attributes of the `<svg>`. `None`
                             (default) OMITS them: the SVG scales to fill the
                             container (or the browser window) — it is vector,
                             zoom as much as you like. Pass a string like `"800"`
                             to fix the width in px (the height follows the
                             `viewBox` ratio).
        units:               `"mm"` → SVG **in real scale** for a 1:1 CAM/laser
                             import (`width="…mm" height="…mm"`, padding and
                             background forced to 0/None). Ignores `size` and
                             `padding`. `None` = SVG for viewing.
        role_styles:         the caller's `{role: RoleStyle}`: the colour of
                             every role, as in every exporter.

    An invalid `result` is drawn anyway (empty or with `loose` only);
    `allow_invalid=False` → `ValueError`, for whoever delivers to a machine (same
    contract as every exporter)."""
    result = as_result(result)
    if not allow_invalid and not result.is_valid:
        raise ValueError("to_svg(): the Result is not valid, no output. " + " ".join(result.errors))
    pen = _Pen(tolerance)
    role_styles = dict(role_styles or {})
    cam = units == "mm"
    if cam:
        padding = 0.0
        background = None
    groups = []
    for i, cluster in enumerate(result.clusters):
        strokes = [_curve_stroke(contour, role_styles) for contour in (cluster.outer, *cluster.inners)]
        for _, items in (cluster.overlay.items() if cluster.overlay is not None else ()):
            strokes += [s for item in items for s in _overlay_strokes(item, role_styles, true_circles)]
        groups.append((str(cluster.label or i), [s for s in strokes if s.segments or s.circle]))
    loose = [_curve_stroke(curve, role_styles) for curve in result.loose if curve.segments] if include_loose else []
    texts = [_text_entry(text) for text in result.texts] if include_texts else []

    bbox = _drawn_bbox([s for _, strokes in groups for s in strokes] + loose, texts)
    if bbox is None:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'

    minx, miny, maxx, maxy = bbox
    w = max(maxx - minx, 1e-6)
    h = max(maxy - miny, 1e-6)
    pad = max(w, h) * padding
    vminx, vminy = minx - pad, miny - pad
    vw, vh = w + 2 * pad, h + 2 * pad
    sw = stroke_width if stroke_width is not None else (w * w + h * h) ** 0.5 / 400.0

    if cam:
        dims = f' width="{vw:.4f}mm" height="{vh:.4f}mm"'
    elif size is None:
        dims = ""
    else:
        wpx = float(size)
        dims = f' width="{wpx:.0f}" height="{wpx * vh / vw:.0f}"'
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vminx:.4f} {vminy:.4f} '
        f'{vw:.4f} {vh:.4f}"{dims} preserveAspectRatio="xMidYMid meet">'
    ]
    if background:
        out.append(f'<rect x="{vminx:.4f}" y="{vminy:.4f}" width="{vw:.4f}" '
                   f'height="{vh:.4f}" fill="{background}"/>')

    # Y-flip: (x, y) → (x, miny+maxy - y), stays inside [miny, maxy]
    flip = miny + maxy
    out.append(f'<g transform="matrix(1 0 0 -1 0 {flip:.4f})" '
               f'stroke-linejoin="round" stroke-linecap="round">')

    for label, strokes in groups:
        out.append(f'<g data-cluster="{html.escape(label)}">')
        out += [stroke.svg(pen, sw) for stroke in strokes]
        out.append("</g>")
    out += [stroke.svg(pen, sw) for stroke in loose]

    out.append("</g>")  # end flipped group

    # Texts: outside the flipped group (otherwise they would be mirrored)
    for ann in texts:
        txt = (ann.get("text") or "").strip()
        if not txt:
            continue
        x, y = ann["position"]
        fy = flip - y
        size = ann.get("height") or 2.5
        rot = ann.get("rotation") or 0.0
        transform = f' transform="rotate({-rot:.2f} {x:.4f} {fy:.4f})"' if rot else ""
        out.append(
            f'<text x="{x:.4f}" y="{fy:.4f}" font-size="{size:.4f}" '
            f'fill="#c8c8c8" font-family="sans-serif"{transform}>{html.escape(txt)}</text>'
        )

    out.append("</svg>")
    return "\n".join(out)


def save_svg(result: Union[Result, Document, Network, Cluster, Curve, Edge, MathSeg, Sequence], path: str, **kwargs) -> None:
    """Write `to_svg(result, **kwargs)` to a file."""
    with open(path, "w", encoding="utf-8") as f:
        f.write(to_svg(result, **kwargs))


def _drawn_bbox(strokes: Sequence[_Stroke], texts: Sequence[dict]) -> Optional[list]:
    """The box of all that is drawn: every curve and every text. How wide a text
    comes out depends on the viewer's font: estimated."""
    boxes = [stroke.bbox() for stroke in strokes]
    xs = [x for box in boxes for x in box[::2]]
    ys = [y for box in boxes for y in box[1::2]]
    for t in texts:
        if t["text"].strip():
            (x, y), height = t["position"], t["height"]
            c, s = math.cos(math.radians(t["rotation"])), math.sin(math.radians(t["rotation"]))
            width = _GLYPH_WIDTH * height * len(t["text"].strip())
            for u, v in ((0, 0), (width, 0), (width, height), (0, height)):
                xs.append(x + u * c - v * s); ys.append(y + u * s + v * c)

    if not xs:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]
