"""Synthetic unit tests for scripts/weapons/set_musket_charging_reload.py.

Uses in-memory synthetic ESM fixtures exclusively (zero game paths, zero real
FormIDs, zero game asset values).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts" / "weapons"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import set_musket_charging_reload as smcr


class SetMusketChargingReloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.syn_src, self.targets = smcr.make_synthetic_weapon_esm()

    def test_patch_changes_only_target_wrlo_byte8(self) -> None:
        patched, changes = smcr.patch_charging_reload_bytes(self.syn_src, self.targets)
        self.assertEqual(len(changes), 2)
        self.assertEqual(len(patched), len(self.syn_src))

        errors, details = smcr.verify_plugin_diff(
            self.syn_src,
            patched,
            self.targets,
            expected_source_sha256=smcr.sha256_bytes(self.syn_src),
        )
        self.assertEqual(errors, [])
        self.assertEqual(len(details), 2)
        for d in details:
            self.assertEqual(d["byte_before"], "0x00")
            self.assertEqual(d["byte_after"], "0x01")
            self.assertEqual(d["wrlo9_after"], "0x00")
            self.assertTrue(d["wchg_identical"])

        diff_offsets = [i for i, (a, b) in enumerate(zip(self.syn_src, patched)) if a != b]
        self.assertEqual(len(diff_offsets), 2)

    def test_verify_rejects_unpatched_source(self) -> None:
        errors, _ = smcr.verify_plugin_diff(self.syn_src, self.syn_src, self.targets)
        self.assertNotEqual(errors, [])

    def test_verify_rejects_planted_wrlo9_single_reload(self) -> None:
        patched, _ = smcr.patch_charging_reload_bytes(self.syn_src, self.targets)
        spans = smcr.locate_target_weapons(self.syn_src, self.targets)
        fid = smcr.parse_hex_id(self.targets[0]["form_id"])
        mut = bytearray(patched)
        mut[spans[fid].wrlo.data_offset + 9] = 0x01
        errors, _ = smcr.verify_plugin_diff(self.syn_src, bytes(mut), self.targets)
        self.assertTrue(any("WRLO[9]" in e for e in errors), errors)

    def test_verify_rejects_planted_wchg_change(self) -> None:
        patched, _ = smcr.patch_charging_reload_bytes(self.syn_src, self.targets)
        spans = smcr.locate_target_weapons(self.syn_src, self.targets)
        fid = smcr.parse_hex_id(self.targets[0]["form_id"])
        mut = bytearray(patched)
        mut[spans[fid].wchg.data_offset + 13] ^= 0x01
        errors, _ = smcr.verify_plugin_diff(self.syn_src, bytes(mut), self.targets)
        self.assertTrue(any("WCHG" in e for e in errors), errors)

    def test_verify_rejects_planted_stray_byte(self) -> None:
        patched, _ = smcr.patch_charging_reload_bytes(self.syn_src, self.targets)
        spans = smcr.locate_target_weapons(self.syn_src, self.targets)
        fid = smcr.parse_hex_id(self.targets[0]["form_id"])
        mut = bytearray(patched)
        mut[spans[fid].wrlo.data_offset] ^= 0x01
        errors, _ = smcr.verify_plugin_diff(self.syn_src, bytes(mut), self.targets)
        self.assertTrue(any("stray" in e for e in errors), errors)

    def test_cli_build_verify_and_selftest_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_musket_crank_") as td:
            src_p = Path(td) / "syn_src.esm"
            out_p = Path(td) / "syn_out.esm"
            cfg_p = Path(td) / "cfg.json"
            src_p.write_bytes(self.syn_src)
            cfg = {
                "plugins": [
                    {
                        "label": "SyntheticTest.esm",
                        "source": str(src_p),
                        "output": str(out_p),
                        "expected_source_sha256": smcr.sha256_bytes(self.syn_src),
                        "targets": self.targets,
                    }
                ]
            }
            cfg_p.write_text(json.dumps(cfg), encoding="utf-8")
            self.assertEqual(smcr.main(["--config", str(cfg_p), "--build", "--verify"]), 0)
            self.assertEqual(smcr.main(["--selftest", "--work-dir", td]), 0)


if __name__ == "__main__":
    unittest.main()
