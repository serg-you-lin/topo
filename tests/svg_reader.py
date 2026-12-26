"""
tests/svg_reader.py
-------------------
The curves of an SVG image as topo primitives, read from its text alone: what a
browser would draw, to be compared with what topo meant. It shares no code with
`to_svg`: an elliptical arc goes from its ends to its centre by the formulas of
the SVG specification (appendix B.2.4).
"""

import math
import re
import xml.etree.ElementTree as ET
from typing import List

import topo
from topo.primitives import CircleSeg, EllipseSeg, LineSeg

_TOKEN = re.compile(r"([MLQCAZ])|(-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?)")
_NUMBERS = {"M": 2, "L": 2, "Q": 4, "C": 6, "A": 7, "Z": 0}


def drawn_curves(svg: str) -> List[list]:
    """The primitives of every `<path>` and `<circle>`, in the order of the image,
    in the coordinates of the group they are in (topo's own, Y up)."""
    out = []
    for element in ET.fromstring(svg).iter():
        tag = element.tag.rsplit("}")[-1]
        if tag == "circle":
            cx, cy, r = (float(element.get(k)) for k in ("cx", "cy", "r"))
            out.append([CircleSeg((cx, cy), r)])
        elif tag == "path":
            out.append(path_primitives(element.get("d")))
        elif tag in ("polyline", "polygon", "line", "ellipse"):
            raise AssertionError(f"unexpected <{tag}>")
    return out


def path_primitives(d: str) -> list:
    tokens = _TOKEN.findall(d)
    assert "".join(c or n for c, n in tokens) == re.sub(r"[ ,]", "", d), f"not a path: {d}"
    out, k, here, first = [], 0, None, None
    while k < len(tokens):
        letter = tokens[k][0]
        assert letter, f"a number where a command is due: {d}"
        count = _NUMBERS[letter]
        values = [float(n) for _, n in tokens[k + 1:k + 1 + count]]
        k += 1 + count
        if letter == "M":
            here = first = tuple(values)
            continue
        if letter == "Z":
            if here != first:
                out.append(LineSeg(here, first))
            here = first
            continue
        end = tuple(values[-2:])
        if letter == "A":
            out += _arc(here, *values[:3], bool(values[3]), bool(values[4]), end)
        else:
            control = [here, *zip(values[::2], values[1::2])]
            if set(control) != {here}:      # rounded to a point: nothing to see
                out += topo.geometry.bezier(control)
        here = end
    return out


def _arc(start, rx, ry, turn_deg, large, sweep, end) -> list:
    if start == end:
        return []                   # the specification: the arc is left out
    if rx == 0 or ry == 0:
        return [LineSeg(start, end)]
    c, s = math.cos(math.radians(turn_deg)), math.sin(math.radians(turn_deg))
    hx, hy = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    x, y = c * hx + s * hy, -s * hx + c * hy
    excess = (x / rx) ** 2 + (y / ry) ** 2
    if excess > 1:                  # the ends are too far apart for the radii: they grow
        rx, ry = rx * math.sqrt(excess), ry * math.sqrt(excess)
        excess = 1.0
    k = math.sqrt((1 - excess) / excess) * (-1 if large == sweep else 1)
    ox, oy = k * rx * y / ry, -k * ry * x / rx
    center = (c * ox - s * oy + (start[0] + end[0]) / 2, s * ox + c * oy + (start[1] + end[1]) / 2)
    a, b = math.atan2((y - oy) / ry, (x - ox) / rx), math.atan2((-y - oy) / ry, (-x - ox) / rx)
    return [EllipseSeg(center, (rx * c, rx * s), ry / rx, a, b, ccw=sweep)]
