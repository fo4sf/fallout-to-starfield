"""Unit tests for scripts/weapons/check_duplicate_weapon_nifs.py.

Uses synthetic BTDX GNRL BA2 archives only (zero private paths or game data).
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

CHECKER_PATH = REPO_ROOT / "scripts" / "weapons" / "check_duplicate_weapon_nifs.py"
_SPEC = importlib.util.spec_from_file_location("check_duplicate_weapon_nifs", CHECKER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
checker = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = checker
_SPEC.loader.exec_module(checker)


class DuplicateWeaponNifsTests(unittest.TestCase):
    def test_deduplicated_archives_pass(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_dup_nif_clean_") as td:
            a_path = os.path.join(td, "FirstPack - Main.ba2")
            b_path = os.path.join(td, "SecondPack - Main.ba2")
            checker.make_synthetic_gnrl_ba2(
                a_path,
                [
                    ("meshes\\custom\\weapons\\alpha\\rifle_alpha.nif", b"ALPHA_NIF_BYTES"),
                    ("meshes\\custom\\clutter\\box.nif", b"BOX_BYTES"),
                ],
            )
            checker.make_synthetic_gnrl_ba2(
                b_path,
                [
                    ("meshes/custom/weapons/beta/pistol_beta.nif", b"BETA_NIF_BYTES"),
                    ("scripts/sample_stub.txt", b"TEXT_PAYLOAD"),
                ],
            )
            specs = checker.parse_archive_specs([a_path, b_path])
            res = checker.scan_archive_set(specs, prefix="meshes/custom/weapons/", set_name="clean")
            self.assertEqual(res["status"], "PASS")
            self.assertEqual(res["duplicate_nif_count"], 0)
            self.assertEqual(res["byte_identical_count"], 0)
            self.assertEqual(res["byte_distinct_count"], 0)
            self.assertEqual(res["unique_matching_nif_paths"], 2)

    def test_byte_identical_and_byte_distinct_duplicates_and_winner(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_dup_nif_fault_") as td:
            early_ba2 = os.path.join(td, "EarlyBase - Main.ba2")
            middle_ba2 = os.path.join(td, "MiddlePatch - Main.ba2")
            late_ba2 = os.path.join(td, "LateOverride - Main.ba2")

            checker.make_synthetic_gnrl_ba2(
                early_ba2,
                [
                    ("meshes\\custom\\weapons\\carbine\\carbine.nif", b"CARBINE_V1_SHORT"),
                    ("meshes\\custom\\weapons\\club\\club.nif", b"CLUB_SHARED_EXACT"),
                    ("meshes\\custom\\weapons\\unique_early\\only_early.nif", b"ONLY_EARLY"),
                    ("meshes\\custom\\props\\chair.nif", b"CHAIR_V1"),
                ],
            )
            checker.make_synthetic_gnrl_ba2(
                middle_ba2,
                [
                    ("meshes/custom/weapons/carbine/carbine.nif", b"CARBINE_V2_MID"),
                ],
            )
            checker.make_synthetic_gnrl_ba2(
                late_ba2,
                [
                    ("MESHES/CUSTOM/WEAPONS/CARBINE/CARBINE.NIF", b"CARBINE_V3_WINNER_LONG"),
                    ("meshes/custom/weapons/club/club.nif", b"CLUB_SHARED_EXACT"),
                    ("meshes/custom/props/chair.nif", b"CHAIR_V2"),
                ],
            )

            cfg_path = os.path.join(td, "cfg.json")
            rep_path = os.path.join(td, "rep.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "name": "three_archive_set",
                        "prefix": "meshes\\custom\\weapons\\",
                        "report_out": rep_path,
                        "archives": [
                            {"label": "EarlyBase - Main.ba2", "path": early_ba2, "plugin": "EarlyBase.esm"},
                            {"label": "MiddlePatch - Main.ba2", "path": middle_ba2, "plugin": "MiddlePatch.esm"},
                            {"label": "LateOverride - Main.ba2", "path": late_ba2, "plugin": "LateOverride.esm"},
                        ],
                    },
                    f,
                )

            rc = checker.main(["--config", cfg_path])
            self.assertEqual(rc, 1)
            self.assertTrue(os.path.isfile(rep_path))
            with open(rep_path, "r", encoding="utf-8") as f:
                rep = json.load(f)

            self.assertEqual(rep["overall_status"], "FAIL")
            r0 = rep["results"][0]
            self.assertEqual(r0["duplicate_nif_count"], 2)
            self.assertEqual(r0["byte_identical_count"], 1)
            self.assertEqual(r0["byte_distinct_count"], 1)

            by_nif = {d["nif_path"]: d for d in r0["duplicates"]}
            carbine = by_nif["meshes\\custom\\weapons\\carbine\\carbine.nif"]
            self.assertEqual(carbine["classification"], "byte-distinct")
            self.assertEqual(carbine["occurrence_count"], 3)
            self.assertEqual(carbine["winning_archive"], "LateOverride - Main.ba2")
            self.assertEqual(carbine["winning_load_index"], 2)
            self.assertEqual(carbine["winning_size"], len(b"CARBINE_V3_WINNER_LONG"))
            self.assertEqual(
                carbine["shadowed_archives"],
                ["EarlyBase - Main.ba2", "MiddlePatch - Main.ba2"],
            )

            club = by_nif["meshes\\custom\\weapons\\club\\club.nif"]
            self.assertEqual(club["classification"], "byte-identical")
            self.assertEqual(club["unique_sha256_count"], 1)
            self.assertEqual(club["winning_archive"], "LateOverride - Main.ba2")

            # Prefix override '' scans all NIFs, catching props\chair.nif as a 3rd duplicate
            rc_all, rep_all = checker.run_config(cfg_path, prefix_override="")
            self.assertEqual(rc_all, 1)
            self.assertEqual(rep_all["results"][0]["duplicate_nif_count"], 3)

    def test_multiple_archive_sets_and_selftest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_dup_nif_sets_") as td:
            self.assertEqual(checker.run_selftest(td), 0)

            a_path = os.path.join(td, "A - Main.ba2")
            b_path = os.path.join(td, "B - Main.ba2")
            checker.make_synthetic_gnrl_ba2(a_path, [("meshes\\w\\one.nif", b"ONE")])
            checker.make_synthetic_gnrl_ba2(b_path, [("meshes\\w\\two.nif", b"TWO")])

            cfg_path = os.path.join(td, "multi.json")
            with open(cfg_path, "w", encoding="utf-8-sig") as f:
                json.dump(
                    {
                        "prefix": "meshes/w/",
                        "archive_sets": [
                            {"name": "set_one", "archives": [a_path, b_path]},
                        ],
                    },
                    f,
                )
            self.assertEqual(checker.main(["--config", cfg_path]), 0)


if __name__ == "__main__":
    unittest.main()
