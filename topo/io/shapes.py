"""
topo/io/shapes.py
-----------------
`to_shapely`: topo's geometry as shapely objects, for whoever needs overlay,
buffer or WKT. An explicit conversion, like a format: the model exposes no
shapely types, this function builds them.
"""

from __future__ import annotations

from typing import Optional

from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.ops import unary_union

from ..core.geometry.measure import track_points
from ..core.geometry.shapely_polygons import build_polygon, curve_polygon, polygon_within
from ..core.primitives.mathseg import DEFAULT_TOLERANCE
from ..model import Cluster, OpenCurve


def to_shapely(item, *, tolerance: Optional[float] = None):
    """
    Convert topo geometry to a shapely object.

    - a closed curve (`Contour`, a `ClosedCurve` in `loose`, or anything
      with a closed ring of `segments`) → `Polygon`;
    - an `OpenCurve` → `LineString`;
    - a `Cluster` → its filled region by the even-odd rule of `area`: the
      outer with its depth-1 holes, every depth-2 island with its depth-3
      holes, and so on, minus the overlay voids → `Polygon`, or
      `MultiPolygon` when islands sit inside holes.

    `tolerance=None` gives the polygon the reading itself used (the same
    vertices topo's own containment tests see); a number rebuilds it from
    the `segments` within that tolerance. `ValueError` if the segments
    enclose no valid polygon, `TypeError` if `item` carries no geometry.
    """
    if isinstance(item, Cluster):
        return _cluster(item, tolerance)
    segments = getattr(item, "segments", None)
    if not segments:
        raise TypeError(f"to_shapely(): {type(item).__name__} has no `segments`")
    if isinstance(item, OpenCurve):
        return LineString(track_points(segments, tolerance=tolerance or DEFAULT_TOLERANCE))
    return _ring(item, tolerance)


def _ring(item, tolerance: Optional[float]) -> Polygon:
    polygon = curve_polygon(item) if tolerance is None else None
    if polygon is None:
        polygon = build_polygon(list(item.segments), tolerance or DEFAULT_TOLERANCE)
    if polygon is None:
        raise ValueError("to_shapely(): the segments do not enclose a valid polygon")
    return polygon


def _cluster(cluster: Cluster, tolerance: Optional[float]):
    """Even-odd on the hierarchy: every contour at even depth is a shell, its
    children at odd depth its holes. An overlay void is taken from every shell
    but the islands that lie in it."""
    contours = [cluster.outer] + list(cluster.inners)
    voids = [(curve_polygon(v), _ring(v, tolerance)) for v in cluster.overlay_voids]
    pieces = []
    for shell in contours:
        if shell.depth % 2:
            continue
        holes = [c for c in cluster.inners
                 if c.depth == shell.depth + 1 and (c.parent or cluster.outer) is shell]
        outline = _ring(shell, tolerance)
        piece = Polygon(outline.exterior.coords,
                        [_ring(h, tolerance).exterior.coords for h in holes])
        cuts = [ring for whole, ring in voids
                if shell is cluster.outer or whole is None
                or not polygon_within(curve_polygon(shell), whole)]
        pieces.append(piece.difference(unary_union(cuts)) if cuts else piece)
    filled = unary_union(pieces)
    if isinstance(filled, (Polygon, MultiPolygon)):
        return filled
    return MultiPolygon([g for g in getattr(filled, "geoms", []) if isinstance(g, Polygon)])
