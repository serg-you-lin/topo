"""
tests/adapters/dxf/test_diagnostic_codes.py
-------------------------------------------
The loader's own diagnostics that no other test makes fire: what each says,
where it points, and, when it carries a call as `help`, that the call makes it
go away.

The fixtures use ezdxf because topo cannot write an INSERT, a LEADER or a DIMENSION: it is the
input format itself that is tested here. The two conversions that need an
external program (DWG through ODA, the ezdxf audit) are stood in for, so only
the loader's own branch is exercised.
"""

import os
import tempfile
import unittest
from unittest import mock

import ezdxf
from ezdxf.addons import odafc
from ezdxf.entities import Insert

import topo_dxf
from topo_dxf import loader, sanitize


def _codes(diagnostics) -> list:
    return [d.code for d in diagnostics]


class _TmpDir(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def save(self, doc, name: str = "drawing.dxf") -> str:
        path = os.path.join(self.dir, name)
        doc.saveas(path)
        return path


def _doc_with_insert(version: str = "R2010"):
    doc = ezdxf.new(version)
    block = doc.blocks.new("B")
    block.add_line((0, 0), (1, 1))
    msp = doc.modelspace()
    msp.add_line((0, 0), (10, 0))
    msp.add_blockref("B", (5, 5))
    return doc


class TestInsertsIgnored(_TmpDir):

    def test_points_at_the_insert_and_the_help_reads_it(self):
        path = self.save(_doc_with_insert())
        doc = topo_dxf.load_dxf(path, explode_inserts=False)
        [warning] = [w for w in doc.warnings if w.code == "dxf-inserts-ignored"]
        self.assertEqual(warning.points, ((5.0, 5.0),))
        self.assertEqual(warning.message, "INSERT not exploded, its geometry ignored: 1")
        self.assertIn("explode_inserts=True", warning.help)
        read = topo_dxf.load_dxf(path, explode_inserts=True)
        self.assertEqual(_codes(read.warnings), [])
        self.assertEqual(_codes(read.notes), ["dxf-inserts-exploded"])
        self.assertEqual(len(read.edges), len(doc.edges) + 1)


class TestNestedInserts(_TmpDir):

    def test_an_insert_inside_a_block_is_read(self):
        doc = ezdxf.new("R2010")
        doc.blocks.new("INNER").add_line((0, 0), (1, 0))
        outer = doc.blocks.new("OUTER")
        outer.add_line((0, 1), (1, 1))
        outer.add_blockref("INNER", (0, 0))
        doc.modelspace().add_blockref("OUTER", (10, 0))
        read = topo_dxf.load_dxf(self.save(doc))
        self.assertEqual(_codes(read.warnings), [])
        [note] = [n for n in read.notes if n.code == "dxf-inserts-exploded"]
        self.assertEqual(note.message, "INSERT exploded into the entities of its block: 2")
        self.assertEqual(sorted((e.segment.start[1], e.segment.start[0]) for e in read.edges),
                         [(0.0, 10.0), (1.0, 10.0)])

    def test_a_block_nested_in_itself_is_left_out_with_a_warning(self):
        doc = ezdxf.new("R2010")
        doc.blocks.new("LOOP").add_line((0, 0), (1, 0))
        doc.blocks.get("LOOP").add_blockref("LOOP", (0, 5))
        doc.modelspace().add_blockref("LOOP", (0, 0))
        sink: list = []
        sanitize._explode_inserts(doc.modelspace(), sink=sink)
        self.assertEqual(len(doc.modelspace().query("INSERT")), 1)
        [warning] = sink
        self.assertEqual(warning.code, "dxf-explode-failed")
        self.assertEqual(warning.notes, ("block 'LOOP' nested in itself",))


class TestExplodeFailed(_TmpDir):

    def test_an_insert_that_does_not_explode_is_counted_with_its_reason(self):
        path = self.save(_doc_with_insert())
        with mock.patch.object(Insert, "explode", side_effect=RuntimeError("no block")):
            doc = topo_dxf.load_dxf(path)
        [warning] = [w for w in doc.warnings if w.code == "dxf-explode-failed"]
        self.assertEqual(warning.message, "INSERT that could not be exploded, left out: 1")
        self.assertEqual(warning.notes, ("no block",))
        self.assertNotIn("dxf-inserts-exploded", _codes(doc.notes))
        self.assertEqual(len(doc.edges), 1)

    def test_the_upgrade_of_a_legacy_file_counts_what_it_could_not_explode(self):
        path = self.save(_doc_with_insert("R12"))
        with mock.patch.object(Insert, "explode", side_effect=RuntimeError("no block")):
            doc = topo_dxf.load_dxf(path)
        [warning] = [w for w in doc.warnings if w.code == "dxf-explode-failed"]
        self.assertEqual(warning.message, "entities that could not be exploded in the upgrade: 1")
        self.assertEqual(warning.notes, ("INSERT: no block",))
        self.assertEqual(_codes(doc.notes).count("dxf-upgraded"), 1)


class TestDwgConversion(_TmpDir):

    def _read_dwg(self, oda_path: str):
        path = os.path.join(self.dir, "drawing.dwg")
        with open(path, "wb") as f:
            f.write(b"AC1032" + bytes(20))
        converted = ezdxf.new("R2010")
        converted.modelspace().add_line((0, 0), (5, 5))
        with mock.patch.object(odafc, "readfile", return_value=converted), \
                mock.patch.object(loader, "ODA_PATH", oda_path), \
                mock.patch.object(loader.shutil, "which", return_value="ODAFileConverter"):
            return topo_dxf.load_dxf(path)

    def test_a_dwg_says_which_version_it_converted(self):
        doc = self._read_dwg(oda_path="")
        [note] = [n for n in doc.notes if n.code == "dxf-dwg-converted"]
        self.assertEqual((note.level, note.message), ("note", "DWG R2018+ (AC1032) converted through odafc"))
        self.assertEqual(len(doc.edges), 1)

    def test_an_oda_path_that_is_no_file_falls_back_to_the_path_variable(self):
        wrong = os.path.join(self.dir, "missing.exe")
        doc = self._read_dwg(oda_path=wrong)
        [warning] = [w for w in doc.warnings if w.code == "dxf-oda-path"]
        self.assertIn(repr(wrong), warning.message)
        self.assertIn("ODA_PATH", warning.help)
        self.assertEqual(len(doc.edges), 1)


class TestAudit(_TmpDir):

    def test_the_problems_of_the_audit_are_counted_with_the_first_five(self):
        path = self.save(_doc_with_insert())
        problems = [mock.Mock(__str__=lambda self, i=i: f"problem {i}") for i in range(7)]
        auditor = mock.Mock(errors=problems)
        with mock.patch("ezdxf.document.Drawing.audit", return_value=auditor):
            doc = topo_dxf.load_dxf(path)
        [warning] = [w for w in doc.warnings if w.code == "dxf-audit"]
        self.assertEqual(warning.message, "7 problems found by the ezdxf audit")
        self.assertEqual(warning.notes, tuple(f"problem {i}" for i in range(5)))

    def test_a_curve_the_audit_deletes_is_warned_with_its_handle(self):
        # a cubic with 3 control points: the audit removes it as a fix, not an error
        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        spline = msp.add_spline()
        spline.dxf.degree = 3
        spline.control_points = [(0, 0), (5, 5), (10, 0)]
        spline.knots = [0, 0, 0, 1, 1, 1]
        msp.add_line((10, 0), (20, 0))
        loaded = topo_dxf.load_dxf(self.save(doc))
        self.assertEqual(len(loaded.edges), 1)
        [warning] = [w for w in loaded.warnings if w.code == "dxf-audit-removed"]
        self.assertEqual(warning.message, "curves the ezdxf audit deleted as invalid, not read: 1")
        self.assertTrue(warning.notes[0].startswith(f"SPLINE #{spline.dxf.handle}: "))

    def test_a_clean_file_has_no_removal_warning(self):
        doc = ezdxf.new("R2010")
        doc.modelspace().add_line((0, 0), (10, 0))
        loaded = topo_dxf.load_dxf(self.save(doc))
        self.assertEqual([w for w in loaded.warnings if w.code == "dxf-audit-removed"], [])


class TestLeaderWithNoString(unittest.TestCase):

    def test_the_help_reads_it_as_curves(self):
        doc = ezdxf.new("R2010")
        doc.modelspace().add_leader([(0, 0), (10, 5), (20, 5)])
        bare = topo_dxf.document_from_msp(doc.modelspace())
        [warning] = [w for w in bare.warnings if w.code == "dxf-not-modeled"]
        self.assertEqual(warning.message, "LEADER with no string of its own not read (not exploded here): 1")
        self.assertEqual(bare.edges, [])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "leader.dxf")
            doc.saveas(path)
            read = topo_dxf.load_dxf(path)
        self.assertEqual(_codes(read.warnings), [])
        self.assertGreater(len(read.edges), 0)


class TestDimensionWrittenByHand(unittest.TestCase):

    def _read(self, text: str):
        doc = ezdxf.new("R2010")
        doc.modelspace().add_linear_dim(base=(0, 5), p1=(0, 0), p2=(20, 0), text=text).render()
        return topo_dxf.document_from_msp(doc.modelspace())

    def test_a_written_number_is_counted(self):
        [warning] = self._read("2000.00").warnings
        self.assertEqual(warning.code, "dxf-dimension-written-number")
        self.assertTrue(warning.message.endswith(": 1"), warning.message)

    def test_the_measure_placeholder_is_not(self):
        self.assertEqual(_codes(self._read("<>").warnings), [])


if __name__ == "__main__":
    unittest.main()
