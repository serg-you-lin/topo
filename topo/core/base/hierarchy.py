"""
topo/core/base/hierarchy.py
---------------------------
The containment tree of closed contours: which is inside which (shapely), and
the clusters that come out of it, ordered. The loop that becomes a curve is in
`curves.py`.
"""

from typing import Iterable, Optional

from ...model.curve import ClosedCurve
from ...model.cluster import Cluster
from ...model.contour import Contour
from ...model.role import ContourRole
from ..geometry.shapely_polygons import curve_polygon, with_polygon
from ..geometry.containment import containing, repeated
from ..geometry.measure import FLOAT_NOISE, noise_runs, track_points
from ..geometry.rings import ring_scale
from ..geometry.regions import enclosing


# --- Containment tree ---

def sort_clusters(clusters: list) -> list:
    """The clusters from the largest: exact area of the outer, then on equal area the
    (xmin, ymin) corner of the bbox — between two congruent copies the only fact
    that tells them apart. Equal means within the noise (FLOAT_NOISE on the
    perimeter for the area, FLOAT_NOISE for xmin), not in the same cell of a grid."""
    ordered = []
    by_area = sorted(clusters, key=lambda c: -c.outer.area)
    for same_area in noise_runs(by_area, lambda a, b: a.outer.area - b.outer.area
                           <= FLOAT_NOISE * ring_scale(a.outer.segments)):
        by_x = sorted(same_area, key=lambda c: c.bbox[0])
        for same_x in noise_runs(by_x, lambda a, b: b.bbox[0] - a.bbox[0] <= FLOAT_NOISE):
            ordered += sorted(same_x, key=lambda c: c.bbox[1])
    return ordered


def _build_tree(proxies: list) -> tuple[list, list]:
    """(roots, copies): the tree, and the curves left out of it because the same
    contour is already there (a contour does not lie in itself)."""
    ordered = sorted(proxies, key=lambda p: round(p.area, 6), reverse=True)
    polygons = [curve_polygon(p) for p in ordered]
    inside = containing(polygons)
    copies = _copies(ordered, repeated(polygons, [list(p.segments) for p in ordered], inside), inside)
    nodes = [[proxy, []] for proxy in ordered]
    roots = []
    for k, (node, around) in enumerate(zip(nodes, inside)):
        if k in copies:
            continue
        around = [j for j in around if j not in copies]
        (nodes[around[-1]][1] if around else roots).append(node)
    return roots, [ordered[k] for k in sorted(copies)]


def _copies(ordered: list, pairs: Iterable[tuple], inside: list) -> set:
    """Of the contours given more than once, all but one. An inner with a role the
    caller assigned stays before one without; an outer takes the role `outer`
    whatever it had, so there the one without a role stays and the assigned role
    is not lost. Between two assigned roles the first in alphabetical order: the
    order of the input decides nothing."""
    twins: dict = {}
    for a, b in pairs:
        twins.setdefault(a, set()).add(b)
        twins.setdefault(b, set()).add(a)
    undecided = (ContourRole.UNKNOWN, ContourRole.OUTER, ContourRole.INNER)

    def rank(k: int) -> tuple:
        outermost = not set(inside[k]) - twins[k]
        role = str(getattr(ordered[k].role, "value", ordered[k].role))
        return (ordered[k].role in undecided) != outermost, role, k

    kept: set = set()
    for k in sorted(twins, key=rank):
        if not twins[k] & kept:
            kept.add(k)
    return set(twins) - kept


# --- Semantic construction ---

def _make_inner(
    proxy: ClosedCurve,
    parent_role: ContourRole = ContourRole.UNKNOWN,
    depth: int = 1,
    parent: Optional[Contour] = None,
) -> Contour:
    role = (
        proxy.role if proxy.role not in (ContourRole.UNKNOWN, ContourRole.INNER)
        else parent_role if parent_role not in (ContourRole.UNKNOWN, ContourRole.INNER)
        else ContourRole.INNER
    )
    return with_polygon(Contour(
        role=role,
        segments=list(proxy.segments),
        styles=list(getattr(proxy, "styles", []) or []),
        depth=depth,
        parent=parent,
    ), curve_polygon(proxy))


def _collect_inners(
    children: list,
    inners: list,
    classified_proxies: set,
    parent_role: ContourRole = ContourRole.UNKNOWN,
    depth: int = 1,
    parent: Optional[Contour] = None,
):
    """Flatten the containment tree into `cluster.inners` (every descendant of an
    outer becomes a `Contour`, at any depth), but keep the shape of the tree:
    each contour carries `depth` (0 for the outer, 1 for a direct child, 2 for a
    grandchild, ...) and `parent` (the `Contour` that directly contains it). A
    consumer of the cluster can thus climb the containment chain without
    recomputing it — it is the data `topo.tools.strips` reads to know which
    borders face each other.

    heal() stops here — it decides nothing beyond outer and inner. A consumer
    that wants a meaning for the nesting derives it from containment."""
    for child_proxy, grandchildren in children:
        classified_proxies.add(id(child_proxy))
        contour = _make_inner(child_proxy, parent_role=parent_role, depth=depth, parent=parent)
        inners.append(contour)
        if grandchildren:
            _collect_inners(
                grandchildren, inners, classified_proxies,
                parent_role=parent_role, depth=depth + 1, parent=contour,
            )


# ---------------------------------------------------------------------------
# HierarchyBuilder
# ---------------------------------------------------------------------------

class HierarchyBuilder:
    def __init__(self, label: str):
        self.label = label

    def build(self, proxies: list) -> tuple[list[Cluster], list]:
        """(clusters, loose). `copies` keeps the contours found given twice, in `loose` too."""
        self._classified_proxies: set[int] = set()
        self.copies: list = []

        valid = [p for p in proxies if curve_polygon(p) is not None]
        if not valid:
            return [], self._collect_loose(proxies)

        tree, self.copies = _build_tree(valid)
        clusters = self._build_parts(tree)
        loose = self._collect_loose(proxies)

        return sort_clusters(clusters), loose

    def _build_parts(self, tree: list) -> list[Cluster]:
        clusters = []

        for root_node in tree:
            father_proxy, children = root_node

            outer = with_polygon(Contour(
                role=ContourRole.OUTER,
                segments=list(father_proxy.segments),
                styles=list(getattr(father_proxy, "styles", []) or []),
                depth=0,
                parent=None,
            ), curve_polygon(father_proxy))
            self._classified_proxies.add(id(father_proxy))

            inners = []
            _collect_inners(
                children, inners, self._classified_proxies,
                parent_role=father_proxy.role, depth=1, parent=outer,
            )

            cluster = Cluster(
                outer=outer,
                inners=inners,
                label=self.label,
            )
            clusters.append(cluster)

        return clusters

    def _collect_loose(self, proxies: list) -> list:
        return [p for p in proxies if id(p) not in self._classified_proxies]


# --- cluster_ref of the loose curves ---

def assign_cluster_refs(curves: list, clusters: list, tolerance: float) -> None:
    """Write on every curve of `curves` (`result.loose`) `cluster_ref`: the index in
    `clusters` of the cluster whose outer contour contains it wholly, border and
    holes included; `None` if none (`geometry.regions.enclosing`).
    """
    tracks = [
        list(poly.exterior.coords) if poly is not None
        else track_points(getattr(c, "segments", []) or [])
        for c in curves
        for poly in [curve_polygon(c)]
    ]
    outers = [curve_polygon(c.outer) if c.outer is not None else None for c in clusters]
    for curve, ref in zip(curves, enclosing(tracks, outers, tolerance)):
        curve.cluster_ref = ref
