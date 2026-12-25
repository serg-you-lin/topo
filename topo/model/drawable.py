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
    - a primitive, an `Edge`, a curve (`Contour`, `ClosedCurve`, `OpenCurve`), or
      a list of these, lists inside it included: each a curve in `loose`, a bare
      primitive with role `unknown`;
    - a `Cluster`, alone or in the list: in `clusters`.

    The result has no `reading` and no errors: whether it is valid is a question
    about a reading. The curves are the caller's own, not copies. Raises
    `TypeError` for anything else.
    """
    if isinstance(item, Result):
        return item
    if isinstance(item, Document):
        return Result([], source_file=item.source_path, source_format=item.source_format,
                      warnings=list(item.warnings), notes=list(item.notes),
                      loose=[_edge_curve(e) for e in item.edges], texts=list(item.texts))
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
        raise TypeError(f"nothing to draw in a {type(item).__name__}: a Result, a Document, a Cluster, a curve, "
                        "an Edge, a primitive, or a list of the last four")
