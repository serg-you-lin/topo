"""
topo/core/geometry/__init__.py
-------------------------------
topo's geometry, in one place: `topo.geometry.<name>`.
Facts with geometric names - "circle", nothing more: what they mean is
decided by the consumer.

Public (below):
    build.py          build shapes and curves as segments: polygon, rectangle, rounded_rectangle, regular_polygon,
                      circle, ellipse, superellipse, stadium, triangle, right_triangle; arc_through,
                      arc_from_bulge, bezier, parabola, hyperbola, blend, polynomial, involute, trochoid, epitrochoid, hypotrochoid,
                      archimedean_spiral, logarithmic_spiral, clothoid, and in place of a corner
                      arc_corner, blend_corner, clothoid_corner
    shape.py          shape of a closed contour; the smallest rectangle around any primitives
    concentric.py     concentric circles; arcs around a circle
    lines.py          a chord that splits a contour; runs of collinear strokes joined across contours; hatching of a segment
    regions.py        which way a contour runs, its corners; direction of a primitive at a point; point on a contour (vertex, fillet, side); stroke cut by a region; contour minus region
    cut_shift.py      a chain cut along a line, one side translated, bridges between the two (`cut_and_shift`)
    offset.py         the parallel of a line, an arc or an involute; the bisector of two lines
    distance.py       distance between two boundaries: the nearest pair (`gap`), every local minimum
                      below a threshold, within one boundary too (`gaps`); `Gap`
    hausdorff.py      how far two sets of curves stray from each other, and where (`hausdorff`)
    axis.py           rectangles covered by strokes, lines that cross them, sides on another's edge, dimension on the axes;
                      strokes on the axes
    measure.py        length of a segment and how much of it lies in a box,
                      the vertices of an open trace
    lines.py          also: strokes grouped by line
    fitting.py        points back to primitives: lines, arcs, conics, splines within a tolerance (`simplify_points`)
    beziers.py        any primitive as Bézier curves of degree 1 to 3, exact or within a tolerance (`bezier_pieces`)
    knot_removal.py   a spline with fewer control points within a guaranteed deviation (`simplify_spline`)
    recognize.py      which line, conic, involute or clothoid a primitive is, with its numbers and the deviation (`recognize`, `fit_involute`, `fit_clothoid`);
                      the coefficients of a polynomial's graph (`polynomial_coefficients`)

Building blocks (imported from the submodule, internal):
    measure.py        a segment's reach in a direction, the longest segment, a threshold with its float margin (reach)
    numeric.py        golden-section search (maximum, minimum)
    shapely_polygons.py  the bridge to shapely: a contour as a Polygon
    points.py         point sequences: duplicates, spacing, Douglas-Peucker, circle fit
    spline_fit.py     b-spline through points / within a tolerance of them
    curve_tests.py    do the points lie on a chord, a circle, a conic, a smooth curve?
    corners.py        corners of a sampled sequence
    strips.py         a strip between two contours, an open contour where the strips cover it
                      (the facts on the hierarchy are in topo.tools.strips)
    intersections.py  line/line, circle/line, circle/circle
                      (public: `intersections(a, b)` between any two primitives,
                      `overlaps(a, b)` the stretches they share)
    nearest.py        the nearest point of a primitive, with its parameter
    pieces.py         a boundary as chains of smooth spans, cut into pieces with a proved enclosure
    lines.py, axis.py also: distance from a line, collinearity, intervals, strokes inside a box
    measure.py        also: angle of a chord, length of a polyline
"""

from .build import (polygon, rectangle, rounded_rectangle, regular_polygon, circle, ellipse, superellipse, stadium,
                    triangle, right_triangle, arc_through, arc_from_bulge, bezier, parabola, hyperbola, blend, polynomial,
                    involute, trochoid, epitrochoid, hypotrochoid, archimedean_spiral, logarithmic_spiral,
                    clothoid, arc_corner, blend_corner, clothoid_corner)
from .shape import contour_shape, ContourShape, ShapeKind, oriented_bbox, OrientedBox
from .concentric import (
    concentric_groups, ConcentricGroup,
    arcs_around, ArcAround,
)
from .lines import splits_contour, bridged_runs, CollinearRun, dash_line, group_collinear_lines
from .measure import (
    segment_length, length_inside,
    track_points,
)
from .regions import is_ccw, contour_corners, point_on_contour, ContourPoint, nearest_point, tangent_at, cut_by, contour_minus, contour_union
from .cut_shift import cut_and_shift, ShiftedPiece
from .offset import bisector, offset_segment
from .intersections import intersections, Intersection, overlaps, Overlap
from .distance import gap, gaps, Gap
from .hausdorff import hausdorff
from .fitting import simplify_points
from .beziers import bezier_pieces
from .knot_removal import simplify_spline
from .recognize import Recognition, fit_clothoid, fit_involute, polynomial_coefficients, recognize
from .axis import (
    covered_rectangles, CoveredRectangle, spanning_lines, sides_on_border, axis_aligned_share,
    axis_lines, AxisLine,
)

__all__ = [
    "polygon", "rectangle", "rounded_rectangle", "regular_polygon", "circle", "ellipse", "superellipse", "stadium", "triangle", "right_triangle",
    "arc_through", "arc_from_bulge", "bezier", "parabola", "hyperbola",
    "blend", "polynomial", "involute", "trochoid", "epitrochoid", "hypotrochoid",
    "archimedean_spiral", "logarithmic_spiral", "clothoid",
    "arc_corner", "blend_corner", "clothoid_corner",
    "contour_shape", "ContourShape", "ShapeKind", "oriented_bbox", "OrientedBox",
    "concentric_groups", "ConcentricGroup",
    "arcs_around", "ArcAround",
    "splits_contour", "bridged_runs", "CollinearRun", "dash_line", "group_collinear_lines",
    "segment_length", "length_inside",
    "track_points",
    "is_ccw", "contour_corners", "point_on_contour", "ContourPoint", "nearest_point", "tangent_at", "cut_by", "contour_minus", "contour_union", "intersections",
    "cut_and_shift", "ShiftedPiece",
    "offset_segment", "bisector",
    "Intersection", "overlaps", "Overlap",
    "gap", "gaps", "Gap", "hausdorff",
    "simplify_points", "simplify_spline", "bezier_pieces",
    "recognize", "fit_involute", "fit_clothoid", "Recognition", "polynomial_coefficients",
    "covered_rectangles", "CoveredRectangle", "spanning_lines", "sides_on_border", "axis_aligned_share",
    "axis_lines", "AxisLine",
]
