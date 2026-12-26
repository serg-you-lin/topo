"""
topo/tools/rejoin.py
---------------------
The sides of the contours of a Result drawn in pieces, with a small step
between them, made one curve each. A repair of the sizes, not of the topology:
which side of a step is right is the caller's to say, so no reading does it and
the distance is always given.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import replace
from typing import Dict, List

from shapely import STRtree

from ..core.geometry.rejoin import RejoinedRing, rejoin_ring
from ..core.readings.network import drawn_step_warnings
from ..core.geometry.shapely_polygons import build_polygon, curve_polygon, polygon_within, with_polygon
from ..model.contour import Contour
from ..model.diagnostic import Diagnostic, plural
from ..model.result import Result


def rejoin_sides(result: Result, *, distance: float) -> Result:
    """
    A new `Result` where consecutive curves of one contour that nearly continue
    one another are one curve: a side drawn in two pieces with a step up to
    `distance` (mm) between them. Every primitive, lines with lines, arcs with
    arcs, and so on; pieces with different styles stay apart.

    The longest piece stays and the others go onto it, the line or the curve it
    lies on carried on over them; pieces of equal length give the middle one. The
    corners beside are recomputed: a side is trimmed or lengthened, a round
    tangent to the merged side slides along the next one and keeps its radius.
    No piece ends up farther than `distance` from where it was drawn.

    The pieces that continue one another are judged all together: if one of them
    is farther than `distance` from the one that stays, none is touched. So a
    curve written as short strokes and a staircase stay as drawn. At a step the
    side turns and comes back; where it only turns there is a corner, and it stays
    however small the angle, unless within `SAME_POINT`. A contour that
    would cross itself or another contour stays as drawn too.

    What was done is in `notes`: `sides-rejoined` (where, and how large the
    steps were) and `sides-left` (where a row stays as drawn).

    **Mutates** nothing. Only the contours of the clusters (`outer`, `inners`)
    change: `loose`, the texts and `cluster.overlay` are the same objects.

    Raises `ValueError` if `distance` is not a positive finite number.
    """
    if isinstance(distance, bool) or not isinstance(distance, numbers.Real):
        raise TypeError(f"distance must be a number in mm, got {type(distance).__name__}")
    if not (math.isfinite(distance) and distance > 0):
        raise ValueError(f"distance must be a finite number of mm, greater than zero; got {distance}")
    contours = [c for cluster in result.clusters for c in [cluster.outer, *cluster.inners]]
    rings = [rejoin_ring(c.segments, c.styles, distance) for c in contours]
    new = _apart(contours, rings)

    for old, contour in new.items():
        if contour.parent is not None:
            contour.parent = new.get(id(contour.parent), contour.parent)
    clusters = [replace(cluster, outer=new[id(cluster.outer)], inners=[new[id(c)] for c in cluster.inners])
                for cluster in result.clusters]
    out = replace(result, clusters=clusters, warnings=[w for w in result.warnings if getattr(w, "code", "") != "drawn-step"],
                  notes=result.notes + _notes(rings, distance))
    out.warnings += drawn_step_warnings(clusters, result.max_gap)
    return out


def _apart(contours: List[Contour], rings: List[RejoinedRing]) -> Dict[int, Contour]:
    """id of each contour -> its copy with the merged ring. A ring that would make
    the contour cross another it did not cross goes back to the drawn one, and
    its rows to `left`."""
    before = [curve_polygon(c) for c in contours]
    after = [build_polygon(r.segments) if r.rejoined else p for r, p in zip(rings, before)]
    tree = STRtree(before)
    for k, ring in enumerate(rings):
        if not ring.rejoined:
            continue
        near = [int(j) for j in tree.query(after[k].buffer(max(m.offset for m in ring.rejoined)))
                if j != k] if after[k] is not None else []
        if after[k] is None or any(_place(before[k], before[j]) != _place(after[k], after[j]) for j in near):
            after[k] = before[k]
            rings[k] = RejoinedRing(list(contours[k].segments), list(contours[k].styles), [], ring.rejoined + ring.left)
    return {id(c): with_polygon(replace(c, segments=r.segments, styles=r.styles), p)
            for c, r, p in zip(contours, rings, after)}


def _place(a, b) -> str:
    """Where `a` is with respect to `b`: in it, around it, beside it."""
    if a is None or b is None:
        return "none"
    if a.disjoint(b):
        return "beside"
    return "in" if polygon_within(a, b) else "around" if polygon_within(b, a) else "across"


def _notes(rings: List[RejoinedRing], distance: float) -> List[Diagnostic]:
    notes = []
    merged = sorted((m for r in rings for m in r.rejoined), key=lambda m: -m.offset)
    if merged:
        notes.append(Diagnostic(
            "sides-rejoined", f"{sum(m.count for m in merged)} pieces of sides rejoined in {len(merged)}",
            points=[m.at for m in merged],
            notes=[f"up to {merged[0].offset:.4f} mm from the curve that stays, distance {distance:g} mm"],
            level="note"))
    left = [m for r in rings for m in r.left]
    if left:
        notes.append(Diagnostic(
            "sides-left", f"{plural(len(left), 'row', 'rows')} of nearly aligned curves left as drawn",
            points=[m.at for m in left],
            notes=["the row turns without coming back or climbs beyond distance, or the merged curve would not meet what stands beside it"],
            level="note"))
    return notes
