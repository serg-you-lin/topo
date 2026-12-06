"""
topo_dxf/layers.py
------------------
Where the DXF adapter writes a role when the caller does not say, and how it
translates topo's palette colour into DXF.

topo has no layers: the names here are the DXF adapter's default, not a topo
rule. The caller chooses the layers with `to_dxf(layers=...)`. The colour is
not the adapter's: it is topo's palette (`topo.model.role_style`), only
written here as an ACI index when it has an exact one.

A role's layer is the role's own name (`outer`, `inner`, `unknown`, `mark`):
one name for the role in every format. Until 1.3 the default still writes the
engine's three roles on the names of 1.0 (`OuterContour`, `InnerContour`,
`Trash`) and `to_dxf` warns of the change.
"""

import warnings
from typing import Callable, Mapping, Optional, Union

from ezdxf.colors import aci2rgb

from topo.model import ContourRole, role_str, role_style

# Texts and dimensions with no role: the DXF "foreground" (white on a dark
# background, black on a light one) — a colour that exists only in DXF, not a role
COLOR_ANNOTATION = 7

LAYER_ANNOTATION = "Annotation"

# The layers of 1.0 for the engine's roles, still the default until 1.3
_OLD_LAYERS: dict[str, str] = {
    ContourRole.OUTER.value:   "OuterContour",
    ContourRole.INNER.value:   "InnerContour",
    ContourRole.UNKNOWN.value: "Trash",
}

# The layers the writer uses for what is not part geometry: whoever re-reads a
# file already passed through topo (round-trip, re-heal) and does not want them
# passes them to `load_dxf(skip_layers=SKIP_LAYERS)`; by default everything is read.
# `Trash` for files written before 1.3, `unknown` for those after.
SKIP_LAYERS: tuple[str, ...] = ("Trash", ContourRole.UNKNOWN.value, LAYER_ANNOTATION)

# A role's layer as the caller gives it: a name, or a function of the written
# element (a Contour, an element of `cluster.overlay`, a `loose` curve, a Text)
# that returns its name — so the entities of a role can split over several
# layers (an "up" and a "down" bend).
LayerChoice = Union[str, Callable[[object], str]]
LayerMap = Mapping[str, LayerChoice]
LayerMap.__doc__ = """
The type of the `layers` argument of `to_dxf`: a mapping `{role: layer name}`
or `{role: function(element) -> layer name}`.
"""


def role_to_dxf_layer(role, element: object = None, *, layers: Optional[LayerMap] = None) -> str:
    """
    Name of the DXF layer for `role`. The caller's choice (`layers`, keys
    already normalized to slugs) wins: a name, or the function called with
    `element`. Otherwise the slug itself; until 1.3 the engine's roles keep
    the names of 1.0, `OuterContour`/`InnerContour`/`Trash`.
    """
    slug = _slug(role)
    choice = (layers or {}).get(slug)
    if callable(choice):
        return choice(element)
    if choice:
        return choice
    return _OLD_LAYERS.get(slug, slug)


# RGB → ACI index, only for colours that have an exact index
_ACI_BY_RGB: dict[tuple, int] = {}
for _aci in range(255, 0, -1):          # on equal RGB the lowest index wins
    _ACI_BY_RGB[tuple(aci2rgb(_aci))] = _aci


def color_for_role(role) -> Optional[int]:
    """The colour of topo's palette for `role` as an ACI index: green 3, yellow 2,
    red 1, grey 8. None if it has no exact one."""
    return _ACI_BY_RGB.get(tuple(role_style(role).color or ()))


def _slug(role) -> str:
    return role_str(role) if role else ContourRole.UNKNOWN.value


# The default layers with their colour — created in every written document
ALL_LAYERS: dict[str, int] = {
    _OLD_LAYERS[ContourRole.OUTER.value]:   color_for_role(ContourRole.OUTER),
    _OLD_LAYERS[ContourRole.INNER.value]:   color_for_role(ContourRole.INNER),
    LAYER_ANNOTATION:                       COLOR_ANNOTATION,
    _OLD_LAYERS[ContourRole.UNKNOWN.value]: color_for_role(ContourRole.UNKNOWN),
}

# name → (value, what replaces it)
_DEPRECATED = {
    "LAYER_OUTER": (_OLD_LAYERS[ContourRole.OUTER.value], "role_to_dxf_layer('outer')"),
    "LAYER_INNER": (_OLD_LAYERS[ContourRole.INNER.value], "role_to_dxf_layer('inner')"),
    "TRASH_LAYER": (_OLD_LAYERS[ContourRole.UNKNOWN.value], "role_to_dxf_layer('unknown')"),
    "DEFAULT_LAYERS": (_OLD_LAYERS, "role_to_dxf_layer(role)"),
}


def __getattr__(name):
    if name in _DEPRECATED:
        value, instead = _DEPRECATED[name]
        warnings.warn(f"topo_dxf.{name} is deprecated in 1.1 and removed in 1.3: a role's layer is the role's "
                      f"own name from 1.3; use {instead}", FutureWarning, stacklevel=2)
        return dict(value) if isinstance(value, dict) else value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
