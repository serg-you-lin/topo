# tests/engine/base/test_tied_facing_ends.py

"""Two already bound ends facing each other along their own extension, within
`max_gap`, are joined by a new stretch. The side view of drw_0031: the two
sides broken with a hole of a few thousandths."""

import unittest

import topo
from topo.primitives import LineSeg

STEP = 0.005   # the hole between the two pieces of each side


def _line(a, b):
    return LineSeg(start=a, end=b)


def _side_view() -> list:
    """Strip 100x2 below; above, the body, with the sides restarting STEP higher and
    a 0.3-wide return at each side."""
    top = 2 + STEP
    return [_line((0, 0), (100, 0)), _line((100, 0), (100, 2)), _line((100, 2), (0, 2)), _line((0, 2), (0, 0)),
            _line((0, top), (0, 10)), _line((0, 10), (100, 10)), _line((100, 10), (100, top)),
            _line((0, top), (0.3, top)), _line((0.3, top), (0.3, 3)), _line((0.3, 3), (99.7, 3)),
            _line((99.7, 3), (99.7, top)), _line((99.7, top), (100, top))]


def _tied(net) -> list:
    return [d for d in net.notes if d.code == "tied-ends-joined"]


class TestSideInTwoPieces(unittest.TestCase):

    def test_the_view_is_a_single_piece(self):
        net = topo.heal(topo.load_segments(_side_view()), max_gap=0.05)
        result = net.outlines()
        self.assertTrue(result.is_valid)
        self.assertEqual(len(result.clusters), 1)
        xmin, ymin, xmax, ymax = result.clusters[0].outer.bbox
        self.assertAlmostEqual(ymin, 0.0)
        self.assertAlmostEqual(ymax, 10.0)
        self.assertEqual(len(_tied(net)[0].points), 2)

    def test_beyond_max_gap_two_remain(self):
        net = topo.heal(topo.load_segments(_side_view()), max_gap=0.003)
        self.assertEqual(_tied(net), [])

    def test_without_max_gap_nothing_joins(self):
        # heal(doc) reads the drawing as it is
        self.assertEqual(_tied(topo.heal(topo.load_segments(_side_view()))), [])


class TestFilletIsNoGap(unittest.TestCase):
    """Two lines meeting through a fillet whose chord (0.003) is under `max_gap`:
    their ends face each other, but the fillet already joins them."""

    ENTITIES = [
        {"type": "line", "start": [2091.521379541247, -318.33814292482646], "end": [2087.7312475967415, -323.11714336780864]},
        {"type": "arc", "center": [2087.725342573973, -323.11246020954286], "radius": 0.007536661411698498,
         "start_angle": -38.417247340674635, "end_angle": -61.189206257178405, "ccw": False},
        {"type": "line", "start": [2087.728974632418, -323.1190639521701], "end": [2085.4, -324.4]},
    ]

    def test_no_stretch_is_added(self):
        net = topo.heal(topo.load_geometry(self.ENTITIES), max_gap=0.01)
        self.assertEqual(_tied(net), [])
        self.assertEqual(len(net.edges), 3)
        self.assertEqual(sum(len(curve.segments) for curve in net.faces().loose), 3)


if __name__ == "__main__":
    unittest.main()
