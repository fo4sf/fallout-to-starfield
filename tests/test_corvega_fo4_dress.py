"""Synthetic unit tests for scripts/actone/check_corvega_fo4_dress.py and 3-master ActOne dress build.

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
ACTONE_PROJECT = REPO_ROOT / "dotnet" / "ActOne"
ACTONE_CSPROJ = ACTONE_PROJECT / "ActOne.csproj"
HAS_DOTNET = shutil.which("dotnet") is not None


def _load_gate_module():
    spec = importlib.util.spec_from_file_location("check_corvega_fo4_dress", str(CHECK_SCRIPT))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_corvega_fo4_dress"] = mod
    spec.loader.exec_module(mod)
    return mod


gate = _load_gate_module()


class TestCorvegaFo4DressGate(unittest.TestCase):
    def test_synthetic_clean_plugin_passes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_dress_clean_") as td_s:
            esm_p = gate.build_synthetic_plugin(Path(td_s) / "clean.esm")
            ok, violations, errors, metrics = gate.verify_plugin(
                esm_p,
                max_qust=0,
                expected_placed_achr=1,
                expected_masters=["Starfield.esm", "SynthCore.esm", "SynthWeapons.esm"],
            )
            self.assertTrue(ok, msg=f"violations={violations} errors={errors}")
            self.assertEqual(len(violations), 0)
            self.assertEqual(len(errors), 0)
            self.assertEqual(metrics["total_qust"], 0)
            self.assertEqual(metrics["total_achr"], 1)
            self.assertEqual(metrics["total_npc"], 1)

    def test_planted_starfield_standins_all_rejected(self) -> None:
        fault_cases = [
            ("achr_npc", {"achr_name_fid": 0x00112233}),
            ("npc_tplt", {"npc_tplt_fid": 0x00270255}),
            ("npc_outfit", {"npc_doft_fid": 0x0005B422}),
            ("npc_outfit", {"npc_soft_fid": 0x003D094D}),
            ("npc_item", {"npc_cnto_fid": 0x002984DF}),
            ("npc_voice", {"npc_vtck_fid": 0x002BCA3E}),
            ("npc_class", {"npc_cnam_fid": 0x00010B2F}),
            ("npc_faction", {"npc_snam_fid": 0x0027BB8C}),
            ("outfit_item", {"otft_inam_fid": 0x00228826}),
            ("armor_addon", {"armo_modl_fid": 0x00012204}),
            ("faction_relation", {"fact_extra_xnam_fid": 0x0027BB8C}),
        ]
        with tempfile.TemporaryDirectory(prefix="test_dress_faults_") as td_s:
            td = Path(td_s)
            for idx, (expect_cat, kw) in enumerate(fault_cases):
                esm_p = gate.build_synthetic_plugin(td / f"fault_{idx}.esm", **kw)
                ok, violations, _errors, _metrics = gate.verify_plugin(esm_p)
                self.assertFalse(ok, msg=f"Expected FAIL for {expect_cat} ({kw})")
                cats = {v.category for v in violations}
                self.assertIn(expect_cat, cats, msg=f"Expected {expect_cat} in {cats}")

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

    def test_selftest_cli_returns_zero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_dress_cli_") as td_s:
            rc = gate.main(["--selftest", "--tmp-dir", td_s])
            self.assertEqual(rc, 0)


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

    def test_dotnet_selftest_dress_plugin_passes_dress_gate(self) -> None:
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
            ok, violations, errors, metrics = gate.verify_plugin(
                dress_esm,
                max_qust=0,
                expected_placed_achr=2,
                expected_masters=["SynthSF.esm", "SynthCore.esm", "SynthWeapons.esm"],
            )
            self.assertTrue(ok, msg=f"violations={violations} errors={errors}")
            self.assertEqual(metrics["total_qust"], 0)
            self.assertEqual(metrics["total_clas"], 2)
            self.assertEqual(metrics["total_vtyp"], 1)
            self.assertEqual(metrics["total_otft"], 1)
            self.assertEqual(metrics["total_armo"], 1)
            self.assertEqual(metrics["total_arma"], 1)
            self.assertEqual(metrics["starfield_violations"], 0)


if __name__ == "__main__":
    unittest.main()
