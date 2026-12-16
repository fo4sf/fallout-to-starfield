"""Synthetic unit tests for scripts/weapons/build_workbench_arms.py and check_workbench_arms.py.

Uses in-memory synthetic ESM fixtures exclusively (zero game paths, zero real
FormIDs, zero game asset values).
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts" / "weapons"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_workbench_arms as bwa
import check_workbench_arms as cwa


class WorkbenchArmsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base_bytes, self.syn_cfg = bwa.make_synthetic_workbench_esm()
        self.arm_k_bytes, _ = bwa.build_arm_k(self.base_bytes, self.syn_cfg["arm_k"])
        self.arm_o_bytes, _ = bwa.build_arm_o(self.base_bytes, self.syn_cfg["arm_o"])

    def test_arm_k_passes_gate_and_changes_only_target_kywd_tnam(self) -> None:
        self.assertEqual(len(self.arm_k_bytes), len(self.base_bytes) + 20)
        errors, summary = cwa.check_arm_k(self.base_bytes, self.arm_k_bytes, self.syn_cfg["arm_k"])
        self.assertEqual(errors, [])
        self.assertEqual(summary["verified_target_kywds"], 2)
        self.assertEqual(summary["other_records_changed"], 0)
        self.assertEqual(summary["base_records"], summary["cand_records"])

    def test_arm_o_passes_gate_and_changes_only_target_weap_obts(self) -> None:
        self.assertEqual(len(self.arm_o_bytes), len(self.base_bytes) + 61)
        errors, summary = cwa.check_arm_o(self.base_bytes, self.arm_o_bytes, self.syn_cfg["arm_o"])
        self.assertEqual(errors, [])
        self.assertTrue(summary["verified_target_weap"])
        self.assertEqual(summary["other_records_changed"], 0)
        self.assertEqual(summary["base_records"], summary["cand_records"])

    def test_gate_rejects_unmodified_baseline(self) -> None:
        ek, _ = cwa.check_arm_k(self.base_bytes, self.base_bytes, self.syn_cfg["arm_k"])
        eo, _ = cwa.check_arm_o(self.base_bytes, self.base_bytes, self.syn_cfg["arm_o"])
        self.assertNotEqual(ek, [])
        self.assertNotEqual(eo, [])

    def test_gate_rejects_arm_k_with_planted_full_or_weap_edit(self) -> None:
        k_full = cwa._mutate_add_subrecord(self.arm_k_bytes, b"KYWD", 0x01000901, "FULL", b"Slot\x00")
        errs_full, _ = cwa.check_arm_k(self.base_bytes, k_full, self.syn_cfg["arm_k"])
        self.assertTrue(any("FULL" in e for e in errs_full), errs_full)

        k_weap = cwa._mutate_flip_subrecord_byte(self.arm_k_bytes, b"WEAP", 0x01000910, "WAIM")
        errs_weap, _ = cwa.check_arm_k(self.base_bytes, k_weap, self.syn_cfg["arm_k"])
        self.assertTrue(any("non-target record modified" in e for e in errs_weap), errs_weap)

    def test_gate_rejects_arm_o_with_planted_kywd_or_waim_edit(self) -> None:
        o_kw = cwa._mutate_add_subrecord(self.arm_o_bytes, b"KYWD", 0x01000901, "TNAM", struct.pack("<I", 2))
        errs_kw, _ = cwa.check_arm_o(self.base_bytes, o_kw, self.syn_cfg["arm_o"])
        self.assertTrue(any("non-target record modified" in e for e in errs_kw), errs_kw)

        o_waim = cwa._mutate_flip_subrecord_byte(self.arm_o_bytes, b"WEAP", 0x01000910, "WAIM")
        errs_waim, _ = cwa.check_arm_o(self.base_bytes, o_waim, self.syn_cfg["arm_o"])
        self.assertTrue(any("WAIM" in e for e in errs_waim), errs_waim)

    def test_gate_rejects_combined_multi_change_esm_with_extra_zoom(self) -> None:
        both, _ = bwa.build_arm_o(self.arm_k_bytes, self.syn_cfg["arm_o"])
        zoom_grp = bwa._pack_grup("ZOOM", bwa._pack_rec("ZOOM", 0x01000999, bwa.pack_subrecord("EDID", b"SYN_ZM\x00")))
        multi = both + zoom_grp
        ek, _ = cwa.check_arm_k(self.base_bytes, multi, self.syn_cfg["arm_k"])
        eo, _ = cwa.check_arm_o(self.base_bytes, multi, self.syn_cfg["arm_o"])
        self.assertTrue(any("record count changed" in e for e in ek), ek)
        self.assertTrue(any("record count changed" in e for e in eo), eo)

    def test_cli_build_check_and_selftest_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_wb_arms_") as td:
            src_p = Path(td) / "base.esm"
            k_p = Path(td) / "arm_k.esm"
            o_p = Path(td) / "arm_o.esm"
            cfg_p = Path(td) / "cfg.json"
            src_p.write_bytes(self.base_bytes)
            cfg = {
                "source_esm": str(src_p),
                "expected_source_sha256": bwa.sha256_bytes(self.base_bytes),
                "arm_k": {**self.syn_cfg["arm_k"], "output_esm": str(k_p)},
                "arm_o": {**self.syn_cfg["arm_o"], "output_esm": str(o_p)},
            }
            cfg_p.write_text(json.dumps(cfg), encoding="utf-8")
            self.assertEqual(bwa.main(["--config", str(cfg_p)]), 0)
            self.assertEqual(cwa.main(["--config", str(cfg_p), "--check-all"]), 0)
            self.assertEqual(bwa.main(["--selftest", "--work-dir", td]), 0)
            self.assertEqual(cwa.main(["--selftest"]), 0)


if __name__ == "__main__":
    unittest.main()
