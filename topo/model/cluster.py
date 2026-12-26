"""
model/cluster.py

The Cluster: an outer contour with its inner contours and a consumer's
overlay.
"""
from __future__ import annotations

from dataclasses import KW_ONLY, dataclass, field
from typing import Any, List, Optional

from topo.core.geometry.containment import containing, repeated
from topo.core.geometry.integrals import ring_area
from topo.core.geometry.rings import ring_perimeter
from topo.core.geometry.shapely_polygons import build_polygon, with_polygon
from topo.model.contour import Contour
from topo.model.overlay import Overlay


@dataclass
class Cluster:
    """
    One outer contour (`outer`) and its inner contours (`inners`), with a
    `label`; the file it comes from is the `Result`'s. `overlay` is the open
    overlay of a consumer's reading, `None` until a consumer writes to it.
    """
    outer:         Contour
    _: KW_ONLY
    inners:        List[Contour]                      = field(default_factory=list)
    label:         str                                     = ""
    # A consumer's overlay (any tool that reads the cluster), normally a
    # `model.overlay.Overlay`. `None` until someone has written to it: it tells
    # "nobody has read the cluster yet" from "read and no element", which the old
    # fixed fields (always empty lists) could not. The only contract required,
    # never enforced at runtime, is duck-typed: `.get(name, default)` and `.items()`.
    overlay:       Optional[Any]                           = None

    def features(self, name: str) -> list:
        """Collection `name` attached to `self.overlay`, or `[]` if `overlay` is `None`
        or that name was not written — safe access for a consumer that does not want
        to handle `None` by hand. Generic: it does not need to know which names exist
        (`"marks"`, `"guides"`, any other)."""
        if self.overlay is None:
            return []
        return self.overlay.get(name, [])

    def add_feature(self, name: str, item: Any) -> None:
        """Add `item` to the collection `name` of `self.overlay`, creating both if
        missing: the write side of `features`. No contract on `item`, as in
        `Overlay.add`. **Mutates** the cluster."""
        if self.overlay is None:
            self.overlay = Overlay()
        self.overlay.add(name, item)

    def update_tree(self) -> None:
        """Write `depth` and `parent` of `outer` and `inners` again from what lies
        inside what: to be called after changing the contours (one replaced, added,
        removed, moved to or from another cluster). Roles, contour objects and
        their order stay the caller's.

        The rule is the one of `faces()`: on a cluster just read nothing changes, and
        a contour that crosses another is beside it, not in it. A void of the overlay
        counts in the depth of what lies in it, as in `area`, and is never a
        `parent`: that is the closest contour of the cluster.

        Raises `ValueError`, touching nothing, if an inner is not inside `outer`, if
        the same contour is there twice (as an overlay void too), or if a contour
        encloses no area."""
        contours = [self.outer, *self.inners]
        names = ["outer", *(f"inners[{k}]" for k in range(len(self.inners)))]
        found = [build_polygon(list(c.segments)) for c in contours]
        for name, polygon in zip(names, found):
            if polygon is None:
                raise ValueError(f"update_tree(): {name} encloses no area")
        empty = [(v, build_polygon(list(v.segments))) for v in self.overlay_voids]
        empty = [(v, p) for v, p in empty if p is not None]
        voids = [p for _, p in empty]
        names += ["an overlay void"] * len(voids)
        polygons = found + voids
        curves = [list(item.segments) for item in [*contours, *(v for v, _ in empty)]]

        order = sorted(range(len(polygons)), key=lambda k: round(polygons[k].area, 6), reverse=True)
        ordered = [polygons[k] for k in order]
        inside = containing(ordered)
        for a, b in repeated(ordered, [curves[k] for k in order], inside):
            a, b = sorted((order[a], order[b]))
            if a < len(contours):
                raise ValueError(f"update_tree(): {names[a]} and {names[b]} are the same contour")

        depth, parent = {0: 0}, {}
        for k, around in zip(order, inside):
            if k == 0:
                continue
            if k < len(contours) and 0 not in (order[j] for j in around):
                raise ValueError(f"update_tree(): {names[k]} is not inside the outer")
            closest = order[around[-1]] if around else 0
            depth[k] = depth[closest] + 1
            parent[k] = closest if closest < len(contours) else parent[closest]
        self.outer.depth, self.outer.parent = 0, None
        for k in range(1, len(contours)):
            contours[k].depth, contours[k].parent = depth[k], contours[parent[k]]
        for contour, polygon in zip(contours, found):
            with_polygon(contour, polygon)

    @property
    def overlay_voids(self) -> list:
        """The overlay elements that are voids of the figure: whoever read them declares
        `is_void = True` and carries the `segments` of a closed loop. A consumer that
        takes a contour out of `inners` to make an element of its own (a circle,
        say) does not change the figure's area."""
        if self.overlay is None:
            return []
        return [
            item for _name, items in self.overlay.items() for item in items
            if getattr(item, "is_void", False) and getattr(item, "segments", None)
        ]

    @property
    def bbox(self):
        return self.outer.bbox

    @property
    def area(self) -> float:
        """Net area: odd depth is void, even depth is filled (an island in the
        parent's void) — the signs alternate with the level."""
        return (
            self.outer.area
            - sum(_void_area(v) for v in self.overlay_voids)
            - sum(i.area if i.depth % 2 else -i.area for i in self.inners)
        )

    @property
    def summary(self) -> dict:
        """Raw count by name — `{name}_count: len(items)` for every collection attached
        to `self.overlay` (`{}` if `overlay is None`).

        Generic and always available, no runtime import: it works the same for whoever
        only did `heal()` (today: always `{}`) and for any custom name attached by an
        external tool — topo does not need to know what it is.

        The rich count by type belongs to the consumer that read them."""
        if self.overlay is None:
            return {}
        return {f"{name}_count": len(items) for name, items in self.overlay.items()}

    def to_dict(self) -> dict:
        """The geometric facts of the cluster, without coordinates: `label`, `area`, exact
        perimeters on the primitives, number of inner contours, `bbox`, and how many
        elements each `overlay` collection has. In mm, no rounding."""
        outer_perimeter = ring_perimeter(self.outer.segments)
        inner_perimeter = sum(ring_perimeter(i.segments) for i in self.inners)
        minx, miny, maxx, maxy = self.bbox
        return {
            "label":           self.label,
            "area":            self.area,
            "outer_perimeter": outer_perimeter,
            "inner_perimeter": inner_perimeter,
            "inner_count":     len(self.inners),
            "bbox":            {"minx": minx, "miny": miny, "maxx": maxx, "maxy": maxy},
            "overlay":        {} if self.overlay is None
                               else {name: len(items) for name, items in self.overlay.items()},
        }


def _void_area(item) -> float:
    """Area of an overlay void, exact on its `segments`."""
    return ring_area(item.segments)

