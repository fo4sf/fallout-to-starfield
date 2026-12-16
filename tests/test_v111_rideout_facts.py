"""Unit tests for scripts/quests/check_v111_rideout_facts.py (purely synthetic fixtures)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_QUESTS_DIR = Path(__file__).resolve().parents[1] / "scripts" / "quests"
if str(_QUESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_QUESTS_DIR))

import check_v111_rideout_facts as gate  # noqa: E402


class TestCheckV111RideoutFacts(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = gate._synthetic_raw_reads()
        self.good_md = gate._synthetic_pass_sheet()

    def test_clean_synthetic_sheet_passes(self) -> None:
        res = gate.verify_fact_sheet(self.good_md, self.raw)
        self.assertTrue(res.ok, res.findings)
        self.assertEqual(res.table_count, 2)
        self.assertEqual(res.total_rows, 5)
        self.assertEqual(res.read_only_rows, 2)
        self.assertEqual(res.measured_only_rows, 1)
        self.assertEqual(res.read_measured_rows, 1)
        self.assertEqual(res.unknown_rows, 1)
        self.assertEqual(res.assumed_rows, 0)
        self.assertEqual(res.defined_dqs, ["DQ-1"])
        self.assertEqual(res.referenced_dqs, ["DQ-1"])

    def test_row_without_source_id_fails(self) -> None:
        bad = self.good_md.replace("| READ | SYN-READ-001 |", "| READ | - |")
        res = gate.verify_fact_sheet(bad, self.raw)
        self.assertFalse(res.ok)
        self.assertTrue(any("row has no Source ID" in f for f in res.findings), res.findings)

    def test_assumed_in_evidence_column_fails(self) -> None:
        bad = self.good_md.replace("| READ | SYN-READ-002 |", "| ASSUMED | SYN-READ-002 |")
        res = gate.verify_fact_sheet(bad, self.raw)
        self.assertFalse(res.ok)
        self.assertGreaterEqual(res.assumed_rows, 1)
        self.assertTrue(any("forbidden ASSUMED token" in f for f in res.findings), res.findings)

    def test_assumed_in_description_cell_fails(self) -> None:
        bad = self.good_md.replace("Platform rises", "Platform rises (assumed)")
        res = gate.verify_fact_sheet(bad, self.raw)
        self.assertFalse(res.ok)
        self.assertGreaterEqual(res.assumed_rows, 1)
        self.assertTrue(any("forbidden ASSUMED token" in f for f in res.findings), res.findings)

    def test_nonexistent_source_id_fails(self) -> None:
        bad = self.good_md.replace("| READ | SYN-READ-002 |", "| READ | SYN-READ-404 |")
        res = gate.verify_fact_sheet(bad, self.raw)
        self.assertFalse(res.ok)
        self.assertTrue(any("nonexistent source ID 'SYN-READ-404'" in f for f in res.findings), res.findings)

    def test_unknown_row_missing_dq_definition_fails(self) -> None:
        bad = self.good_md.replace("### DQ-1 - Native handoff behavior", "### Notes")
        res = gate.verify_fact_sheet(bad, self.raw)
        self.assertFalse(res.ok)
        self.assertTrue(any("undefined decomp question 'DQ-1'" in f for f in res.findings), res.findings)

    def test_unknown_row_without_dq_token_fails(self) -> None:
        bad = self.good_md.replace("| UNKNOWN | DQ-1 |", "| UNKNOWN | SYN-READ-001 |")
        res = gate.verify_fact_sheet(bad, self.raw)
        self.assertFalse(res.ok)
        self.assertTrue(any("UNKNOWN row lacks a DQ-<n>" in f for f in res.findings), res.findings)

    def test_empty_cell_in_row_fails(self) -> None:
        bad = self.good_md.replace("| SynthClipA |", "| |")
        res = gate.verify_fact_sheet(bad, self.raw)
        self.assertFalse(res.ok)
        self.assertTrue(any("empty cell" in f for f in res.findings), res.findings)

    def test_side_by_side_missing_measured_rows_fails(self) -> None:
        bad = self.good_md.replace(
            "| Climb | 5.00 s | 6.20 s | +1.20 s | READ / MEASURED | SYN-READ-002, SYN-MEAS-001 |",
            "| Climb | 5.00 s | 6.20 s | +1.20 s | READ | SYN-READ-002 |",
        ).replace(
            "| Settle | 0.00 m | 0.00 m | 0.00 m | MEASURED | SYN-MEAS-001 |",
            "| Settle | 0.00 m | 0.00 m | 0.00 m | READ | SYN-READ-001 |",
        )
        res = gate.verify_fact_sheet(bad, self.raw)
        self.assertFalse(res.ok)
        self.assertTrue(any("side-by-side comparison table has zero MEASURED rows" in f for f in res.findings), res.findings)

    def test_evidence_kind_mismatch_fails(self) -> None:
        bad = self.good_md.replace("| MEASURED | SYN-MEAS-001 |", "| MEASURED | SYN-READ-001 |")
        res = gate.verify_fact_sheet(bad, self.raw)
        self.assertFalse(res.ok)
        self.assertTrue(any("tagged MEASURED but cites no MEASURED source" in f for f in res.findings), res.findings)

    def test_cli_selftest_and_out_file(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_v111_gate_") as td:
            out_path = Path(td) / "selftest.txt"
            rc = gate.main(["--selftest", "--out", str(out_path)])
            self.assertEqual(rc, 0)
            txt = out_path.read_text(encoding="utf-8")
            self.assertIn("SELFTEST OVERALL: PASS", txt)
            self.assertIn("planted_fault_1_no_source_id", txt)
            self.assertIn("planted_fault_2_assumed_tag", txt)
            self.assertIn("planted_fault_3_nonexistent_source_id", txt)

    def test_cli_check_files_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_v111_files_") as td:
            root = Path(td)
            raw_p = root / "raw.json"
            md_p = root / "sheet.md"
            out_p = root / "report.txt"
            raw_p.write_text(json.dumps(self.raw), encoding="utf-8", newline="\n")
            md_p.write_text(self.good_md, encoding="utf-8", newline="\n")
            rc = gate.main(["--fact-sheet", str(md_p), "--raw-reads", str(raw_p), "--out", str(out_p)])
            self.assertEqual(rc, 0)
            self.assertIn("RESULT: PASS", out_p.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
