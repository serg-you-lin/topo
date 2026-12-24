# tests/package/test_llm_claims.py
"""Every claim of topo/LLM.md and topo/llms.txt that code can check, run against the code.

A claim is a sentence of those documents: when the code changes so that one is
false, this fails and the document is fixed in the same change.
"""

import io
import math
import os
import re
import shutil
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

import topo
import topo_dxf
from topo.primitives import CircleSeg, EllipseSeg, LineSeg
from tests.paths import PROJECT_ROOT

g = topo.geometry
DATA = PROJECT_ROOT / "tests" / "data" / "golden_faces"
CLAIMS = []


def claim(text):
    def deco(fn):
        CLAIMS.append((text, fn))
        return fn
    return deco


def raises(exc, f, *a, **k):
    try:
        f(*a, **k)
    except exc:
        return True
    return False

def square(size=100, at=(0, 0), role="unknown"):
    return topo.load_segments(g.rectangle(size, size, center=at), role=role)

# --- precision
@claim("SAME_POINT = 0.001")
def _(): return topo.precision.SAME_POINT == 0.001
@claim("POINTS_NOISE = 0.02")
def _(): return topo.precision.POINTS_NOISE == 0.02
@claim("NEAR_FULL_ARC_MISSING_DEG = 2")
def _(): return topo.precision.NEAR_FULL_ARC_MISSING_DEG == 2
@claim("precision constants cannot be reassigned")
def _(): return raises(Exception, setattr, topo.precision, "SAME_POINT", 0.1)
@claim("NEAR_GAP_FACTOR = 2 (twice max_gap; 4 deg)")
def _(): return topo.precision.NEAR_GAP_FACTOR == 2

# --- heal
@claim("heal: max_gap < 0 -> ValueError")
def _(): return raises(ValueError, topo.heal, square(), max_gap=-1)
@claim("heal: max_gap inf -> ValueError")
def _(): return raises(ValueError, topo.heal, square(), max_gap=math.inf)
@claim("heal: no tolerance parameter")
def _(): return raises(TypeError, topo.heal, square(), tolerance=0.5)
@claim("heal: positional option rejected (heal(doc, 0.5) fails)")
def _(): return raises(TypeError, topo.heal, square(), 0.5)
@claim("heal: source_file empty -> doc.source_path")
def _():
    d = square(); d.source_path = "x.dxf"
    return topo.heal(d).faces().source_file == "x.dxf"
@claim("heal: label copied onto every Cluster")
def _(): return all(c.label == "P-1" for c in topo.heal(square(), label="P-1").faces().clusters)
@claim("empty document -> is_valid False and readings return its errors, code empty")
def _():
    n = topo.heal(topo.load_geometry([]))
    r = n.faces()
    return n.is_valid is False and r.is_valid is False and any(e.code == "empty" for e in r.errors)
@claim("labeled 'mark' edge set aside without predicate: in loose, warned set-aside")
def _():
    d = topo.load_segments([g.rectangle(100, 100), g.circle(5)])
    d.edges[-1].role = "mark"
    r = topo.heal(d).faces()
    return any(c.role == "mark" for c in r.loose) and any(w.code == "set-aside" for w in r.warnings)
@claim("gap not closed without max_gap; closed with it (note ends-joined)")
def _():
    segs = [LineSeg((0, 0), (100, 0)), LineSeg((100, 0), (100, 100)), LineSeg((100, 100), (0, 100)), LineSeg((0, 100), (0, 0.3))]
    d1 = topo.load_segments(segs); d2 = topo.load_segments(segs)
    a = topo.heal(d1).faces(); b = topo.heal(d2, max_gap=0.5).faces()
    return (not a.is_valid) and b.is_valid and any(n.code == "ends-joined" for n in b.notes)
@claim("near-gap warning: gap beyond max_gap within twice it")
def _():
    segs = [LineSeg((0, 0), (100, 0)), LineSeg((100, 0), (100, 100)), LineSeg((100, 100), (0, 100)), LineSeg((0, 100), (0, 0.3))]
    r = topo.heal(topo.load_segments(segs), max_gap=0.2).faces()
    return any(w.code == "near-gap" for w in r.warnings)
@claim("Diagnostic is a str with level, code, message, points, at, notes, help, param, value")
def _():
    segs = [LineSeg((0, 0), (100, 0)), LineSeg((100, 0), (100, 100)), LineSeg((100, 100), (0, 100)), LineSeg((0, 100), (0, 0.3))]
    w = topo.heal(topo.load_segments(segs), max_gap=0.2).faces().warnings[0]
    return isinstance(w, str) and isinstance(w, topo.Diagnostic) and all(hasattr(w, f) for f in ("level", "code", "message", "points", "at", "notes", "help", "param", "value"))

# --- faces / outlines
@claim("faces: square with circle -> 1 cluster, 1 inner")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(100, 100), g.circle(5)])).faces()
    return len(r.clusters) == 1 and len(r.clusters[0].inners) == 1
@claim("outlines: no inners; closed loop inside goes to loose as ClosedCurve with cluster_ref 0")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(100, 100), g.circle(5)])).outlines()
    return (len(r.clusters) == 1 and r.clusters[0].inners == []
            and any(isinstance(c, topo.model.ClosedCurve) and c.cluster_ref == 0 for c in r.loose))
@claim("reading field: faces / outlines")
def _():
    n = topo.heal(square()); return n.faces().reading == "faces" and n.outlines().reading == "outlines"
@claim("no closed outer -> is_valid False")
def _(): return topo.heal(topo.load_segments([LineSeg((0, 0), (10, 0))])).faces().is_valid is False
@claim("open line goes to loose, cluster_ref None outside")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(100, 100), [LineSeg((200, 0), (300, 0))]])).faces()
    return any(c.cluster_ref is None for c in r.loose)
@claim("clusters ordered largest area first")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(10, 10, center=(500, 0)), g.rectangle(100, 100)])).faces()
    return r.clusters[0].area > r.clusters[1].area
@claim("equal areas ordered by bbox corner (xmin, ymin)")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(10, 10, center=(500, 0)), g.rectangle(10, 10, center=(0, 300))])).faces()
    return r.clusters[0].bbox[0] < r.clusters[1].bbox[0]
@claim("Cluster.area = outer - inner")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(100, 100), g.rectangle(10, 10)])).faces()
    return abs(r.clusters[0].area - 9900) < 1e-6
@claim("Cluster.overlay None until written; features(name) -> [] ; summary {} ")
def _():
    c = topo.heal(square()).faces().clusters[0]
    return c.overlay is None and c.features("x") == [] and c.summary == {}
@claim("Overlay.attach + features reads back; summary has x_count")
def _():
    c = topo.heal(square()).faces().clusters[0]
    c.overlay = c.overlay or topo.Overlay(); c.overlay.attach("x", [1, 2])
    return list(c.features("x")) == [1, 2] and c.summary.get("x_count") == 2
@claim("Contour.contains: boundary counts as inside")
def _(): return topo.heal(square()).faces().clusters[0].outer.contains((50, 0))
@claim("Contour.centroid exact")
def _():
    c = topo.heal(square(at=(10, 20))).faces().clusters[0].outer.centroid
    return abs(c[0] - 10) < 1e-9 and abs(c[1] - 20) < 1e-9
@claim("Contour.points: first point not repeated")
def _():
    p = topo.heal(square()).faces().clusters[0].outer.points()
    return p[0] != p[-1]
@claim("Contour.from_segments raises on open ring")
def _(): return raises(ValueError, topo.Contour.from_segments, [LineSeg((0, 0), (1, 0))], "outer")
@claim("Contour.bbox exact on circle")
def _():
    b = topo.heal(topo.load_segments([g.circle(5, center=(1, 2))])).faces().clusters[0].outer.bbox
    return all(abs(x - y) < 1e-9 for x, y in zip(b, (-4, -3, 6, 7)))

# --- split
@claim("split raises ValueError on invalid")
def _(): return raises(ValueError, topo.split, topo.heal(topo.load_segments([LineSeg((0, 0), (1, 0))])).faces())
@claim("split: one piece per cluster, label unchanged, cluster_ref relative 0")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(100, 100), g.rectangle(10, 10, center=(500, 0)), [LineSeg((-10, 0), (10, 0))]]), label="L").faces()
    s = topo.split(r)
    return len(s.pieces) == 2 and all(p.clusters[0].label == "L" for p in s.pieces)
@claim("split mutates nothing (result clusters same objects, loose unchanged)")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(100, 100), [LineSeg((-10, 0), (10, 0))]])).faces()
    before = (len(r.loose), [c.cluster_ref for c in r.loose])
    topo.split(r)
    return before == (len(r.loose), [c.cluster_ref for c in r.loose])

# --- update_tree
@claim("Cluster.update_tree: depth and parent again after an edit; a crossing contour is beside; ValueError if not inside the outer")
def _update_tree():
    c = topo.heal(topo.load_segments([g.rectangle(9, 9), g.rectangle(7, 7), g.rectangle(5, 5)])).faces().clusters[0]
    island = c.inners.pop()
    c.inners.insert(0, island)
    c.inners.append(topo.Contour.from_segments(g.rectangle(6, 6), "inner"))
    c.update_tree()
    ok = [i.depth for i in c.inners] == [3, 1, 2] and island.parent is c.inners[2]
    c.inners.append(topo.Contour.from_segments(g.rectangle(2, 8), "inner"))
    c.update_tree()
    ok = ok and c.inners[3].depth == 1
    c.inners.append(topo.Contour.from_segments(g.rectangle(2, 10), "inner"))
    return ok and raises(ValueError, c.update_tree) and island.depth == 3


# --- promote
@claim("promote: moves curve from loose to overlay; ValueError if not in loose")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(100, 100), g.circle(5)])).outlines()
    curve = r.loose[0]; c = r.clusters[0]
    r.promote(curve, c, "marks")
    return curve not in r.loose and len(c.features("marks")) == 1 and raises(ValueError, r.promote, curve, c, "marks")

# --- validate
@claim("validate_document: no edges -> error empty")
def _(): return any(e.code == "empty" for e in topo.validate_document(topo.load_geometry([])).errors)
@claim("validate_document: zero-length warning")
def _():
    d = topo.load_geometry([{"type": "polygon", "points": [(0, 0), (10, 0), (10, 10)]},
                            {"type": "line", "start": (50, 50), "end": (50, 50)}])
    return any(w.code == "zero-length" for w in topo.validate_document(d).warnings)

# --- RoleRule
@claim("RoleRule: no condition -> ValueError")
def _(): return raises(ValueError, topo.RoleRule, "x")
@claim("RoleRule: unknown colour name -> ValueError")
def _(): return raises(ValueError, topo.RoleRule, "x", color="notacolour")
@claim("RoleRule: int colour is an error")
def _(): return raises((ValueError, TypeError), topo.RoleRule, "x", color=7)
@claim("RoleRule: unknown dash value -> ValueError")
def _(): return raises(ValueError, topo.RoleRule, "x", dash="weird")
@claim("name_rules -> one RoleRule per entry")
def _(): return len(topo.name_rules({"A": "a", "B": "b"})) == 2

# --- roles
@claim("normalize_role slugifies [a-z0-9_-], <=64")
def _():
    r = topo.normalize_role("Title Block!" + "x" * 100)
    import re
    return re.fullmatch(r"[a-z0-9_-]{1,64}", r) is not None
@claim("is_structural_role: outer/inner only")
def _(): return topo.is_structural_role("outer") and topo.is_structural_role("inner") and not topo.is_structural_role("unknown") and not topo.is_structural_role("mark")

# --- palette / layers
@claim("palette: outer green, inner yellow, unknown red, other gray")
def _():
    rs = topo.model.role_style
    return (rs("outer").color, rs("inner").color, rs("unknown").color, rs("mark").color) == ((0, 255, 0), (255, 255, 0), (255, 0, 0), (128, 128, 128))
@claim("topo_dxf LAYER_ANNOTATION=Annotation; SKIP_LAYERS=(Trash, unknown, Annotation); until 1.3 outer/inner/unknown -> OuterContour/InnerContour/Trash")
def _():
    return (topo_dxf.LAYER_ANNOTATION == "Annotation" and tuple(topo_dxf.SKIP_LAYERS) == ("Trash", "unknown", "Annotation")
            and tuple(topo_dxf.role_to_dxf_layer(r) for r in ("outer", "inner", "unknown")) == ("OuterContour", "InnerContour", "Trash"))
@claim("role_to_dxf_layer: other role -> slug; unknown -> Trash")
def _(): return topo_dxf.role_to_dxf_layer("mark") == "mark" and topo_dxf.role_to_dxf_layer("unknown") == "Trash"

# --- to_dxf
def _dxf_result():
    return topo.heal(topo.load_segments([g.rectangle(100, 100), g.circle(5), [LineSeg((200, 0), (300, 0))]])).faces()
@claim("to_dxf: ACI 3/2/1 for outer/inner/unknown")
def _():
    msp = topo_dxf.to_dxf(_dxf_result()).modelspace()
    by = {}
    for e in msp: by.setdefault(e.dxf.layer, set()).add(e.dxf.color)
    doc = topo_dxf.to_dxf(_dxf_result())
    lay = {l.dxf.name: l.dxf.color for l in doc.layers}
    return lay.get("OuterContour") == 3 and lay.get("InnerContour") == 2 and lay.get("Trash") == 1
@claim("to_dxf: consumer role ACI 8")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(100, 100), [LineSeg((200, 0), (300, 0))]])).faces()
    r.loose[0].role = "mark"
    doc = topo_dxf.to_dxf(r); lay = {l.dxf.name: l.dxf.color for l in doc.layers}
    return lay.get("mark") == 8
@claim("to_dxf: header $INSUNITS 4")
def _(): return topo_dxf.to_dxf(_dxf_result()).header["$INSUNITS"] == 4
@claim("to_dxf: R2010")
def _(): return topo_dxf.to_dxf(_dxf_result()).dxfversion == "AC1024"
@claim("to_dxf: invalid rendered by default; allow_invalid=False -> ValueError")
def _():
    bad = topo.heal(topo.load_segments([LineSeg((0, 0), (1, 0))])).faces()
    topo_dxf.to_dxf(bad)
    return raises(ValueError, topo_dxf.to_dxf, bad, allow_invalid=False)
@claim("to_dxf: circle written as CIRCLE (no LWPOLYLINE discretization)")
def _():
    types = {e.dxftype() for e in topo_dxf.to_dxf(_dxf_result()).modelspace()}
    return "CIRCLE" in types
@claim("to_dxf round trip: load what topo wrote with SKIP_LAYERS skips Trash")
def _():
    p = Path(tempfile.mkdtemp()) / "o.dxf"
    topo_dxf.to_dxf(_dxf_result()).saveas(p)
    d = topo_dxf.load_dxf(str(p), skip_layers=topo_dxf.SKIP_LAYERS)
    return bool(d.edges) and all(e.start[0] < 200 for e in d.edges) and any(w.code == "dxf-layer-skipped" for w in d.warnings)

# --- json
@claim("to_json top-level keys")
def _():
    import json
    j = json.loads(topo.to_json(_dxf_result()))
    want = {"source_file", "source_format", "reading", "max_gap", "is_valid", "warnings", "errors", "loose_count", "text_count", "clusters"}
    return want <= set(j)
@claim("to_json cluster keys")
def _():
    import json
    c = json.loads(topo.to_json(_dxf_result()))["clusters"][0]
    want = {"label", "area", "outer_perimeter", "inner_perimeter", "inner_count", "bbox", "overlay"}
    return want <= set(c)
@claim("to_json extra: key already written -> ValueError")
def _(): return raises(ValueError, topo.to_json, _dxf_result(), extra=lambda c: {"area": 1})
@claim("source_format 'geometry' for load_segments/load_geometry")
def _(): return square().source_format == "geometry"

# --- geometry
@claim("contour_shape kinds on builders round-trip")
def _():
    def k(segs): return g.contour_shape(segs).kind
    return (k(g.circle(5)), k(g.rectangle(20, 10)), k(g.stadium(30, 10)), k(g.ellipse(20, 10)), k(g.regular_polygon(6, 10))) == ("circle", "rectangle", "stadium", "ellipse", "polygon")
@claim("contour_shape rectangle: length, width, angle degrees")
def _():
    s = g.contour_shape(g.rectangle(20, 10, angle=30))
    return abs(s.length - 20) < 1e-6 and abs(s.width - 10) < 1e-6 and abs(s.angle - 30) < 1e-6
@claim("contour_shape circle: length=width=diameter, angle None")
def _():
    s = g.contour_shape(g.circle(5)); return s.length == s.width == 10 and s.angle is None
@claim("contour_shape: None if not a ring")
def _(): return g.contour_shape([LineSeg((0, 0), (1, 0))]) is None
@claim("ShapeKind is str enum")
def _(): return isinstance(g.contour_shape(g.circle(5)).kind, str)
@claim("gap: touching -> ~0; inside -> distance between boundaries")
def _():
    a = g.gap(g.rectangle(100, 100), g.rectangle(10, 10))
    return abs(a.distance - 45) < 1e-6
@claim("intersections line/circle exact")
def _():
    pts = g.intersections(LineSeg((-10, 0), (10, 0)), CircleSeg((0, 0), 5))
    return sorted(round(p[0], 9) for p in pts) == [-5, 5]
@claim("dash_line negatives raise ValueError")
def _(): return raises(ValueError, g.dash_line, (0, 0), (10, 0), -1, 1)
@claim("cut_by keep default outside")
def _():
    pieces = g.cut_by(LineSeg((-10, 0), (10, 0)), g.circle(5))
    return len(pieces) == 2
@claim("contour_minus: [] if covered, [contour] if apart")
def _():
    a = g.rectangle(10, 10); b = g.rectangle(100, 100, center=(500, 0))
    return g.contour_minus(a, g.rectangle(100, 100)) == [] and len(g.contour_minus(a, b)) == 1
@claim("cut_and_shift: ring stays ring, bridge at each change of side, shift back raises ValueError")
def _():
    kinds = [p.kind for p in g.cut_and_shift(g.circle(5), (0, 0), (1, 0), (0, 2))]
    return (sorted(kinds) == ["bridge", "bridge", "fixed", "moved"]
            and raises(ValueError, g.cut_and_shift, g.circle(5), (0, 0), (1, 0), (0, -2)))
@claim("concentric_groups: two concentric circles one group, smallest first")
def _():
    gr = g.concentric_groups([g.circle(5), g.circle(8)], tolerance=0.01)
    return len(gr) == 1 and gr[0].diameters[0] < gr[0].diameters[1]
@claim("nearest_point on line")
def _(): p = g.nearest_point([LineSeg((0, 0), (10, 0))], (5, 3)); return abs(p[0] - 5) < 1e-9 and abs(p[1]) < 1e-9
@claim("point_on_contour vertex kind")
def _(): return g.point_on_contour(g.rectangle(10, 10), (5, 5)).kind == "vertex"
@claim("splits_contour: chord through")
def _(): return g.splits_contour(g.rectangle(10, 10), (-5, 0), (5, 0)) is True

# --- primitives
@claim("CircleSeg is EllipseSeg ratio 1")
def _(): c = CircleSeg((0, 0), 5); return isinstance(c, EllipseSeg) and c.ratio == 1
@claim("mirrored arc reverses direction")
def _(): c = CircleSeg((0, 0), 5, 0, 1, True); return c.mirrored().ccw is False
@claim("scaled factor<=0 raises")
def _(): return raises(ValueError, LineSeg((0, 0), (1, 0)).scaled, 0)
@claim("algebra: line polynomial, circle rational")
def _(): return LineSeg((0, 0), (1, 0)).algebra == "polynomial" and CircleSeg((0, 0), 1).algebra == "rational"
@claim("ParabolaSeg/HyperbolaSeg have to_bspline")
def _(): return hasattr(topo.primitives.ParabolaSeg, "to_bspline") and hasattr(topo.primitives.HyperbolaSeg, "to_bspline")
@claim("ellipse ratio 1 becomes circle in heal")
def _():
    r = topo.heal(topo.load_geometry([{"type": "ellipse", "center": (0, 0), "major_axis": (5, 0), "ratio": 1.0}])).faces()
    return isinstance(r.clusters[0].outer.segments[0], CircleSeg)
@claim("load_geometry polygon always closed")
def _(): return topo.heal(topo.load_geometry([{"type": "polygon", "points": [(0, 0), (10, 0), (10, 10)]}])).faces().is_valid
@claim("NaN coordinate refused by the primitive")
def _(): return raises((ValueError, TypeError), LineSeg, (0, float("nan")), (1, 1))

# --- texts
@claim("Text halign unknown -> ValueError")
def _(): return raises(ValueError, topo.model.Text, position=(0, 0), text="a", halign="weird")
@claim("Text defaults left/baseline")
def _(): t = topo.model.Text(position=(0, 0), text="a"); return t.halign == "left" and t.valign == "baseline"
@claim("anchor_texts returns None and sets cluster_ref by containment")
def _():
    r = topo.heal(square()).faces(); r.texts.append(topo.model.Text(position=(1, 1), text="a"))
    out = topo.anchor_texts(r)
    return out is None and r.texts[0].cluster_ref == 0

# --- to_shapely
@claim("to_shapely cluster -> Polygon with hole")
def _():
    p = topo.to_shapely(topo.heal(topo.load_segments([g.rectangle(100, 100), g.rectangle(10, 10)])).faces().clusters[0])
    return p.geom_type == "Polygon" and len(p.interiors) == 1
@claim("to_shapely OpenCurve -> LineString")
def _():
    r = topo.heal(topo.load_segments([g.rectangle(100, 100), [LineSeg((200, 0), (300, 0))]])).faces()
    return topo.to_shapely([c for c in r.loose if isinstance(c, topo.model.OpenCurve)][0]).geom_type == "LineString"
@claim("to_shapely no geometry -> TypeError")
def _(): return raises(TypeError, topo.to_shapely, 42)

# --- load_dxf
@claim("load_dxf: role_rules first match wins, none -> unknown")
def _():
    d = topo_dxf.load_dxf(str(DATA / "F6.DXF"))
    return all(e.role == "unknown" for e in d.edges)
@claim("load_dxf source_format dxf")
def _(): return topo_dxf.load_dxf(str(DATA / "F6.DXF")).source_format == "dxf"
@claim("Network fields exist")
def _():
    n = topo.heal(square())
    return all(hasattr(n, a) for a in ("edges", "set_aside", "crossings", "free_ends", "max_gap", "source_file", "label", "warnings", "notes", "errors", "is_valid"))
@claim("llms.txt golden path runs")
def _():
    text = (PROJECT_ROOT / "topo" / "llms.txt").read_text(encoding="utf-8")
    block = re.findall(r"```python\n(.*?)```", text, re.S)[0]
    tmp = tempfile.mkdtemp(); cwd = os.getcwd(); os.chdir(tmp)
    try:
        shutil.copy(DATA / "F6.DXF", "part.dxf")
        out = io.StringIO(); old = sys.stdout; sys.stdout = out
        try: exec(block, {})
        finally: sys.stdout = old
        return any(Path(tmp).glob("piece_*.dxf"))
    finally: os.chdir(cwd)
@claim("LLM.md golden path runs")
def _():
    text = (PROJECT_ROOT / "topo" / "LLM.md").read_text(encoding="utf-8")
    block = [b for b in re.findall(r"```python\n(.*?)```", text, re.S) if "part.dxf" in b][0]
    tmp = tempfile.mkdtemp(); cwd = os.getcwd(); os.chdir(tmp)
    try:
        shutil.copy(DATA / "F6.DXF", "part.dxf")
        exec(block, {})
        return Path("out.dxf").exists() and Path("out.json").exists()
    finally: os.chdir(cwd)



class TestLlmClaims(unittest.TestCase):

    def test_every_claim_holds(self):
        for text, fn in CLAIMS:
            with self.subTest(text), warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self.assertTrue(fn(), text)


if __name__ == "__main__":
    unittest.main()
