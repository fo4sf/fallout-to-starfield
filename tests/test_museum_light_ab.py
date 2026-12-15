"""Synthetic unit tests for dotnet/MuseumLight A/B isolation flags and IMGS REFL preservation.

Runs entirely on synthetic master plugins and synthetic specs (zero game files or external data).
Verifies raw binary ESM output via src/fo4sf/planet/esm.py, including:
  - Unconditional IMGS REFL preservation (only Cinematic Saturation/Brightness/Contrast and BloomScale patched;
    SunAndSky and TintColorValue bytes stay 100% byte-identical to donor)
  - --use-donor-imgs (points CELL.XCIM directly to donor IMGS, omits custom IMGS, preserves LIGH/REFR FormIDs)
  - --lumen-scale <float> (scales LIGH DAT2+52 lumens cleanly including 0.25x, 0/1 boundary, and rounding,
    leaving all other LIGH/LGTM/CELL/REFR bytes untouched)
  - Strict refusal of invalid --lumen-scale values, unknown CLI flags, bad REFL paths, and invalid specs
"""
import copy
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fo4sf.planet import esm  # noqa: E402

PROJECT = ROOT / "dotnet" / "MuseumLight" / "MuseumLight.csproj"


def walk_all_records(plugin_path):
    """Return (masters, header_flags, list of (sig_str, formid, flags, parent_group_type, record))."""
    out = []
    with esm.Plugin(str(plugin_path)) as p:
        masters = list(p.masters)
        hdr_flags = p.flags
        for _grp_label, spans in p.groups.items():
            for start, end in spans:
                stack = [(start, end, 0)]
                while stack:
                    s, e, gtype = stack.pop()
                    off = s
                    while off < e:
                        sig = bytes(p.buf[off:off + 4])
                        if sig == b"GRUP":
                            _, gsize, _lab, child_gt, _, _ = esm._GRP.unpack_from(p.buf, off)
                            stack.append((off + 24, off + gsize, child_gt))
                            off += gsize
                        else:
                            sz = struct.unpack_from("<I", p.buf, off + 4)[0]
                            rec = esm.Record.parse(p.buf, off)
                            out.append((sig.decode("ascii"), rec.formid, rec.flags, gtype, rec))
                            off += 24 + sz
    return masters, hdr_flags, out


def index_by_sig(recs):
    by_sig = {}
    for sig, fid, flags, gtype, rec in recs:
        by_sig.setdefault(sig, {})[fid] = (flags, gtype, rec)
    return by_sig


def decode_beth_refl_floats(data):
    """Return {field_path: (abs_offset, float_value)} for all float fields in a BETH v8 REFL stream."""
    assert data[:4] == b"BETH"
    p = 16
    strt = None
    clas = []
    objt_abs = -1
    objt_len = -1
    while p + 8 <= len(data):
        tag = data[p:p + 4].decode("ascii")
        clen = struct.unpack_from("<I", data, p + 4)[0]
        doff = p + 8
        if tag == "STRT":
            strt = data[doff:doff + clen]
        elif tag == "CLAS":
            clas.append(data[doff:doff + clen])
        elif tag == "OBJT":
            objt_abs = doff
            objt_len = clen
        p = doff + clen
    assert strt is not None and objt_abs >= 0

    def get_str(off):
        return strt[off:strt.index(b"\x00", off)].decode("latin1")

    classes = {}
    for payload in clas:
        cname_off, _, cflags, nf = struct.unpack_from("<IIHH", payload, 0)
        fields = []
        fp = 12
        for _ in range(nf):
            fn_off, ft, _, _ = struct.unpack_from("<IiHH", payload, fp)
            fields.append((get_str(fn_off), ft))
            fp += 12
        classes[cname_off] = (get_str(cname_off), cflags, fields)

    objt = data[objt_abs:objt_abs + objt_len]
    root_off = struct.unpack_from("<I", objt, 0)[0]
    pos = 4
    floats = {}

    def walk(tref, pref):
        nonlocal pos
        if tref >= 0 and tref in classes:
            _, cflags, fields = classes[tref]
            if cflags & 0x4:
                return
            for fn, st in fields:
                walk(st, f"{pref}.{fn}")
            return
        u = tref & 0xFFFFFFFF
        if u in (0xFFFFFF10, 0xFFFFFF09, 0xFFFFFF08):
            pos += 1
        elif u == 0xFFFFFF0B:
            pos += 2
        elif u == 0xFFFFFF11:
            floats[pref] = (objt_abs + pos, struct.unpack_from("<f", objt, pos)[0])
            pos += 4
        elif u in (0xFFFFFF0D, 0xFFFFFF0E):
            pos += 4
        elif u == 0xFFFFFF02:
            slen = struct.unpack_from("<H", objt, pos)[0]
            pos += 2 + slen
        elif u == 0xFFFFFF05:
            pos += 8
        elif u == 0xFFFFFF03:
            pass
        else:
            raise AssertionError(f"Unexpected BETH primitive 0x{u:08X}")

    walk(root_off, classes[root_off][0])
    assert pos == len(objt), f"Consumed {pos} of {len(objt)}"
    return floats


class MuseumLightAbTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="museum_light_ab_test_")
        cls.tmp = Path(cls._tmp.name)
        cls.build_obj = cls.tmp / "obj"
        cls.build_bin = cls.tmp / "bin"
        cls.build_obj.mkdir()
        cls.build_bin.mkdir()
        cmd = [
            "dotnet", "build", str(PROJECT), "-c", "Release",
            f"-p:BaseIntermediateOutputPath={cls.build_obj}{os.sep}",
            "-o", str(cls.build_bin),
            "/nr:false",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        subprocess.run(["dotnet", "build-server", "shutdown"], capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"dotnet build failed:\n{res.stdout}\n{res.stderr}")
        cls.dll = cls.build_bin / "MuseumLight.dll"
        if not cls.dll.is_file():
            raise RuntimeError(f"Missing built assembly: {cls.dll}")

        cls.work = cls.tmp / "selftest_work"
        st = subprocess.run(
            ["dotnet", str(cls.dll), "--selftest", "--work-dir", str(cls.work)],
            capture_output=True,
            text=True,
        )
        if st.returncode != 0:
            raise RuntimeError(f"MuseumLight --selftest failed:\n{st.stdout}\n{st.stderr}")
        cls.selftest_stdout = st.stdout
        cls.base_spec = json.loads((cls.work / "synth_spec.json").read_text(encoding="utf-8"))

        # Load synthetic donor IMGS REFL directly from SynthStarfield.esm
        _, _, sf_recs = walk_all_records(cls.work / "SynthStarfield.esm")
        sf_by = index_by_sig(sf_recs)
        cls.donor_refl = sf_by["IMGS"][0x00000811][2].get(b"REFL")
        cls.donor_floats = decode_beth_refl_floats(cls.donor_refl)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def run_build(self, spec_dict, out_name="TestOut.esm", extra_args=None, formids_name=None):
        spec_path = self.tmp / f"{out_name}.spec.json"
        out_path = self.tmp / out_name
        spec_path.write_text(json.dumps(spec_dict), encoding="utf-8")
        cmd = [
            "dotnet", str(self.dll), "build",
            "--starfield", str(self.work / "SynthStarfield.esm"),
            "--port", str(self.work / "SynthPort.esm"),
            "--spec", str(spec_path),
            "--out", str(out_path),
        ]
        formids_path = None
        if formids_name:
            formids_path = self.tmp / formids_name
            cmd.extend(["--formids", str(formids_path)])
        if extra_args:
            cmd.extend(extra_args)
        proc = subprocess.run(cmd, capture_output=True, text=True)
        return proc, out_path, formids_path

    def test_selftest_and_custom_imgs_unconditionally_preserves_donor_refl(self):
        self.assertIn("SELFTEST PASS", self.selftest_stdout)
        masters, hdr_flags, recs = walk_all_records(self.work / "SynthLightOut.esm")
        self.assertEqual(masters, ["SynthStarfield.esm", "SynthPort.esm"])
        self.assertTrue(hdr_flags & esm.ESM)

        by = index_by_sig(recs)
        self.assertEqual(sorted(by.keys()), ["CELL", "IMGS", "LGTM", "LIGH", "REFR"])
        self.assertEqual(list(by["IMGS"].keys()), [0x02000801])

        cand_refl = by["IMGS"][0x02000801][2].get(b"REFL")
        self.assertEqual(len(cand_refl), len(self.donor_refl))
        cand_floats = decode_beth_refl_floats(cand_refl)

        # Allowlisted fields were patched
        self.assertAlmostEqual(cand_floats["TESImageSpace.Settings.Cinematic.Brightness.Value"][1], 1.25, places=5)
        self.assertAlmostEqual(cand_floats["TESImageSpace.Settings.Bloom.BloomScale.Value"][1], 0.25, places=5)

        # Non-allowlisted fields (SunAndSky & TintColorValue) stayed byte-identical to donor despite spec patches
        sky_off, sky_donor = self.donor_floats["TESImageSpace.Settings.SunAndSky.SkyLightingMultiplier.Value"]
        self.assertAlmostEqual(cand_floats["TESImageSpace.Settings.SunAndSky.SkyLightingMultiplier.Value"][1], sky_donor, places=6)
        self.assertEqual(cand_refl[sky_off:sky_off + 4], self.donor_refl[sky_off:sky_off + 4])

        tint_x_off, tint_x_donor = self.donor_floats["TESImageSpace.Settings.Cinematic.TintColorValue.Value.x"]
        self.assertAlmostEqual(cand_floats["TESImageSpace.Settings.Cinematic.TintColorValue.Value.x"][1], tint_x_donor, places=6)
        self.assertEqual(cand_refl[tint_x_off:tint_x_off + 16], self.donor_refl[tint_x_off:tint_x_off + 16])

        # Every differing byte in REFL must lie strictly inside Brightness or BloomScale
        allowed_bytes = set()
        for key in (
            "TESImageSpace.Settings.Cinematic.Brightness.Value",
            "TESImageSpace.Settings.Bloom.BloomScale.Value",
        ):
            off, _ = self.donor_floats[key]
            allowed_bytes.update(range(off, off + 4))
        diff_bytes = {i for i in range(len(self.donor_refl)) if self.donor_refl[i] != cand_refl[i]}
        self.assertTrue(diff_bytes, "Expected allowlisted patches to modify REFL")
        self.assertTrue(diff_bytes.issubset(allowed_bytes), f"Disallowed REFL diffs: {sorted(diff_bytes - allowed_bytes)}")

    def test_all_four_allowlisted_refl_fields_apply_and_rest_stay_donor(self):
        spec = copy.deepcopy(self.base_spec)
        spec["image_space"]["refl_float_patches"] = {
            "TESImageSpace.Settings.Cinematic.Saturation.Value": 0.8,
            "TESImageSpace.Settings.Cinematic.Brightness.Value": 1.15,
            "TESImageSpace.Settings.Cinematic.Contrast.Value": 0.95,
            "TESImageSpace.Settings.Bloom.BloomScale.Value": 0.125,
            "TESImageSpace.Settings.SunAndSky.SkyLightingMultiplier.Value": 0.0,
            "TESImageSpace.Settings.Cinematic.TintColorValue.Value.x": 1.0,
            "TESImageSpace.Settings.Cinematic.TintColorValue.Value.y": 0.2,
            "TESImageSpace.Settings.Cinematic.TintColorValue.Value.z": 0.3,
            "TESImageSpace.Settings.Cinematic.TintColorValue.Value.w": 0.9,
        }
        proc, out_path, _ = self.run_build(spec, "AllFourAllowed.esm")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        _, _, recs = walk_all_records(out_path)
        by = index_by_sig(recs)
        cand_refl = by["IMGS"][0x02000801][2].get(b"REFL")
        cand_fl = decode_beth_refl_floats(cand_refl)

        self.assertAlmostEqual(cand_fl["TESImageSpace.Settings.Cinematic.Saturation.Value"][1], 0.8, places=5)
        self.assertAlmostEqual(cand_fl["TESImageSpace.Settings.Cinematic.Brightness.Value"][1], 1.15, places=5)
        self.assertAlmostEqual(cand_fl["TESImageSpace.Settings.Cinematic.Contrast.Value"][1], 0.95, places=5)
        self.assertAlmostEqual(cand_fl["TESImageSpace.Settings.Bloom.BloomScale.Value"][1], 0.125, places=5)

        allowed_bytes = set()
        for key in (
            "TESImageSpace.Settings.Cinematic.Saturation.Value",
            "TESImageSpace.Settings.Cinematic.Brightness.Value",
            "TESImageSpace.Settings.Cinematic.Contrast.Value",
            "TESImageSpace.Settings.Bloom.BloomScale.Value",
        ):
            off, _ = self.donor_floats[key]
            allowed_bytes.update(range(off, off + 4))
        diff_bytes = {i for i in range(len(self.donor_refl)) if self.donor_refl[i] != cand_refl[i]}
        self.assertTrue(diff_bytes.issubset(allowed_bytes), f"Unexpected REFL diffs: {sorted(diff_bytes - allowed_bytes)}")

    def test_use_donor_imgs_points_xcim_and_keeps_formids_and_lumens(self):
        _, _, base_recs = walk_all_records(self.work / "SynthLightOut.esm")
        base_by = index_by_sig(base_recs)

        proc, out_path, fids_path = self.run_build(
            self.base_spec,
            "DonorImgs.esm",
            extra_args=["--use-donor-imgs", "--lumen-scale", "1.0"],
            formids_name="donor_formids.json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        _, _, recs = walk_all_records(out_path)
        by = index_by_sig(recs)

        # Custom IMGS omitted; CELL.XCIM points directly to donor 0x00000811
        self.assertNotIn("IMGS", by)
        cell = by["CELL"][0x01000802][2]
        self.assertEqual(struct.unpack("<I", cell.get(b"XCIM"))[0], 0x00000811)

        # All other CELL subrecords, LGTM, LIGH (same FormIDs & lumens), and REFR (same FormIDs) are byte-identical
        base_cell = base_by["CELL"][0x01000802][2]
        self.assertEqual(
            [(t, v) for t, v in cell.subs if t != b"XCIM"],
            [(t, v) for t, v in base_cell.subs if t != b"XCIM"],
        )
        self.assertEqual(by["LGTM"][0x02000800][2].subs, base_by["LGTM"][0x02000800][2].subs)
        self.assertEqual(set(by["LIGH"].keys()), set(base_by["LIGH"].keys()))
        for fid in base_by["LIGH"]:
            self.assertEqual(by["LIGH"][fid][2].subs, base_by["LIGH"][fid][2].subs)
        self.assertEqual(set(by["REFR"].keys()), set(base_by["REFR"].keys()))
        for fid in base_by["REFR"]:
            self.assertEqual(by["REFR"][fid][2].subs, base_by["REFR"][fid][2].subs)

        fmap = json.loads(fids_path.read_text(encoding="utf-8"))
        self.assertTrue(fmap["use_donor_imgs"])
        self.assertAlmostEqual(fmap["lumen_scale"], 1.0)
        self.assertEqual(fmap["imgs"], "0x000811:SynthStarfield.esm")

    def test_lumen_scale_0p25_and_boundary_values(self):
        _, _, base_recs = walk_all_records(self.work / "SynthLightOut.esm")
        base_by = index_by_sig(base_recs)

        proc, out_path, fids_path = self.run_build(
            self.base_spec,
            "Scaled0p25.esm",
            extra_args=["--lumen-scale", "0.25"],
            formids_name="scaled_formids.json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        _, _, recs = walk_all_records(out_path)
        by = index_by_sig(recs)

        # LGTM, IMGS, CELL, REFR must be 100% byte-identical to default 1.0x build
        self.assertEqual(by["LGTM"][0x02000800][2].subs, base_by["LGTM"][0x02000800][2].subs)
        self.assertEqual(by["IMGS"][0x02000801][2].subs, base_by["IMGS"][0x02000801][2].subs)
        self.assertEqual(by["CELL"][0x01000802][2].subs, base_by["CELL"][0x01000802][2].subs)
        for fid in base_by["REFR"]:
            self.assertEqual(by["REFR"][fid][2].subs, base_by["REFR"][fid][2].subs)

        # Only DAT2+52..55 (PbrLuminousPowerLm) changed on each LIGH base
        for fid in base_by["LIGH"]:
            br = base_by["LIGH"][fid][2]
            sr = by["LIGH"][fid][2]
            self.assertEqual(
                [(t, v) for t, v in sr.subs if t != b"DAT2"],
                [(t, v) for t, v in br.subs if t != b"DAT2"],
            )
            bd2 = br.get(b"DAT2")
            sd2 = sr.get(b"DAT2")
            self.assertEqual(sd2[:52], bd2[:52])
            self.assertEqual(sd2[56:], bd2[56:])
            blm = struct.unpack_from("<I", bd2, 52)[0]
            slm = struct.unpack_from("<I", sd2, 52)[0]
            self.assertEqual(slm, round(blm * 0.25))

        fmap = json.loads(fids_path.read_text(encoding="utf-8"))
        self.assertFalse(fmap["use_donor_imgs"])
        self.assertAlmostEqual(fmap["lumen_scale"], 0.25)

        # Boundary values: 0 lumens stays 0; tiny positive base clamps to >= 1; combined with --use-donor-imgs
        edge_spec = copy.deepcopy(self.base_spec)
        edge_spec["light_bases"][0]["lumens"] = 0
        edge_spec["light_bases"][1]["lumens"] = 1
        proc2, out2, _ = self.run_build(
            edge_spec,
            "EdgeCombined.esm",
            extra_args=["--use-donor-imgs", "--lumen-scale", "0.25"],
        )
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        _, _, recs2 = walk_all_records(out2)
        by2 = index_by_sig(recs2)
        self.assertNotIn("IMGS", by2)
        self.assertEqual(struct.unpack("<I", by2["CELL"][0x01000802][2].get(b"XCIM"))[0], 0x00000811)
        by_edid2 = {rec.edid: struct.unpack_from("<I", rec.get(b"DAT2"), 52)[0] for _, _, rec in by2["LIGH"].values()}
        self.assertEqual(by_edid2["Synth_LightOmni"], 0)
        self.assertEqual(by_edid2["Synth_LightSpot"], 1)

        # Tiny positive subnormal scale clamps positive bases to 1 while keeping 0 -> 0
        proc3, out3, _ = self.run_build(
            edge_spec,
            "TinySubnormal.esm",
            extra_args=["--lumen-scale", "1e-45"],
        )
        self.assertEqual(proc3.returncode, 0, proc3.stderr)
        _, _, recs3 = walk_all_records(out3)
        by3 = index_by_sig(recs3)
        by_edid3 = {rec.edid: struct.unpack_from("<I", rec.get(b"DAT2"), 52)[0] for _, _, rec in by3["LIGH"].values()}
        self.assertEqual(by_edid3["Synth_LightOmni"], 0)
        self.assertEqual(by_edid3["Synth_LightSpot"], 1)

    def test_empty_and_disallowed_only_refl_patches_keep_100pct_donor_refl(self):
        for tag, patches in (
            ("EmptyPatches.esm", {}),
            ("DisallowedOnly.esm", {
                "TESImageSpace.Settings.SunAndSky.SkyLightingMultiplier.Value": 0.0,
                "TESImageSpace.Settings.Cinematic.TintColorValue.Value.x": 1.0,
                "TESImageSpace.Settings.Cinematic.TintColorValue.Value.y": 0.25,
            }),
        ):
            spec = copy.deepcopy(self.base_spec)
            spec["image_space"]["refl_float_patches"] = patches
            proc, out_path, _ = self.run_build(spec, tag)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            _, _, recs = walk_all_records(out_path)
            by = index_by_sig(recs)
            self.assertEqual(by["IMGS"][0x02000801][2].get(b"REFL"), self.donor_refl)

    def test_refuses_invalid_lumen_scales_and_specs(self):
        for bad_scale in ("0", "-0.25", "NaN", "Infinity", "abc", "1e10", "477219"):
            proc, _, _ = self.run_build(self.base_spec, f"BadScale_{bad_scale}.esm", extra_args=["--lumen-scale", bad_scale])
            self.assertNotEqual(proc.returncode, 0, f"Expected refusal for --lumen-scale {bad_scale}")
            self.assertIn("REFUSED", proc.stderr)

        # Missing value after --lumen-scale
        proc, _, _ = self.run_build(self.base_spec, "MissingScaleVal.esm", extra_args=["--lumen-scale"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Missing value for --lumen-scale", proc.stderr)

        # Duplicate --lumen-scale
        proc, _, _ = self.run_build(self.base_spec, "DupScale.esm", extra_args=["--lumen-scale", "0.25", "--lumen-scale", "0.5"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Duplicate --lumen-scale", proc.stderr)

        # Unknown CLI flag (both build and --selftest)
        proc, _, _ = self.run_build(self.base_spec, "BadFlag.esm", extra_args=["--unknown-flag"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        st_bad = subprocess.run(["dotnet", str(self.dll), "--selftest", "--unknown-flag"], capture_output=True, text=True)
        self.assertNotEqual(st_bad.returncode, 0)
        self.assertIn("REFUSED", st_bad.stderr)

        # Non-finite overflow float (1e40) inside a disallowed REFL field still refused
        bad = copy.deepcopy(self.base_spec)
        bad["image_space"]["refl_float_patches"]["TESImageSpace.Settings.SunAndSky.SkyLightingMultiplier.Value"] = 1e40
        proc, _, _ = self.run_build(bad, "BadReflInf.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        # Unknown REFL float field path still refused
        bad = copy.deepcopy(self.base_spec)
        bad["image_space"]["refl_float_patches"]["TESImageSpace.Settings.NoSuchField"] = 1.0
        proc, _, _ = self.run_build(bad, "BadReflField.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        # Missing donor IMGS refused even with --use-donor-imgs
        bad = copy.deepcopy(self.base_spec)
        bad["image_space"]["donor_formid"] = "0x00DEAD99"
        proc, _, _ = self.run_build(bad, "BadDonorImgs.esm", extra_args=["--use-donor-imgs"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        # Missing donor LIGH, disallowed carried_flags, dangling XESP, missing target CELL
        bad = copy.deepcopy(self.base_spec)
        bad["light_bases"][0]["sf_donor_formid"] = "0x00DEAD01"
        proc, _, _ = self.run_build(bad, "BadDonorLigh.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        bad = copy.deepcopy(self.base_spec)
        bad["light_refs"][0]["carried_flags"] = 0x800
        proc, _, _ = self.run_build(bad, "BadCarriedFlags.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        bad = copy.deepcopy(self.base_spec)
        bad["light_refs"][1]["xesp"]["parent_fo4_formid"] = "0x00DEAD99"
        proc, _, _ = self.run_build(bad, "BadXesp.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        bad = copy.deepcopy(self.base_spec)
        bad["cell_override"]["target_cell_local_id"] = "0x00DEAD"
        proc, _, _ = self.run_build(bad, "BadCell.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

    def test_preserve_fo4_imgs_applies_all_refl_patches_and_rejects_flag_conflict(self):
        proc, out_path, fids_path = self.run_build(
            self.base_spec,
            "PreserveFo4Imgs.esm",
            extra_args=["--preserve-fo4-imgs"],
            formids_name="preserve_fo4_imgs_formids.json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        _, _, recs = walk_all_records(out_path)
        by = index_by_sig(recs)
        cand_refl = by["IMGS"][0x02000801][2].get(b"REFL")
        cand_fl = decode_beth_refl_floats(cand_refl)

        self.assertAlmostEqual(cand_fl["TESImageSpace.Settings.Cinematic.Brightness.Value"][1], 1.25, places=5)
        self.assertAlmostEqual(cand_fl["TESImageSpace.Settings.Bloom.BloomScale.Value"][1], 0.25, places=5)
        self.assertAlmostEqual(
            cand_fl["TESImageSpace.Settings.SunAndSky.SkyLightingMultiplier.Value"][1], 0.0, places=6
        )
        self.assertAlmostEqual(cand_fl["TESImageSpace.Settings.Cinematic.TintColorValue.Value.x"][1], 1.0, places=6)

        fmap = json.loads(fids_path.read_text(encoding="utf-8"))
        self.assertFalse(fmap["use_donor_imgs"])
        self.assertTrue(fmap["preserve_fo4_imgs"])
        self.assertEqual(fmap["preserved_refl_patches"], 0)

        conflict_proc, _, _ = self.run_build(
            self.base_spec,
            "ConflictImgsFlags.esm",
            extra_args=["--use-donor-imgs", "--preserve-fo4-imgs"],
        )
        self.assertNotEqual(conflict_proc.returncode, 0)
        self.assertIn("REFUSED", conflict_proc.stderr)

    def test_scale_installed_and_check_museum_c_single_variable_gate(self):
        sys.path.insert(0, str(ROOT / "scripts" / "probes"))
        import check_museum_c  # noqa: E402

        # Build synthetic installed baseline with --preserve-fo4-imgs and half-way (.5) lumen bases
        spec = copy.deepcopy(self.base_spec)
        spec["light_bases"][0]["lumens"] = 10      # 10 * 0.25 = 2.5 -> 3 (away-from-zero, vs 2 banker's)
        spec["light_bases"][1]["lumens"] = 80000   # 80000 * 0.25 = 20000
        proc_base, base_esm, fids_path = self.run_build(
            spec,
            "SynthInstalledBase.esm",
            extra_args=["--preserve-fo4-imgs"],
            formids_name="synth_installed_fids.json",
        )
        self.assertEqual(proc_base.returncode, 0, proc_base.stderr)
        base_bytes = base_esm.read_bytes()
        fids = json.loads(fids_path.read_text(encoding="utf-8"))
        spot_local_hex = fids["light_bases"]["0x0000A002"]

        # 1. scale-installed across all LIGH bases -> 0 non-lumen byte diffs, passes check_museum_c
        var_c_esm = self.tmp / "SynthVariantC.esm"
        sc_all = subprocess.run(
            [
                "dotnet", str(self.dll), "scale-installed",
                "--in", str(base_esm),
                "--out", str(var_c_esm),
                "--lumen-scale", "0.25",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(sc_all.returncode, 0, sc_all.stderr)
        rep_c = check_museum_c.check_candidate_bytes(base_bytes, var_c_esm.read_bytes(), lumen_scale=0.25)
        self.assertTrue(rep_c.ok, rep_c.errors)
        self.assertEqual(rep_c.changed_ligh_fields, 2)
        self.assertEqual(rep_c.non_lumen_diff_bytes, 0)

        # Verify away-from-zero midpoint rounding (10 * 0.25 = 2.5 -> 3)
        _, _, c_recs = walk_all_records(var_c_esm)
        c_by = index_by_sig(c_recs)
        c_lumens = {rec.edid: struct.unpack_from("<I", rec.get(b"DAT2"), 52)[0] for _, _, rec in c_by["LIGH"].values()}
        self.assertEqual(c_lumens["Synth_LightOmni"], 3)
        self.assertEqual(c_lumens["Synth_LightSpot"], 20000)

        # 2. scale-installed on spotlight subset (--only-ligh-ids) -> 1 LIGH field changed, 0 non-lumen diffs
        var_d_esm = self.tmp / "SynthVariantD.esm"
        sc_spot = subprocess.run(
            [
                "dotnet", str(self.dll), "scale-installed",
                "--in", str(base_esm),
                "--out", str(var_d_esm),
                "--lumen-scale", "0.25",
                "--only-ligh-ids", spot_local_hex,
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(sc_spot.returncode, 0, sc_spot.stderr)
        only_ids = check_museum_c.parse_only_ligh_ids(spot_local_hex)
        rep_d = check_museum_c.check_candidate_bytes(
            base_bytes, var_d_esm.read_bytes(), lumen_scale=0.25, only_ligh_ids=only_ids
        )
        self.assertTrue(rep_d.ok, rep_d.errors)
        self.assertEqual(rep_d.changed_ligh_fields, 1)
        self.assertEqual(rep_d.non_lumen_diff_bytes, 0)
        self.assertEqual(rep_d.untargeted_lumen_diff_bytes, 0)

        # 3. Two-variable build (allowlisted IMGS REFL stripping Sky/Tint + 0.25x lumens) MUST FAIL check_museum_c!
        _, old_two_var_esm, _ = self.run_build(
            spec,
            "SynthOldTwoVarC.esm",
            extra_args=["--lumen-scale", "0.25"],
        )
        rep_old_c = check_museum_c.check_candidate_bytes(base_bytes, old_two_var_esm.read_bytes(), lumen_scale=0.25)
        self.assertFalse(rep_old_c.ok)
        self.assertGreater(rep_old_c.non_lumen_diff_bytes, 0)
        self.assertTrue(any("STOP:" in e and "IMGS:" in e for e in rep_old_c.errors), rep_old_c.errors)

        # 4. Unmodified installed baseline MUST FAIL check_museum_c (0 lumen bytes changed)
        rep_unmod = check_museum_c.check_candidate_bytes(base_bytes, base_bytes, lumen_scale=0.25)
        self.assertFalse(rep_unmod.ok)
        self.assertEqual(rep_unmod.changed_lumen_bytes, 0)

        # 5. scale-installed refusals: overwrite --in, missing LIGH id, empty --only-ligh-ids
        for bad_args in (
            ["--in", str(base_esm), "--out", str(base_esm), "--lumen-scale", "0.25"],
            ["--in", str(base_esm), "--out", str(self.tmp / "BadId.esm"), "--lumen-scale", "0.25", "--only-ligh-ids", "0x00DEAD"],
            ["--in", str(base_esm), "--out", str(self.tmp / "EmptyId.esm"), "--lumen-scale", "0.25", "--only-ligh-ids", ""],
        ):
            bad_proc = subprocess.run(
                ["dotnet", str(self.dll), "scale-installed", *bad_args],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(bad_proc.returncode, 0, f"Expected refusal for {bad_args}")
            self.assertIn("REFUSED", bad_proc.stderr)

        # 6. check_museum_c.py CLI --selftest passes under -I -B
        st_dir = self.tmp / "chk_c_selftest"
        st_proc = subprocess.run(
            [sys.executable, "-I", "-B", str(ROOT / "scripts" / "probes" / "check_museum_c.py"), "--selftest", "--work-dir", str(st_dir)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(st_proc.returncode, 0, f"{st_proc.stdout}\n{st_proc.stderr}")
        self.assertIn("SELFTEST PASS", st_proc.stdout)


if __name__ == "__main__":
    unittest.main()
