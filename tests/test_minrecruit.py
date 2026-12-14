"""Unit tests for scripts/actone/check_minrecruit.py using synthetic binary fixtures."""
from __future__ import annotations

import importlib.util
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_SRC = REPO_ROOT / "src"
if str(REPO_SRC) not in sys.path:
    sys.path.insert(0, str(REPO_SRC))

from fo4sf.planet import esm  # noqa: E402


def _load_checker_module():
    mod_path = REPO_ROOT / "scripts" / "actone" / "check_minrecruit.py"
    spec = importlib.util.spec_from_file_location("check_minrecruit", mod_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_minrecruit"] = module
    spec.loader.exec_module(module)
    return module


check_minrecruit = _load_checker_module()


class CheckMinRecruitTests(unittest.TestCase):
    def test_valid_synthetic_bundle_passes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_minrecruit_ok_") as td:
            epath, qpath, ppath = check_minrecruit.build_synthetic_fixture(Path(td))
            ok, rows = check_minrecruit.check_minrecruit_bundle(
                epath,
                qpath,
                ppath,
                quest_edid="SynthActOne_Quest01",
                gate_glob_edid="SynthActOne_GateGlob",
                script_name="Synth_ActOneDriver",
            )
            self.assertTrue(ok, msg=f"Expected PASS, got rows={rows}")
            self.assertEqual(len(rows), 7)
            for rname, rok, _ in rows:
                self.assertTrue(rok, msg=f"Row {rname} unexpectedly failed")

    def test_dropped_stage_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_minrecruit_st_") as td:
            epath, qpath, ppath = check_minrecruit.build_synthetic_fixture(
                Path(td), drop_last_stage=True
            )
            ok, rows = check_minrecruit.check_minrecruit_bundle(
                epath,
                qpath,
                ppath,
                quest_edid="SynthActOne_Quest01",
                gate_glob_edid="SynthActOne_GateGlob",
                script_name="Synth_ActOneDriver",
            )
            self.assertFalse(ok)
            row_map = {r: rok for r, rok, _ in rows}
            self.assertFalse(row_map["stages_parity"])

    def test_missing_alias_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_minrecruit_al_") as td:
            epath, qpath, ppath = check_minrecruit.build_synthetic_fixture(
                Path(td), drop_last_alias=True
            )
            ok, rows = check_minrecruit.check_minrecruit_bundle(
                epath,
                qpath,
                ppath,
                quest_edid="SynthActOne_Quest01",
                gate_glob_edid="SynthActOne_GateGlob",
                script_name="Synth_ActOneDriver",
            )
            self.assertFalse(ok)
            row_map = {r: rok for r, rok, _ in rows}
            self.assertFalse(row_map["aliases_parity"])

    def test_start_game_enabled_flags_fail(self) -> None:
        for bad_flags in (0x00000129, 0x00010128):
            with tempfile.TemporaryDirectory(prefix="ut_minrecruit_sge_") as td:
                epath, qpath, ppath = check_minrecruit.build_synthetic_fixture(
                    Path(td), quest_flags=bad_flags
                )
                ok, rows = check_minrecruit.check_minrecruit_bundle(
                    epath,
                    qpath,
                    ppath,
                    quest_edid="SynthActOne_Quest01",
                    gate_glob_edid="SynthActOne_GateGlob",
                    script_name="Synth_ActOneDriver",
                )
                self.assertFalse(ok)
                row_map = {r: rok for r, rok, _ in rows}
                self.assertFalse(row_map["qust_present_and_dormant"])

    def test_nonzero_start_gate_glob_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_minrecruit_glob_") as td:
            epath, qpath, ppath = check_minrecruit.build_synthetic_fixture(
                Path(td), gate_value=1.0
            )
            ok, rows = check_minrecruit.check_minrecruit_bundle(
                epath,
                qpath,
                ppath,
                quest_edid="SynthActOne_Quest01",
                gate_glob_edid="SynthActOne_GateGlob",
                script_name="Synth_ActOneDriver",
            )
            self.assertFalse(ok)
            row_map = {r: rok for r, rok, _ in rows}
            self.assertFalse(row_map["start_gate_glob"])

    def test_creature_race_or_race_record_fails_fl11(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_minrecruit_fl11_") as td:
            epath, qpath, ppath = check_minrecruit.build_synthetic_fixture(
                Path(td), npc_race_fid=0x000ABCDE
            )
            ok, rows = check_minrecruit.check_minrecruit_bundle(
                epath,
                qpath,
                ppath,
                quest_edid="SynthActOne_Quest01",
                gate_glob_edid="SynthActOne_GateGlob",
                script_name="Synth_ActOneDriver",
            )
            self.assertFalse(ok)
            row_map = {r: rok for r, rok, _ in rows}
            self.assertFalse(row_map["no_starfield_creatures_fl11"])

    def test_invalid_pex_magic_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_minrecruit_pex_") as td:
            epath, qpath, ppath = check_minrecruit.build_synthetic_fixture(Path(td))
            ppath.write_bytes(struct.pack("<I", 0x12345678) + b"\x00" * 32)
            ok, rows = check_minrecruit.check_minrecruit_bundle(
                epath,
                qpath,
                ppath,
                quest_edid="SynthActOne_Quest01",
                gate_glob_edid="SynthActOne_GateGlob",
                script_name="Synth_ActOneDriver",
            )
            self.assertFalse(ok)
            row_map = {r: rok for r, rok, _ in rows}
            self.assertFalse(row_map["vmad_and_pex"])

    def test_mutated_objective_target_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_minrecruit_obj_") as td:
            epath, qpath, ppath = check_minrecruit.build_synthetic_fixture(Path(td))
            qdoc = json.loads(qpath.read_text(encoding="utf-8"))
            qdoc["objectives"][0]["target_aliases"][0]["alias_id"] = 99
            qpath.write_text(json.dumps(qdoc), encoding="utf-8")
            ok, rows = check_minrecruit.check_minrecruit_bundle(
                epath,
                qpath,
                ppath,
                quest_edid="SynthActOne_Quest01",
                gate_glob_edid="SynthActOne_GateGlob",
                script_name="Synth_ActOneDriver",
            )
            self.assertFalse(ok)
            row_map = {r: rok for r, rok, _ in rows}
            self.assertFalse(row_map["objectives_parity"])

    def test_cli_selftest_entrypoint(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_minrecruit_cli_") as td:
            rc = check_minrecruit.main(["--selftest", "--tmp-dir", td])
            self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
