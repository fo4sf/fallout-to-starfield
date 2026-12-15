"""Synthetic unit tests for build_cv_gun_textures.py and check_cv_gun_textures.py."""
from __future__ import annotations

import importlib.util
import json
import os
import struct
import sys
import tempfile
import unittest
import zipfile


def _ensure_user_site() -> None:
    try:
        import numpy  # noqa: F401
        return
    except ModuleNotFoundError:
        pass
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        ver = f"Python{sys.version_info.major}{sys.version_info.minor}"
        cand = os.path.join(appdata, "Python", ver, "site-packages")
        if os.path.isdir(cand) and cand not in sys.path:
            sys.path.append(cand)


_ensure_user_site()

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if os.path.join(REPO_ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
WEAPONS_SCRIPTS = os.path.join(REPO_ROOT, "scripts", "weapons")
if WEAPONS_SCRIPTS not in sys.path:
    sys.path.insert(0, WEAPONS_SCRIPTS)

from fo4sf import ba2 as ba2mod  # noqa: E402
from fo4sf import convert_material as cm  # noqa: E402
from fo4sf import textures  # noqa: E402


def _load_script(name: str):
    mod_path = os.path.join(WEAPONS_SCRIPTS, f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, mod_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_v2_bgsm(diffuse: str, normal: str, spec: str, smoothness: float = 0.8, spec_mult: float = 0.64) -> bytes:
    """Build a minimal synthetic v2 BGSM binary."""
    hdr = bytearray(63)
    hdr[:4] = b"BGSM"
    struct.pack_into("<II", hdr, 4, 2, 3)
    struct.pack_into("<4f", hdr, 12, 0.0, 0.0, 1.0, 1.0)
    hdr[41] = 128
    strings = [diffuse, normal, spec, "", "", "", "", "", ""]
    str_blob = b"".join(
        struct.pack("<I", len(s) + 1) + s.encode("latin-1") + b"\x00"
        for s in strings
    )
    tail = bytearray(44)
    struct.pack_into("<ff", tail, 28, spec_mult, smoothness)
    struct.pack_into("<f", tail, len(tail) - 5, 1.0)
    return bytes(hdr) + str_blob + bytes(tail)


def _make_synthetic_content_resources_zip(zip_path: str) -> None:
    tmpl = {
        "Version": 1,
        "Objects": [
            {
                "Components": [
                    {"Data": {"Name": "MetalIronCast01"}, "Index": 0, "Type": "BSComponentDB::CTName"},
                    {"Data": {"ID": "res:11111111:00000001:A487E721"}, "Index": 0, "Type": "BSMaterial::LayerID"},
                ],
                "Edges": [],
            },
            {
                "ID": "res:22222222:00000001:A487E721",
                "Components": [
                    {"Data": {"ID": "res:33333333:00000001:A487E721"}, "Index": 0, "Type": "BSMaterial::TextureSetID"},
                    {
                        "Data": {"Value": {"Data": {"w": "0", "x": "1", "y": "1", "z": "1"}, "Type": "XMFLOAT4"}},
                        "Index": 0,
                        "Type": "BSMaterial::Color",
                    },
                ],
                "Edges": [],
            },
            {
                "ID": "res:33333333:00000001:A487E721",
                "Components": [
                    {"Data": {"FileName": cm.TEMPLATE_TEXTURES["Albedo"]}, "Index": 0, "Type": "BSMaterial::MRTextureFile", "Version": 1},
                    {"Data": {"FileName": cm.TEMPLATE_TEXTURES["Normal"]}, "Index": 1, "Type": "BSMaterial::MRTextureFile", "Version": 1},
                    {"Data": {"FileName": cm.TEMPLATE_TEXTURES["Roughness"]}, "Index": 3, "Type": "BSMaterial::MRTextureFile", "Version": 1},
                    {
                        "Data": {
                            "Color": {"Data": {"Value": {"Data": {"w": "1", "x": "1", "y": "1", "z": "1"}, "Type": "XMFLOAT4"}}, "Type": "BSMaterial::Color", "Version": 1},
                            "Enabled": "true",
                        },
                        "Index": 4,
                        "Type": "BSMaterial::TextureReplacement",
                    },
                ],
            },
        ],
        "Summary": {
            "Layer1": {
                "Tint": {"w": 0, "x": 1, "y": 1, "z": 1},
                "Textures": {
                    "Albedo": {"File": cm.TEMPLATE_TEXTURES["Albedo"], "UseReplacement": False},
                    "Normal": {"File": cm.TEMPLATE_TEXTURES["Normal"], "UseReplacement": False},
                    "Roughness": {"File": cm.TEMPLATE_TEXTURES["Roughness"], "UseReplacement": False},
                    "Metalness": {"File": "", "Replacement": {"w": 1, "x": 1, "y": 1, "z": 1}, "UseReplacement": True},
                },
            }
        },
    }
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(cm.TEMPLATE_MAT, json.dumps(tmpl))


def _stub_texconv(_exe: str, src: str, out_dir: str, fmt: str, _extra=()) -> None:
    """Pure-Python synthetic DX10 DDS compressor for unit tests (no external binary required)."""
    with open(src, "rb") as fh:
        in_dds = fh.read()
    hdr = textures.read_dds_header(in_dds)
    w, h = hdr["width"], hdr["height"]
    dst = os.path.join(out_dir, os.path.basename(src))
    fmt_map = {
        "BC1_UNORM_SRGB": (72, 8),
        "BC7_UNORM_SRGB": (99, 16),
        "BC5_SNORM": (84, 16),
        "BC4_UNORM": (80, 8),
    }
    if fmt == "R8G8B8A8_UNORM":
        textures.write_dds_dx10(dst, w, h, textures.DXGI_R8G8B8A8_UNORM, bytes([200]) * (w * h * 4), 4)
        return
    dxgi, bb = fmt_map[fmt]
    mips = 1
    dx10_hdr = ba2mod._dds_header_dx10(w, h, mips, dxgi, False)
    blocks = max(1, (w + 3) // 4) * max(1, (h + 3) // 4)
    # Preserve a signature byte from input pixels so converted roughness/normals are deterministic
    seed_byte = in_dds[hdr["data_offset"]] if len(in_dds) > hdr["data_offset"] else 0x42
    with open(dst, "wb") as out_fh:
        out_fh.write(dx10_hdr + bytes([seed_byte]) * (blocks * bb))


class CvGunTexturesTests(unittest.TestCase):
    def _work_parent(self) -> str:
        return os.environ.get("FO4SF_TEST_WORK_DIR") or tempfile.gettempdir()

    def test_checker_selftest_catches_all_planted_faults_and_passes(self) -> None:
        chk = _load_script("check_cv_gun_textures")
        rc = chk.run_selftest(self._work_parent())
        self.assertEqual(rc, 0)

    def test_builder_repaths_legacy_dx10_converts_missing_and_enforces_stops(self) -> None:
        chk = _load_script("check_cv_gun_textures")
        bld = _load_script("build_cv_gun_textures")

        with tempfile.TemporaryDirectory(dir=self._work_parent(), prefix="ut_cv_gun_tex_") as td:
            sf_data = os.path.join(td, "TargetGame", "Data")
            fo4_data = os.path.join(td, "SourceGame", "Data")
            inflight_dir = os.path.join(td, "inflight_alpha")
            stage_data = os.path.join(td, "item_out", "stage", "Data")
            scratch_dir = os.path.join(td, "item_out", "scratch")
            for d in (sf_data, fo4_data, os.path.join(inflight_dir, "Data"), stage_data, scratch_dir):
                os.makedirs(d, exist_ok=True)

            cr_zip = os.path.join(td, "SynthResources.zip")
            _make_synthetic_content_resources_zip(cr_zip)

            # Target plugin owns gun_a and gun_b; early plugin owns gun_c
            chk._make_synthetic_esm(
                os.path.join(sf_data, "SynthValues.esm"),
                [
                    (11, "Synth_GunA", r"synthnew\guns\gun_a.nif"),
                    (12, "Synth_GunB", r"synthnew\guns\gun_b.nif"),
                    (13, "Synth_GunC", r"synthnew\guns\gun_c.nif"),
                ],
            )
            chk._make_synthetic_esm(
                os.path.join(sf_data, "SynthEarly.esm"),
                [
                    (11, "Synth_EarlyGunC", r"synthnew\guns\gun_c.nif"),
                ],
            )

            # gun_a uses mat_a (whose 3 textures exist under textures/synthold/... in Legacy - Textures.ba2)
            # gun_b uses mat_b (whose 3 textures are absent from target game and must be converted from source game)
            mat_a_rel = "materials/synthnew/guns/part_a.mat"
            mat_b_rel = "materials/synthnew/guns/part_b.mat"
            mat_a_doc = {
                "Version": 1,
                "Summary": {
                    "Layer1": {
                        "Textures": {
                            "Albedo": {"File": r"Data\textures\synthnew\guns\part_a_color.dds"},
                            "Normal": {"File": r"Data\textures\synthnew\guns\part_a_normal.dds"},
                            "Roughness": {"File": r"Data\textures\synthnew\guns\part_a_rough.dds"},
                        }
                    }
                },
            }
            mat_b_doc = {
                "Version": 1,
                "Summary": {
                    "Layer1": {
                        "Textures": {
                            "Albedo": {"File": r"Data\textures\synthnew\guns\part_b_color.dds"},
                            "Normal": {"File": r"Data\textures\synthnew\guns\part_b_normal.dds"},
                            "Roughness": {"File": r"Data\textures\synthnew\guns\part_b_rough.dds"},
                        }
                    }
                },
            }
            main_ba2 = os.path.join(sf_data, "SynthActors - Main.ba2")
            chk._pack_synthetic_gnrl_ba2(
                {
                    "meshes/synthnew/guns/gun_a.nif": chk._make_synthetic_bs173_nif(mat_a_rel),
                    "meshes/synthnew/guns/gun_b.nif": chk._make_synthetic_bs173_nif(mat_b_rel),
                    mat_a_rel: json.dumps(mat_a_doc).encode("utf-8"),
                    mat_b_rel: json.dumps(mat_b_doc).encode("utf-8"),
                },
                main_ba2,
            )

            # Legacy texture BA2 holds part_a under textures/synthold/ + an unrelated already-installed texture
            already_inst_dds = "textures/synthnew/guns/already_installed_color.dds"
            legacy_tex_ba2 = os.path.join(sf_data, "SynthActors - Textures.ba2")
            chk.pack_dx10_ba2_bytes(
                {
                    "textures/synthold/guns/part_a_color.dds": chk._make_synthetic_dx10_dds(4, 4, 72, 0xA1),
                    "textures/synthold/guns/part_a_normal.dds": chk._make_synthetic_dx10_dds(4, 4, 84, 0xA2),
                    "textures/synthold/guns/part_a_rough.dds": chk._make_synthetic_dx10_dds(4, 4, 80, 0xA3),
                    already_inst_dds: chk._make_synthetic_dx10_dds(4, 4, 72, 0xEE),
                },
                legacy_tex_ba2,
            )

            # Source game archives ("Fallout4 - Materials.ba2" & "Fallout4 - Textures1.ba2" naming pattern for Fo4Archives)
            fo4_prefix = "".join(("Fallout", "4 - "))
            bgsm_bytes = _make_v2_bgsm(
                "guns/part_b_d.dds",
                "guns/part_b_n.dds",
                "guns/part_b_s.dds",
            )
            chk._pack_synthetic_gnrl_ba2(
                {"materials/guns/part_b.bgsm": bgsm_bytes},
                os.path.join(fo4_data, fo4_prefix + "Materials.ba2"),
            )
            chk.pack_dx10_ba2_bytes(
                {
                    "textures/guns/part_b_d.dds": chk._make_synthetic_dx10_dds(4, 4, 72, 0xB1),
                    "textures/guns/part_b_n.dds": chk._make_synthetic_dx10_dds(4, 4, 83, 0x80),
                    "textures/guns/part_b_s.dds": chk._make_synthetic_dx10_dds(4, 4, 83, 0xC0),
                },
                os.path.join(fo4_data, fo4_prefix + "Textures1.ba2"),
            )

            rec_path = os.path.join(td, "receipt.json")
            with open(rec_path, "w", encoding="utf-8-sig") as rfh:
                json.dump(
                    {
                        "files": [
                            {"path": main_ba2, "size": os.path.getsize(main_ba2)},
                            {"path": legacy_tex_ba2, "size": os.path.getsize(legacy_tex_ba2)},
                        ]
                    },
                    rfh,
                )

            out_ba2 = os.path.join(stage_data, "SynthValues - Textures.ba2")
            prov_tsv = os.path.join(td, "item_out", "provenance.tsv")
            cfg = {
                "starfield_data_dir": sf_data,
                "fallout4_data_dir": fo4_data,
                "installed_receipt": rec_path,
                "in_flight_dirs": [inflight_dir],
                "target_plugin_esm": "SynthValues.esm",
                "exclude_plugin_esms": ["SynthEarly.esm"],
                "nif_and_mat_ba2": "SynthActors - Main.ba2",
                "repath_source_ba2": "SynthActors - Textures.ba2",
                "repath_from_prefix": "textures/synthold/",
                "repath_to_prefix": "textures/synthnew/",
                "material_target_prefix": "synthnew",
                "content_resources_zip": cr_zip,
                "texconv_exe": cr_zip,
                "output_ba2": out_ba2,
                "provenance_tsv": prov_tsv,
                "scratch_dir": scratch_dir,
                "max_ba2_bytes": 10_000_000,
                "expected_missing_total": 6,
                "expected_repathed_count": 3,
                "expected_converted_count": 3,
            }

            # 1. Baseline-only check MUST FAIL with 6 missing textures
            rc_base, rep_base = chk.evaluate_config(cfg, baseline_only=True)
            self.assertEqual(rc_base, 1)
            self.assertEqual(rep_base["missing_count"], 6)

            # 2. Hard STOP on shadowed installed texture
            bad_shadow_cfg = {**cfg, "force_target_dds_paths": [already_inst_dds]}
            with self.assertRaises(bld.BuildTexturesStopError) as ctx_sh:
                bld.build_from_config(
                    bad_shadow_cfg,
                    texconv_fn=_stub_texconv,
                    check_processes=False,
                    check_disk_floor=False,
                )
            self.assertIn("STOP:", str(ctx_sh.exception))
            self.assertFalse(os.path.exists(out_ba2))

            # 3. Hard STOP on size cap breach
            bad_cap_cfg = {**cfg, "max_ba2_bytes": 32}
            with self.assertRaises(bld.BuildTexturesStopError) as ctx_cap:
                bld.build_from_config(
                    bad_cap_cfg,
                    texconv_fn=_stub_texconv,
                    check_processes=False,
                    check_disk_floor=False,
                )
            self.assertIn("STOP:", str(ctx_cap.exception))
            self.assertFalse(os.path.exists(out_ba2))

            # 4. Full build + verification PASS
            res = bld.build_from_config(
                cfg,
                texconv_fn=_stub_texconv,
                check_processes=False,
                check_disk_floor=False,
            )
            self.assertEqual(res["entry_count"], 6)
            self.assertEqual(res["repathed_count"], 3)
            self.assertEqual(res["converted_count"], 3)
            self.assertTrue(os.path.isfile(out_ba2))
            self.assertTrue(os.path.isfile(prov_tsv))
            # Scratch dir must contain zero leftover build subfolders
            self.assertEqual(os.listdir(scratch_dir), [])

            rc_staged, rep_staged = chk.evaluate_config(cfg, baseline_only=False)
            self.assertEqual(rc_staged, 0)
            self.assertEqual(rep_staged["still_missing_count"], 0)
            self.assertEqual(rep_staged["shadowed_count"], 0)


if __name__ == "__main__":
    unittest.main()
