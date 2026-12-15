"""Unit tests for the offline door-pair, target-cell, music, and zero-actor verifier."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GATE_PATH = REPO_ROOT / "scripts" / "actone" / "check_corvega_doors.py"

spec = importlib.util.spec_from_file_location("check_corvega_doors", str(GATE_PATH))
assert spec is not None and spec.loader is not None
gate = importlib.util.module_from_spec(spec)
sys.modules["check_corvega_doors"] = gate
spec.loader.exec_module(gate)


class TestCorvegaDoorsGate(unittest.TestCase):
    def test_selftest_passes_zero_exit(self) -> None:
        rc = gate.main(["--selftest"])
        self.assertEqual(rc, 0)

    def test_complete_fixture_passes_zero_exit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_doors_ok_") as td:
            cfg = gate.build_synthetic_fixture(Path(td))
            ok, errs, metrics = gate.verify_door_gate(cfg)
            self.assertTrue(ok, msg=f"unexpected errors: {errs}")
            self.assertEqual(errs, [])
            self.assertEqual(metrics["pairs_checked"], 2)
            self.assertEqual(metrics["doors_checked"], 4)
            self.assertEqual(metrics["must_tracks"], 8)
            self.assertEqual(metrics["placed_actors"], 0)
            self.assertEqual(gate.main(["--config", str(cfg)]), 0)

    def test_removed_door_pair_from_esm_fails_rc1(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_doors_no_esm_pair_") as td:
            cfg = gate.build_synthetic_fixture(Path(td), omit_esm_pair2=True)
            self.assertEqual(gate.main(["--config", str(cfg)]), 1)

    def test_removed_door_pair_from_table_fails_rc1(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_doors_no_tbl_pair_") as td:
            cfg = gate.build_synthetic_fixture(Path(td), omit_table_one_door=True)
            self.assertEqual(gate.main(["--config", str(cfg)]), 1)

    def test_non_reciprocal_half_pair_fails_rc1(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_doors_broken_recip_") as td:
            cfg = gate.build_synthetic_fixture(Path(td))
            cfg_obj = json.loads(cfg.read_text(encoding="utf-8"))
            tbl_p = Path(cfg_obj["door_table_json"])
            tbl = json.loads(tbl_p.read_text(encoding="utf-8"))
            tbl["doors"][0]["actone_reciprocal_refr_formid"] = "0x02001013"
            tbl_p.write_text(json.dumps(tbl, indent=2), encoding="utf-8")
            ok, errs, _ = gate.verify_door_gate(cfg)
            self.assertFalse(ok)
            self.assertTrue(any("non-reciprocal" in e or "XTEL" in e for e in errs))
            self.assertEqual(gate.main(["--config", str(cfg)]), 1)

    def test_missing_target_cell_fails_rc1(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_doors_no_cell_") as td:
            cfg = gate.build_synthetic_fixture(Path(td), broken_target_cell=True)
            ok, errs, _ = gate.verify_door_gate(cfg)
            self.assertFalse(ok)
            self.assertTrue(any("target CELL" in e for e in errs))
            self.assertEqual(gate.main(["--config", str(cfg)]), 1)

    def test_missing_music_xcmo_fails_rc1(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_doors_no_music_") as td:
            cfg = gate.build_synthetic_fixture(Path(td), omit_music=True)
            ok, errs, _ = gate.verify_door_gate(cfg)
            self.assertFalse(ok)
            self.assertTrue(any("XCMO" in e for e in errs))
            self.assertEqual(gate.main(["--config", str(cfg)]), 1)

    def test_placed_actor_in_target_cell_fails_rc1(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_doors_has_actor_") as td:
            cfg = gate.build_synthetic_fixture(Path(td), inject_actor=True)
            ok, errs, _ = gate.verify_door_gate(cfg)
            self.assertFalse(ok)
            self.assertTrue(any("placed ACHR" in e for e in errs))
            self.assertEqual(gate.main(["--config", str(cfg)]), 1)


if __name__ == "__main__":
    unittest.main()
