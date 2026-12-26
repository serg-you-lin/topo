# topo — API reference

One distribution (`g-topo`), three packages:
`topo`, the engine, which knows no file format; `topo_dxf`, the DXF adapter
(`pip install g-topo[dxf]`); `topo_pdf`, the experimental PDF adapter
(`g-topo[pdf]`). Internal modules are not imported directly. This
document covers every name exported in `topo.__all__` (§1–§7),
`topo_dxf.__all__` (§8) and `topo_pdf.__all__` (§9).

Conventions of this document:

- **signature** — real parameters and defaults
- **takes / returns** — the types
- **mutates** — whether it modifies something in place (important: several
  processing stages work by side effect)
- **raises** — the exceptions the caller must expect

The domain types (`Document`, `Result`, `Cluster`, …) are described
at the end.

**How to write a call.** `import topo` (and `import topo_dxf` if you read or
write DXF), then every name with its full path: `topo.heal(...)`,
`topo_dxf.load_dxf(...)`, `topo.Result`,
`topo.geometry.contour_shape(...)`, `topo.experimental.face_loops(...)`. Never
`from topo.experimental import face_loops`: a name read on its own halfway
through a script does not say whose it is, `topo.experimental.face_loops` does.
All the examples in this document are written this way.

**The promise**. Every name in this document is stable
except those of `topo.experimental`, which are meant to be used but may change in a
minor. From 1.0 on, a stable name that changes shape arrives under the new name, the
old one stays with a `FutureWarning` for two minors and then goes away. In every
signature the **data** are positional and the **options** are passed by name only
(the `*` in the signature): `topo.heal(doc, max_gap=0.5)`, never `topo.heal(doc, 0.5)`.
A function that modifies its argument returns `None`.

---

## Index

1. [Input geometry](#1-input-geometry) — `load_segments`, `load_geometry`, `RoleRule`, `name_rules`, writing an adapter
2. [Validation](#2-validation) — `validate_document`, `validate_result`
3. [Processing](#3-processing) — `heal` → `Network` (`faces()` / `outlines()`) and their building blocks (core), experimental `parity_faces` (a third reading), `rejoin_sides`, `split`, `anchor_texts` (tools)
4. [Export](#4-export) — `save_json`, `to_json`, `to_shapely`; experimental `to_view_model`, `to_svg`, `save_svg`
5. [Inspection / debug](#5-inspection--debug) — `inspect_document`, `inspect_result`
6. [Domain types](#6-domain-types)
7. [The complete flow, in order](#7-the-complete-flow-in-order)
8. [`topo_dxf` — the DXF adapter](#8-topo_dxf--the-dxf-adapter) — `load_dxf`, `document_from_msp`, `to_dxf`, `inspect_dxf` / `inspect_file`, the default layers
9. [`topo_pdf` — the PDF adapter](#9-topo_pdf--the-pdf-adapter) — `load_pdf` (experimental)

---

## 1. Input geometry

topo opens no files: a file enters through an adapter (`topo_dxf.load_dxf`, §8;
`topo_pdf.load_pdf`, §9), the geometry you already hold comes in from here. The
role rules (`RoleRule`, `name_rules`) belong to topo and every adapter
applies them.

### `RoleRule`

```python
topo.RoleRule(role, *, name=None, name_contains=None, dashed=None, dash=None, color=None, filled=None)
```

One rule: if **all** the given conditions are true, the line takes `role`.
topo provides the mechanism; the content (which names, which styles, which
role) is written by the caller.

| field | meaning |
|---|---|
| `role` | assigned role, cleaned by `normalize_role`. Open vocabulary: topo knows only `outer`, `inner`, `unknown`; any other slug (`frame`, `guide`, `mark`, …) is preserved, treated as non-structural and written to the output on a layer of its own name. |
| `name` | name of the source group, equal (case ignored). |
| `name_contains` | substring of the group name (case ignored). |
| `dashed` | `True` only dashed lines, `False` only continuous ones. Dashed = the linetype pattern has at least one gap (`EdgeStyle.is_dashed`), not the name of the linetype. Chains count too. |
| `dash` | shape of the stroke (`EdgeStyle.dash_kind`), read from the marks of the pattern: `"continuous"` no gap; `"uniform"` a single mark repeated (all dashes equal, or only dots); `"chain"` different marks alternating (long dash + short dash or dot). Two marks are different if they differ by more than 5% of the pattern length. Unknown value → `ValueError`. |
| `color` | effective colour in RGB: `(r, g, b)`, `"#rrggbb"` or a basic name (`red`, `yellow`, `green`, `cyan`, `blue`, `magenta`, `white`, `black`, `gray`/`grey`, `lightgray`/`lightgrey`, `pink`). Every adapter reads the colour of the source as RGB: for a DXF an ACI index becomes its canonical RGB (7 is white). An integer is an error. |
| `filled` | `True` only the sides of a filled area (`EdgeStyle.filled`: a DXF SOLID, TRACE, solid HATCH or polyline with width; a filled PDF/SVG path), `False` only the others. An arrowhead is such a side: a rule that gives it a non-structural role keeps it out of the contours. |

Method `matches(name, style) -> bool`. Conditions left as `None` do not
count.

**Raises** `ValueError` if there is no condition at all (it would match everything), if
the colour name is not recognised or if `dash` is not one of the three shapes.

```python
rules = [
    topo.RoleRule("guide", name="Guide"),           # a chain-dashed line named "Guide" stays a guide
    topo.RoleRule("construction", dash="chain"),    # axes and construction lines
]
```

### `name_rules`

```python
topo.name_rules(mapping: dict[str, str]) -> list[RoleRule]
```

Shortcut: `{name: role}` → one `RoleRule(role, name=name)` per entry, in the
same order.

```python
rules = topo.name_rules({"Guide": "guide", "MARK": "mark"})
rules.append(topo.RoleRule("guide", dashed=True))   # after the names
```

### `load_segments`

```python
topo.load_segments(segments, *, role="unknown", source_path="") -> Document
```

A `Document` from topo segments (`LineSeg`, `CircleSeg`, …) or
from lists of segments — the ones the constructors of
`topo.geometry` return. All edges take `role`. It is the way to draw with
topo in hand; `load_geometry` remains for those who do not import topo.

```python
fg = topo.geometry
doc = topo.load_segments(fg.rectangle(200, 100) + fg.rectangle(100, 50))
result = topo.heal(doc).faces()     # one part: outer 200×100, one inner 100×50
```

---

### `load_geometry`

```python
topo.load_geometry(
    entities,
    *, source_path="",
) -> Document
```

Builds a `Document` from pure geometry — Python dicts, not a file.
Same return contract as `topo_dxf.load_dxf`, but the source is
the caller: a parametric generator (a cone/cylinder development computed
elsewhere) or a contour reconstructor from points (a vectorised trace from
computer vision). The caller imports no internal topo type.

| parameter | meaning |
|---|---|
| `entities` | list of dicts, one per geometric entity. Supported `type`s: `line` (`start`, `end`), `arc` (`center`, `radius`, `start_angle`/`end_angle` **in degrees**, `ccw`), `circle` (`center`, `radius`), `polygon` (`points` — always closed), `spline` (`control_points`, `knots`, `degree`, plus optional `weights` — same fields as `BSplineSeg`, which carries only the geometry: `closed`/`periodic` are derived), `ellipse` (`center`, `major_axis` as a **vector** from the centre, plus optional `ratio`/`start_param`/`end_param`/`ccw` — same fields as `EllipseSeg`, same parametrisation as the DXF ELLIPSE group; default = full ellipse). `role` is optional on every entity — same vocabulary as `RoleRule.role` (`outer`, `hole`, `bending`, …); a different value is preserved as a consumer slug, not an error. |
| `source_path` | free label for `Document.source_path`; it is not a file, it is only for diagnostics. |

```python
doc = topo.load_geometry([
    {"type": "arc",  "center": (0, 0), "radius": 50,
     "start_angle": -30, "end_angle": 30, "role": "outer"},
    {"type": "line", "start": (43.3, -25.0), "end": (34.6, -20.0), "role": "outer"},
    {"type": "arc",  "center": (0, 0), "radius": 40,
     "start_angle": -30, "end_angle": 30, "role": "outer"},
    {"type": "line", "start": (34.6, 20.0), "end": (43.3, 25.0), "role": "outer"},
])
result = topo.heal(doc, label="sviluppo_cono").faces()
topo_dxf.to_dxf(result)
```

```python
# "spline" entity — the fields are those of BSplineSeg, taken 1:1
segments = topo.geometry.simplify_points(points, tolerance=0.01, scale=25.0, arcs=False, corner_turn_deg=35)
doc = topo.load_geometry([
    {
        "type": "spline",
        "control_points": seg.control_points,
        "knots": seg.knots,
        "degree": seg.degree,
        "role": "outer",
    }
    for seg in segments
])
```

Tried on a real case (`snapbend`, formerly bendly, which uses it to bring the developments it
generates into a `Document` without going through a file; the
`spline` type comes from `smoother`, which passes it the output of `simplify_points()`). The `ellipse` type exists because `EllipseSeg`
is a topo primitive like the others — it needs no real case of its own,
it follows the same scheme as `spline`/`circle`.

### Writing an adapter

An adapter (DXF, PDF, a format of your own) is a topo consumer like any other: it uses
public names only and delivers a `Document`. `topo_dxf` and
`topo_pdf` are written this way, and the index check enforces it:
they do not import `topo.core`/`tools`/`io`/`rules`. What it needs:

| name | what it is for |
|---|---|
| `topo.primitives.LineSeg` … `EllipseSeg` | the geometry read from the source, native (never discretised by the adapter) |
| `topo.primitives.MathSeg`, `ConicSeg` | the mothers: every segment has `t_range`, `point_at(t)`, `derivative_at(t)`, `endpoints()`, `algebra` ("polynomial" / "rational" / "transcendental"); circles, ellipses, parabolas and hyperbolas are `ConicSeg` with `equation` (A..F) |
| `topo.primitives.ParabolaSeg`, `HyperbolaSeg` | the other conics; `to_bspline()` is the same curve as an exact rational quadratic spline, for a format that has no conics |
| `topo.primitives.FormulaSeg` | a curve given by `x` and `y` formulas in `t` (text, closed grammar, named `params`), exact symbolic derivative; `to_bspline(tolerance=)` approximates it for a format without formulas |
| `topo.primitives.InvoluteSeg` | `(center, angle, base_radius, start_param, end_param, *, left=True)`: the involute of a circle, a `FormulaSeg` whose formula is fixed; the parameter is the unwinding angle (radians). `center`, `angle`, `base_radius`, `left` are read on it after any motion or cut; exact length; `curvature_at(t)`, infinite at the cusp on the base circle |
| `topo.primitives.ClothoidSeg` | the Euler spiral, curvature growing with arc length (κ = s/a²); exact length, tangent and `curvature_at`; `to_bspline(tolerance=)` approximates it |
| `topo.model.Edge.of(segment, role, *, style=None) -> Edge` | the `Edge` of a segment: endpoints on the segment's true points (no grid); a closed circle, spline or ellipse has a single node |
| `topo.model.EdgeStyle(*, linetype="", linetype_desc="", dash=None, color=None, filled=False)` | the effective look of the source entity, with no words of any format: `dash` are signed marks (`> 0` dash, `0` dot, `< 0` gap; `()` continuous, `None` unknown — a dash-array `[3, 1]` is `(3, -1)`), `color` is `(r, g, b)`, `filled` the line is a side of a filled area; `to_dxf` writes each ring of filled sides back as a solid fill. The adapter resolves inheritance (a "by layer" style) before handing it over |
| `topo.model.RoleRule`, `topo.model.resolve_role(rules, name, style) -> str` | the role of an entity from the caller's rules: the first that matches, otherwise `unknown` |
| `topo.model.as_result(item) -> Result` | for whoever writes a renderer: bare geometry (what `to_dxf` takes besides a `Result`) as a `Result` with everything in `loose`, nothing read; a `Result` comes back as it is |
| `topo.model.Document` | the adapter's result; two endpoints closer than `topo.precision.SAME_POINT` are one node |
| `topo.model.Text`, `RenderedGeometry`, `RenderedText`, `MeasuredDistance`/`Radius`/`Diameter`/`Angle` (also `topo.*`) | the texts read from the source, each with its `role` (the source group does not stay in the model) |

To write out in a format: `segment.endpoints()` gives the
two endpoints of a segment, `topo.model.feature_role(contour, item_role)` the
role with which a contour of an overlay item is drawn,
`topo.model.role_style(role, *, role_styles=None)` how it is drawn: topo's
palette with the caller's map laid over it. An exporter does not choose colours,
it translates what `role_style` gives it into the encoding of its format.

```python
edges = [topo.model.Edge.of(seg, topo.model.resolve_role(rules, name, style), style=style)
         for seg, name, style in read_my_format(path)]
doc = topo.model.Document(edges=edges, source_path=str(path))
```

---

## 2. Validation

### `validate_document`

```python
topo.validate_document(doc: Document) -> Result
```

Validates the **input** before `heal()`. Modifies nothing. Returns a
`Result` with only `warnings` / `errors` / `is_valid` (`clusters` empty).

- **`is_valid = False`** — the file cannot be processed: no geometry, all
  segments degenerate. A NaN/inf coordinate does not reach the document: the
  primitive rejects it and the loader reports it in `doc.warnings`.
- **warning** — processable but to keep an eye on: zero-length edges
  (`zero-length`, `heal()` drops them). It also includes the loader's
  `doc.warnings`. Open ends and gaps are not checked here: `heal()` reports them.

**Raises** `TypeError` if you do not pass a `Document`.

```python
check = topo.validate_document(doc)
if not check.is_valid:
    raise SystemExit(check.errors)
for w in check.warnings:
    print("warn:", w)
```

### `validate_result`

```python
topo.validate_result(result: Result) -> None
```

Validates the **output** after `Network.faces()`. **Mutates** the `result` passed and returns
`None`: it adds `warnings` / `errors` (any error makes `is_valid` `False`). For each cluster it checks:
outer polygon valid and non-empty, area > 0, every inner contained in the outer.

It is **already called automatically by `Network.faces()`** — you call it by hand only if
you build a `Result` by other means.

---

## 3. Processing

`heal` repairs the geometry once and returns a `Network`; `faces()` and
`outlines()` are its two readings (`topo/core/`), one from the inside and one
from the outside — the caller picks the one that suits the input;
`rejoin_sides`, `split`, `anchor_texts` are optional stages on a
`Result` (`topo/tools/`, the caller chooses which and in what order). Writing
in a format belongs to an adapter: `topo_dxf.to_dxf` (§8); `to_svg`/`to_view_model`
are in §4, experimental. What a contour or a line *means* is
a consumer's reading, written to `cluster.overlay`.

### `heal`

```python
topo.heal(doc: Document, *, max_gap=None, is_structural=None,
           source_file="", label="") -> Network
```

The repair, one for every reading: non-structural roles set
aside, nodes decided, duplicates merged, tessellations refitted, gaps closed up to
`max_gap`. It works on `doc.edges`, zero `ezdxf`. It reads nothing yet: the
contours are found by `faces()` and `outlines()`.

A tessellation (10 or more lines in a row, each under `TESSELLATION_SIDE` =
0.1 mm: a curve written as points) is replaced by lines, arcs, conics and
splines within `POINTS_NOISE` = 0.02 mm of its points. The points are not
reproduced exactly: a detail smaller than 0.02 (a corner, a hook) can be
smoothed away.

| parameter | meaning |
|---|---|
| `max_gap` | the widest gap that is closed between free endpoints, and the distance at which `outlines()` puts two edges in the same group. If `None`, no gap is closed; each gap closed is listed in the note `ends-joined`. |
| `is_structural` | `Callable[[str], bool] \| None` — "is this role part-contour topology?", used to decide which already-labelled `Edge`s (by `role_rules`) stay in the network. By itself it knows only `outer`/`inner`/`unknown`; without this parameter a consumer role (`"hole"`, ...) is treated as non-structural and **leaves** the network (heal reports it with a warning). The consumer passes its own (snapbend: `snapbend.flat.is_structural`). |
| `source_file` | source file name, ends up in every `Result`. Empty: `doc.source_path`. |
| `label` | label, ends up in `cluster.label` of both readings. |

`role_rules` is **not a parameter of `heal`** — it is passed to `topo_dxf.load_dxf()`, which
assigns the roles to the `Edge`s.

**Returns** a `Network`. An empty document does not raise: `net.errors` is
populated and `net.is_valid` is `False`.

**Raises** `TypeError` if you do not pass a `Document`, or if `max_gap` is not a
number; `ValueError` if `max_gap` is negative or not finite.

```python
net = topo.heal(doc, max_gap=0.5, label="P-1024")
result = net.faces()
```

### `Network`

The repaired network, built only by `heal()` (keyword-only fields).
The readings do not modify it.

| field | type | meaning |
|---|---|---|
| `edges` | `list[Edge]` | the repaired edges, nodes decided |
| `set_aside` | `list[Edge]` | the edges with a non-structural role: each reading puts them in `loose` with their role |
| `crossings` | `list` | the points where two edges cross without a node |
| `free_ends` | `list[(point, mm)]` | the endpoints that no other edge touches, with the distance from the nearest node |
| `max_gap` | `float` | the widest gap closed; 0 when `heal()` had none |
| `source_file`, `label` | `str` | `source_file` copied onto every `Result`, `label` onto every `Cluster` read from here |
| `warnings`, `errors` | `list[str]` | what the repair did; with `errors` no reading finds anything |
| `is_valid` | `bool` | `True` if the repair gave no errors |
| method | returns | what it does |
|---|---|---|
| `faces()` | `Result` | reads from the inside: edges that do not close a contour are left out (`non_contour_candidates()` exposes the same criterion to a consumer, section 8), closed loops, outer / inner containment tree. **Does not classify holes**: `Cluster(outer, inners=[Contour...])`; calling a circle a hole is a process reading (snapbend). No closed outer contour → `is_valid=False`, `errors` populated (`loose` stays full for diagnostics). |
| `outlines()` | `Result` | reads from the outside, see below. |

`faces()` and `outlines()` are two readings of the same network, not two steps:
do not feed the output of one to the other. Both give a `Result`; `split()` and every
renderer work on either.

#### The steps of `heal()` — experimental

They live in `topo.experimental`: they are meant to be used, but making them stable
would freeze how the algorithm inside is built. A step that a real recipe
proves solid is promoted to stable in a minor.

`heal()` is a recipe: it composes these steps, in the order below, and writes the
warnings that tell their story. Exposed for those who compose their own (snapdraw: for example
stopping before `build_hierarchy`, until it has decided for itself what a
contour inside another means). The same pieces as `heal()`, no criterion
duplicated.

```python
topo.experimental.prepare(edges, is_structural=None) -> Prepared
topo.experimental.normalize(edges, gap, *, keep_junctions) -> Normalized
topo.experimental.merge_collinear_overlaps(edges, keep_junctions=False) -> list[Edge]
topo.experimental.merge_cocircular_overlaps(edges) -> list[Edge]
topo.experimental.near_copies(edges, distance) -> list[NearCopy]
topo.experimental.merge_near_copies(edges, *, distance) -> list[Edge]
topo.experimental.weld_degenerate_linesegs(edges) -> list[Edge]
topo.experimental.refit_tessellations(edges, ...) -> list[Edge]
topo.experimental.split_labeled(edges, is_structural=None) -> tuple[list[Edge], list[Edge]]
topo.experimental.close_near_full_arcs(edges, tolerance, max_missing_angle=math.radians(topo.precision.NEAR_FULL_ARC_MISSING_DEG))
    -> tuple[list[Edge], int]
topo.experimental.close_free_gaps(edges, tolerance) -> list[Edge]
topo.experimental.dangling_splines(edges) -> list[Edge]
topo.experimental.split_at_crossings(edges, tolerance, cut_crossings=True) -> NodedEdges
topo.experimental.non_contour_pieces(noded, tolerance) -> set[int]
topo.experimental.find_non_contour_edges(edges, tolerance) -> set[int]
topo.experimental.find_joining_edges(edges, candidate_ids) -> list[Edge]
topo.experimental.free_ends(edges, epsilon=0.0) -> list[tuple[point, float]]
topo.experimental.face_loops(edges, epsilon=GRAPH_EPSILON) -> list[loop]   # GRAPH_EPSILON = SAME_POINT
topo.experimental.structural_loops(loops, is_structural=None) -> list[loop]
topo.experimental.loops_to_curves(loops) -> list[ClosedCurve | OpenCurve]
topo.experimental.loose_curves(edges) -> list[ClosedCurve | OpenCurve]
topo.experimental.build_hierarchy(features, label="", *, copies=None)
    -> tuple[list[Cluster], list]
```

The foundations are the same for every reading: `faces()`, `outlines()` and
a recipe composed by a caller go through the same functions.

| step | takes → returns | what it does |
|---|---|---|
| `prepare` | `list[Edge]` → `Prepared` (`edges`, `labeled`, `welded`) | non-structural roles set aside (`split_labeled`), then the nodes decided once: from the real points, endpoints within `GRAPH_EPSILON` (= `SAME_POINT`) are one node. |
| `normalize` | `list[Edge]`, `gap` → `Normalized` (`edges` and the counts of each step) | tessellations refitted, duplicates merged, degenerate strokes welded, near-full arcs closed, gaps closed: the same cleanups for everyone. `gap` already with the margin (`reach(tolerance)`). `keep_junctions`: two collinear pieces that touch only at a junction are not merged. |
| `merge_collinear_overlaps` | `list[Edge]` → `list[Edge]` | merges lines drawn as overlapping pieces, judging "same line" on the true segments. |
| `near_copies` | `list[Edge]`, `distance` → `list[NearCopy]` | the pairs of lines with the same role where the shorter lies wholly over the longer (both ends project inside it) within `distance`, not already the same line when the role is unassigned (`merge_collinear_overlaps` takes those; an assigned role is never merged there, so an exact copy with a role is a pair here); each copy once, with its nearest line, nearest first. `NearCopy`: `kept` (the longer), `copy`, `offset` (mm), `at` (the copy's midpoint). What the `near-copy` warning reports; nothing is changed. |
| `merge_near_copies` | `list[Edge]`, `distance` → `list[Edge]` | drops the `copy` of every pair `near_copies` finds, keeping the longer line. |
| `merge_cocircular_overlaps` | `list[Edge]` → `list[Edge]` | the same on co-circular arcs. |
| `weld_degenerate_linesegs` | `list[Edge]` → `list[Edge]` | welds `LineSeg`s under `SAME_POINT` into a single node; a wider group is a piecewise curve and stays. |
| `split_labeled` | `list[Edge]` → `(kept, labelled)` | sets aside the edges with an already decided, non-structural role. Without `is_structural`, only `outer`/`inner` are structural. |
| `close_near_full_arcs` | `list[Edge]` → `(edges, n_closed)` | the arcs (`CircleSeg`) with free ends on the same circle are joined across every gap within `tolerance` **and** within `max_missing_angle` (default `topo.precision.NEAR_FULL_ARC_MISSING_DEG` = 2°, in radians): all closed gives a `CircleSeg`, otherwise an `CircleSeg` open on the remaining gaps; `n` = edges rebuilt. `tolerance=math.inf` leaves only the angle. |
| `close_free_gaps` | `list[Edge]` → `list[Edge]` | every free endpoint closes onto the nearest point of the network within `tolerance`: another free endpoint (meeting or segment, each endpoint at most one gap) or the point where its curve, continued, meets another edge — never with a bridge across. An endpoint whose two nearest points tie does not choose. |
| `dangling_splines` | `list[Edge]` → `list[Edge]` | the open `BSplineSeg`s with one unconnected endpoint — diagnostics only. |
| `split_at_crossings` | `list[Edge]` → `NodedEdges` | the planar network: every contact decided once on the true curves. `cut_crossings`: a crossing cuts too — yes for `outlines()`, no for the network of `heal()` (the cut is made by the reading); the crossings are in `crossings` anyway. `NodedEdges.whole(loop)` gives back the original edge where a loop runs along all its pieces. |
| `non_contour_pieces` | `NodedEdges` → `set[id(piece)]` | the pieces that do not close a contour (chords and bridges), on the network: the same judgement for every reading. |
| `find_non_contour_edges` | `list[Edge]` → `set[id(Edge)]` | the same, on whole edges (all their pieces non-contour). `non_contour_candidates(doc)` is the same thing on a document. |
| `find_joining_edges` | `list[Edge]`, `set[id]` → `list[Edge]` | among the candidates, the edges that join two shapes that would otherwise be detached: heal() reports them in a warning. |
| `free_ends` | `list[Edge]`, `epsilon` → `[(point, mm)]` | the endpoints that no other edge touches, with the distance from the nearest node. |
| `face_loops` | `list[Edge]` → `list[loop]` | the loops of the bounded faces of the network, split into simple loops (two lobes touching at a point are two loops), counter-clockwise, plus the pieces closed on their own. The walk is that of the outer face, taken on each side of each edge: no choice depends on the order. |
| `structural_loops` | loop → loop | keeps the loops with no edge of a non-structural role. |
| `loops_to_curves` | loop → `list[ClosedCurve \| OpenCurve]` | one `ClosedCurve` per loop, native geometry; a loop that does not make a contour (zero area, micro-circle) comes back as one `OpenCurve` per edge, never lost. |
| `loose_curves` | `list[Edge]` → `list[ClosedCurve \| OpenCurve]` | the curves of `loose`, one rule for all: a piece that closes on its own is a `ClosedCurve`, the rest one `OpenCurve` per edge; role intact. |
| `build_hierarchy` | feature → `(cluster, loose)` | containment tree: each root a `Cluster`, the descendants `inners` with `depth`/`parent`; `loose` is every other curve, whatever its role. A contour given twice is in the tree once, the others in `loose` and in the list `copies`, if given. |

None **mutates** the input: they return new lists/objects.

```python
# the recipe of heal() up to the closed contours, without hierarchy
x = topo.experimental
prepared = x.prepare(doc.edges, is_structural)
edges = x.normalize(prepared.edges, 0.1 + 1e-6, keep_junctions=True).edges
noded = x.split_at_crossings(edges, 0.1, cut_crossings=False)
non_contour = x.non_contour_pieces(noded, 0.1)
loops = [noded.whole(l) for l in x.face_loops([p for p in noded.pieces if id(p) not in non_contour])]
curves = x.loops_to_curves(x.structural_loops(loops, is_structural))
```

---

### `Network.outlines`

```python
topo.heal(doc, max_gap=g).outlines() -> Result
```

The second reading of a repaired network, beside `faces()`: **by outlines**.
`faces()` rebuilds the topology from the inside (which loops close, what
lies inside what) and finds the figure by containment. `outlines()` reads the geometry
from the outside. The repair is already done by `heal()` (gaps up to `max_gap`,
tessellations refitted, duplicates merged); `outlines()`:

1. separates the **groups**: the edges that touch, within `max_gap` (`touching_groups`);
2. for each group makes the network **planar** (`split_at_crossings`, crossings
   cut);
3. the **outline** is the border of the outer face of the network (`outer_face`) —
   edges walked there and back (axes, protruding marks) are not
   outline;
4. every outline that does not lie inside another is a `Cluster` with only the `outer`;
   a group that lies inside another, with its outline or without, is not a
   cluster;
5. everything else — closed or open, inside or outside the outline — goes into
   `loose`, from the repaired network, with the role it had (`unknown` if
   nobody decided one) and with `cluster_ref`, the index of the cluster that
   contains or touches it (`None` outside all of them).

**When to use it instead of `faces()`**: figures made of several projections side by
side, a projected 3D figure, silhouettes with nearly coincident lines
where the graph of `faces()` is ambiguous. For flat silhouettes (one or more
separate figures, exact geometry to be stitched) `faces()` remains.

**No `inner`**: the closed loops inside an outline go into `loose`
as `ClosedCurve`, without saying what they are. Two outer outlines are two
clusters however close they are: there is no distance between figures. With
a border around everything, therefore, the only cluster is the border: removing it (or giving
a role to it, or to any other enclosing curve) is the caller's
job. What a cluster is is decided by whoever uses it.

The numbers are those of `heal()` (`SAME_POINT` for nodes, `net.max_gap`); `max_gap`
is also the distance at which two edges belong to the same group.

**Returns** a `Result` with one `Cluster` per outline, sorted by the area of the
outer contour. Invalid network (`net.errors`) or no closed outline →
`is_valid=False`, `errors` populated.

```python
doc = topo_dxf.load_dxf("input.dxf")
result = topo.heal(doc, max_gap=0.5).outlines()
for cluster in result.clusters:          # one view / one part per cluster
    print(cluster.outer.area)
```

#### The building blocks of `outlines()` — experimental

In `topo.experimental`, like the steps of `heal()`. Exposed for those who compose their own recipe (snapdraw: removing frame and title block
by role, then reading the views) — the same pieces, no criterion duplicated.

```python
topo.experimental.read_outlines(edges, tolerance, max_gap) -> list[OutlineReading]
topo.experimental.read_outline(edges, tolerance, max_gap) -> OutlineReading
topo.experimental.touching_groups(edges, gap_tolerance) -> list[TouchingGroup]
topo.experimental.split_at_crossings(edges, tolerance, cut_crossings=True) -> NodedEdges
topo.experimental.outer_face(edges, epsilon=0.0) -> OuterFace | None
topo.experimental.refit_tessellations(edges, max_segment=0.1, min_run=10,
                          tolerance=0.02) -> list[Edge]
```

| function | takes → returns | what it does |
|---|---|---|
| `read_outlines` | `list[Edge]` → `list[OutlineReading]` | the same repair as `heal()` on loose edges, then the touching groups + `read_outline` for each + nesting (`nested_in`, also for a group with no outline lying entirely inside another). It is `outlines()` before it becomes a `Result`. |
| `read_outline` | `list[Edge]` → `OutlineReading` | one group: the same repair as `heal()`, planar network, outer face, the rest classified. |
| `touching_groups` | `list[Edge]` → `list[TouchingGroup]` | the groups of edges that touch: union-find on the pairs at true distance `<= gap_tolerance` (STRtree), chained. No notion of closure or of inside. `TouchingGroup`: `edges`, `bbox`, `.width`, `.height`. |
| `split_at_crossings` | `list[Edge]` → `NodedEdges` | planar network: every contact is decided once per pair of edges, on the true curves — a crossing, an endpoint within `GRAPH_EPSILON` (= `SAME_POINT`, 0.001 mm) of the other curve (T or two endpoints), two curves that pass within `GRAPH_EPSILON` (= `SAME_POINT`) without crossing — and gives a single node tuple for all the edges it touches (union-find; never the two endpoints of the same edge). Several meetings of the same pair within `tolerance` along one of the two edges are a single contact (the two roots of a near-tangency). Every type is cut, splines and ellipses included (a periodic spline stays whole). `NodedEdges.parent_of(piece)` gives the original `Edge`, `.crossings` the interior crossings. |
| `outer_face` | `list[Edge]` (planar network) → `OuterFace \| None` | border of the outer face, per component, the one of largest area; `spurs` = edges walked there and back. |
| `parallel_families` | `(strokes, *, tolerance) -> list[ParallelFamily]` | strokes (`(start, end)` or anything with `start`/`end`) split by direction, then by line: a stroke joins the family of the first stroke it is parallel to, its two ends at distances from that line that differ by at most `tolerance`; strokes of a family on one line (offsets within `tolerance` of the row's first) make a `ParallelRow`. `ParallelFamily`: `direction` (unit vector, x > 0), `rows`. `ParallelRow`: `offset` (from the first row, along the direction turned 90° counter-clockwise), `members` (input indices, in order along the line), `intervals` (low, high along the direction). Null strokes are left out. Step, missing rows, what a family means: the caller's. |
| `refit_tessellations` | `list[Edge]` → `list[Edge]` | chains of short `LineSeg`s (a curve written as points) refitted by `simplify_points` (lines, arcs, ellipses, splines within `tolerance`, the simplest that fits; a corner where no smooth curve passes within `tolerance` over `max_segment`); chain endpoints on the original nodes. |

None **mutates** the input: they return new lists/objects.

`topo.experimental.OutlineReading` — what was decided on a group, piece by piece:

| field | type | meaning |
|---|---|---|
| `edges` | `list[Edge]` | the edges of the group, as they arrive |
| `outer` | `OuterFace \| None` | outer contour (`segments`, `styles`, `edges`, `spurs`; the polygon with `topo.to_shapely(outer)`) |
| `spurs` | `list[Edge]` | edges walked there and back from the contour |
| `outside` | `list[Edge]` | pieces of the group left outside the contour (detached network) |
| `non_contour` | `list[Edge]` | non-contour candidates, same criterion as `faces()` |
| `unclassified` | `list[Edge]` | the rest |
| `nested_in` | `int \| None` | index of the outermost group that contains it |

### `topo.experimental.parity_faces` — a third reading, by parity (experimental)

```python
topo.experimental.parity_faces(net) -> Result      # result.reading == "parity"
```

Reads the network so that every remaining line separates an inside face from an outside one. Same `Result` as
`faces()` (clusters, inners by containment, `loose`, diagnostics); crossings are cut; edges with a decided
non-structural role take no part.

- **Guaranteed — every node of even degree.** The faces of a planar network admit an inside/outside labelling with
  every line a contour if and only if every node has even degree, and then the labelling is unique (the colour of a
  face is the parity of the lines crossed to reach it from outside: the even-odd rule). Here the reading is the only one
  that keeps every line, and it does not depend on the frame.
- **Chosen — a node of odd degree.** No reading keeps every line. Free ends and bridges go first (the same face on both
  sides, never a contour). Then the set of lines that leaves every node even, removing first the least length of the
  outer boundary, then the least length overall: a minimum T-join, exact on integer lengths. This minimum is a choice
  ("change the geometry as little as possible"), not a theorem.
- **Declared limit — ties.** Where two such sets have the same length (symmetric figures: a stadium crossed by two axes),
  the coordinates decide which one goes, so a moved or mirrored figure can read differently: 108 of the 631 files
  in `tests/` do. This is why it is not `faces()`.

New diagnostics: `rim-cut` (warning: part of the outer boundary had to go), `face-colour` (warning: two neighbouring
faces read the same side, where the walk round a node does not order tangent branches).

---


## Geometry — `topo.geometry`

**Constructing** (`topo.geometry.<name>`, they return a list of segments,
a closed loop, to be passed to `topo.load_segments`). The arguments are the
measures that `contour_shape` returns, so `contour_shape(rectangle(80, 30,
angle=20))` gives back 80, 30, 20:

| constructor | shape |
|---|---|
| `polygon(points)` | the polygon through the given points, closed on its own; at least 3 points |
| `rectangle(length, width, *, center=(0, 0), angle=0)` | rectangle, long side at `angle` degrees |
| `rounded_rectangle(length, width, radius, *, center=(0, 0), angle=0)` | overall `length` × `width`, four true arcs of `radius`; `ValueError` unless 0 < 2·`radius` < both sides (at the limit: `stadium`, `circle`) |
| `regular_polygon(sides, radius, *, center=(0, 0), angle=0)` | regular polygon inscribed in the circle of radius `radius`, first vertex at `angle` |
| `circle(radius, *, center=(0, 0))` | a `CircleSeg` |
| `ellipse(length, width, *, center=(0, 0), angle=0)` | a whole `EllipseSeg`, axes `length` × `width` (`length` >= `width`), long axis at `angle` |
| `superellipse(length, width, exponent, *, center=(0, 0), angle=0)` | the Lamé curve \|2x/length\|ⁿ + \|2y/width\|ⁿ = 1, n = `exponent` > 2 (2 is the ellipse, growing n tends to the rectangle): eight `FormulaSeg`, tangent at the joints; `ValueError` for n <= 2 or so large that it is the rectangle |
| `stadium(length, width, *, center=(0, 0), angle=0)` | two true semicircles (`CircleSeg`) and two parallel sides; overall `length` × `width` |
| `triangle(a, b, c, *, start=(0, 0), angle=0)` | the triangle with sides `a`, `b`, `c`; side `a` from `start` at `angle` degrees |
| `right_triangle(leg_a, leg_b, *, start=(0, 0), angle=0)` | the right triangle with the right angle at `start`; `leg_a` at `angle`, `leg_b` at `angle` + 90° |
| `arc_through(start, middle, end)` | the arc from `start` to `end` through `middle`, a `CircleSeg`; `ValueError` if the points are aligned or two coincide |
| `arc_from_bulge(start, end, bulge)` | the arc whose height over half its chord is `bulge` = tan(sweep / 4): positive counter-clockwise, ±1 half a turn; `ValueError` for bulge 0 (a straight line) or not finite, or coincident ends |
| `bezier(control_points)` | the Bézier curve of any degree, an exact `BSplineSeg` (a `LineSeg` on two points); `ValueError` with fewer than 2 points or all coincident |
| `parabola(length, width, *, vertex=(0, 0), angle=0)` | the symmetric arch `length` deep along its axis and `width` wide at the opening, a `ParabolaSeg`; the axis leaves `vertex` at `angle` towards the opening |
| `hyperbola(length, width, semi_axis, *, vertex=(0, 0), angle=0)` | the same arch on one branch of a hyperbola, a `HyperbolaSeg`; `semi_axis` is the distance centre–vertex |
| `blend(start, start_direction, end, end_direction, *, continuity=1)` | the polynomial curve joining two ends along their directions: cubic, tangent (G1); `continuity=2` quintic with zero curvature at the ends (G2 with lines). An exact `BSplineSeg` |
| `polynomial(coefficients, x_from, x_to)` | the graph of y = c0 + c1·x + … as an exact Bézier `BSplineSeg` (a `LineSeg` up to degree 1) |
| `involute(base_radius, end, *, start=0, center=(0, 0), angle=0)` | the involute of a circle, unwinding angle `start`..`end` in radians, an `InvoluteSeg` |
| `trochoid(radius, distance, end, *, start=0, origin=(0, 0), angle=0)` | the path of a point at `distance` from the centre of a circle rolling on a line, rolling angle `start`..`end` in radians, a `FormulaSeg`; `distance` = `radius` is the cycloid |
| `epitrochoid(fixed_radius, rolling_radius, distance, end, *, start=0, center=(0, 0), angle=0)` | the same, rolling outside a circle; `start`..`end` is the angle of the line of the centres, in radians; `distance` = `rolling_radius` is the epicycloid. Closes after as many turns as the denominator of fixed / rolling in lowest terms |
| `hypotrochoid(fixed_radius, rolling_radius, distance, end, *, start=0, center=(0, 0), angle=0)` | the same, rolling inside; `ValueError` unless the rolling circle is the smaller, and for the one hypocycloid that is a straight line (fixed = 2 · rolling) |
| `archimedean_spiral(pitch, end, *, start=0, center=(0, 0), angle=0)` | radius growing by `pitch` every turn, turning angle `start`..`end` in radians, >= 0, a `FormulaSeg` |
| `logarithmic_spiral(radius, growth, end, *, start=0, center=(0, 0), angle=0)` | radius multiplied by `growth` every turn, `radius` at turning angle 0, a `FormulaSeg`; `growth` 1 (a circle) refused |
| `clothoid(a, length, *, start=(0, 0), angle=0, left=True)` | the Euler spiral from zero curvature, `length` along the curve, a `ClothoidSeg` |
| `arc_corner(corner, direction_in, direction_out, radius=None, *, distance=None)` | the arc in place of the corner of a line arriving along `direction_in` and one leaving along `direction_out`, tangent to both. A `CircleSeg` |
| `blend_corner(corner, direction_in, direction_out, radius=None, *, distance=None, continuity=1)` | the `blend` in place of the same corner: cubic (G1), or with `continuity=2` quintic, curvature 0 at both ends (G2 with both lines). A `BSplineSeg` |
| `clothoid_corner(corner, direction_in, direction_out, radius=None, *, distance=None)` | the two equal clothoids, head to tail, in place of the same corner: curvature 0 at both ends (G2 with both lines), growing linearly up to the joint, each piece `radius·deflection` long. Returns `list[ClothoidSeg]` |

The three `*_corner` take the same corner and the same size, so one can take the place of
another: either the smallest `radius` of the curve, or the `distance` of its ends from
`corner` along the two lines (how much of each line it uses). `ValueError` if both or
neither is given, if it is not positive, or if the directions are parallel. They build the
curve only: the lines are to be trimmed at `chain[0].endpoints()[0]` and
`chain[-1].endpoints()[1]`.

In the arches, the paths of a rolling circle and the spirals a measure that is not
positive, or `start` equal to `end`, is a `ValueError`. The epi- and hypotrochoid and
the spirals go round counter-clockwise; `.mirrored()` gives the other hand.

Rhombi, trapezoids and every other shape with straight sides are a `polygon`.

**Reading**:

The geometric facts all live in `topo.geometry` (the package
`topo/core/geometry/`) and are called in full,
`topo.geometry.<name>(...)`, without importing the name on its own. Geometric
names: "circle", never "hole". The basic measures (length of a
segment, the vertices of an open trace, strokes on axes) are public; what
remains in the submodules of `topo.core.geometry` (point sequences, fitting,
intervals, …) is internal, with no guarantees. `python scripts/gen_index.py` writes the list with `file:line`
to `docs/INDEX.md` (generated locally, not in git).

### `contour_shape`

```python
topo.geometry.contour_shape(item) -> ContourShape | None
```

The shape of a closed contour (`Contour`, an object with `.segments`
the list of segments, or a raw `Edge`: its one segment): `circle`, `ellipse`, `stadium` (two
equal semicircles and two parallel lines — a geometric name, not "slot"),
`rectangle`, `polygon` (lines only), `other`. A geometric
fact, not a feature: `circle` does not mean anything beyond a circle: any meaning is decided by whoever reads
the geometry. It holds equally on `faces()` and on `outlines()`. Consecutive
segments on the same line or circumference are recomposed first.
Every measure of the shape agrees within `SAME_POINT` (0.001 mm); there is
no tolerance to pass: a rectangle off by more is a `polygon`.

**Closed and stable list**: `kind` is a `ShapeKind` (`str`, so
`kind == "circle"` works) and in 1.x no other kinds are born and no
contour changes kind. A shape has a name only if centre, length,
width and angle determine it; a filleted rectangle, an arc slot,
a hexagon are `other` or `polygon`. The rules read the primitives as they are:
an ellipse with axes equal within `SAME_POINT` is a `circle`, a
circle made of splines stays `other`.

`ContourShape`: `kind`, `center`, `length` (major; circle: diameter;
ellipse: major axis; stadium: overall), `width` (minor; ellipse: minor
axis; stadium: 2 × radius), `angle` (degrees
[0, 180) of the long axis, `None` for the circle), `sides` (segments after
recomposition), `diameter` (circle only), `.to_dict()`.

**Mutates** nothing.

---

### `oriented_bbox`, `OrientedBox`

```python
topo.geometry.oriented_bbox(segments) -> OrientedBox      # OrientedBox(center, length, width, angle)
```

The rectangle of smallest area around the primitives `segments` (a ring, an open chain, or loose
pieces), at whatever angle. Its sides touch the true curves, not a polyline. `center` is the centre
of the rectangle (`contour_shape` gives the centroid of the area for a generic shape), `length` >= `width`,
`angle` the degrees in [0, 180) of the long side. Where several rectangles are equally small (a circle,
an equilateral triangle) the one with the smallest angle. A straight line has a box of width 0.
The box along the axes is `contour.bbox`.

```python
box = topo.geometry.oriented_bbox(contour.segments)
frame = topo.geometry.rectangle(box.length, box.width, center=box.center, angle=box.angle)
```

**Mutates** nothing. **Raises** `ValueError` if `segments` is empty.

---

### `concentric_groups`

```python
topo.geometry.concentric_groups(items, *, tolerance) -> list[ConcentricGroup]
```

The circular contours of `items` (as for `contour_shape`; a raw `Edge` counts as
its one segment, so this works before `heal()`) grouped by centre: each circle is in exactly one group, even alone; non-circular ones do not
appear. `tolerance` is the maximum distance between centres, in the
units of the input; among several groups within `tolerance` a circle joins the nearest.
At equal diameter the reference of the group is the first given; groups sorted
by centre (x, y), ties within noise: the partition does not depend on the
reference. A geometric fact: two concentric circles are not a countersink,
how to pair them is decided by the consumer.

`ConcentricGroup`: `center` (of the smallest circle), `items` and `shapes`
(`ContourShape`) from smallest to largest radius, `diameters`.

**Mutates** nothing.

---

### `arcs_around`

```python
topo.geometry.arcs_around(center, radius, arcs, *, tolerance) -> list[ArcAround]
```

The arcs (`CircleSeg`) of `arcs` concentric to the circle (`center`, `radius`) within
`tolerance` and larger than it, from nearest to farthest. No threshold
on the angle: any angular criterion on those arcs is the consumer's.

`ArcAround`: `arc`, `sweep` (degrees, in the direction of the arc), `radius_ratio`
(radius of the arc / `radius`).

**Mutates** nothing.

---

### `splits_contour`

```python
topo.geometry.splits_contour(contour, start, end, *, reach=0.0) -> bool
```

The chord `start`-`end`, extended by `reach` at both ends, divides the region
of the contour into two or more parts: a stretch of it runs from edge to edge passing
through the inside; a touch or a stretch along the edge does not divide. `contour` is a `Contour`,
anything that carries a closed loop of `segments`, or the list of segments.
Computed on the primitives: an arc is the true arc, not chords. A geometric fact: what that chord means
is decided by the consumer.

**Mutates** nothing.

---

### `bridged_runs`

```python
topo.geometry.bridged_runs(segments, bridges, *, tolerance) -> list[CollinearRun]
```

Rows of two or more strokes on the same line where the space between one stroke and the
next lies entirely inside one of the contours of `bridges` (for example the voids
of a part; a `Contour`, a loop of `segments` or the list of segments, border
included, computed on the primitives). A stroke is a pair `(start, end)` or
anything that carries `start`/`end` (a `LineSeg`, an `Edge`);
`tolerance` (mm, chosen by the caller) is the maximum distance of a stroke's ends from the
line: a difference of direction is in it, there is no separate angle. Strokes left alone do not appear.

`CollinearRun`: `start`, `end` (the outer ends of the row), `members` (indices into
`segments`, in order along the line).

**Mutates** nothing.

---

### `intersections`, `Intersection`, `overlaps`, `Overlap`

```python
topo.geometry.intersections(a, b) -> list[Intersection]   # Intersection((x, y), t_a, t_b, kind)
topo.geometry.overlaps(a, b) -> list[Overlap]             # Overlap(start, end, t_a, t_b)
```

`intersections`: the points where two primitives meet: crossings and touches, endpoints included.
Exact between `LineSeg`, `CircleSeg`, and between a line and any conic (closed form); on `BSplineSeg` and
`EllipseSeg` within `SAME_POINT` (0.001), because there is no closed
form. Two overlapping strokes (same line, same circle) give no points: their
meeting is a stretch, given by `overlaps`; two strokes of one line or one circle that only touch end to end give
that point.

An `Intersection` is the tuple `(x, y)` (used as any point: `x, y = p`, `math.dist(p, q)`, `p == (2, 0)`) with
`t_a`, `t_b`, the parameter of the point on `a` and on `b` (the `t` of `point_at`, in `t_range`: exactly an end of
it when the point is within float noise of that end; nan on a spline whose knots do not define it), and `kind`:

- `"end"`: an end of either curve (which one, its exact `t` says); a full circle or ellipse has no ends;
- `"tangent"`: the two directions closer than the angle at which two curves stay within float noise of each other
  for more than `SAME_POINT` (sin θ < 2·`FLOAT_NOISE`/`SAME_POINT`, about 0.11°);
- `"crossing"`: otherwise.

`overlaps`: the stretches longer than float noise that `a` and `b` share, each from `start` to `end` in the
direction of `a`; `t_a`, `t_b` the parameters of `start` and `end` on each (`t_b` decreases when `b` runs the
other way; on a full circle a stretch across its start has `t[0] > t[1]`, the whole circle `t[0] == t[1]`). Exact
between lines and between arcs and circles. A line and a conic, or two conics of different kinds, share no stretch
(they meet in at most four points), however close they run: an arc of radius 1e9 along a line is still an arc.

```python
a = topo.primitives.LineSeg(start=(0, 0), end=(10, 0))
b = topo.primitives.LineSeg(start=(15, 0), end=(5, 0))
topo.geometry.intersections(a, b)   # []
topo.geometry.overlaps(a, b)        # [Overlap(start=(5.0, 0.0), end=(10.0, 0.0), t_a=(0.5, 1.0), t_b=(1.0, 0.5))]
```

**Mutates** nothing. **Raises** (`overlaps`) `NotImplementedError` for the pairs that can share a stretch but are
not computed: two ellipses, parabolas or hyperbolas, a spline or another curve with anything.

---

### `is_ccw`

```python
topo.geometry.is_ccw(segments) -> bool
```

True if the ring `segments` (head to tail, like `contour.segments`) runs counter-clockwise: its
interior is on the left of the direction of travel. Exact on the primitives, not on a polyline.
In what `contour_minus` and `contour_union` return, a hole runs opposite to the outers.
A ring that crosses itself answers for the larger area.

```python
rings = topo.geometry.contour_minus(plate, disc)
holes = [r for r in rings if topo.geometry.is_ccw(r) != topo.geometry.is_ccw(plate)]
```

**Mutates** nothing. **Raises** `ValueError` if the segments do not close, or enclose no area.

---

### `contour_corners`

```python
topo.geometry.contour_corners(segments) -> list[ContourPoint]
```

Every corner of the ring `segments` (head to tail, like `contour.segments`), in its order: the
same `ContourPoint` that `point_on_contour` gives at a vertex. `turn_deg` is how much the contour
turns there: the interior angle is `180 - turn_deg` at a convex corner, `180 + turn_deg` at a
concave one. Joints that continue smoothly (a fillet) are left out; a circle has none. A
kink inside one primitive (a spline) is not a joint and is not seen.

```python
concave = [c.point for c in topo.geometry.contour_corners(contour.segments) if c.concave]
```

**Mutates** nothing. **Raises** `ValueError` if the segments do not close.

---

### `point_on_contour`, `ContourPoint`

```python
topo.geometry.point_on_contour(segments, point, *, tolerance=0.001) -> ContourPoint | None
```

Where `point` falls on the ring `segments` (head to tail, like `contour.segments`).
`ContourPoint`: `point`, `kind` (`"vertex"` two sides with an angle, `"smooth"`
two sides that continue into one another — a fillet: along the longer side one strays
less than `SAME_POINT` from the other's direction —, `"edge"` in the middle of a
side), `segments` (indices: incoming and outgoing for a vertex, a single one for a
side), `turn_deg`, `concave` (the interior occupies more than half a turn). The tangents
are exact; concave or convex is told by the direction of the ring. None if `point`
is farther than `tolerance`.

**Mutates** nothing.

---

### `nearest_point`

```python
topo.geometry.nearest_point(segments, point) -> Point
```

The point of the primitives `segments` nearest to `point`, even in the middle of a
side. Exact on lines, arcs and circles; on splines and ellipses refined on the true
curve, not on its polyline.
`point` may be anywhere (a click, the centre of another figure): to know
where the result falls on the contour, pass it to `point_on_contour`.

**Mutates** nothing. **Raises** `ValueError` if `segments` is empty.

---

### `tangent_at`

```python
topo.geometry.tangent_at(segment, point) -> (x, y)
```

The unit direction of travel of the primitive `segment` at its point nearest to `point`,
from the curve's own derivative. The normal to the left is `(-y, x)`, the one to the right `(y, -x)`.
It takes one primitive, not a ring: at a joint there are two directions, one for each side.
At a cusp it is the direction the curve leaves along; at a cusp that is its end, the one it
arrives along. With the parameter in hand, `segment.derivative_at(t)` is the same direction,
not of unit length.

**Mutates** nothing.

---

### `gap`, `Gap`

```python
topo.geometry.gap(a, b) -> Gap        # Gap(distance, on_a, on_b, index_a, t_a, index_b, t_b)
```

The minimum distance between the boundaries `a` and `b`, and the closest pair of points: `on_a` on `a`, `on_b` on
`b`. `index_a`, `t_a`: the primitive of `a` that `on_a` falls on (the first one, at a vertex) and its parameter
there (the `t` of `point_at`); the same for `b`. Each of `a` and `b` is a `Contour`, any object with `.segments`, a
list of primitives (a ring, or open pieces), or one primitive. Boundaries that
touch or cross give 0 within float noise: compare with a small threshold (1e-6 mm), never with `== 0`. One
boundary inside the other gives the distance between the two boundaries, not 0: it is about boundaries, not regions.
It is the nearest of the minima `gaps` finds, on the true curves.

```python
cluster = result.clusters[0]
g = topo.geometry.gap(cluster.inners[0], cluster.outer)
g.distance       # 0.0 where the inner touches the outer
```

**Mutates** nothing. **Raises** `ValueError` if `a` or `b` is empty.

---

### `gaps`

```python
topo.geometry.gaps(a, b=None, *, within) -> list[Gap]
```

Every local minimum of the distance between the boundaries `a` and `b` that is at most `within`, nearest first.
Without `b`, the minima of `a` with itself: between its primitives, inside one curve, between its rings — a neck,
a slot, two sides of one contour closer than a given width. `a` and `b` are taken as `gap` takes them.

A minimum is a pair of points facing each other (the chord perpendicular to both curves), or a corner or an end
that no move along either curve brings closer; a crossing is a minimum at 0. Within one curve, two points with less
than `SAME_POINT` of curve between them are one point: a joint, a tip, a cusp is never a minimum. Two stretches at
constant distance (parallel lines, concentric arcs, the straight walls of a spline) give one `Gap`, halfway along the
stretch of `a`, or at the start of `a` when it goes all the way round; constant means within float noise. Found on the
true curves of every primitive type: pieces with a proved enclosure, a Newton descent on each pair of pieces closer
than `within`.

```python
for g in topo.geometry.gaps(contour, within=1.0):
    g.distance, g.on_a, g.on_b      # where the contour comes closer to itself than 1 mm
```

**Mutates** nothing. **Raises** `ValueError` if a boundary is empty or `within` is not a finite number >= 0.

---

### `hausdorff`

```python
topo.geometry.hausdorff(a, b, *, tolerance=0.001) -> Gap
```

The Hausdorff distance: the farthest any point of `a` is from `b`, or any point of `b` from `a`,
whichever is larger. Where `gap` says how near two boundaries come, this says how far they stray:
two boundaries that draw the same curve give 0, however they are cut and whichever way they run.
`a` and `b` are what `gap` takes.

The `Gap` says where: one of `on_a`, `on_b` is the point that strays most, the other the point nearest to
it on the other side. `distance` is measured between the two on the true curves, so it is always
reached; no point strays more than `tolerance` beyond it (two curves that differ by less may give 0).
Between straight lines it is exact to float noise. A smaller `tolerance` costs time on curves.

```python
stray = topo.geometry.hausdorff(before.segments, after.segments)
if stray.distance > 0.05:
    print("moved by", stray.distance, "at", stray.on_a)
```

**Mutates** nothing. **Raises** `ValueError` if `a` or `b` is empty, or `tolerance` is not positive.

---

### `simplify_points`

```python
topo.geometry.simplify_points(points, *, tolerance=POINTS_NOISE, scale, closed=True, corner_turn_deg,
                              arcs=True, spline_degree=3) -> list[MathSeg]
```

A sequence of points (traced from a raster, a curve written as points) back to primitives: a head-to-tail chain
(open: its ends exactly the first and last point; closed: it closes), every point within `tolerance` of it except
the one sample on each side of a corner the sampling had cut off. A line where straight, an arc through its ends
where the radius is constant, else an ellipse or a hyperbola through its ends, a spline within `tolerance` elsewhere;
a piece runs the short way between two consecutive points. A corner where the curve turns at least
`corner_turn_deg` over `scale` (the caller's choice: sparse points cannot tell), or with `None` where no smooth
curve passes within `tolerance` over `scale` (dense points only, as `heal()`'s refit); it comes back sharp at the
crossing of its two sides. `arcs=False`: only lines and splines. Where the points have no corner, consecutive pieces
meet with one direction: a line keeps its own line (its ends may slide along it), the curve beside it leaves along
it (an arc tangent to it if one is within `tolerance`, else a spline), two lines meet through a round; a closed
contour without corners has no seam. Points with a turn sharper than that between two samples (a spike shorter
than `scale`) stay a polygon there.

```python
prims = topo.geometry.simplify_points(traced, tolerance=0.1, scale=2.0, corner_turn_deg=35)
```

**Mutates** nothing. `topo.experimental.simplify_points(points, tolerance, scale, closed, ...)` is the old form,
deprecated in 1.1 (`FutureWarning`), removed in 1.3.

---

### `recognize`

```python
topo.geometry.recognize(segment, *, tolerance=SAME_POINT) -> Recognition | None
```

**Which line, conic, involute or clothoid a primitive is**, within `tolerance` (mm); `None` if none. A DXF
has no parabola and no hyperbola: they come back as splines, and this finds their numbers.

| `Recognition` | |
|---|---|
| `family` | `"line"`, `"circle"`, `"parabola"`, `"ellipse"`, `"hyperbola"`, `"involute"`, `"clothoid"` |
| `segment` | that curve over the same stretch, in the same direction; its fields are the parameters (`vertex`, `focus`, `center`, ...) |
| `deviation` | the farthest a point of the primitive lies from it, mm |

The family with the fewest parameters wins (line 2, circle 3, parabola 4, ellipse and
hyperbola 5; the involute of a circle and the clothoid are tried last, the nearer wins): one with more always comes at least as near. So a **short stretch of any
curve is an arc**: at the default tolerance a parabola with the focus at 5 mm is told
from an arc from about 3.5 mm of length, a 30 x 15 ellipse from a parabola from about
12 mm.

It answers for one primitive, not for a chain. It is a question: nothing is replaced.
`heal()` on its own already turns a spline that is an arc or an ellipse into it.

**Mutates** nothing. **Raises** `ValueError` if `tolerance` is not positive and finite.

```python
found = topo.geometry.recognize(edge.segment)
if found and found.family == "parabola":
    print(found.segment.vertex, found.segment.focus, found.deviation)
```

### `fit_involute`

```python
topo.geometry.fit_involute(curve, *, center=None) -> Recognition | None
```

**The involute of a circle nearest `curve`**, by least squares: a primitive, or a list
head to tail (one curve broken in pieces, or written as strokes). It answers whatever
the distance, so whether the curve *is* that involute is yours to judge: `deviation`
against your limit, `segment.base_radius` against the radius you expect. It works on a
short stretch, where `recognize` answers with a simpler family.

`center`: the centre of the base circle, when known. On a short stretch centre and
radius trade one for the other. Measured on a stretch of 1.7 to 3.5 mm with a base
radius of 18.8 and an error of 0.001 in the points: 0.01 to 1.2 mm off in the radius with the
centre free, under 0.0005 with the centre given. On an exact curve both are exact.

**Returns** a `Recognition` with family `"involute"` and an `InvoluteSeg`; `None` for a
line, a circle, a curve that turns back or passes the cusp.
**Mutates** nothing. **Raises** `ValueError` if `curve` is empty or not head to tail.

```python
found = topo.geometry.fit_involute(edge.segment, center=(0, 0))
right = found and found.deviation < 0.005 and abs(found.segment.base_radius - 18.794) < 0.005
```

### `fit_clothoid`

```python
topo.geometry.fit_clothoid(curve) -> Recognition | None
```

**The clothoid (Euler spiral) nearest `curve`**, by least squares: a primitive, or a
list head to tail (one curve broken in pieces, or written as strokes). As
`fit_involute`, it answers whatever the distance: judge `deviation` against your limit
and `segment.a` against the parameter you expect.

`segment.origin` is the point of zero curvature and the parameters are arc lengths from
there, so a transition that leaves a straight line has `start_param` or `end_param` at 0.
At arc length s the radius is `a`² / s. The corner made by `clothoid_corner` is two
clothoids: ask for each.

On an exact curve the numbers are exact. Measured on strokes with an error of 0.001 in
the points, transitions from a line to a radius of 10: `a` off by up to 0.25 on a length
of 2 (`a` 4.5), 0.08 on 4, 0.01 on 15.

**Returns** a `Recognition` with family `"clothoid"` and a `ClothoidSeg`; `None` for a
line, a circle, a curve that turns back.
**Mutates** nothing. **Raises** `ValueError` if `curve` is empty or not head to tail.

```python
found = topo.geometry.fit_clothoid(edge.segment)
if found and found.deviation < 0.005:
    print(found.segment.a, found.segment.origin)
```

### `polynomial_coefficients`

```python
topo.geometry.polynomial_coefficients(segment) -> tuple[float, ...] | None
```

The coefficients `(c0, c1, c2, ...)` of y = c0 + c1·x + c2·x² + … if the primitive `segment` is the graph of a
polynomial, else `None`: the inverse of `polynomial`. A line that is not vertical has two (one if
horizontal), a parabola with a vertical axis three. A spline or a formula has them when its x runs
evenly while y is a polynomial; inner knots do not matter if the curve is the same polynomial on both sides.

It is not a fit: the graph lies on the curve within `FLOAT_NOISE` (1e-6 mm), or the answer is `None`. A
last term that moves no point by more than that is left out. The question is about x and y as they are: the
same curve turned by an angle is no longer a graph of the same kind. Coefficients refer to x = 0; for a
curve far from it, move it near first (`segment.translated`), or the low ones carry rounding, magnified.

```python
(arch,) = topo.geometry.polynomial([1, 0, -0.5], -3, 3)
topo.geometry.polynomial_coefficients(arch)        # (1.0, 0.0, -0.5), within float noise
```

**Mutates** nothing. **Raises** `ValueError` on a formula with a power above 100.

---

### `simplify_spline`

```python
topo.geometry.simplify_spline(spline, *, tolerance=POINTS_NOISE) -> BSplineSeg
```

The same spline with fewer control points: knots are removed (each one a control point less) while the curve stays
within `tolerance` of the original at every parameter. The bound is exact, from the control points of the difference
between the two curves, not checked on samples. The ends of the domain do not move; on a closed spline the stretches
next to the seam are untouched, so the seam keeps its point and direction. Rational splines are reduced in
homogeneous coordinates (the weights stay positive). Degree and parameter domain do not change. `heal()` does not
call it: it runs only when the caller asks.

```python
lighter = topo.geometry.simplify_spline(spline, tolerance=0.05)
```

**Mutates** nothing. **Raises** `ValueError` if `tolerance` is negative, the knots do not match the control points,
or a weight is not positive.

---

### `bezier_pieces`

```python
topo.geometry.bezier_pieces(segment, *, tolerance=SAME_POINT) -> list[list[Point]]
```

Any primitive as Bézier curves head to tail, for a surface that draws lines, quadratics and cubics (SVG, a canvas,
a font). Each piece is the list of its control points: 2 a line, 3 a quadratic, 4 a cubic; never weights.

| primitive | pieces |
|---|---|
| line, parabola, spline without weights of degree 1 to 3 | the same curve, one piece per knot span |
| circle, ellipse, arcs, hyperbola, spline with weights or of degree over 3, clothoid, involute, formula | cubics within `tolerance`, tangent to the curve where they meet |

The distance is proved, not sampled. Exceptions: a formula around a point where it has no bounded derivative gets
short lines instead (each within `tolerance`), and past 30 halvings (a pole) the halving stops without proof.
The first point and the last are the ends of the segment. A spline
whose knots do not define it gives the lines of its polygon.

```python
for piece in topo.geometry.bezier_pieces(spline):
    command = {2: "lineTo", 3: "quadraticCurveTo", 4: "bezierCurveTo"}[len(piece)]
```

**Mutates** nothing. **Raises** `ValueError` if `tolerance` is not positive or a weight is not, `TypeError` if
`segment` is not a primitive.

---

### `cut_by`

```python
topo.geometry.cut_by(segment, region, *, keep="outside") -> list
```

The pieces of `segment` outside (`"outside"`) or inside (`"inside"`) the closed
region `region`, in the direction of `segment`, cut at the points of
`intersections`. A region is a ring of any primitives
(`topo.geometry.circle`, `rectangle`, `polygon`, `contour.segments`). The pieces
stay primitives of the same type: a cut arc is an arc.

**Mutates** nothing. **Raises** `ValueError` if a piece runs along the border
of the region (neither inside nor outside).

---

### `contour_minus`

```python
topo.geometry.contour_minus(contour, region) -> list[list]
```

The ring `contour` minus the closed region `region`: the rings of the border that
remains, each head to tail. An outer ring has the direction of `contour`, a hole
(region entirely inside) the opposite one. `[]` if the region covers everything,
`[contour]` if it does not touch it. As many rings as result: a cut that
detaches a piece gives two, and which to keep is decided by the caller. A single touch
(tangency) does not change the shape. To be passed to `Contour.from_segments`
.

**Mutates** nothing. **Raises** `ValueError` if the two borders run
along each other.

---

### `contour_union`

```python
topo.geometry.contour_union(contour, other) -> list[list]
```

The union of the rings `contour` and `other`: the rings of the resulting border,
each head to tail, the largest first. An outer ring has the direction of
`contour`, a hole (enclosed between the two) the opposite one. Two distant contours, or
ones that touch at a single point, remain two rings. A shared border is the
case that matters: where the two sit side by side the common stretch disappears, where they
overlap it remains once. Where the border continues on the same line or
the same circle the pieces become one again (two half discs give a
`CircleSeg`). To be passed to `Contour.from_segments`.

**Mutates** nothing. **Raises** `ValueError` if one border runs along the other
without coinciding piece by piece (same line, same circle, same curve
between the same endpoints).

---

### `offset_segment`

```python
topo.geometry.offset_segment(segment, distance) -> LineSeg | CircleSeg | InvoluteSeg
```

The parallel of the primitive `segment` at `distance`: every point moved along the normal, positive
to the left of the direction of travel (inside, on a ring where `is_ccw` is true), negative to the
right. Walked the same way, and exact: a line gives a line, an arc or a circle one with the same
centre and angles, an involute another involute of the same base circle.

It works on one primitive. The parallels of two sides that meet do not meet at their ends: where
to trim or join them is the caller's (`intersections`, `arc_corner`).

**Mutates** nothing. **Raises** `ValueError` for any other curve (the parallel of an ellipse is not an
ellipse, that of a spline not a spline); when an arc would have no radius left; when an involute
would reach its base circle, or passes through its cusp.

---

### `bisector`

```python
topo.geometry.bisector(a, b, length=None) -> LineSeg
```

The line at equal distance from the lines of the two `LineSeg` `a` and `b`.

- **The lines cross.** It starts at the crossing, whether or not the strokes reach it, and runs for
  `length` inside the angle the two strokes are in. `length` is required: a bisector has no end of its own.
- **The lines are parallel** (over the longer stroke they stray at most `SAME_POINT`). It is the middle
  line, in the direction of `a`, over the stretch where the two strokes face each other. `length` is not given.

```python
axis = topo.geometry.bisector(side_1, side_2, 30)
walls = [topo.geometry.offset_segment(axis, d) for d in (0.5, -0.5)]   # a channel 1 mm wide
```

**Mutates** nothing. **Raises** `ValueError` if `length` is missing (or not positive) on crossing lines, or
given on parallel ones; if a stroke passes through the crossing, so it is in two angles; if two
parallels do not face each other, or lie on one line.

---

### `cut_and_shift`

```python
topo.geometry.cut_and_shift(segments, start, end, shift) -> list[ShiftedPiece]
```

The chain or ring `segments` (head to tail) cut along the infinite line through
`start` and `end`: what lies on its left is translated by the vector `shift`, and
wherever the chain passes from one side to the other a straight bridge joins the
two. A ring stays a ring, an open chain a chain, in the direction of `segments`;
the pieces stay primitives of the same type. To translate the other side, swap
`start` and `end`.

Each `ShiftedPiece` has `segment`, `kind` and `index` (the input primitive it comes
from; for a bridge, the one it leaves). `kind`: `"fixed"` (behind the line),
`"moved"` (beyond it, translated), `"bridge"`, `"on_line"` (the whole chain lies on
the line: left where it was, the caller decides). For the bare chain:
`[p.segment for p in pieces]`; for a contour pass that to `Contour.from_segments`.

The cut is exact on the line for every primitive. A bridge exists only where the
chain changes side: a touch is not cut, and a contour resting on the line with one
side moves, or stays, whole. A side that is the step from one side of the line to
the other stays. A bridge is never merged with a straight side it continues.

A ring that does not cross itself still does not, and its area grows by the length
of the line inside it times how far `shift` leads away from the line.

**Mutates** nothing. **Raises** `ValueError` if `shift` does not lead away from the
line, to its left (the pieces would overlap), if `start` and `end` are the same
point, if the segments are not head to tail, or if a curve that crosses the line
cannot be cut exactly (periodic spline, or without knots).

---

### `dash_line`

```python
topo.geometry.dash_line(start, end, head, tail, *, middle=0.0, n_middle=0) -> list[tuple[Point, Point]]
```

The segment `start`→`end` reduced to strokes: one of length `head` attached to
`start`, one of length `tail` attached to `end`, and `n_middle` strokes of length
`middle` between the two, with all the gaps equal. Each stroke is `(start, end)` in the
direction of the segment; a zero-length stroke does not appear. If the strokes cover all of
the segment, `[(start, end)]` comes back, whole. A geometric fact: what that segment
means is decided by the consumer.

**Mutates** nothing. **Raises** `ValueError` on negative lengths or `n_middle`.

---

### `covered_rectangles`

```python
topo.geometry.covered_rectangles(items, *, min_side, eps, cluster_tolerance, coverage) -> list[CoveredRectangle]
```

The axis-aligned rectangles whose four sides are covered at least by
`coverage` by straight strokes (`items`: objects with `start`/`end`, for example the
straight `Edge`s of a document), built on the coordinates of the strokes at least
`min_side` long. It does not use `polygonize`: a border full of notches remains a
rectangle, a double-bordered frame gives two. Whether a rectangle is a
frame or a title block is decided by the consumer (snapdraw).

`CoveredRectangle`: `bbox`, `items` (the strokes on its sides), `segments` (the
four sides as `LineSeg`), `area`, `long_side`, `short_side`, `ratio`.

**Mutates** nothing.

---

### `spanning_lines`

```python
topo.geometry.spanning_lines(bounds, items, *, coverage, eps, cluster_tolerance) -> (list[float], list[float])
```

`(ys, xs)`: the lines strictly inside `bounds` that cross it for
at least `coverage` of the width (horizontal) or of the height (vertical).

**Mutates** nothing.

---

### `sides_on_border`

```python
topo.geometry.sides_on_border(bounds, border, *, tolerance) -> list[str]
```

The sides of `bounds` (`"left"`, `"bottom"`, `"right"`, `"top"`) that lie on the
homologous side of `border` within `tolerance`: a box resting on the border of
another. Empty list if it touches none.

**Mutates** nothing.

---

### `axis_aligned_share`

```python
topo.geometry.axis_aligned_share(segments, *, angle_tolerance) -> float | None
```

Fraction of the length of the `LineSeg`s that is horizontal or vertical within
`angle_tolerance` degrees; `None` without `LineSeg`s.

**Mutates** nothing.

---

### `axis_lines`

```python
topo.geometry.axis_lines(items, *, eps) -> (list[AxisLine], list[AxisLine])
```

`(horizontal, vertical)`: the strokes (`items`, objects with `start`/`end`) that
deviate from the axis by at most `eps`; the others do not appear.
`AxisLine`: `item` (the stroke received), `lo`, `hi` (the interval along its
axis: x for a horizontal one), `at` (the constant coordinate, mean of the two ends).

**Mutates** nothing.

---

### `group_collinear_lines`

```python
topo.geometry.group_collinear_lines(lines, *, tolerance) -> list[list]
```

The strokes (`start`/`end`) grouped by line: `[[L1, L2], [L3], ...]`. A stroke
joins a group when both its ends lie within `tolerance` (mm, chosen by the caller) of the line of the group's first stroke, in the order given; it does not look at whether the
strokes touch (for rows across gaps: `bridged_runs`).

**Mutates** nothing.

---

### `segment_length`, `length_inside`

```python
topo.geometry.segment_length(segment) -> float
topo.geometry.length_inside(segment, bounds) -> float
```

- `segment_length`: the length of a native primitive. A closed formula for
  `LineSeg`, `CircleSeg`, the parameter for `ClothoidSeg`; for every other
  curve the integral of its exact speed |P'(t)|.
- `length_inside`: how much of `segment` lies inside the rectangle
  `bounds` = `(xmin, ymin, xmax, ymax)`, border included (curves on the
  polyline of `discretize()`).

**Mutate** nothing.

---

### `track_points`

```python
topo.geometry.track_points(segments, *, tolerance=None) -> list[Point]
```

An open trace (an unclosed chain of curves) is a chain of native segments.
`track_points` gives its vertices (the `discretize()` of each segment, without
repeating the junction point). A single straight stroke is
`len(track_points(segments)) == 2`. Its exact length is the sum of
`segment_length` over its segments.

**Mutate** nothing.

---


### `rejoin_sides`

```python
topo.rejoin_sides(result: Result, *, distance) -> Result
```

A new `Result` where a side drawn in pieces, with a step up to `distance` (mm)
between them, is one curve. It works on the contours of the clusters (`outer`,
`inners`) and on every primitive, each with its own kind; pieces with different
styles stay apart.

- The longest piece stays and is carried on over the others. Pieces of equal length
  give the middle one.
- The corners beside are recomputed: a side is trimmed or lengthened, a round tangent
  to the merged side slides along the next side and keeps its radius.
- Pieces that continue one another are judged together: if one is farther than
  `distance` from the one that stays, none is touched. A curve written as short
  strokes and a staircase stay as drawn.
- At a step the side turns and comes back. Where it only turns there is a corner, and
  it stays however small the angle: two pieces that touch are one only if aligned
  within 0.001 mm.
- A notch as deep as a step is a step: keep `distance` below the smallest notch meant.
- A contour that would cross itself, or another contour, stays as drawn.

**Returns** a new `Result`; `notes` gains `sides-rejoined` (where, how large the
steps) and `sides-left` (where a row stays as drawn).
**Mutates** nothing; `loose`, texts and `cluster.overlay` are the same objects, so
write the overlay after the call.
**Raises** `ValueError` if `distance` is not positive and finite, `TypeError` if it is
no number.

No reading calls it: which side of a step is right is the caller's to say. With a
`max_gap`, both readings warn (`drawn-step`) of the steps up to that size and name
the `distance` that merges them.

A B-spline is carried on along its last polynomial piece, so two splines are one only
where the second follows it.

```python
result = topo.heal(doc, max_gap=0.05).faces()
result = topo.rejoin_sides(result, distance=0.05)
```

### `split`

```python
topo.split(result: Result) -> Split
```

**One `Result` per cluster**, with no format, and **what no part contains, apart**:
`split` decides nothing, the caller does. Each part is a `Result` with a single
cluster (a copy, its `label` unchanged), plus the loose curves and the texts that
belong to it. A `loose` curve goes to the cluster of its `cluster_ref`. A text goes
to its `cluster_ref` (`anchor_texts(result, snap_distance=)` sets it), else to the
first part whose outer contour contains its position, border included (computed on
the primitives). A loose curve with no `cluster_ref`, and a text that no part owns,
are not given to the nearest part: no distance is computed. They come back in
`Split.loose` and `Split.texts`. Nothing is duplicated, nothing lost: each element is
copied with `cluster_ref` referring to the part (`0` if it was the part's, `None`
otherwise). A promoted curve (`Result.promote`) is already in `cluster.overlay` and
travels with its cluster. The other fields (source, warnings) are copied. Every
writer takes a `Result`, so a part goes to DXF, SVG or text in the same way.

| `Split` field | meaning |
|---|---|
| `pieces` | `list[Result]`, one per cluster, in the order of `result.clusters` |
| `loose` | the loose curves with no `cluster_ref` |
| `texts` | the texts with no `cluster_ref` that no outer contour contains |

**Mutates** nothing: the cluster of each piece is a copy; the original does not change.
**Raises `ValueError`** if `result.is_valid` is `False`: a file per piece
makes no sense without pieces.

```python
outcome = topo.split(result)
for text in outcome.texts:         # your call: here, the nearest part
    near = min(outcome.pieces, key=lambda p: math.dist(
        text.position, topo.geometry.nearest_point(p.clusters[0].outer.segments, text.position)))
    near.texts.append(text)
for index, part in enumerate(outcome.pieces):    # the index is the cluster's index in result.clusters
    name = f"piece_{index + 1}"                   # naming is the caller's
    topo_dxf.to_dxf(part).saveas(f"{name}.dxf")
    topo.experimental.save_svg(part, f"{name}.svg")
```

---

### `RoleStyle`

```python
@dataclass(frozen=True)
class RoleStyle:                                          # topo.RoleStyle, topo.model.RoleStyle
    color:      tuple[int, int, int] | None = None   # RGB 0-255
    linetype:   str | None = None                     # name of the linetype; alone, a standard type ("DASHED")
    dash:       tuple[float, ...] | None = None       # the stroke, signed marks like EdgeStyle.dash
    lineweight: float | None = None                   # mm
```

How the caller wants a role drawn in the output, in the same vocabulary
as `EdgeStyle` and with no format. It holds for an engine role
(`"outer"`, `"inner"`, `"unknown"`) as for a consumer's — snapbend
(its own roles), snapdraw (`"frame"`, `"title_block"`, ...) — none is
privileged. The dictionary `{role: RoleStyle}` is the caller's and is passed to
every exporter: `topo_dxf.to_dxf` and, experimental, `to_svg` and `to_view_model`.
Underneath there is always topo's palette; a `None` field
stays that of the palette. Where a role ends up (a DXF layer) is not
here: it is `topo_dxf.to_dxf(layers=...)`.

**topo's palette** (`topo.model.DEFAULT_ROLE_STYLES`) gives the colour
to the roles that `faces()` and `outlines()` produce, the same for every format: `outer` green
(0, 255, 0), `inner` yellow (255, 255, 0), `unknown` red (255, 0, 0); every
other role is grey (`CONSUMER_ROLE_STYLE`, (128, 128, 128)) until the
caller gives it a colour. `topo.model.role_style(role, role_styles=...)`
resolves a style: the palette, with the non-`None` fields of the caller's map
laid over it. Every exporter calls it and only translates (ACI or true colour in
DXF, hex in SVG): whoever writes an adapter does not choose colours.

```python
topo.model.role_style("outer")                                   # green
topo.model.role_style("mark", role_styles=consumer.ROLE_STYLES)   # the consumer's colour
topo.model.role_style("outer", role_styles={"outer": topo.RoleStyle(lineweight=0.3)})   # green, 0.3 mm
```

In DXF: a palette colour becomes its exact ACI index (3, 2, 1, 8);
the caller's `color` → true colour of the layer; `dash` → a linetype registered
under the name `linetype` or, without it, `<ROLE>_DASH`; a `linetype` without `dash` must
be in the document or among the standard ones, otherwise `ValueError`;
`lineweight` → hundredths of a mm.

```python
topo_dxf.to_dxf(result, role_styles={
    "frame":   topo.RoleStyle(color=(0, 0, 0)),          # frame: black
    "unknown": topo.RoleStyle(lineweight=0.05),          # loose curves: hairline
    "guide":   topo.RoleStyle(dash=(5.0, -2.0)),         # guides: dash 5, gap 2
})
```

---

### `anchor_texts`

```python
topo.anchor_texts(result: Result, *, snap_distance=0.0) -> None
```

Links every text to the part that contains it: `cluster_ref` = index of the
cluster whose outer contour contains its position (with
`snap_distance` > 0, also the nearest within that distance). What a
text measures or where a pointer lands is a reading of whoever uses the
geometry, not topo's.

**Mutates** the texts of `result` and returns `None`.

---

## 4. Export

### `save_json` / `to_json`

```python
topo.save_json(result: Result, path, *, indent=2,
               extra: Callable[[Cluster], dict] = None) -> None   # writes to file
topo.to_json(result: Result, *, indent=2,
             extra: Callable[[Cluster], dict] = None) -> str      # returns the string
```

`result.to_dict()` as JSON, **geometry only**: where it comes from
(`source_format`, told by the adapter), how it was read (`reading`,
`max_gap`), whether it is valid, the warnings, and the facts of each part.
No coordinates (the exact curves are carried by `topo_dxf.to_dxf`), nothing of a
process, lengths in mm. `extra(cluster) -> dict`, called once per
cluster, adds the caller's fields (material, part code, what
topo cannot know); a key that topo already writes → `ValueError`, never a
replacement. A field of the whole file needs no hook:
`{"generator": "my-tool", **json.loads(topo.to_json(result))}`. Structure:

```json
{
  "source_file": "batch.dxf", "source_format": "dxf", "reading": "faces",
  "tolerance": 0.001, "max_gap": 0.0,
  "is_valid": true, "warnings": [], "errors": [],
  "loose_count": 2, "text_count": 4,
  "clusters": [
    {
      "label": "P-1", "area": 12345.67,
      "outer_perimeter": 480.0, "inner_perimeter": 60.0, "inner_count": 1,
      "bbox": {"minx": 0, "miny": 0, "maxx": 200, "maxy": 100},
      "overlay": {"marks": 3}
    }
  ]
}
```

Area, perimeters and bbox are exact, measured on the primitives,
not on the discretised polygon.

### `to_shapely`

```python
topo.to_shapely(item, *, tolerance=None) -> Polygon | MultiPolygon | LineString
```

The explicit conversion to shapely, for those who need overlay, buffer or
WKT: the model exposes no shapely types.

| takes | returns |
|---|---|
| a closed contour (`Contour`, a `ClosedCurve` of `loose`, any object with a ring of `segments`) | `Polygon` |
| an `OpenCurve` | `LineString` |
| a `Cluster` | its material by even-odd, like `area`: the outer with the holes at depth 1, each island at depth 2 with its holes at depth 3, …, minus the voids of the overlay. `Polygon`, or `MultiPolygon` if there are islands inside the holes |

`tolerance=None`: the polygon of the reading, the same as topo's containment
tests; a number rebuilds it from the `segments` within that
tolerance. **Raises** `ValueError` if the segments do not enclose a
valid polygon, `TypeError` if `item` carries no geometry.

shapely is a dependency of topo, but topo's contract does not promise it
: a consumer that calls shapely itself declares it among its
dependencies. Questions about a contour (area, bbox, centroid, `contains`,
a chord that divides it) do not go through here: they are facts of the contour.

> **The viewer** — `to_view_model`, `to_svg`, `save_svg` — is **outside the
> stable 1.0**: it lives in `topo.experimental` and will be
> redone. The signatures below hold today, with no
> guarantee that they stay.

### `to_view_model`

```python
topo.experimental.to_view_model(
    result: Result | Document | Network | bare geometry,
    tolerance=SAME_POINT,              # topo.precision, 0.001
    include_loose=True,
    include_texts=True,
    role_styles=None,
) -> dict
```

`Result` → **rendering-oriented** JSON dictionary: the coordinates of
*every* feature + role + hex colour. It is the geometric counterpart of `to_json` (which gives
metadata only). It is for an external front-end
(a JS dashboard that draws with SVG/Canvas). `to_svg` does not go through it.

**Every curve travels as itself**, never as points. An entry (`outer`, each of `inners` and `loose`, each contour
under `features`) has `role`, `color`, `closed` and `curves`, its primitives in order; an overlay entry also has the
scalar fields of the element's `to_dict()`. Coordinates in the source's system (Y up).

| `type` | numbers | drawn from |
|---|---|---|
| `line` | `start`, `end` | its numbers |
| `circle`, `arc` | `center`, `radius`; the arc `start_angle`, `end_angle` in degrees, `ccw` | its numbers |
| `ellipse` | `center`, `major_axis`, `ratio`, `start_param`, `end_param`, `ccw` | its numbers |
| `spline` | `degree`, `control_point_count`, `rational` | `beziers` (its points and knots are in the model) |
| `parabola`, `hyperbola`, `clothoid`, `involute`, `formula` | the fields of the primitive (`angle` in radians) | `beziers` |

`line`, `circle`, `arc` and `ellipse` are the words of `load_geometry`, which reads them back. `beziers` is
what `geometry.bezier_pieces` gives: lists of 2, 3 or 4 points. `tolerance` is how far a drawn curve may be from
topo's, rounding included; it sets the decimals (4 at 0.001). Where a curve does not start at the end of the previous
one there is a jump: move there, do not draw it.

```python
vm = topo.experimental.to_view_model(result, role_styles=None)   # the caller's {role: RoleStyle}: its colour is read
vm["clusters"][0]["outer"]        # {"role": "outer", "color": "#00ff00", "curves": [{"type": "line", ...}, ...], "closed": true}
vm["clusters"][0]["features"]     # {"marks": [{"role": "mark", "curves": [...], "diameter": ..., ...}], ...}
vm["palette"]                  # {"outer": "#00ff00", ...} + the roles that role_styles colours
```

**Bare geometry** goes in the place of a `Result`, the same things as in `topo_dxf.to_dxf`: a `Document`, a `Network`,
primitives, edges, curves, a `Cluster`. It is all in `loose`, and `bbox` is the box of all of it.

It does not mutate `result`, does not raise on an invalid `result` (the dict comes back with
`is_valid=False`).

### `to_svg` / `save_svg`

```python
topo.experimental.to_svg(
    result: Result | Document | Network | bare geometry,
    tolerance=SAME_POINT,     # topo.precision, 0.001: how far a drawn curve may be from topo's
    include_loose=True,
    include_texts=True,
    padding=0.03,
    background="#1e1e1e",     # None = transparent
    true_circles=True,        # an overlay element with center + diameter → that circle; False = its segments
    stroke_width=None,        # None = auto (bbox diagonal / 400)
    size=None,                # None = no width/height → scales to the container
    units=None,               # "mm" = SVG at real scale, 1 unit = 1 mm
    allow_invalid=True,       # False → ValueError on an invalid result
    role_styles=None,         # {role: RoleStyle}: the colour of each role, as in topo_dxf.to_dxf
) -> str
topo.experimental.save_svg(result, path, **kwargs) -> None
```

SVG renderer of the model — for visualisation (UI/report/
preview) or for a machine that imports SVG. One colour per role: topo's palette, with the caller's `role_styles` laid over it
. The
Y is flipped (model Y-up → SVG Y-down). One part = one `<g data-cluster="…">`.

**Every curve is written as a curve**, never as a polyline:

| topo | SVG | |
|---|---|---|
| line | `L` | the same curve |
| circle | `<circle>` (inside a contour: `A`) | the same curve |
| arc, ellipse, ellipse arc | `A`, cut at the ends of the axes | the same curve |
| parabola, spline without weights of degree 1 to 3 | `Q`, `L`, `Q`, `C` | the same curve |
| spline with weights or of degree over 3, hyperbola, clothoid, involute, formula | `C` (`geometry.bezier_pieces`) | within `tolerance` |

`tolerance` includes the rounding of the coordinates, and sets their decimals: 4 at 0.001, 2 at 0.1. "The same
curve" means up to that rounding. A contour is one `<path>`; where two of its segments do not meet the path
stops and starts again, as in `topo_dxf.to_dxf`.

The frame holds everything that is drawn: clusters, overlay, `loose` curves and texts, also
outside the clusters (leave them out with `include_loose=False`, `include_texts=False`). The width of a
text is estimated, because it depends on the viewer's font.

`size=None` (default) does **not** write `width`/`height` on the `<svg>`: the image is
vector and scales to fill the container (or the browser window) — you can zoom it as much as
you like. Pass `size="800"` to fix the width in px.

`units="mm"` produces an SVG **at real scale** (`width="…mm"`, padding and background
at zero) for those who import SVG into software that wants 1 unit = 1 mm.

An invalid `result` is drawn all the same. `allow_invalid=False` →
`ValueError`, same contract as `topo_dxf.to_dxf`.

```python
topo.experimental.save_svg(result, "result.svg")
topo.experimental.save_svg(doc, "as_read.svg")                       # no heal(), no reading
topo.experimental.save_svg(topo.heal(doc), "as_repaired.svg")        # no reading
topo.experimental.save_svg(topo.geometry.involute(20, 3), "curve.svg")
```

---

## 5. Inspection / debug

The two levels of topo, in processing order; the first, the raw entities
of a file, belongs to the adapter (`topo_dxf.inspect_dxf`, and `topo_dxf.inspect_file`
which prints all three in a row, §8). All print to stdout.

```python
topo.inspect_document(doc, *, graph=True, limit=60) -> None
```
**Level 2** — a `Document`: loader warnings,
the `Edge`s (role, primitive, endpoints), the texts, and the
node graph (total nodes, degenerate loops, branching nodes, free ends).
"What the adapter understood."

```python
topo.inspect_result(result, *, coords=False) -> None
```
**Level 3** — a `Result`: validity, warnings/errors, and for each part
outer/inner, the collections of `cluster.overlay` (what a consumer
attached), custom, plus `loose` and texts. "What topo produced."

---

## 6. Domain types

Besides the top level there are three public namespaces; what
lies under `topo.core`, `topo.tools`, `topo.io`, `topo.rules` is internal, with no
guarantees. The adapters are separate packages (§8, §9):

- **`topo.primitives`** — the native segments `LineSeg`, `CircleSeg`,
  `BSplineSeg`, `EllipseSeg` (pure math, no role) and
  `sub_segment(seg, a, b, via)`, the stretch of `seg` from `a` to `b` (`via`, an
  interior point, is needed only on a closed curve). Every segment has
  `reversed()`, `translated(dx, dy)`, `rotated(angle, *, origin=(0, 0))`,
  `mirrored(*, origin=(0, 0), angle=0.0)` (about the line through `origin` at `angle`
  radians; by default the x axis, y → −y) and `scaled(factor, *, origin=(0, 0))`
  (`factor > 0`, uniform, otherwise `ValueError`): they return a new segment
  of the same type, exact. A rigid motion is the chain
  `s.mirrored(origin=o, angle=a).rotated(t).translated(dx, dy)`. No non-uniform
  scale nor generic affine: an arc would become an ellipse.
- **`topo.model`** — the types below (`Document`, `Result`, `Cluster`,
  `Contour`), the curves (`Curve`, `ClosedCurve`, `OpenCurve`), `Edge` (a
  segment with role and style), `EdgeStyle`, the texts, the overlay
  and the roles: `ContourRole`, `role_str`, `normalize_role`,
  `is_structural_role`. The four most used are also in `topo.<Name>`.
- **`topo.experimental`** — what is used with no promise of stability: the steps of `heal()` and the building blocks of `outlines()` (§3), the viewer (§4), `rotate_*`.

```python
import topo

side = topo.primitives.LineSeg(start=(0, 0), end=(100, 0))

class Ring(topo.model.ClosedCurve): ...
```

### `Document`

Produced by `topo_dxf.load_dxf` / `topo_dxf.document_from_msp`. It is the contract between the adapter and the
core: after it, `ezdxf` is never touched again.

| field | type | content |
|---|---|---|
| `edges` | `list[Edge]` | geometry translated into pure primitives — input of `heal()` |
| `texts` | `list[Text]` | the texts of the source |
| `source_path` | `str` | path of the file |
| `warnings` | `list[str]` | loader diagnostics on the raw file |

Two endpoints closer than `topo.precision.SAME_POINT` are one node; it is not a
parameter of the document or of `heal()`.

### `Text`

A text of the source, a single type. Whether it is a note, a
dimension or a callout is a reading by whoever uses it, even when the format
already says so: the source's entity type is not in the model.

| field | content |
|---|---|
| `position` | `(x, y)` — the anchor point; for a text with its source drawing (`rendered`), that of its first string, with its `halign`/`valign`, `height`, `rotation` |
| `text` | the string as it reads on the drawing (a DXF dimension's `<>` replaced by the number its block draws: `"12 H7"`; a `<>` left is where the measure goes when the source writes no number) |
| `height`, `rotation`, `width_factor` | how the string is written |
| `role` | what it is for whoever uses it (see below) |
| `cluster_ref` | index of the cluster that contains it (from `anchor_texts`) |
| `halign`, `valign` | where `position` lies on the string: `left`/`center`/`right` and `baseline`/`bottom`/`center`/`top`, one meaning for every format; `left`/`baseline` when the source does not say; anything else → `ValueError` |
| `rendered` | the strokes, fills and strings the source draws with the string (a DXF dimension's or leader's own block): `to_dxf` rewrites that instead of the string alone; empty when the source does not group them, never built by topo |
| `measures` | what the text measures, with the points its source writes: `MeasuredDistance`, `MeasuredRadius`, `MeasuredDiameter`, `MeasuredAngle` (below); `None` for any other text or when the source does not say. Where a pointer lands stays a reading |

`role` says what the text is for whoever uses it (`"title_block"`, `"part_code"`,
...), like the role of an edge. topo does not read it and does not
decide it: it is written by the consumer (`Text(..., role="title_block")`, cleaned by
`normalize_role`), or by its `role_rules` at load, on the name of the source
group (the layer of a DXF). On a text only the rules on the name count
(`name`, `name_contains`): a rule on stroke or colour does not touch it.
`unknown` if nobody said. The source group serves only this and does not
stay in the model: whoever wants a distinct text in the output gives it a
role. `topo_dxf.to_dxf` writes a text that has a role on the layer of its
role, like an edge; without a role, on `text_layer`.

### `MeasuredDistance`, `MeasuredRadius`, `MeasuredDiameter`, `MeasuredAngle`

What a text measures, with the points its source writes (`Text.measures`): the same fields from every adapter that knows them, so a consumer reads
what a dimension measures without rebuilding it from the strokes. Frozen.

| class | fields |
|---|---|
| `MeasuredDistance` | `first`, `second` (the measured points), `line_at` (a point of the measure line), `direction` (degrees; `None` = along `first` → `second`) |
| `MeasuredRadius` | `center`, `on_circle` |
| `MeasuredDiameter` | `on_circle`, `opposite` |
| `MeasuredAngle` | `first_leg`, `second_leg` (two points each), `arc_at` (a point of the measure arc: it picks which of the four angles) |

All four carry `decimals`, how many decimals the source writes the number with;
the three lengths also `drawn_to_real`, drawn length → real length: the number
is the distance between the points times it (a view drawn at 1:4 has 4, a detail
at 4:1 has 0.25). `None` when the source does not say, or writes the number by
hand (`120` on a side drawn 100): then `Text.text` is the number, kept as written,
and a `dxf-dimension-written-number` warning counts them. They are what the text
says, not how it looks: height and rotation are the consumer's. topo
computes no measure from them: the number, if the source writes none, is the
consumer's (`<>` in `Text.text`).

### `Split`

What `topo.split(result)` returns: the pieces, and what no piece contains.

| field | type | content |
|---|---|---|
| `pieces` | `list[Result]` | one `Result` per cluster, in the order of `result.clusters`, each with its one cluster (a copy, `label` unchanged), the loose curves and the texts that belong to it |
| `loose` | `list[OpenCurve \| ClosedCurve]` | the loose curves with no `cluster_ref`: no piece owns them |
| `texts` | `list[Text]` | the texts with no `cluster_ref` that no piece's outer contour contains |

A plain dataclass (`Split(pieces, loose, texts)`), no methods. Nothing in `loose` or `texts` is also in a piece. What to do with them (nearest piece, every piece, none) is the caller's: see `split` in §3.

### `Result`

Produced by `Network.faces()` or `Network.outlines()`, enriched by a consumer.

| field | type | content |
|---|---|---|
| `clusters` | `list[Cluster]` | one element per closed outer contour |
| `is_valid` | property, `bool` | `not errors`, computed, never set. **Check it before `split` or before writing (`topo_dxf.to_dxf`)** |
| `warnings` / `errors` | `list[str]` | diagnostics |
| `loose` | `list[OpenCurve \| ClosedCurve]` | every curve that is the contour of no cluster: chains that close nothing, open traces, closed curves with a non-structural role. `curve.cluster_ref` = index of the cluster whose outer contour contains all of it, border and holes included (a line from side to side, a cross inside a hole); `None` otherwise. With `outlines()` also the cluster that the curve touches. A consumer moves it into `cluster.overlay` with `result.promote` |
| `texts` | `list[Text]` | copied from the `Network` (from the `Document`) |

Method `to_dict()` → JSON-ready dictionary (used internally by the exports).

#### `Result.promote`

```python
result.promote(
    curves,                           # an element of result.loose, or more than one
    cluster: Cluster,                 # an element of result.clusters
    name: str,                        # the collection of cluster.overlay
    *, item=None,                     # what to attach: the curve itself if None
) -> None
```

**Loose curves become part of a cluster**. It removes `curves`
(a curve, or a sequence) from `result.loose` and puts **a single** `item`
in the collection `name` of `cluster.overlay`, creating it if missing. `item` is
what the caller made of the curves (an object of its own with `role` and
geometry); with a single curve it may be absent, and then it is the curve itself.
Several curves read as one thing — two concentric circles — are one item.

What the curves are is decided by the caller, and it does not matter where they are: a line
inside the part that a consumer reads as an axis, a guide outside the part
that points to a detail of it. topo promotes nothing on its own.

**Raises `ValueError`**, touching nothing, if a curve is not in
`result.loose` or is given twice, if `curves` is empty, if `cluster` is not in
`result.clusters`, if there are several curves and `item` is missing, or if
`item` carries no geometry a renderer draws (no contour with `segments` and a
role): a curve is never in two places, nor
lost — the curves would otherwise leave `loose` and reach no file.

```python
for curve in list(result.loose):
    if curve.cluster_ref is not None and is_axis(curve):   # the reading is yours
        result.promote(curve, result.clusters[curve.cluster_ref], "axes")

# two concentric circles: two curves, one item
result.promote([inner_circle, outer_circle], view, "features", item=my_ring)
```

### `Cluster`

| field | type | content |
|---|---|---|
| `outer` | `Contour` | outer profile (has `segments`, `role`, `area`, `bbox`) |
| `inners` | `list[Contour]` | closed contours inside the outer, with no reading (a circle is not a hole) |
| `label` | `str` | label, basis of the file name |
| `overlay` | `Optional[Overlay]` | a consumer's overlay — `None` until someone has written to it |
| `features(name)` | method | collection `name` from `overlay` — `[]` if `overlay` is `None` or `name` has not been written |
| `add_feature(name, item)` | method | adds `item` to the collection `name` of `overlay`, creating both if missing (mutates the cluster) |
| `update_tree()` | method | writes `depth` and `parent` of every contour again, after the caller has changed them (see below) |
| `summary` | property | **raw** count, always available: `{name}_count: len(items)` for each collection in `overlay` — `{}` if `overlay` is `None` |
| `overlay_voids` | property | the elements of the overlay with `is_void = True` and the `segments` of a closed loop: voids of the part read by a consumer |
| `area` | property | outer − overlay voids − inners at odd depth + inners at even depth |
| `bbox` | property | `(minx, miny, maxx, maxy)` |
| `to_dict()` | method | the facts that `to_json` writes: `label`, `area`, perimeters, `inner_count`, `bbox`, `overlay` |

A consumer attaches its detection like this (`topo.Overlay`):
`cluster.add_feature("flange_view_hint", item)`, one item at a time, or
`cluster.overlay.attach("flange_view_hint", [...])` for a whole collection on an
`Overlay` already there; then reads it with `cluster.features("flange_view_hint")`. No name is privileged and there is no contract on the elements, not even at runtime.

#### `Cluster.update_tree`

```python
cluster.update_tree() -> None
```

Writes `depth` and `parent` of `outer` and `inners` again from what lies inside
what. The caller changes the contours as it likes, then calls it once on every
cluster it has changed:

```python
cluster.inners.append(new_cut)                                # add
cluster.inners.remove(ring)                                   # remove: what was in it goes up a level
cluster.inners[2] = topo.Contour.from_segments(segments, "inner")   # replace

cluster.inners = [window]                                     # an island on its own
island_cluster = topo.Cluster(island, inners=[hole])
cluster.update_tree()
island_cluster.update_tree()
```

**Mutates** the contours: `depth`, `parent`, and the polygon that
`topo.to_shapely` gives, built again from the `segments`. Roles, contour objects
and the order of `inners` stay the caller's; so do the `cluster_ref` indices of a
`Result` whose `clusters` have changed.

A void of the overlay counts in the depth of what lies in it, as `area` wants,
and is never a `parent`: an island whose window has gone to the overlay stays at
depth 2 with the outer as `parent`.

The rule is the one of `faces()`: on a cluster just read nothing changes.
Contours may touch, along a side too, and a contour that crosses another is
beside it, not in it. A crossing made by the edit is not reported: `faces()`
warns of those in the drawing, `topo.geometry.gap` tells whether two contours meet.

**Raises `ValueError`**, touching nothing, if an inner is not inside `outer`
(one across its border included), if the same contour is there twice within `SAME_POINT` (an inner
left in `inners` and written as an overlay void too), or if a contour encloses no
area.

### `Contour`

`role` (`ContourRole`), `segments` (native primitives, a head-to-tail ring),
`depth`, `parent`. No shapely type: the polygon is requested from
`topo.to_shapely(contour)`. Facts computed on the `segments`, not on the
polygon: exact `area` and `centroid` (Green; `centroid` raises
`ValueError` if the loop encloses no area), exact `bbox` (arcs and ellipses
at their true extremes, not on the chords), `contains(point, tolerance=1e-6)`
(closed region: the border within `tolerance` is inside), `points(tolerance=0.001)`
(the discretised loop as `(x, y)` tuples, the first point not repeated at the
end). The same on every `ClosedCurve` of `result.loose`. A `Contour` is not a
`ClosedCurve` and has no `cluster_ref`: that is a loose curve's fact; a contour
is reached through its cluster, and `parent`/`depth` say what contains it.

```python
topo.Contour.from_segments(segments, role, *, depth=0, parent=None, tolerance=0.001) -> Contour
```

A contour from a ring of primitives written by a caller (for example the
result of `geometry.contour_minus`): it checks that every segment starts where
the previous one ends and that the last closes on the first.
**Raises** `ValueError` if the ring does not close or does not enclose a valid
polygon.

### `ContourRole` (engine roles — open vocabulary)

The engine knows only three roles: `unknown`, `outer`, `inner` (any other meaning belongs to a consumer).
**It is not a closed universe**: anyone can assign a role the engine does not know (`mark`,
`frame`, `title_block`, `section`, …). It goes through `normalize_role()` — cleaned
into a slug `[a-z0-9_-]` ≤ 64 chars — and topo preserves it without raising; in
the output the DXF adapter writes it by default on a layer **named after the slug**,
grey (`unknown` red, on `Trash` until 1.3), unless the caller chooses otherwise
(`topo_dxf.to_dxf(layers=..., role_styles=...)`). `role_str(role)` gives the string value whether the role is a
constant or a slug.

**`topo.normalize_role(value) -> str`** and **`topo.is_structural_role(role) ->
bool`** are public. `is_structural_role` (the engine's
predicate, only `outer`/`inner`) is what `heal()` uses by default if you do not
pass `is_structural=...` — see `heal()` above. A consumer that marks the geometry **before
`heal`**: keeps the references to the `Edge`s of `doc.edges`, sets
`edge.role = topo.normalize_role("frame")` — it stays out of the graph by
default (no predicate recognises it as structural), the marked geometry
ends up in `loose` with its role intact and the output writes it on the layer
`frame`. This is the hook used by `snapdraw` for frame and title block.

### `non_contour_candidates`

```python
topo.non_contour_candidates(doc: Document) -> list[Edge]
```

Edges of `doc.edges` that the topological criterion of `heal()` would exclude from the
contour graph (chains between two distinct branching nodes, and not on the border
of the outer face of their connected component) — **without saying what they are**. `heal()` by itself
assigns no meaning to these edges: it just excludes them, they stay in
`loose` with the role they had. A consumer interprets them (a consumer
may read, for instance, a straight edge with both endpoints on the outer contour as a line of its own kind).

A consumer that wants
an interpretation of its own (an edge that merely looks like such a candidate) calls `non_contour_candidates(doc)` to get the same list
of candidates that `heal()` would use, without duplicating the criterion, and decides
for itself how to mark them — then assigns `edge.role` on the returned `Edge`s (they are
references into `doc.edges`, mutating them is reflected there) **before** calling
`heal()` (see `ContourRole` above).

It works on `doc.edges` as they are, **before** `heal()` merges overlapping/co-circular
segments and closes tiny gaps (its first internal steps): on an input with duplicates or gaps below tolerance the result may
differ slightly from what `heal()` would exclude in the end. This is not a
problem for the intended use — deciding `edge.role` before `heal()` — because
the final word on what stays in the graph is said by `heal()` itself anyway.

```python
for edge in topo.non_contour_candidates(doc):
    if <your logic decides it is not part of a contour>:
        edge.role = topo.normalize_role("guide")

result = topo.heal(doc).faces()   # "guide" is already out of the graph, no meaning is ever guessed
```

---

## 7. The complete flow, in order

```python
import topo, topo_dxf

# 1. open — the adapter is the only one that reads a format
doc = topo_dxf.load_dxf("part.dxf")

# 2. validate the input (optional but recommended)
check = topo.validate_document(doc)
if not check.is_valid:
    raise SystemExit(check.errors)

# 3. topology
result = topo.heal(doc, label="P-1024").faces()
# 4. (optional) a reading of the result, outside topo: a consumer decides
#    what the contours and the loose curves mean and writes it to cluster.overlay

# 5. ALWAYS check before rendering
if not result.is_valid:
    raise SystemExit(result.errors)

# 6a. render — one document with all the pieces
topo_dxf.to_dxf(result).saveas("healed.dxf")

# 6b. or render — one file per part
for index, part in enumerate(topo.split(result).pieces):
    topo_dxf.to_dxf(part).saveas(f"output/piece_{index + 1}.dxf")

# 7. the facts as JSON
topo.save_json(result, "result.json")
```

If something does not add up on a real file: `topo_dxf.inspect_file("input.dxf")`.

---

## 8. `topo_dxf` — the DXF adapter

```python
import topo, topo_dxf          # pip install g-topo[dxf]
```

A topo consumer like any other, in the same distribution: it reads DXF/DWG
into a `Document`, writes a `Result` into an `ezdxf` `Drawing`. It uses only the public
names of topo; without `ezdxf` installed, `import topo_dxf`
says which extra is missing. Layers and colours are the caller's choices; what the
caller does not say is this adapter's default.

### `load_dxf`

```python
topo_dxf.load_dxf(
    path,
    *, upgrade=False,
    explode_inserts=True,
    flatten_z=True,
    verbose=False,
    role_rules=(),
    skip_layers=(),                   # layer names, or a function name -> bool
) -> Document
```

The only point where `ezdxf` is used to **read**. It opens a `.dxf` or `.dwg`,
audits it, brings it to R2010 if legacy, explodes the `INSERT`s, sanitises (OCS, Z≠0),
translates the entities into pure `Edge`s and the texts into `Text`. After this
function the source `ezdxf` document disappears.

| parameter | meaning |
|---|---|
| `path` | path of the `.dxf` or `.dwg`. For `.dwg` see the **DWG** section below. |
| `upgrade` | forces the upgrade to R2010 even if not necessary. |
| `explode_inserts` | `True` (default): explodes the blocks into primitives. **Set `False` only if you want to ignore the blocks on purpose** — an unexploded `INSERT` is discarded and its geometry disappears. |
| `flatten_z` | brings entities with Z ≠ 0 back onto the plane. |
| `role_rules` | list of `RoleRule` — they assign the **role** to the `Edge`s already during translation. Evaluated in order, the first that matches wins, none → `unknown`. The name evaluated by `name`/`name_contains` is the layer; `dashed` and `color` look at the **effective** look (a `ByLayer` entity is resolved to the linetype/colour of its layer). The layer does not leave the adapter: the `Edge` carries only the role. See **`RoleRule`** below. |
| `skip_layers` | the layers whose geometry is skipped. A sequence matches by **exact name** (case ignored); a function `name -> bool` decides by itself, with the name as it is in the file: part of the name, a regex, an algorithm of your own (`skip_layers=lambda n: "quote" in n.lower()`). By default `()`: every layer is read. To read back a file written by topo without its `loose` and text layers, pass `skip_layers=topo_dxf.SKIP_LAYERS` (`Trash_old` is still read). The curves skipped are counted per layer in one `dxf-layer-skipped` warning in `doc.warnings`. |

**Returns** a `Document`. The diagnostics on the raw file (audit, curves the
audit deleted as invalid — `dxf-audit-removed`, with type and handle —, unexploded
INSERTs, Z≠0, duplicates removed, types that cannot be re-materialised in output) end up
in `doc.warnings`; `topo.validate_document(doc)` raises them again.

**What it reads.** Geometry: `LINE`, `ARC`, `CIRCLE`, `ELLIPSE`, `SPLINE`,
`LWPOLYLINE`, `POLYLINE` — every one becomes `Edge`s, and `heal()` decides what
closes. Texts: `TEXT`, `MTEXT`, `DIMENSION`, `LEADER`, `MULTILEADER`. Blocks:
`INSERT` exploded (`explode_inserts`). A `HATCH` with a pattern becomes the lines
of its pattern; a solid fill stays out. Files older than R2000 are upgraded to
R2010 (a note says so). Every other entity type is not in the `Document` and is
named in the `dxf-not-modeled` warning, never dropped in silence.

**Raises** `FileNotFoundError`, `EnvironmentError` (DWG without `ODA_PATH`),
`RuntimeError` (DWG conversion failed), `ValueError` (the file has entities but
none topo models, e.g. only `3DFACE`: an empty `Document` would read as an empty
sheet; a file with no entities at all gives an empty `Document`), or the
read exceptions of `ezdxf`.

```python
doc = topo_dxf.load_dxf("part.dxf",
                     role_rules=topo.name_rules({"Guide": "guide", "MARK": "mark"}))
for w in doc.warnings:
    print("loader:", w)
```

When the intent lies in the line style, or in a combination of
name and style:

```python
doc = topo_dxf.load_dxf("input.dxf", role_rules=[
    topo.RoleRule("construction", name_contains="constr", dashed=True),
    topo.RoleRule("guide", dashed=True),
    topo.RoleRule("mark", color="cyan"),
])
```

See `14_style_classification.py` for a complete example (one rule per
step, on a real file in `tests/examples/`).

#### DWG

**`topo` does not read DWG by itself, and neither does `ezdxf`.** DWG is a closed
format: the "DWG support" of `ezdxf` is the `odafc` addon, which is a wrapper around
**ODA File Converter** — it converts the `.dwg` into a temporary `.dxf` and `ezdxf`
reads that back. `topo` uses exactly this (`topo_dxf/loader.py`).

To open a `.dwg` you therefore need:

1. **ODA File Converter** installed — free download:
   <https://www.opendesign.com/guestfiles/oda_file_converter>
2. `topo` must find the executable. Two ways:
   - environment variable **`ODA_PATH`** = *full path of the executable*
     (not the folder — if ODA is in `ODAFileConverter X.Y.Z\`, the path must
     include `\ODAFileConverter.exe`);
   - or `ODAFileConverter` reachable from the system `PATH`.

Setting `ODA_PATH`:

| OS | command |
|---|---|
| Windows, permanent | `setx ODA_PATH "C:\Program Files\ODA\ODAFileConverter X.Y.Z\ODAFileConverter.exe"` — then **reopen the terminal** |
| Windows, session only (PowerShell) | `$env:ODA_PATH = "C:\...\ODAFileConverter.exe"` |
| Windows, GUI | Settings → *Edit the system environment variables* → *Environment Variables…* → *New* |
| Linux / macOS, permanent | `export ODA_PATH="/opt/ODAFileConverter/ODAFileConverter"` in `~/.bashrc` or `~/.zshrc`, then reopen the shell |
| Linux / macOS, session only | `export ODA_PATH="/opt/ODAFileConverter/ODAFileConverter"` |

Reference guides for environment variables:
[Windows](https://learn.microsoft.com/windows/win32/procthread/environment-variables) ·
[Linux/macOS (`export`)](https://www.gnu.org/software/bash/manual/bash.html#Environment).

If everything is missing, `load_dxf` on a `.dwg` raises `EnvironmentError` with the link and
this same guide in the message.

---


### `document_from_msp`

```python
topo_dxf.document_from_msp(
    msp,
    *, role_rules=(),
    source_path="",
    skip_layers=(),
) -> Document
```

Builds a `Document` from an `ezdxf` `modelspace` that is **already open**. Useful for
tests or for hand-generated geometry. It does **not** do audit / upgrade / sanitize, and explodes nothing: `HATCH`, fills and
leaders with no string are not read (a `dxf-not-modeled` warning names them); an INSERT is
not read either, and no warning says so (known defect). The `msp` is assumed to be ready already. `role_rules` and `skip_layers` work as in `load_dxf()` — see above.

```python
import ezdxf
doc_ez = ezdxf.new("R2010"); msp = doc_ez.modelspace()
msp.add_line((0, 0), (100, 0)); msp.add_line((100, 0), (100, 50))
# ...
document = topo_dxf.document_from_msp(msp)
```

### `to_dxf`

```python
topo_dxf.to_dxf(
    result: Result | Document | bare geometry,
    *, filter_cluster=None,
    include_texts=True,
    include_loose=True,
    text_layer="Annotation",
    role_styles: dict[str, RoleStyle] = None,
    layers: dict[str, str | Callable[[object], str]] = None,
    allow_invalid: bool = True,
    exclude_types: set[str] = None,
) -> ezdxf.document.Drawing
```

Materialises the model into a **new DXF document** (R2010). It never re-reads
entities from the source; the header says millimetres (`$INSUNITS` 4,
`$MEASUREMENT` 1), the unit topo works in. The texts come from `result.texts`.

**Bare geometry** goes in the place of a `Result`, to look at something without reading it: a
`Document` (every edge as the adapter read it, before `heal()`, and its texts), a `Network` (the edges as
`heal()` repaired them, before `faces()` or `outlines()`), a primitive, an `Edge`, a curve, a
`Contour`, a `Cluster`, or a list of these, lists inside it included. Nothing is closed, joined or judged:
one entity per primitive, or per curve. A bare primitive has role `unknown`; every role goes on the layer of its own
name (`outer`, `inner`, `unknown`), without the old default names below and their warning. `allow_invalid`
concerns a `Result` and a `Network`; the rest is never invalid.

```python
doc = topo_dxf.load_dxf("part.dxf")
topo_dxf.to_dxf(doc).saveas("as_read.dxf")
topo_dxf.to_dxf(topo.heal(doc, max_gap=0.05)).saveas("as_repaired.dxf")
topo_dxf.to_dxf(topo.geometry.involute(20, 1.5) + topo.geometry.circle(20)).saveas("curve.dxf")
```

| parameter | meaning |
|---|---|
| `filter_cluster` | `callable(Cluster) -> bool` — writes only the clusters that pass; `loose` and texts are all written. For one file per part, the part comes from `topo.split` (§3), which has already divided them. |
| `exclude_types` | set of `dxftype`s to remove from the document (e.g. `{"TEXT"}`). |
| `include_loose` | `True` (default): the curves of `result.loose` go on the layer of their role (`unknown`; `Trash` until 1.3). Whoever opens the file must be able to see every entity of the starting drawing. |
| `allow_invalid` | `True` (default): an invalid `result` is written all the same (`loose` and texts), as `to_svg` does. `False` → `ValueError`: for the caller that hands the file to a machine. |
| `layers` | where each role goes: `{role: "Name"}`, or `{role: function(element) -> name}` to split the entities of a role over several layers by looking at the element written (the `Contour`, the element of `cluster.overlay`, the curve of `loose` or the `Text`). A role you do not name stays at the adapter's default: `OuterContour`, `InnerContour`, `Trash` for `unknown`, the slug for every other role. |
| `role_styles` | how each role is drawn: `{role: RoleStyle}` (see below). It acts on the layer — everything is written BYLAYER — and on a layer shared by several roles the first one written wins. A role with a style has its layer even without entities. Underneath there is always topo's palette (`DEFAULT_ROLE_STYLES`): the map adds the caller's roles and changes only the fields it gives. |
| `text_layer` | the layer of the texts **without a role** (default `"Annotation"`). A text with a role goes on the layer of its role, like an edge. No text is ever discarded. |

The maps are the caller's and hold for its call: topo keeps none of them
. A consumer publishes its own (`snapbend.flat.ROLE_STYLES`,
`snapbend.flat.LAYERS`) and whoever exports passes them, or composes them:

```python
# the frame (role "frame", assigned by a consumer such as snapdraw) in black, on "Frame"
topo_dxf.to_dxf(result,
            layers={"frame": "Frame"},
            role_styles={"frame": topo.RoleStyle(color=(0, 0, 0))})

# guides on two layers, according to direction (information carried by the element)
topo_dxf.to_dxf(result, layers={"guide": lambda g: "GuideUp" if is_up(g) else "GuideDown"})   # is_up: the caller's
```

**The overlay**: it writes every collection of `cluster.overlay`,
without knowing any by name. Of an element it reads only `role` and
geometry: `item.contours` if present (each with `segments`/`styles` and
possibly a `role` of its own), otherwise the element itself. A contour is
written closed (LWPOLYLINE/CIRCLE) if it is a `ClosedCurve`, if the element
declares itself a void (`is_void`) or if its `segments` close a loop
(`topo.model.feature_closed`); otherwise as one entity per primitive
(LINE/ARC/SPLINE). The `role` of a contour wins over that
of the element only if it is not an engine role (`outer`/`inner`/`unknown`).
Without a role or without geometry it is skipped.

**Returns** an `ezdxf` `Drawing`. It is up to you to call `doc_out.saveas(...)`.

**Raises `ValueError`** only with `allow_invalid=False` and `result.is_valid`
`False`. The refusal is not the format's, it is the refusal of whoever hands the file to a machine:
that caller asks for it explicitly. **`TypeError`** if there is nothing to draw in what is given.

```python
topo_dxf.to_dxf(result).saveas("to_look_at.dxf")                         # always
topo_dxf.to_dxf(result, allow_invalid=False).saveas("to_machine.dxf")  # only if valid
```

---

### `inspect_dxf` / `inspect_file`

```python
topo_dxf.inspect_dxf(path, *, entities=True, limit=40) -> None
```
**Level 1** — raw DXF entities: version, header, count by type and by
layer, detail of each entity. Does not touch `topo`.

```python
topo_dxf.inspect_file(path, *, role_rules=(),
                   run_heal=True, entities=True, coords=False) -> None
```
Orchestrator: opens the file and prints the three levels in a row. `run_heal=False` to
stop at the `Document`. `role_rules` as in
`load_dxf()`.

```python
topo_dxf.inspect_file("input.dxf", role_rules=topo.name_rules({"Guide": "guide"}))
topo_dxf.inspect_file("input.dxf", role_rules=[topo.RoleRule("guide", dashed=True)])
```

### The default layers

topo has no layers; these are the adapter's defaults, when the
caller does not pass `layers=`:

| name | value | |
|---|---|---|
| `topo_dxf.LAYER_ANNOTATION` | `"Annotation"` | texts and dimensions without a role |
| `topo_dxf.SKIP_LAYERS` | `("Trash", "unknown", "Annotation")` | the writer's layers of `unknown` (`Trash` before 1.3, `unknown` after) and of texts: pass them as `skip_layers` to read a topo file back without them |

A role's layer is the role's own name. Until 1.3 the default keeps the names
of 1.0 for the engine's roles — `outer` → `OuterContour`, `inner` →
`InnerContour`, `unknown` → `Trash` — and `to_dxf` raises a `FutureWarning`
when it writes on them; `layers={"outer": "outer", "inner": "inner",
"unknown": "unknown"}` switches now and silences it. `LAYER_OUTER`,
`LAYER_INNER`, `TRASH_LAYER` and `DEFAULT_LAYERS` are deprecated in 1.1 and
removed in 1.3: `role_to_dxf_layer(role)` gives a role's layer.

```python
topo_dxf.role_to_dxf_layer(role, element=None, *, layers: LayerMap = None) -> str
```

The layer of a role as `to_dxf` chooses it: the caller's map (a
name, or the function called with `element`), otherwise the default, otherwise
the slug of the role. `LayerMap` is the type of that map:
`Mapping[str, str | Callable[[object], str]]`.

```python
topo_dxf.role_to_dxf_layer("mark", layers={"mark": "Mark"})      # "Mark"
topo_dxf.role_to_dxf_layer("frame")                               # "frame"
```

---

## 9. `topo_pdf` — the PDF adapter

```python
topo_pdf.load_pdf(path, snap_tolerance=0.15) -> list[Edge]     # pip install g-topo[pdf]
```

**Experimental**: opens a PDF, extracts the vector geometry
of each page, brings it to mm with the Cartesian Y axis and cleans it with a
snap of nearby nodes. Returns a list of `Edge`s, **not a `Document`**:
it cannot yet be passed to `topo.heal()`, and the API may change or disappear. Work
on the PDF resumes here.
