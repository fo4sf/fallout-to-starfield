"""Synthetic unit tests and FL-13 AST checks for scripts/actone/parity_run.py.

Uses purely synthetic binary plugins, specs, archives, and JSON fixtures inside a
temporary directory with zero game files or proprietary strings.
"""
from __future__ import annotations

import ast
import copy
import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_SRC = REPO_ROOT / "src"
if str(REPO_SRC) not in sys.path:
    sys.path.insert(0, str(REPO_SRC))

PARITY_RUN_PATH = REPO_ROOT / "scripts" / "actone" / "parity_run.py"


def _load_parity_run():
    spec = importlib.util.spec_from_file_location("parity_run", str(PARITY_RUN_PATH))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["parity_run"] = mod
    spec.loader.exec_module(mod)
    return mod


parity_run = _load_parity_run()


def _tmp_root() -> str:
    return os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()


class TestParityRunASTAndVerdict(unittest.TestCase):
    def test_format_verdict_behavior(self) -> None:
        self.assertEqual(parity_run.format_verdict(True), "PASS")
        self.assertEqual(parity_run.format_verdict(False), "FAIL")
        with self.assertRaises(TypeError):
            parity_run.format_verdict(1)  # type: ignore[arg-type]

    def test_ast_zero_literal_verdicts_outside_format_verdict(self) -> None:
        source = PARITY_RUN_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(PARITY_RUN_PATH))
        forbidden_re = re.compile(r"\b(?:PASS|FAIL|NOT CHECKED)\b")
        forbidden_exact_lower = {"pass", "fail", "not checked"}

        found_helper = False
        violations: list[str] = []

        def walk_node(node: ast.AST, inside_helper: bool) -> None:
            nonlocal found_helper
            if isinstance(node, ast.FunctionDef) and node.name == "format_verdict":
                found_helper = True
                for child in ast.iter_child_nodes(node):
                    walk_node(child, True)
                return
            if not inside_helper and isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value
                if forbidden_re.search(val) or val.strip().lower() in forbidden_exact_lower:
                    violations.append(f"line {getattr(node, 'lineno', '?')}: {val!r}")
            for child in ast.iter_child_nodes(node):
                walk_node(child, inside_helper)

        walk_node(tree, False)
        self.assertTrue(found_helper, "format_verdict helper function missing")
        self.assertEqual(violations, [], f"Forbidden raw verdict string literals outside format_verdict: {violations}")


class TestParityRunSynthetic(unittest.TestCase):
    def test_synthetic_clean_suite_passes_with_all_metrics(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_prun_clean_", dir=_tmp_root()) as td:
            cfg = parity_run.build_synthetic_suite(Path(td))
            rows = parity_run.run_all_checks(cfg)
            overall_ok, lines = parity_run.format_report(rows)
            report_text = "\n".join(lines)
            self.assertTrue(overall_ok, msg=report_text)
            ok, total, passed, failed, skipped = parity_run.evaluate_rows(rows)
            self.assertTrue(ok)
            self.assertGreaterEqual(total, 15)
            self.assertEqual(passed, total)
            self.assertEqual(failed, 0)
            self.assertEqual(skipped, 0)

            required_metrics = (
                "stages=",
                "objectives=",
                "aliases=",
                "scenes=",
                "refs=",
                "max_pos_err_m=",
                "lights=",
                "navms=",
                "doors=",
                "t1_bytes=",
                "archive_missing=",
                "creature_bases=",
                "gate_value=",
            )
            for key in required_metrics:
                self.assertIn(key, report_text, msg=f"Missing metric {key} in:\n{report_text}")

    def test_synthetic_selftest_four_defects_and_combined(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_prun_self_", dir=_tmp_root()) as td:
            ok, lines = parity_run.run_selftest(Path(td))
            out = "\n".join(lines)
            self.assertTrue(ok, msg=out)
            self.assertIn("SELFTEST [0] clean_unmutated_copy | PASS", out)
            self.assertIn("SELFTEST [1] defect1_moved_ref | PASS", out)
            self.assertIn("SELFTEST [2] defect2_dropped_stage | PASS", out)
            self.assertIn("SELFTEST [3] defect3_changed_wrld | PASS", out)
            self.assertIn("SELFTEST [4] defect4_creature_npc | PASS", out)
            self.assertIn("SELFTEST [5] combined_4defects | PASS", out)
            self.assertIn("SELFTEST [6] zero_skip_enforced | PASS", out)
            self.assertIn("OVERALL | FAIL | ", out)
            self.assertIn("failed=4 skipped=0", out)
            self.assertIn("SELFTEST OVERALL | PASS", out)
            self.assertTrue((Path(td) / "combined_4defects.esm").is_file())

    def test_skipped_row_always_fails_cli(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_prun_skip_", dir=_tmp_root()) as td:
            cfg = parity_run.build_synthetic_suite(Path(td))
            assert cfg.source_esm and cfg.parity_dir and cfg.actone_esm and cfg.interiors_spec
            assert cfg.core_esm and cfg.sf_data_dir and cfg.fix2_receipt and cfg.main_ba2 and cfg.tex_ba2
            assert cfg.port_quest_json and cfg.pex_path

            # Missing --id-map causes actone.id_maps to be skipped -> must exit 1
            rc_skip = parity_run.main([
                "--source-esm", str(cfg.source_esm),
                "--parity-dir", str(cfg.parity_dir),
                "--actone-esm", str(cfg.actone_esm),
                "--interiors-spec", str(cfg.interiors_spec),
                "--core-esm", str(cfg.core_esm),
                "--sf-data", str(cfg.sf_data_dir),
                "--fix2-receipt", str(cfg.fix2_receipt),
                "--main-ba2", str(cfg.main_ba2),
                "--tex-ba2", str(cfg.tex_ba2),
                "--quest-json", str(cfg.port_quest_json),
                "--pex", str(cfg.pex_path),
                "--quest-edid", cfg.quest_edid,
                "--gate-glob-edid", cfg.gate_glob_edid,
                "--script-name", cfg.script_name,
                "--sf-master", cfg.expected_sf_master,
                "--core-master", cfg.expected_core_master or "",
            ])
            self.assertEqual(rc_skip, 1)

            # With --id-map included, CLI exits 0
            rc_ok = parity_run.main([
                "--source-esm", str(cfg.source_esm),
                "--parity-dir", str(cfg.parity_dir),
                "--actone-esm", str(cfg.actone_esm),
                "--interiors-spec", str(cfg.interiors_spec),
                "--core-esm", str(cfg.core_esm),
                "--sf-data", str(cfg.sf_data_dir),
                "--fix2-receipt", str(cfg.fix2_receipt),
                "--main-ba2", str(cfg.main_ba2),
                "--tex-ba2", str(cfg.tex_ba2),
                "--id-map", str(cfg.id_maps[0]),
                "--quest-json", str(cfg.port_quest_json),
                "--pex", str(cfg.pex_path),
                "--quest-edid", cfg.quest_edid,
                "--gate-glob-edid", cfg.gate_glob_edid,
                "--script-name", cfg.script_name,
                "--sf-master", cfg.expected_sf_master,
                "--core-master", cfg.expected_core_master or "",
            ])
            self.assertEqual(rc_ok, 0)

    def test_missing_nif_archive_coverage_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_prun_arc_", dir=_tmp_root()) as td:
            root = Path(td)
            cfg = parity_run.build_synthetic_suite(root)
            assert cfg.actone_esm is not None
            bad_esm = root / "missing_modl.esm"

            def add_missing_modl(flags, subs):
                return flags, subs + [(b"MODL", b"meshes\\synth\\missing_prop.nif\x00")]

            hits = parity_run.mutate_esm_records(
                cfg.actone_esm,
                bad_esm,
                [(b"STAT", lambda r: r.formid == 0x02020100, add_missing_modl)],
            )
            self.assertEqual(hits, [1])
            rows = parity_run.run_all_checks(parity_run._clone_cfg(cfg, actone_esm=bad_esm))
            ok, _tot, _good, bad, skipped = parity_run.evaluate_rows(rows)
            self.assertFalse(ok)
            self.assertEqual(skipped, 0)
            self.assertEqual(bad, 1)
            arc_row = next(r for r in rows if r.row_id == "actone.archives")
            self.assertFalse(arc_row.effective_ok)
            self.assertEqual(arc_row.metrics["archive_missing"], 1)

    def test_optional_dlc_parity_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_prun_dlc_", dir=_tmp_root()) as td:
            root = Path(td)
            cfg = parity_run.build_synthetic_suite(root)
            dlc_dir = root / "dlc_parity"
            dlc_qdir = dlc_dir / "SynthQuestAlpha_00000900"
            dlc_qdir.mkdir(parents=True)
            assert cfg.port_quest_json is not None
            dlc_qjson = dlc_qdir / "quest.json"
            dlc_qjson.write_text(cfg.port_quest_json.read_text(encoding="utf-8"), encoding="utf-8")

            # Passing DLC run
            rows_ok = parity_run.run_all_checks(
                parity_run._clone_cfg(cfg, dlc_esm=cfg.source_esm, dlc_parity_dir=dlc_dir)
            )
            ok1, _t, _g, b1, s1 = parity_run.evaluate_rows(rows_ok)
            self.assertTrue(ok1)
            self.assertEqual((b1, s1), (0, 0))
            self.assertTrue(any(r.row_id.startswith("item8.quest.") and r.effective_ok for r in rows_ok))

            # Missing --dlc-esm with --dlc-parity-dir set must FAIL via skipped row
            rows_skip = parity_run.run_all_checks(
                parity_run._clone_cfg(cfg, dlc_esm=None, dlc_parity_dir=dlc_dir)
            )
            ok2, _t, _g, _b2, s2 = parity_run.evaluate_rows(rows_skip)
            self.assertFalse(ok2)
            self.assertGreaterEqual(s2, 1)

            # Mutated DLC stage index must FAIL
            bad_doc = copy.deepcopy(json.loads(dlc_qjson.read_text(encoding="utf-8")))
            bad_doc["stages"][0]["index"] = 999
            dlc_qjson.write_text(json.dumps(bad_doc), encoding="utf-8")
            rows_bad = parity_run.run_all_checks(
                parity_run._clone_cfg(cfg, dlc_esm=cfg.source_esm, dlc_parity_dir=dlc_dir)
            )
            ok3, _t, _g, b3, s3 = parity_run.evaluate_rows(rows_bad)
            self.assertFalse(ok3)
            self.assertEqual((b3, s3), (1, 0))


if __name__ == "__main__":
    unittest.main()
