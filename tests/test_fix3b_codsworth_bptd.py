"""fix3b (15 Dec 2026): Codsworth's body part types come from Fallout 4's own Mr. Handy record, read at build time.

Owner run 14 Dec: the talk camera sat too close on Codsworth. His body part data was the Mini Bot's with the bones
renamed, so the chest was the head part and six parts shared one arm type. Every number below is synthetic: Fallout 4's
values are read from the player's game at build time and are not in this repository.
"""
import importlib.util
import json
import os
import struct
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
from fo4sf import handy_race as hr  # noqa: E402
from fo4sf.planet import esm  # noqa: E402


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, *rel.split("/")))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


chk = load("check_codsworth_bptd", "scripts/mission/check_codsworth_bptd.py")

# our record as built before fix3b: (node, type) with the Mini Bot's pattern (one head on the chest, a shared arm type)
OLD = [("Chest", 1), ("Pelvis", 10), ("Arm1_0", 6), ("Spine2", 0), ("COM", 19), ("Root", 18), ("Arm1_1", 6),
       ("Arm1_2", 6), ("EyeArm3_0", 6), ("EyeArm3_1", 6), ("EyeArm3_2", 6)]
# a made-up source table in Fallout 4's spelling (Arm1|0, SPINE2); the types are NOT Fallout 4's
SRC = [("Chest", 21), ("SPINE2", 22), ("Pelvis", 23), ("Root", 18), ("Arm1|0", 24), ("Arm1|1", 25), ("Arm1|2", 11),
       ("EyeArm3|0", 1), ("EyeArm3|1", 12), ("EyeArm3|2", 13)]


def sf_bptd(parts, edid="FO4SF_CodsworthBodyPartData", formid=0x0100081A):
    subs = [(b"EDID", esm.zbytes(edid)), (b"MODL", esm.zbytes("x\\skeleton_ref.nif"))]
    for node, t in parts:
        bpd2 = bytearray(34)
        bpd2[0:4] = struct.pack("<f", 1.0)
        bpd2[hr.SF_PART_TYPE_AT] = t
        subs += [(b"BPTN", esm.zbytes(node)), (b"BPNN", esm.zbytes(node)), (b"BPNT", esm.zbytes(node)),
                 (b"BPD2", bytes(bpd2)), (b"DNAM", b"\0")]
    return esm.Record(b"BPTD", formid, subs, version=581)


def fo4_bptd(parts, formid=hr.FO4_HANDY_BPTD):
    subs = [(b"EDID", esm.zbytes("SourceBodyPartData"))]
    for node, t in parts:
        bpnd = bytearray(101)
        bpnd[hr.FO4_PART_TYPE_AT] = t
        subs += [(b"BPTN", esm.zbytes(node)), (b"BPNN", esm.zbytes(node)), (b"BPNT", esm.zbytes(node)),
                 (b"BPND", bytes(bpnd))]
    return esm.Record(b"BPTD", formid, subs, version=131)


class PartTypeTests(unittest.TestCase):
    def test_the_source_table_is_read_by_node_with_fallout_4s_spelling_folded(self):
        table = hr.fo4_part_types(fo4_bptd(SRC))
        self.assertEqual(table["arm1_0"], 24)
        self.assertEqual(table["spine2"], 22)
        self.assertEqual(len(table), 10)

    def test_every_part_takes_the_source_type_and_only_that_byte_changes(self):
        old = sf_bptd(OLD)
        new = hr.apply_part_types(old, hr.fo4_part_types(fo4_bptd(SRC)))
        self.assertEqual(dict(hr.part_types(new)), {"Chest": 21, "Pelvis": 23, "Arm1_0": 24, "Spine2": 22, "COM": 19,
                                                     "Root": 18, "Arm1_1": 25, "Arm1_2": 11, "EyeArm3_0": 1,
                                                     "EyeArm3_1": 12, "EyeArm3_2": 13})
        self.assertEqual([s for s, _ in new.subs], [s for s, _ in old.subs])
        for (s, a), (_, b) in zip(old.subs, new.subs):
            if s == b"BPD2":
                self.assertEqual(a[:hr.SF_PART_TYPE_AT] + a[hr.SF_PART_TYPE_AT + 1:],
                                 b[:hr.SF_PART_TYPE_AT] + b[hr.SF_PART_TYPE_AT + 1:])
            else:
                self.assertEqual(a, b)

    def test_a_row_without_a_part_a_part_without_a_row_and_a_shared_type_are_refused(self):
        table = hr.fo4_part_types(fo4_bptd(SRC))
        with self.assertRaisesRegex(ValueError, "rows with no body part"):
            hr.apply_part_types(sf_bptd(OLD[:-1]), table)
        with self.assertRaisesRegex(ValueError, "has no row"):
            hr.apply_part_types(sf_bptd(OLD + [("Tail", 3)]), table)
        with self.assertRaisesRegex(ValueError, "share a part type"):
            hr.apply_part_types(sf_bptd(OLD), dict(table, chest=19))          # 19 is our COM part's own type

    def test_the_template_builder_takes_the_table(self):
        src = sf_bptd([("C_Chassis", 1), ("C_Base", 10)], edid="MiniBotABodyPartData", formid=hr.MINIBOT_BPTD)
        new = hr.build_bptd(src, 0x01000801, hr.HandyPaths(), bone_map={"C_Chassis": "Chest", "C_Base": "Pelvis"},
                            extra_parts=(), part_type_table={"Chest": 21, "Pelvis": 23})
        self.assertEqual(hr.part_types(new), [("Chest", 21), ("Pelvis", 23)])
        kept = hr.build_bptd(src, 0x01000801, hr.HandyPaths(), bone_map={"C_Chassis": "Chest", "C_Base": "Pelvis"},
                             extra_parts=())
        self.assertEqual(hr.part_types(kept), [("Chest", 1), ("Pelvis", 10)])


class OfflineCheckTests(unittest.TestCase):
    def test_the_check_fails_on_the_old_record_and_passes_on_the_new(self):
        table = hr.fo4_part_types(fo4_bptd(SRC))
        problems = chk.compare(OLD, table)
        self.assertTrue(any("share a part type" in p for p in problems), problems)
        self.assertTrue(any(p.startswith("part chest:") for p in problems), problems)
        self.assertTrue(any("head parts" in p for p in problems), problems)
        new = hr.part_types(hr.apply_part_types(sf_bptd(OLD), table))
        self.assertEqual(chk.compare(new, table), [])

    def test_the_check_reads_both_plugins_from_disk(self):
        with tempfile.TemporaryDirectory() as d:
            paths = {}
            for name, rec in (("old.esm", sf_bptd(OLD)),
                              ("new.esm", hr.apply_part_types(sf_bptd(OLD), hr.fo4_part_types(fo4_bptd(SRC)))),
                              ("src.esm", fo4_bptd(SRC, formid=0x01000000 | hr.FO4_HANDY_BPTD))):
                w = esm.PluginWriter(["Starfield.esm"])
                w.add(rec)
                paths[name] = os.path.join(d, name)
                w.write(paths[name])
            real = hr.FO4_HANDY_BPTD
            hr.FO4_HANDY_BPTD = 0x01000000 | real                # the synthetic source plugin has one master
            try:
                self.assertEqual(chk.main([paths["old.esm"], "--fo4", paths["src.esm"]]), 1)
                self.assertEqual(chk.main([paths["new.esm"], "--fo4", paths["src.esm"]]), 0)
            finally:
                hr.FO4_HANDY_BPTD = real


class BuildPlumbingTests(unittest.TestCase):
    def test_the_builder_writes_the_table_to_a_private_json_and_no_fallout_4_value_sits_in_the_sources(self):
        sys.path.insert(0, os.path.join(REPO, "scripts", "mission"))
        import make_mission as mm
        with tempfile.TemporaryDirectory() as d:
            w = esm.PluginWriter(["Starfield.esm"])
            w.add(fo4_bptd(SRC, formid=0x01000000 | hr.FO4_HANDY_BPTD))
            src = os.path.join(d, "src.esm")
            w.write(src)
            real = hr.FO4_HANDY_BPTD
            hr.FO4_HANDY_BPTD = 0x01000000 | real
            try:
                out = mm.write_codsworth_bptd_json(src, os.path.join(d, "codsworth_bptd.json"))
            finally:
                hr.FO4_HANDY_BPTD = real
            doc = json.load(open(out, encoding="utf-8"))
            self.assertEqual(doc["parts"]["arm1_0"], 24)
            self.assertEqual(len(doc["parts"]), 10)
        cs = open(os.path.join(REPO, "dotnet", "Mission", "Program.cs"), encoding="utf-8").read()
        self.assertIn('Mission.ArgOrNull(args, "--codsworth-bptd")', cs)
        self.assertIn("ApplyPartTypes(bptd, LoadPartTypes(bptdTablePath))", cs)
        py = open(os.path.join(REPO, "scripts", "mission", "make_mission.py"), encoding="utf-8").read()
        self.assertIn('cods = cods + ["--codsworth-bptd", bptd_json]', py)
        self.assertIn('os.path.join(tmp_dir, "codsworth_bptd.json")', py)      # the build's temp folder, not the stage


if __name__ == "__main__":
    unittest.main()
