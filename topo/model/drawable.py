"""
topo/model/drawable.py
----------------------
What a renderer draws, whatever the caller has in hand: `as_result` turns bare
geometry into a `Result` with everything in `loose`. One conversion for every
renderer, so all of them take the same things.
"""

from __future__ import annotations

from typing import List

from .cluster import Cluster
from .curve import Curve, OpenCurve
from .document import Document
from .result import Result
from .role import ContourRole
from ..core.primitives.mathseg import MathSeg


def as_result(item) -> Result:
    """
    `item` as the `Result` a renderer draws. A `Result` is returned as it is.
    Anything else has not been read, and nothing is read here: no node, no
    contour, no hierarchy.

    - a `Document`: every edge a curve in `loose`, with its role and its style,
      and its texts;
    - a `Network` (what `heal()` returns): the repaired edges and those it set aside,
      each a curve in `loose`, its texts, and its errors if it has any;
    - a primitive, an `Edge`, a curve (`Contour`, `ClosedCurve`, `OpenCurve`), or
      a list of these, lists inside it included: each a curve in `loose`, a bare
      primitive with role `unknown`;
    - a `Cluster`, alone or in the list: in `clusters`.

    The result has no `reading`, and only a `Network` can make it invalid. The curves are the caller's own, not copies. Raises
    `TypeError` for anything else.
    """
    if isinstance(item, Result):
        return item
    if isinstance(item, Document):
        return Result([], source_file=item.source_path, source_format=item.source_format,
                      warnings=list(item.warnings), notes=list(item.notes),
                      loose=[_edge_curve(e) for e in item.edges], texts=list(item.texts))
    from ..core.readings.network import Network     # it imports the model
    if isinstance(item, Network):
        return Result([], source_file=item.source_file, source_format=item.source_format, max_gap=item.max_gap,
                      warnings=list(item.warnings), notes=list(item.notes), errors=list(item.errors),
                      loose=[_edge_curve(e) for e in item.edges + item.set_aside], texts=list(item._texts))
    clusters: List[Cluster] = []
    loose: list = []
    _collect(item, clusters, loose)
    return Result(clusters, source_format="geometry", loose=loose)


def _edge_curve(edge) -> OpenCurve:
    return OpenCurve(role=edge.role, segments=[edge.segment], styles=[edge.style])


def _collect(item, clusters: list, loose: list) -> None:
    from ..core.topology.edge import Edge     # it imports model.style: at the top it would close a circle
    if isinstance(item, MathSeg):
        loose.append(OpenCurve(role=ContourRole.UNKNOWN, segments=[item]))
    elif isinstance(item, Edge):
        loose.append(_edge_curve(item))
    elif isinstance(item, Curve):
        loose.append(item)
    elif isinstance(item, Cluster):
        clusters.append(item)
    elif isinstance(item, (list, tuple)):
        for one in item:
            _collect(one, clusters, loose)
    else:
        raise TypeError(f"nothing to draw in a {type(item).__name__}: a Result, a Document, a Network, a Cluster, "
                        "a curve, an Edge, a primitive, or a list of the last four")
