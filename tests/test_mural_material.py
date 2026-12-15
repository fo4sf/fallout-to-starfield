"""Synthetic unit tests for scripts/materials/check_mural_material.py."""
from __future__ import annotations

import importlib.util
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER_PATH = REPO_ROOT / "scripts" / "materials" / "check_mural_material.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_mural_material", CHECKER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_mural_material"] = mod
    spec.loader.exec_module(mod)
    return mod


chk = _load_checker()


class TestMuralMaterialChecker(unittest.TestCase):
    ENTRY = "materials/synth/panel01.mat"
    TEX_NAMES = [
        "textures/synth/panel01_color.dds",
        "textures/synth/panel01_normal.dds",
        "textures/synth/panel01_opacity.dds",
        "textures/synth/panel01_rough.dds",
    ]

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="test_mural_mat_")
        self.td = self._tmp.name
        self.tex_ba2 = os.path.join(self.td, "Synth - Textures.ba2")
        chk.build_minimal_dx10_ba2(self.tex_ba2, self.TEX_NAMES)
        self.clean_esm = os.path.join(self.td, "SynthDummy.esm")
        chk.build_minimal_dummy_esm(self.clean_esm, masters=["BaseMaster.esm"])

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write_mat_ba2(self, filename: str, doc: dict, *, compress: bool = False, extra_entries: dict | None = None) -> str:
        path = os.path.join(self.td, filename)
        payloads = {self.ENTRY: json.dumps(doc).encode("utf-8")}
        if extra_entries:
            payloads.update(extra_entries)
        chk.build_minimal_gnrl_ba2(path, payloads, compress=compress)
        return path

    def test_clean_absent_offset_and_alpha_pass(self) -> None:
        ba2_p = self._write_mat_ba2("clean.ba2", chk.make_synthetic_mat(offset=None, alpha_threshold="0.824"))
        errs, report = chk.check_mural_material(
            ba2_p,
            self.ENTRY,
            expected_alpha=0.824,
            textures_ba2=self.tex_ba2,
            esm_path=self.clean_esm,
            expected_master="BaseMaster.esm",
            max_entries=1,
            expected_material_id=chk.material_id_crc32(self.ENTRY),
        )
        self.assertEqual(errs, [])
        self.assertEqual(report["ba2_entry_count"], 1)
        self.assertEqual(len(report["resolved_textures"]), 4)
        self.assertEqual(report["esm"]["num_records"], 0)

    def test_clean_explicit_zero_offset_compressed_pass(self) -> None:
        ba2_p = self._write_mat_ba2(
            "zero_off.ba2",
            chk.make_synthetic_mat(offset=("0", "0"), summary_offset=(0.0, 0.0), alpha_threshold="0.8235"),
            compress=True,
        )
        errs, _ = chk.check_mural_material(ba2_p, self.ENTRY, expected_alpha=0.824, textures_ba2=self.tex_ba2)
        self.assertEqual(errs, [])

    def test_offset_one_one_fails(self) -> None:
        ba2_p = self._write_mat_ba2("off11.ba2", chk.make_synthetic_mat(offset=("1", "1"), alpha_threshold="0.824"))
        errs, _ = chk.check_mural_material(ba2_p, self.ENTRY, expected_alpha=0.824, textures_ba2=self.tex_ba2)
        self.assertTrue(any("BSMaterial::Offset" in e for e in errs), errs)

    def test_partial_nonzero_offset_and_summary_offset_fail(self) -> None:
        ba2_p = self._write_mat_ba2("off_x.ba2", chk.make_synthetic_mat(offset=("0.5", "0"), alpha_threshold="0.824"))
        errs, _ = chk.check_mural_material(ba2_p, self.ENTRY, expected_alpha=0.824)
        self.assertTrue(any("BSMaterial::Offset" in e for e in errs), errs)

        ba2_sum = self._write_mat_ba2(
            "sum_off.ba2", chk.make_synthetic_mat(offset=None, summary_offset=(1.0, 1.0), alpha_threshold="0.824")
        )
        errs2, _ = chk.check_mural_material(ba2_sum, self.ENTRY, expected_alpha=0.824)
        self.assertTrue(any("Summary.Layer1.UVStream.Offset" in e for e in errs2), errs2)

    def test_wrong_alpha_threshold_and_tolerance_boundaries(self) -> None:
        ba2_low = self._write_mat_ba2("alpha_low.ba2", chk.make_synthetic_mat(alpha_threshold="0.1"))
        errs, _ = chk.check_mural_material(ba2_low, self.ENTRY, expected_alpha=0.824)
        self.assertTrue(any("AlphaTestThreshold" in e for e in errs), errs)

        # Within 0.005 tolerance passes
        ba2_near = self._write_mat_ba2("alpha_near.ba2", chk.make_synthetic_mat(alpha_threshold="0.828"))
        errs_near, _ = chk.check_mural_material(ba2_near, self.ENTRY, expected_alpha=0.824)
        self.assertEqual(errs_near, [])

        # Outside 0.005 tolerance fails
        ba2_far = self._write_mat_ba2("alpha_far.ba2", chk.make_synthetic_mat(alpha_threshold="0.831"))
        errs_far, _ = chk.check_mural_material(ba2_far, self.ENTRY, expected_alpha=0.824)
        self.assertTrue(any("AlphaTestThreshold" in e for e in errs_far), errs_far)

    def test_missing_alpha_component_fails(self) -> None:
        doc = chk.make_synthetic_mat(alpha_threshold="0.824")
        doc["Objects"][0]["Components"] = [
            c for c in doc["Objects"][0]["Components"] if c["Type"] != "BSMaterial::AlphaSettingsComponent"
        ]
        ba2_p = self._write_mat_ba2("no_alpha.ba2", doc)
        errs, _ = chk.check_mural_material(ba2_p, self.ENTRY, expected_alpha=0.824)
        self.assertTrue(any("missing BSMaterial::AlphaSettingsComponent" in e for e in errs), errs)

    def test_missing_texture_in_textures_ba2_fails(self) -> None:
        short_tex = os.path.join(self.td, "Short - Textures.ba2")
        chk.build_minimal_dx10_ba2(short_tex, self.TEX_NAMES[:3])
        ba2_p = self._write_mat_ba2("clean2.ba2", chk.make_synthetic_mat(alpha_threshold="0.824"))
        errs, _ = chk.check_mural_material(ba2_p, self.ENTRY, expected_alpha=0.824, textures_ba2=short_tex)
        self.assertTrue(any("missing from" in e for e in errs), errs)

    def test_esm_validation_edge_cases(self) -> None:
        ba2_p = self._write_mat_ba2("clean3.ba2", chk.make_synthetic_mat(alpha_threshold="0.824"))

        # Missing Master flag
        no_flag = os.path.join(self.td, "noflag.esm")
        chk.build_minimal_dummy_esm(no_flag, flags=0)
        errs, _ = chk.check_mural_material(ba2_p, self.ENTRY, expected_alpha=0.824, esm_path=no_flag)
        self.assertTrue(any("Master flag" in e for e in errs), errs)

        # Non-zero override/GRUP payload
        has_rec = os.path.join(self.td, "hasrec.esm")
        chk.build_minimal_dummy_esm(has_rec, num_records=1, trailing=b"GRUP" + b"\x00" * 20)
        errs2, _ = chk.check_mural_material(ba2_p, self.ENTRY, expected_alpha=0.824, esm_path=has_rec)
        self.assertTrue(any("trailing" in e for e in errs2), errs2)
        self.assertTrue(any("num_records=1" in e for e in errs2), errs2)

        # Wrong expected master
        errs3, _ = chk.check_mural_material(
            ba2_p, self.ENTRY, expected_alpha=0.824, esm_path=self.clean_esm, expected_master="OtherMaster.esm"
        )
        self.assertTrue(any("expected master" in e for e in errs3), errs3)

        # NextObjectID < 0x800
        low_id = os.path.join(self.td, "lowid.esm")
        chk.build_minimal_dummy_esm(low_id, next_object_id=0x100)
        errs4, _ = chk.check_mural_material(ba2_p, self.ENTRY, expected_alpha=0.824, esm_path=low_id)
        self.assertTrue(any("next_object_id" in e for e in errs4), errs4)

    def test_ba2_max_entries_and_missing_entry_and_bad_json(self) -> None:
        ba2_two = self._write_mat_ba2(
            "two.ba2", chk.make_synthetic_mat(alpha_threshold="0.824"), extra_entries={"materials/synth/extra.mat": b"{}"}
        )
        errs, _ = chk.check_mural_material(ba2_two, self.ENTRY, expected_alpha=0.824, max_entries=1)
        self.assertTrue(any("exceeds --max-entries 1" in e for e in errs), errs)

        errs_miss, _ = chk.check_mural_material(ba2_two, "materials/synth/nope.mat", expected_alpha=0.824)
        self.assertTrue(any("not found" in e for e in errs_miss), errs_miss)

        bad_json = os.path.join(self.td, "badjson.ba2")
        chk.build_minimal_gnrl_ba2(bad_json, {self.ENTRY: b"<<<invalid>>>"})
        errs_j, _ = chk.check_mural_material(bad_json, self.ENTRY, expected_alpha=0.824)
        self.assertTrue(any("invalid JSON" in e for e in errs_j), errs_j)

    def test_cli_pass_fail_and_selftest(self) -> None:
        ba2_ok = self._write_mat_ba2("cli_ok.ba2", chk.make_synthetic_mat(alpha_threshold="0.824"))
        rc_ok = chk.main(
            [
                "--ba2", ba2_ok,
                "--entry", self.ENTRY,
                "--expected-alpha", "0.824",
                "--textures-ba2", self.tex_ba2,
                "--esm", self.clean_esm,
                "--expected-master", "BaseMaster.esm",
                "--max-entries", "1",
            ]
        )
        self.assertEqual(rc_ok, 0)

        ba2_bad = self._write_mat_ba2("cli_bad.ba2", chk.make_synthetic_mat(offset=("1", "1"), alpha_threshold="0.1"))
        rc_bad = chk.main(["--ba2", ba2_bad, "--entry", self.ENTRY, "--expected-alpha", "0.824"])
        self.assertEqual(rc_bad, 1)

        rc_st = chk.main(["--selftest", "--work-dir", self.td])
        self.assertEqual(rc_st, 0)

    def test_malformed_components_and_summary_offset_do_not_crash_and_fail(self) -> None:
        doc_bad_comps = chk.make_synthetic_mat(alpha_threshold="0.824")
        doc_bad_comps["Objects"][0]["Components"] = 42
        errs, _ = chk.check_mat_dict(doc_bad_comps, expected_alpha=0.824)
        self.assertTrue(any("Components must be a list" in e for e in errs), errs)

        doc_bad_sum = chk.make_synthetic_mat(alpha_threshold="0.824")
        doc_bad_sum["Summary"]["Layer1"]["UVStream"]["Offset"] = "1,1"
        errs2, _ = chk.check_mat_dict(doc_bad_sum, expected_alpha=0.824)
        self.assertTrue(any("Summary.Layer1.UVStream.Offset must be a JSON object" in e for e in errs2), errs2)

    def test_non_finite_or_out_of_range_alpha_parameters_fail(self) -> None:
        doc_bad = chk.make_synthetic_mat(alpha_threshold="0.1")
        errs_nan, _ = chk.check_mat_dict(doc_bad, expected_alpha=float("nan"))
        self.assertTrue(any("not finite" in e for e in errs_nan), errs_nan)

        errs_tol_nan, _ = chk.check_mat_dict(doc_bad, expected_alpha=0.824, alpha_tol=float("nan"))
        self.assertTrue(any("not finite" in e for e in errs_tol_nan), errs_tol_nan)

        errs_tol_neg, _ = chk.check_mat_dict(doc_bad, expected_alpha=0.824, alpha_tol=-0.01)
        self.assertTrue(any("non-negative" in e for e in errs_tol_neg), errs_tol_neg)

        errs_hi, _ = chk.check_mat_dict(doc_bad, expected_alpha=1.5)
        self.assertTrue(any("out of range" in e for e in errs_hi), errs_hi)

    def test_duplicate_texture_slots_non_dds_and_summary_mismatch_fail(self) -> None:
        doc_dup = chk.make_synthetic_mat(alpha_threshold="0.824")
        doc_dup["Objects"][1]["Components"] = [
            {"Data": {"Name": "SynthDecal01_TextureSet1"}, "Index": 0, "Type": "BSComponentDB::CTName"},
            *[
                {"Data": {"FileName": r"Data\textures\synth\panel01_color.dds"}, "Index": 0,
                 "Type": "BSMaterial::MRTextureFile", "Version": 1}
                for _ in range(4)
            ],
        ]
        errs_dup, _ = chk.check_mat_dict(doc_dup, expected_alpha=0.824)
        self.assertTrue(any("duplicate MRTextureFile slot Index 0" in e for e in errs_dup), errs_dup)
        self.assertTrue(any("distinct MRTextureFile slot" in e for e in errs_dup), errs_dup)

        doc_png = chk.make_synthetic_mat(
            alpha_threshold="0.824",
            textures=[
                r"Data\textures\synth\a.png",
                r"Data\textures\synth\b.dds",
                r"Data\textures\synth\c.dds",
                r"Data\textures\synth\d.dds",
            ],
        )
        errs_png, _ = chk.check_mat_dict(doc_png, expected_alpha=0.824)
        self.assertTrue(any("not a .dds texture" in e for e in errs_png), errs_png)

        doc_sum_tex = chk.make_synthetic_mat(alpha_threshold="0.824")
        doc_sum_tex["Summary"]["Layer1"]["Textures"] = {
            "Albedo": {"File": r"Data\textures\synth\stale_other.dds"}
        }
        errs_st, _ = chk.check_mat_dict(doc_sum_tex, expected_alpha=0.824)
        self.assertTrue(any("Summary.Layer1.Textures File" in e for e in errs_st), errs_st)

    def test_child_only_alpha_fails_and_lod_child_does_not_corrupt_root(self) -> None:
        # AlphaSettings only on a non-root child object (missing on root) must FAIL
        doc_child = chk.make_synthetic_mat(alpha_threshold="0.824")
        alpha_c = next(
            c for c in doc_child["Objects"][0]["Components"] if c["Type"] == "BSMaterial::AlphaSettingsComponent"
        )
        doc_child["Objects"][0]["Components"] = [
            c for c in doc_child["Objects"][0]["Components"] if c["Type"] != "BSMaterial::AlphaSettingsComponent"
        ]
        doc_child["Objects"][1]["Components"].append(alpha_c)
        errs_child, _ = chk.check_mat_dict(doc_child, expected_alpha=0.824)
        self.assertTrue(any("missing BSMaterial::AlphaSettingsComponent" in e for e in errs_child), errs_child)

        # LOD child carrying AlphaTestThreshold="0" must not override clean root 0.824
        doc_lod = chk.make_synthetic_mat(alpha_threshold="0.824")
        doc_lod["Objects"][0]["Components"].append(
            {"Data": {"ID": "res:00000099:00000001:00000001"}, "Index": 0, "Type": "BSMaterial::LODMaterialID"}
        )
        doc_lod["Objects"].append(
            {
                "Components": [
                    {"Data": {"AlphaTestThreshold": "0"}, "Index": 0, "Type": "BSMaterial::AlphaSettingsComponent"}
                ],
                "ID": "res:00000099:00000001:00000001",
                "Parent": r"Data\MATERIALS\Layered\ShaderModels\SynthInvisible.mat",
            }
        )
        errs_lod, _ = chk.check_mat_dict(doc_lod, expected_alpha=0.824)
        self.assertEqual(errs_lod, [])

    def test_dummy_esm_extra_hardening_and_data_prefix_material_id(self) -> None:
        ba2_p = self._write_mat_ba2("clean_mid.ba2", chk.make_synthetic_mat(alpha_threshold="0.824"))

        # Empty MAST fails
        empty_mast = os.path.join(self.td, "empty_mast.esm")
        chk.build_minimal_dummy_esm(empty_mast, masters=[""])
        errs_em, _ = chk.check_dummy_esm(empty_mast)
        self.assertTrue(any("empty master filename" in e for e in errs_em), errs_em)

        # Duplicate MAST fails
        dup_mast = os.path.join(self.td, "dup_mast.esm")
        chk.build_minimal_dummy_esm(dup_mast, masters=["BaseMaster.esm", "basemaster.esm"])
        errs_dm, _ = chk.check_dummy_esm(dup_mast)
        self.assertTrue(any("duplicate MAST" in e for e in errs_dm), errs_dm)

        # TES4 COMPRESSED flag fails
        comp_esm = os.path.join(self.td, "comp.esm")
        chk.build_minimal_dummy_esm(comp_esm, flags=chk.TES4_MASTER_FLAG | chk.TES4_COMPRESSED_FLAG)
        errs_cf, _ = chk.check_dummy_esm(comp_esm)
        self.assertTrue(any("COMPRESSED flag" in e for e in errs_cf), errs_cf)

        # TES4 ONAM override list fails
        hedr = struct.pack("<fII", 0.96, 0, 0x800)
        mast = b"BaseMaster.esm\x00"
        onam = struct.pack("<I", 0x00001234)
        body = (
            b"HEDR" + struct.pack("<H", 12) + hedr
            + b"MAST" + struct.pack("<H", len(mast)) + mast
            + b"ONAM" + struct.pack("<H", 4) + onam
        )
        hdr = struct.pack("<4sIIIIHH", b"TES4", len(body), 1, 0, 0, 576, 0)
        onam_esm = os.path.join(self.td, "onam.esm")
        Path(onam_esm).write_bytes(hdr + body)
        errs_on, _ = chk.check_dummy_esm(onam_esm)
        self.assertTrue(any("ONAM" in e for e in errs_on), errs_on)

        # Consistent Data\ prefix stripping between BA2 lookup and MaterialID CRC32
        mid = chk.material_id_crc32(self.ENTRY)
        errs_mid, _ = chk.check_mural_material(
            ba2_p, "Data\\" + self.ENTRY, expected_alpha=0.824, expected_material_id=mid
        )
        self.assertEqual(errs_mid, [])

    def test_ba2_duplicate_entry_and_header_overlap_fail(self) -> None:
        # Duplicate normalized entry paths in BA2 must fail
        ba2_dup = os.path.join(self.td, "dup_entry.ba2")
        payload = json.dumps(chk.make_synthetic_mat(alpha_threshold="0.824")).encode("utf-8")
        chk.build_minimal_gnrl_ba2(
            ba2_dup,
            {self.ENTRY: payload, self.ENTRY.replace("/", "\\").upper(): payload},
        )
        errs_dup, _ = chk.check_mural_material(ba2_dup, self.ENTRY, expected_alpha=0.824)
        self.assertTrue(any("duplicate archive entry" in e for e in errs_dup), errs_dup)

        # GNRL entry offset overlapping header must fail
        ba2_ov = os.path.join(self.td, "overlap.ba2")
        chk.build_minimal_gnrl_ba2(ba2_ov, {self.ENTRY: payload})
        raw = bytearray(Path(ba2_ov).read_bytes())
        # Version 2 GNRL entry 0 starts at byte 32; offset field is at 32 + 16 = 48
        struct.pack_into("<Q", raw, 48, 8)
        Path(ba2_ov).write_bytes(raw)
        errs_ov, _ = chk.check_mural_material(ba2_ov, self.ENTRY, expected_alpha=0.824)
        self.assertTrue(any("overlaps header" in e for e in errs_ov), errs_ov)


if __name__ == "__main__":
    unittest.main()
