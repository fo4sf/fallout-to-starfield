"""Synthetic fixture tests for dotnet/WeaponsEarly and CoreValues iron-sight + charge + capacity OMODs."""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fo4sf.planet.esm import Plugin  # noqa: E402

WE_PROJ = ROOT / "dotnet" / "WeaponsEarly" / "WeaponsEarly.csproj"
WE_CS = ROOT / "dotnet" / "WeaponsEarly" / "Program.cs"
CV_PROJ = ROOT / "dotnet" / "CoreValues" / "CoreValues.csproj"


def _dotnet_cmd(proj: Path, dll_name: str) -> list[str]:
    dll = proj.parent / "bin" / "Release" / "net9.0" / dll_name
    if dll.is_file():
        return ["dotnet", str(dll)]
    return ["dotnet", "run", "--project", str(proj), "-c", "Release", "--"]


def _decode_sf_omod_props(data: bytes) -> list[tuple[int, int, bytes, int, int, float]]:
    _, prop_cnt = struct.unpack_from("<II", data, 0)
    if prop_cnt == 0:
        return []
    tail = len(data) - prop_cnt * 24
    out = []
    for i in range(prop_cnt):
        off = tail + i * 24
        vt, ft = struct.unpack_from("<II", data, off)
        tag = data[off + 8 : off + 12]
        v1, v2, step = struct.unpack_from("<IIf", data, off + 12)
        out.append((vt, ft, tag, v1, v2, step))
    return out


@unittest.skipUnless(shutil.which("dotnet") is not None, "dotnet SDK required")
class WeaponsEarlyMusketTests(unittest.TestCase):
    def test_weapons_early_has_no_hardcoded_weapon_stats(self) -> None:
        src = WE_CS.read_text(encoding="utf-8")
        for forbidden in ("lasermusket", "prestonlasermusket", "0.667f", "PRI" + "VATE:"):
            self.assertNotIn(forbidden, src.lower() if forbidden.islower() else src)

    def test_weapons_early_selftest_and_spec_flag_with_iron_sights_charge_and_crank_omods(self) -> None:
        cmd = _dotnet_cmd(WE_PROJ, "WeaponsEarly.dll")
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            st_dir = tmp / "st"
            r = subprocess.run([*cmd, "selftest", str(st_dir)], cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
            self.assertIn("WeaponsEarly selftest: ok", r.stdout)

            # Reuse synthetic Starfield.esm created by selftest to test --spec with 4 capacity OMODs
            sf_fix = st_dir / "sf_fixture" / "Starfield.esm"
            spec = {
                "plugin_name": "FO4SFWeaponsEarly.esm",
                "keywords": [
                    {"edid_out": "SYN_ma_ChargeRifle", "kind": "ma"},
                    {"edid_out": "SYN_ap_receiver", "kind": "ap"},
                ],
                "ammos": [
                    {
                        "edid_out": "SYN_AmmoCell",
                        "full_name": "Cell",
                        "short_name": "Cell",
                        "value": 3,
                        "weight": 0.029,
                        "model": "syn\\ammo\\cell.nif",
                        "sf_donor_edid": "Ammo45Caliber",
                    }
                ],
                "weapons": [
                    {
                        "config_key": "syn_chargerifle",
                        "edid_out": "SYN_ChargeRifle",
                        "display_name": "Charge Rifle",
                        "model": "syn\\weapons\\rifle.nif",
                        "sf_donor_edid": "XM2311",
                        "sf_impact_kind": "bullet",
                        "anim_grip": "pistol_m1919",
                        "ammo_edid_out": "SYN_AmmoCell",
                        "ma_keyword_edid": "SYN_ma_ChargeRifle",
                        "attach_point_edids": ["SYN_ap_receiver"],
                        "effective": {
                            "effective_weight": 10.0,
                            "effective_value": 50,
                            "effective_physical_damage": 0.0,
                            "effective_energy_damage": 30,
                            "effective_capacity": 2,
                            "effective_speed": 1.0,
                            "effective_attack_delay_sec": 0.5,
                            "effective_ap_cost": 25.0,
                            "effective_min_range_m": 18.0,
                            "effective_max_range_m": 45.0,
                        },
                        "aim_override": {
                            "zoom_form_id": "0x001954DA",
                            "amdl_form_id": "0x001954D9",
                            "has_scope": False,
                            "sighted_transition_sec": 0.26,
                        },
                        "charge": {
                            "full_power_sec": 0.85,
                            "min_power_per_shot": 0.30,
                            "crit_bonus": 2.0,
                            "hold_input": True,
                            "charging_attack": True,
                        },
                    }
                ],
                "omods": [
                    {
                        "edid_out": f"SYN_mod_CapPlus{delta}",
                        "full_name": f"Cap +{delta}",
                        "attach_point_edid": "SYN_ap_receiver",
                        "target_ma_edids": ["SYN_ma_ChargeRifle"],
                        "sf_int_properties": [
                            {"property": "AmmoCapacity", "function": "Add", "value": delta, "step": 0.0}
                        ],
                    }
                    for delta in (1, 2, 3, 4)
                ],
                "cobjs": [],
                "lvlis": [],
            }
            spec_path = tmp / "spec.json"
            spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            out_dir = tmp / "out"

            rb = subprocess.run([*cmd, "build", str(sf_fix), "--spec", str(spec_path), str(out_dir)], cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(rb.returncode, 0, rb.stdout + "\n" + rb.stderr)
            esm_path = out_dir / "FO4SFWeaponsEarly.esm"

            rc = subprocess.run([*cmd, "check", str(esm_path), str(sf_fix), "--spec", str(spec_path)], cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(rc.returncode, 0, rc.stdout + "\n" + rc.stderr)

            with Plugin(str(esm_path)) as plg:
                weaps = list(plg.records("WEAP"))
                self.assertEqual(len(weaps), 1)
                w = weaps[0]
                waim = w.get(b"WAIM")
                wchg = w.get(b"WCHG")
                wam2 = w.get(b"WAM2")
                self.assertIsNotNone(waim)
                self.assertIsNotNone(wchg)
                self.assertIsNotNone(wam2)
                ssec, zfid, afid = struct.unpack_from("<fII", waim, 0)
                self.assertAlmostEqual(ssec, 0.26, places=4)
                self.assertEqual(zfid, 0x001954DA)
                self.assertEqual(afid, 0x001954D9)
                self.assertEqual(waim[13], 0)
                self.assertEqual(struct.unpack_from("<I", wam2, 4)[0], 2)
                full_s, min_p, crit_b = struct.unpack_from("<3f", wchg, 0)
                self.assertAlmostEqual(full_s, 0.85, places=4)
                self.assertAlmostEqual(min_p, 0.30, places=4)
                self.assertAlmostEqual(crit_b, 2.0, places=4)
                self.assertEqual((wchg[12], wchg[13]), (1, 1))

                omods = {r.edid: r for r in plg.records("OMOD")}
                for delta in (1, 2, 3, 4):
                    props = _decode_sf_omod_props(omods[f"SYN_mod_CapPlus{delta}"].get(b"DATA"))
                    self.assertEqual(props, [(0, 2, b"ACPT", delta, 0, 0.0)])

    def test_corevalues_p5_musket_aim_charge_and_preston_untouched(self) -> None:
        cmd = _dotnet_cmd(CV_PROJ, "CoreValues.dll")
        with tempfile.TemporaryDirectory() as td:
            st_dir = Path(td) / "cv_st"
            r = subprocess.run([*cmd, "selftest", str(st_dir)], cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)

            p5_esm = st_dir / "p5_weapons_on" / "FO4SFCoreValues.esm"
            with Plugin(str(p5_esm)) as plg:
                by_fid = {rec.formid: rec for rec in plg.records("WEAP")}
                lm = by_fid[0x0100089D]
                comp = by_fid[0x0100089E]

                waim = lm.get(b"WAIM")
                wchg = lm.get(b"WCHG")
                wam2 = lm.get(b"WAM2")
                self.assertEqual(struct.unpack_from("<II", waim, 4), (0x001954DA, 0x001954D9))
                self.assertEqual(waim[13], 0)
                self.assertEqual(struct.unpack_from("<I", wam2, 4)[0], 2)
                full_s, min_p, crit_b = struct.unpack_from("<3f", wchg, 0)
                self.assertAlmostEqual(full_s, 0.85, places=4)
                self.assertAlmostEqual(min_p, 0.30, places=4)
                self.assertAlmostEqual(crit_b, 2.0, places=4)
                self.assertEqual((wchg[12], wchg[13]), (1, 1))

                # Companion musket 0100089E stays unchanged (zero WCHG charge)
                comp_wchg = comp.get(b"WCHG")
                self.assertEqual((comp_wchg[12], comp_wchg[13]), (0, 0))


if __name__ == "__main__":
    unittest.main()
