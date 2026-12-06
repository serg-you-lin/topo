"""
scripts/readme_figures.py
-------------------------
Draws the figures of README.md into docs/img/ (PNG). Every figure comes from
topo itself: the counts in the captions are what the calls return.

    heal.png        curves as an input gives them, and the closed contour heal() reads
    nesting.png     what lies inside what: depth 0, 1, 2, 3
    refit.png       a thousand straight pieces read back as one circle and one ellipse
    primitives.png  the curves topo holds exactly, each with its class

Usage::

    python scripts/readme_figures.py

README.md cites the images by a URL pinned to the release tag, so that PyPI
shows them too: regenerate before tagging, never after.
"""

import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Polygon

import topo
from topo.core.geometry.rings import ring_points
from topo.primitives import BSplineSeg, CircleSeg, EllipseSeg, FormulaSeg, HyperbolaSeg, LineSeg, ParabolaSeg

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "img"
INPUT = ROOT / "scripts" / "data" / "readme_curves.json"   # plain curves for topo.load_geometry

BG, PANEL, EDGE = "#05090d", "#0e1a24", "#26333f"
INK, DIM, FAINT = "#cdd9e1", "#8296a3", "#5b6c78"
ACCENT, WARM = "#57c7e0", "#e0a45c"
DEPTH = ["#57c7e0", "#e0a45c", "#7fd99a", "#d98ad0"]
MONO = "DejaVu Sans Mono"


def panel(fig, rect, title: str = ""):
    """An axes on a rounded dark panel of the figure, equal scale, no ticks."""
    x, y, w, h = rect
    fig.patches.append(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.01",
                                      transform=fig.transFigure, facecolor=PANEL, edgecolor=EDGE, lw=1))
    if title:
        fig.text(x + 0.015, y + h - 0.03, title, color=DIM, family=MONO, fontsize=13, va="top")
    ax = fig.add_axes((x + 0.02, y + 0.03, w - 0.04, h - (0.13 if title else 0.06)))
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_zorder(2)            # above the figure's panels
    return ax


def stroke(ax, segments, color, lw=1.6, tolerance=0.01, **kw):
    for s in segments:
        xs, ys = zip(*s.discretize(tolerance=tolerance))
        ax.plot(xs, ys, color=color, lw=lw, solid_capstyle="round", **kw)


def fill_by_depth(ax, contours, tolerance=0.01):
    """Each contour in the colour of its depth, drawn outermost first: even depths solid, odd ones void."""
    for c in sorted(contours, key=lambda c: c.depth):
        color = DEPTH[c.depth % len(DEPTH)]
        ring = ring_points(c.segments, tolerance)
        ax.add_patch(Polygon(ring, closed=True, facecolor=PANEL, edgecolor="none"))
        ax.add_patch(Polygon(ring, closed=True, facecolor=color + "55" if c.depth % 2 == 0 else PANEL,
                             edgecolor=color, lw=2))
    ax.autoscale_view()


def save(fig, name: str):
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / name, facecolor=BG, dpi=100)
    plt.close(fig)
    print(OUT / name)


def fig_heal():
    doc = topo.load_geometry(json.loads(INPUT.read_text(encoding="utf-8")))
    result = topo.heal(doc, max_gap=0.5).faces()
    fig = plt.figure(figsize=(14, 6.2), facecolor=BG)
    top = panel(fig, (0.02, 0.51, 0.96, 0.46), f"as the input gives them: {len(doc.edges)} curves, open ends, overlaps")
    bottom = panel(fig, (0.02, 0.03, 0.96, 0.46),
                   f"heal(max_gap=0.5).faces(): {len(result.clusters)} closed contour, "
                   f"{len(result.loose)} curves kept in result.loose (dashed)")
    stroke(top, [e.segment for e in doc.edges], DIM, lw=1.2)
    fill_by_depth(bottom, [result.clusters[0].outer])
    for curve in result.loose:
        stroke(bottom, curve.segments, WARM, lw=1.2, linestyle=(0, (5, 4)))
    bottom.set_xlim(*top.get_xlim())
    bottom.set_ylim(*top.get_ylim())
    save(fig, "heal.png")


def fig_nesting():
    g = topo.geometry
    shapes = (g.rectangle(300, 180)
              + g.circle(70, center=(-60, 0)) + g.stadium(90, 40, center=(-60, 0))
              + g.circle(8, center=(-85, 0)) + g.circle(8, center=(-35, 0))
              + g.regular_polygon(6, 34, center=(90, 0)) + g.ellipse(36, 20, center=(90, 0)))
    cluster = topo.heal(topo.load_segments(shapes)).faces().clusters[0]
    fig = plt.figure(figsize=(14, 6.2), facecolor=BG)
    ax = panel(fig, (0.02, 0.03, 0.96, 0.94), "faces(): every contour knows its depth and its parent")
    ax.set_position((0.06, 0.07, 0.66, 0.78))
    fill_by_depth(ax, [cluster.outer, *cluster.inners])
    for depth in range(4):
        y = 0.70 - depth * 0.15
        color = DEPTH[depth]
        fig.patches.append(FancyBboxPatch((0.79, y), 0.016, 0.036, boxstyle="round,pad=0,rounding_size=0.003",
                                          transform=fig.transFigure, lw=2, edgecolor=color,
                                          facecolor=color + "55" if depth % 2 == 0 else PANEL))
        fig.text(0.815, y + 0.032, f"depth {depth}", color=INK, family=MONO, fontsize=13, va="top")
        fig.text(0.815, y - 0.003, "solid" if depth % 2 == 0 else "void", color=FAINT, family=MONO,
                 fontsize=12, va="top")
    save(fig, "nesting.png")


def tessellated(n: int, a: float, b: float, cx: float) -> list:
    """An ellipse (a circle if a == b) written as n short straight pieces."""
    pts = [(cx + a * math.cos(2 * math.pi * i / n), b * math.sin(2 * math.pi * i / n)) for i in range(n)]
    return [LineSeg(pts[i], pts[(i + 1) % n]) for i in range(n)]


def fig_refit():
    pieces = tessellated(400, 3, 3, 0) + tessellated(600, 6, 3, 13)
    result = topo.heal(topo.load_segments(pieces)).faces()
    clusters = sorted(result.clusters, key=lambda c: c.bbox[0])
    kinds = " + ".join(type(s).__name__ for c in clusters for s in c.outer.segments)
    fig = plt.figure(figsize=(14, 6.2), facecolor=BG)
    left = panel(fig, (0.02, 0.03, 0.47, 0.94), f"{len(pieces)} straight pieces, each under 0.1")
    right = panel(fig, (0.51, 0.03, 0.47, 0.94), f"heal().faces(): {kinds}")
    stroke(left, pieces, DIM, lw=0.8)
    xs, ys = zip(*[s.start for s in pieces[::6]])
    left.plot(xs, ys, "o", color=WARM, ms=2.5)
    for c in result.clusters:
        stroke(right, c.outer.segments, ACCENT, lw=2.2, tolerance=0.001)
        right.plot(*topo.geometry.contour_shape(c.outer).center, "o", color=ACCENT, ms=5)
    for ax in (left, right):
        ax.set_xlim(-4, 20)
        ax.set_ylim(-6, 6)
    save(fig, "refit.png")


def fig_primitives():
    """Each curve by its name, with the class that holds it exactly and the call that builds it."""
    g = topo.geometry
    gallery = [
        ("line", "LineSeg", [LineSeg((0, 0), (10, 6))]),
        ("arc, circle", "CircleSeg", [CircleSeg((0, 0), 5, 0.3, 4.4), CircleSeg((13, 0), 3)]),
        ("ellipse", "EllipseSeg", [EllipseSeg((0, 0), (8 * math.cos(0.5), 8 * math.sin(0.5)), 0.45, 0, 2 * math.pi)]),
        ("parabola", "ParabolaSeg", [ParabolaSeg((0, 0), (0, 2), -8, 8)]),
        ("hyperbola", "HyperbolaSeg", [HyperbolaSeg((0, 0), (4, 0), 0.8, -1.8, 1.8)]),
        ("cubic polynomial", "BSplineSeg · geometry.polynomial",
         g.polynomial([0, 0, 3 * 15 / 40 ** 2, -2 * 15 / 40 ** 3], 0, 40)),
        ("B-spline, NURBS", "BSplineSeg", [BSplineSeg(3, [(0, 0), (3, 7), (7, -5), (11, 6), (14, 0)],
                                                       [0, 0, 0, 0, 0.5, 1, 1, 1, 1])]),
        ("clothoid", "ClothoidSeg · geometry.clothoid", g.clothoid(6, 14)),
        ("involute of a circle", "FormulaSeg · geometry.involute", g.involute(2, 7)),
        ("any x(t), y(t)", "FormulaSeg · 3sin 2t, 2sin 3t",
         [FormulaSeg("3*sin(2*t)", "2*sin(3*t)", 0, 2 * math.pi)]),
    ]
    fig = plt.figure(figsize=(14, 6.6), facecolor=BG)
    cols, rows = 5, 2
    w, h = 0.96 / cols, 0.94 / rows
    for k, (name, held_by, segments) in enumerate(gallery):
        x, y = 0.02 + (k % cols) * w, 0.03 + (rows - 1 - k // cols) * h
        ax = panel(fig, (x + 0.004, y + 0.01, w - 0.008, h - 0.02))
        fig.text(x + 0.014, y + h - 0.035, name, color=INK, family=MONO, fontsize=13, va="top", weight="bold")
        fig.text(x + 0.014, y + h - 0.085, held_by, color=FAINT, family=MONO, fontsize=8.5, va="top")
        ax.set_position((x + 0.025, y + 0.04, w - 0.05, h - 0.18))
        if isinstance(segments[0], BSplineSeg) and len(segments[0].control_points) > 4:
            xs, ys = zip(*segments[0].control_points)
            ax.plot(xs, ys, "o--", color=FAINT, lw=0.8, ms=3)
        stroke(ax, segments, ACCENT, lw=2.2)
        ax.margins(0.08)
    save(fig, "primitives.png")


if __name__ == "__main__":
    fig_heal()
    fig_nesting()
    fig_refit()
    fig_primitives()
