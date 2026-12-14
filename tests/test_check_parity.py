"""Synthetic unit tests for scripts/quests/check_parity.py.

Uses purely synthetic binary plugins and JSON in a temporary directory.
"""
from __future__ import annotations

import copy
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "quests"))

from fo4sf.planet import esm  # noqa: E402
import check_parity  # noqa: E402


def _tmp_root() -> str:
    return os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()


class TestCheckParity(unittest.TestCase):
    def test_clean_synthetic_esm_passes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_parity_clean_", dir=_tmp_root()) as td:
            esm_path, json_path = check_parity.build_synthetic_esm_and_json(Path(td))
            ok, lines = check_parity.check_files(esm_path, [json_path])
            self.assertTrue(ok, "\n".join(lines))
            self.assertTrue(any(ln.startswith("PASS 00000900 SynthQuestAlpha:") for ln in lines))
            rc = check_parity.main(["--fo4-esm", str(esm_path), "--quest-json", str(json_path)])
            self.assertEqual(rc, 0)

    def test_parity_dir_discovery(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_parity_dir_", dir=_tmp_root()) as td:
            root = Path(td)
            esm_path, good_json = check_parity.build_synthetic_esm_and_json(root / "build")
            sub = root / "parity" / "SynthQuestAlpha_00000900"
            sub.mkdir(parents=True)
            (sub / "quest.json").write_text(good_json.read_text(encoding="utf-8"), encoding="utf-8")
            rc = check_parity.main(["--fo4-esm", str(esm_path), "--parity-dir", str(root / "parity")])
            self.assertEqual(rc, 0)

    def test_mutated_stage_index_and_flags_fail(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_parity_stage_", dir=_tmp_root()) as td:
            root = Path(td)
            esm_path, good_json = check_parity.build_synthetic_esm_and_json(root / "base")
            base = json.loads(good_json.read_text(encoding="utf-8"))

            mut_idx = copy.deepcopy(base)
            mut_idx["stages"][1]["index"] = 25
            p1 = root / "mut_idx.json"
            p1.write_text(json.dumps(mut_idx), encoding="utf-8")
            ok1, lines1 = check_parity.check_files(esm_path, [p1])
            self.assertFalse(ok1)
            self.assertTrue(any("stage[1].index mismatch" in ln for ln in lines1))

            mut_fl = copy.deepcopy(base)
            mut_fl["stages"][0]["stage_flags"] = 0
            p2 = root / "mut_fl.json"
            p2.write_text(json.dumps(mut_fl), encoding="utf-8")
            ok2, lines2 = check_parity.check_files(esm_path, [p2])
            self.assertFalse(ok2)
            self.assertTrue(any("stage_flags mismatch" in ln for ln in lines2))

    def test_dropped_alias_and_fill_type_mismatch_fail(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_parity_alias_", dir=_tmp_root()) as td:
            root = Path(td)
            esm_path, good_json = check_parity.build_synthetic_esm_and_json(root / "base")
            base = json.loads(good_json.read_text(encoding="utf-8"))

            drop = copy.deepcopy(base)
            drop["aliases"].pop()
            p1 = root / "drop.json"
            p1.write_text(json.dumps(drop), encoding="utf-8")
            ok1, lines1 = check_parity.check_files(esm_path, [p1])
            self.assertFalse(ok1)
            self.assertTrue(any("alias count mismatch" in ln for ln in lines1))

            bad_ft = copy.deepcopy(base)
            bad_ft["aliases"][0]["fill_type"] = "UniqueActor"
            p2 = root / "bad_ft.json"
            p2.write_text(json.dumps(bad_ft), encoding="utf-8")
            ok2, lines2 = check_parity.check_files(esm_path, [p2])
            self.assertFalse(ok2)
            self.assertTrue(any("fill_type mismatch" in ln for ln in lines2))

    def test_mutated_objective_target_and_scene_count_fail(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_parity_obj_", dir=_tmp_root()) as td:
            root = Path(td)
            esm_path, good_json = check_parity.build_synthetic_esm_and_json(root / "base")
            base = json.loads(good_json.read_text(encoding="utf-8"))

            bad_obj = copy.deepcopy(base)
            bad_obj["objectives"][0]["target_aliases"][0]["alias_id"] = 1
            p1 = root / "bad_obj.json"
            p1.write_text(json.dumps(bad_obj), encoding="utf-8")
            ok1, lines1 = check_parity.check_files(esm_path, [p1])
            self.assertFalse(ok1)
            self.assertTrue(any("target[0].alias_id mismatch" in ln for ln in lines1))

            bad_scen = copy.deepcopy(base)
            bad_scen["scenes"] = []
            p2 = root / "bad_scen.json"
            p2.write_text(json.dumps(bad_scen), encoding="utf-8")
            ok2, lines2 = check_parity.check_files(esm_path, [p2])
            self.assertFalse(ok2)
            self.assertTrue(any("scene count mismatch" in ln for ln in lines2))

    def test_collection_alias_and_force_into_alias(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_parity_alcs_", dir=_tmp_root()) as td:
            root = Path(td)
            esm_path = root / "SynthAlcs.esm"
            qfid = 0x00000A10
            q_subs = [
                (b"EDID", esm.zbytes("SynthQuestBeta")),
                (b"DNAM", struct.pack("<HBBII", 0, 50, 0, 0, 0)),
                (b"INDX", struct.pack("<HBB", 10, 0x02, 0)),
                (b"QSDT", b"\x00"),
                # Alias 5: FindMatchingLocation with ALFI -> 4
                (b"ALLS", struct.pack("<I", 5)),
                (b"ALID", esm.zbytes("CandSite")),
                (b"FNAM", struct.pack("<I", 0x02)),
                (b"ALFI", struct.pack("<I", 4)),
                (b"CTDA", b"\x00" * 32),
                (b"ALED", b""),
                # Alias 4: Unfilled target location
                (b"ALLS", struct.pack("<I", 4)),
                (b"ALID", esm.zbytes("ActiveSite")),
                (b"FNAM", struct.pack("<I", 0x0800)),
                (b"ALED", b""),
                # Alias 7: ALCS RefCollectionAlias
                (b"ALCS", struct.pack("<I", 7)),
                (b"ALST", struct.pack("<I", 7)),
                (b"ALID", esm.zbytes("GroupMembers")),
                (b"FNAM", struct.pack("<I", 0)),
                (b"ALFA", struct.pack("<I", 4)),
                (b"ALRT", struct.pack("<I", 0x00000A99)),
                (b"ALED", b""),
            ]
            q_rec = esm.Record(b"QUST", qfid, q_subs, flags=0, version=131)
            q_top = esm.group_bytes(b"QUST", q_rec.to_bytes(compress=False), gtype=0)
            hedr = esm.Record(b"TES4", 0, [(b"HEDR", struct.pack("<fII", 0.95, 2, 0x1000))], flags=esm.ESM, version=131)
            esm_path.write_bytes(hedr.to_bytes(compress=False) + q_top)

            good = {
                "header": {"form_id": f"{qfid:08X}", "edid": "SynthQuestBeta", "flags": 0, "priority": 50, "quest_type": 0},
                "stages": [{"index": 10, "stage_flags": 2, "log_entries": [{"log_index": 0, "flags": 0}]}],
                "objectives": [],
                "aliases": [
                    {
                        "id": 5, "kind": "location", "is_collection": False, "name": "CandSite", "flags": 2,
                        "fill_type": "FindMatchingLocation", "force_into_alias": 4,
                        "forced_ref": None, "unique_actor": None, "specific_loc": None,
                    },
                    {
                        "id": 4, "kind": "location", "is_collection": False, "name": "ActiveSite", "flags": 0x0800,
                        "fill_type": "Unfilled/ScriptFilled", "force_into_alias": None,
                        "forced_ref": None, "unique_actor": None, "specific_loc": None,
                    },
                    {
                        "id": 7, "kind": "ref_collection", "is_collection": True, "name": "GroupMembers", "flags": 0,
                        "fill_type": "LocationAliasRefType", "force_into_alias": None,
                        "forced_ref": None, "unique_actor": None, "specific_loc": None,
                    },
                ],
                "scenes": [],
                "dialogue_and_voice": {"topic_count": 0, "info_count": 0},
            }
            gp = root / "good.json"
            gp.write_text(json.dumps(good), encoding="utf-8")
            ok, lines = check_parity.check_files(esm_path, [gp])
            self.assertTrue(ok, "\n".join(lines))

            bad = copy.deepcopy(good)
            bad["aliases"][0]["force_into_alias"] = 99
            bp = root / "bad.json"
            bp.write_text(json.dumps(bad), encoding="utf-8")
            ok_b, lines_b = check_parity.check_files(esm_path, [bp])
            self.assertFalse(ok_b)
            self.assertTrue(any("force_into_alias mismatch" in ln for ln in lines_b))

    def test_cli_selftest_passes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_parity_self_", dir=_tmp_root()) as td:
            rc = check_parity.main(["--selftest", "--tmp-dir", td])
            self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
