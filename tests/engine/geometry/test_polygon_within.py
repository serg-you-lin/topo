"""
tests/engine/geometry/test_polygon_within.py
--------------------------------------------
`polygon_within`: inside but for the discretization, with predicates only.
"""

from shapely import wkt
from shapely.geometry import box

from topo.core.geometry.shapely_polygons import polygon_within


def test_a_square_on_the_side_of_the_one_it_lies_in():
    # on this pair shapely's intersection() has an area far from the inner's
    outer = wkt.loads("POLYGON ((445.4288547841365 -968.4049188387602, 449.8980147299025 31.585094416061906, "
                      "-550.0919985249195 36.05425436182793, -554.5611584706855 -963.9357588929942, "
                      "445.4288547841365 -968.4049188387602))")
    inner = wkt.loads("POLYGON ((-301.21178519765556 -215.0605389383191, -300.09449521121405 34.93696437538641, "
                      "-550.0919985249195 36.054254361827915, -551.209288511361 -213.9432489518776, "
                      "-301.21178519765556 -215.0605389383191))")
    assert polygon_within(inner, outer)
    assert not polygon_within(outer, inner)


def test_only_an_overhang_of_the_discretization_is_forgiven():
    outer = box(0, 0, 100, 100)
    assert polygon_within(box(-0.001, 10, 20, 20), outer)
    assert not polygon_within(box(-0.01, 10, 20, 20), outer)


def test_beside_is_not_inside_however_small():
    outer = box(0, 0, 100, 100)
    assert not polygon_within(box(100, 10, 120, 20), outer)
    assert not polygon_within(box(100.0001, 10, 100.0011, 10.001), outer)
    assert polygon_within(box(50, 10, 50.001, 10.001), outer)
