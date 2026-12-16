"""Synthetic unit tests for scripts/actone/check_corvega_fo4_dress.py, fold_actone_archives.py, and ActOne dress build.

Uses purely synthetic TES4 plugins and JSON specs inside temporary directories with zero
game files, Fallout 4 values, or owner paths. Any dotnet build runs strictly out-of-tree.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "actone" / "check_corvega_fo4_dress.py"
FOLD_SCRIPT = REPO_ROOT / "scripts" / "actone" / "fold_actone_archives.py"
ACTONE_PROJECT = REPO_ROOT / "dotnet" / "ActOne"
ACTONE_CSPROJ = ACTONE_PROJECT / "ActOne.csproj"
HAS_DOTNET = shutil.which("dotnet") is not None


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


gate = _load_module("check_corvega_fo4_dress", CHECK_SCRIPT)
folder = _load_module("fold_actone_archives", FOLD_SCRIPT)


class TestCorvegaFo4DressGate(unittest.TestCase):
    def test_synthetic_clean_plugin_passes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_dress_clean_") as td_s:
            td = Path(td_s)
            loose = td / "loose"
            (loose / "meshes" / "synth" / "armor").mkdir(parents=True, exist_ok=True)
            (loose / "meshes" / "synth" / "armor" / "raider_m.nif").write_bytes(b"SYNTH")
            esm_p = gate.build_synthetic_plugin(td / "clean.esm")
            parity = {
                "target_cell_formid": "0x03040001",
                "expected_enabled_live_actors": 1,
                "expected_achr_xlkr_count": 1,
                "expected_total_xlkr_count": 1,
                "expected_xprm_count": 1,
                "required_refr_flags": [
                    {"form_id": "0x03047081", "mask": "0xC00", "expected": "0xC00", "label": "patrol_marker"},
                ],
                "required_class_properties": [
                    {"class_form_id": "0x03047002", "av_form_id": "0x000002D4", "value": 60.0, "label": "citizen_hp"},
                ],
                "distinct_outfit_pairs": [
                    {"boss_npc_form_id": "0x03047011", "regular_npc_form_id": "0x03047010"},
                ],
                "required_npc_items": [
                    {"npc_form_id": "0x03047010", "item_form_id": "0x02000828", "count": 1},
                ],
            }
            ok, violations, errors, metrics = gate.verify_plugin(
                esm_p,
                max_qust=0,
                expected_placed_achr=1,
                expected_masters=["Starfield.esm", "SynthCore.esm", "SynthWeapons.esm"],
                loose_assets_dirs=[loose],
                parity_spec=parity,
            )
            self.assertTrue(ok, msg=f"violations={violations} errors={errors}")
            self.assertEqual(len(violations), 0)
            self.assertEqual(len(errors), 0)
            self.assertEqual(metrics["total_qust"], 0)
            self.assertEqual(metrics["total_achr"], 1)
            self.assertEqual(metrics["total_npc"], 2)
            self.assertEqual(metrics["total_csty"], 1)
            self.assertEqual(metrics["total_pack"], 1)
            self.assertEqual(metrics["total_kywd"], 1)
            self.assertEqual(metrics["total_flst"], 1)
            self.assertEqual(metrics["total_lvli"], 1)
            self.assertEqual(metrics["dangling_xlkr"], 0)

    def test_planted_starfield_standins_and_mesh_paths_all_rejected(self) -> None:
        fault_cases = [
            ("achr_npc", {"achr_name_fid": 0x00112233}),
            ("npc_tplt", {"npc_tplt_fid": 0x00270255}),
            ("npc_outfit", {"npc_doft_fid": 0x0005B422}),
            ("npc_outfit", {"npc_soft_fid": 0x003D094D}),
            ("npc_item", {"npc_cnto_fid": 0x002984DF}),
            ("npc_voice", {"npc_vtck_fid": 0x002BCA3E}),
            ("npc_class", {"npc_cnam_fid": 0x00010B2F}),
            ("npc_faction", {"npc_snam_fid": 0x0027BB8C}),
            ("npc_combat_style", {"npc_znam_fid": 0x000545F1}),
            ("npc_package", {"npc_pkid_fid": 0x00107AEA}),
            ("npc_default_pack_list", {"npc_dplt_fid": 0x002C55CA}),
            ("xlkr_keyword", {"xlkr_kw_fid": 0x0003F76F}),
            ("outfit_item", {"otft_inam_fid": 0x00228826}),
            ("armor_addon", {"armo_modl_fid": 0x00012204}),
            ("faction_relation", {"fact_extra_xnam_fid": 0x0027BB8C}),
            ("asset_mesh_path", {"arma_mod2_path": "clothes\\spacer\\spacer_m.nif"}),
        ]
        with tempfile.TemporaryDirectory(prefix="test_dress_faults_") as td_s:
            td = Path(td_s)
            for idx, (expect_cat, kw) in enumerate(fault_cases):
                esm_p = gate.build_synthetic_plugin(td / f"fault_{idx}.esm", **kw)
                ok, violations, _errors, _metrics = gate.verify_plugin(esm_p)
                self.assertFalse(ok, msg=f"Expected FAIL for {expect_cat} ({kw})")
                cats = {v.category for v in violations}
                self.assertIn(expect_cat, cats, msg=f"Expected {expect_cat} in {cats}")

    def test_dangling_xlkr_and_missing_loose_mesh_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_dress_xlkr_") as td_s:
            td = Path(td_s)
            loose = td / "loose"
            loose.mkdir()
            p_dang = gate.build_synthetic_plugin(td / "dang.esm", xlkr_tgt_fid=0x03047999)
            ok_d, _v, errors_d, m_d = gate.verify_plugin(p_dang)
            self.assertFalse(ok_d)
            self.assertEqual(m_d["dangling_xlkr"], 1)
            self.assertTrue(any("dangles" in e for e in errors_d))

            p_miss = gate.build_synthetic_plugin(td / "miss.esm", arma_mod2_path="synth\\armor\\absent.nif")
            ok_m, _v2, errors_m, _ = gate.verify_plugin(p_miss, loose_assets_dirs=[loose])
            self.assertFalse(ok_m)
            self.assertTrue(any("does not resolve" in e for e in errors_m))

    def test_parity_spec_detects_marker_and_class_health_drift(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_dress_parity_") as td_s:
            td = Path(td_s)
            p_bad = gate.build_synthetic_plugin(td / "bad_parity.esm", clas_health_val=0.0, marker_flags=0x400)
            parity = {
                "target_cell_formid": "0x03040001",
                "required_refr_flags": [
                    {"form_id": "0x03047081", "mask": "0xC00", "expected": "0xC00", "label": "patrol_marker"},
                ],
                "required_class_properties": [
                    {"class_form_id": "0x03047002", "av_form_id": "0x000002D4", "value": 60.0, "label": "citizen_hp"},
                ],
            }
            ok, _v, errors, _ = gate.verify_plugin(p_bad, parity_spec=parity)
            self.assertFalse(ok)
            self.assertTrue(any("patrol_marker" in e for e in errors))
            self.assertTrue(any("citizen_hp" in e for e in errors))

    def test_allowlist_permits_only_listed_pair(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_dress_allow_") as td_s:
            td = Path(td_s)
            allow_p = td / "proposed.json"
            allow_p.write_text(
                json.dumps({"allowed": [{"category": "npc_outfit", "form_id": "0x0005B422"}]}),
                encoding="utf-8",
            )
            al = gate.load_allowlist(allow_p)

            ok_listed, v_listed, e_listed, _ = gate.verify_plugin(
                gate.build_synthetic_plugin(td / "listed.esm", npc_doft_fid=0x0005B422),
                allowlist=al,
            )
            self.assertTrue(ok_listed, msg=f"v={v_listed} e={e_listed}")

            ok_wrong_cat, v_wc, _, _ = gate.verify_plugin(
                gate.build_synthetic_plugin(td / "wrong_cat.esm", npc_vtck_fid=0x0005B422),
                allowlist=al,
            )
            self.assertFalse(ok_wrong_cat)
            self.assertEqual([v.category for v in v_wc], ["npc_voice"])

    def test_duplicate_qust_rejected_when_max_qust_zero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_dress_qust_") as td_s:
            esm_p = gate.build_synthetic_plugin(Path(td_s) / "dup_qust.esm", include_qust=True)
            ok, _v, errors, metrics = gate.verify_plugin(esm_p, max_qust=0)
            self.assertFalse(ok)
            self.assertEqual(metrics["total_qust"], 1)
            self.assertTrue(any("QUST count" in e for e in errors))

    def test_selftest_clis_return_zero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_dress_cli_") as td_s:
            rc1 = gate.main(["--selftest", "--tmp-dir", td_s])
            self.assertEqual(rc1, 0)
            rc2 = folder.main(["--selftest", "--tmp-dir", td_s])
            self.assertEqual(rc2, 0)


@unittest.skipUnless(HAS_DOTNET, ".NET SDK not installed")
class TestActOneDressBuilderIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        prebuilt = os.environ.get("ACTONE_DLL", "")
        if prebuilt and os.path.isfile(prebuilt):
            cls.dll = Path(prebuilt)
            cls._tmp = None
            return
        cls._tmp = tempfile.TemporaryDirectory(prefix="fo4sf-actone-dress-build-")
        cls.addClassCleanup(cls._tmp.cleanup)
        tmp_path = Path(cls._tmp.name)
        obj_dir = tmp_path / "obj"
        bin_dir = tmp_path / "bin"
        obj_dir.mkdir()
        bin_dir.mkdir()
        cmd = [
            "dotnet",
            "build",
            str(ACTONE_CSPROJ),
            "--disable-build-servers",
            "-c",
            "Release",
            f"-p:BaseIntermediateOutputPath={obj_dir}{os.sep}",
            "-o",
            str(bin_dir),
            "/nr:false",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"dotnet build ActOne failed:\n{res.stdout}\n{res.stderr}")
        cls.dll = bin_dir / "ActOne.dll"

    def test_out_of_tree_leaves_no_in_tree_bin_obj(self) -> None:
        self.assertFalse((ACTONE_PROJECT / "bin").exists())
        self.assertFalse((ACTONE_PROJECT / "obj").exists())

    def test_dotnet_selftest_dress_plugin_passes_extended_gate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_dress_dotnet_") as td_s:
            td = Path(td_s)
            res = subprocess.run(
                ["dotnet", "exec", str(self.dll), "--selftest", "--work-dir", str(td)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("SELFTEST PASS", res.stdout)

            dress_esm = td / "SynthActOneDress.esm"
            self.assertTrue(dress_esm.is_file())
            parity = {
                "target_cell_formid": "0x03020001",
                "expected_enabled_live_actors": 0,  # Guard 0x03027100 is disabled via parent 0x03027080 (0xC00)
                "expected_enabled_corpses": 1,      # Corpse 0x03027101
                "expected_disabled_actors": 1,
                "expected_achr_xlkr_count": 3,
                "expected_total_xlkr_count": 5,
                "expected_xprm_count": 1,
                "required_refr_flags": [
                    {"form_id": "0x03027080", "mask": "0xC00", "expected": "0xC00", "label": "enable_parent"},
                ],
                "required_class_properties": [
                    {"class_form_id": "0x03027003", "av_form_id": "0x00000810", "value": 60.0, "label": "citizen_hp"},
                ],
                "distinct_outfit_pairs": [
                    {"boss_npc_form_id": "0x03027010", "regular_npc_form_id": "0x03027011"},
                ],
            }
            ok, violations, errors, metrics = gate.verify_plugin(
                dress_esm,
                max_qust=0,
                expected_placed_achr=2,
                expected_masters=["SynthSF.esm", "SynthCore.esm", "SynthWeapons.esm"],
                parity_spec=parity,
            )
            self.assertTrue(ok, msg=f"violations={violations} errors={errors}")
            self.assertEqual(metrics["total_qust"], 0)
            self.assertEqual(metrics["total_clas"], 2)
            self.assertEqual(metrics["total_vtyp"], 1)
            self.assertEqual(metrics["total_kywd"], 2)
            self.assertEqual(metrics["total_csty"], 1)
            self.assertEqual(metrics["total_pack"], 2)
            self.assertEqual(metrics["total_flst"], 1)
            self.assertEqual(metrics["total_lvli"], 2)
            self.assertEqual(metrics["total_otft"], 2)
            self.assertEqual(metrics["total_armo"], 1)
            self.assertEqual(metrics["total_arma"], 1)
            self.assertEqual(metrics["total_achr_xlkr"], 3)
            self.assertEqual(metrics["total_refr_xlkr"], 2)
            self.assertEqual(metrics["dangling_xlkr"], 0)
            self.assertEqual(metrics["starfield_violations"], 0)


if __name__ == "__main__":
    unittest.main()
