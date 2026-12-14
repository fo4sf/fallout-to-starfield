"""Synthetic unit tests for dotnet/MuseumLight (interior cell lighting override builder).

Runs entirely on synthetic master plugins and synthetic specs (zero game files or external data).
Verifies raw binary ESM output via src/fo4sf/planet/esm.py, including:
  - True 108-byte Starfield LGTM DATA offsets (+0..+104) and 24-byte DALC
  - BETH v8 REFL float patching on IMGS
  - Interior-only CELL override preserving master metadata and setting LTMP/XCIM/XCLL (108B)
  - Cloned LIGH bases (DAT2, OBND, record flags) and placed light REFRs (Persistent/Temporary, XRDS, XLIG, XESP)
  - Refusal of invalid specs (missing donor, unknown base, disallowed flags, bad REFL path, dangling XESP)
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
    """Return list of (sig_str, formid, flags, parent_group_type, record) for every record in plugin_path."""
    out = []
    with esm.Plugin(str(plugin_path)) as p:
        masters = list(p.masters)
        hdr_flags = p.flags
        for grp_label, spans in p.groups.items():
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


def decode_beth_refl_floats(data):
    """Minimal BETH v8 REFL float reader matching BethReflPatcher."""
    assert data[:4] == b"BETH"
    p = 16
    chunks = []
    while p + 8 <= len(data):
        tag = data[p:p + 4].decode("ascii")
        clen = struct.unpack_from("<I", data, p + 4)[0]
        chunks.append((tag, data[p + 8:p + 8 + clen]))
        p += 8 + clen
    strt = next(c[1] for c in chunks if c[0] == "STRT")
    objt = next(c[1] for c in chunks if c[0] == "OBJT")

    def get_str(off):
        return strt[off:strt.index(b"\x00", off)].decode("latin1")

    classes = {}
    for tag, payload in chunks:
        if tag == "CLAS":
            cname_off, _, cflags, nf = struct.unpack_from("<IIHH", payload, 0)
            fields = []
            fp = 12
            for _ in range(nf):
                fn_off, ft, _, _ = struct.unpack_from("<IiHH", payload, fp)
                fields.append((get_str(fn_off), ft))
                fp += 12
            classes[cname_off] = (get_str(cname_off), cflags, fields)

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
            floats[pref] = struct.unpack_from("<f", objt, pos)[0]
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


class MuseumLightBuilderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="museum_light_test_")
        cls.tmp = Path(cls._tmp.name)
        cls.build_obj = cls.tmp / "obj"
        cls.build_bin = cls.tmp / "bin"
        cls.build_obj.mkdir()
        cls.build_bin.mkdir()
        cmd = [
            "dotnet", "build", str(PROJECT), "-c", "Release",
            f"-p:BaseIntermediateOutputPath={cls.build_obj}{os.sep}",
            f"-p:OutputPath={cls.build_bin}{os.sep}",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"dotnet build failed:\n{res.stdout}\n{res.stderr}")
        cls.dll = cls.build_bin / "MuseumLight.dll"
        if not cls.dll.is_file():
            raise RuntimeError(f"Missing built assembly: {cls.dll}")

        # Run --selftest once to produce the synthetic masters & baseline output
        cls.work = cls.tmp / "selftest_work"
        st = subprocess.run(["dotnet", str(cls.dll), "--selftest", "--work-dir", str(cls.work)],
                            capture_output=True, text=True)
        if st.returncode != 0:
            raise RuntimeError(f"MuseumLight --selftest failed:\n{st.stdout}\n{st.stderr}")
        cls.selftest_stdout = st.stdout

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def run_build(self, spec_dict, out_name="TestOut.esm"):
        spec_path = self.tmp / f"{out_name}.spec.json"
        out_path = self.tmp / out_name
        spec_path.write_text(json.dumps(spec_dict), encoding="utf-8")
        proc = subprocess.run(
            [
                "dotnet", str(self.dll), "build",
                "--starfield", str(self.work / "SynthStarfield.esm"),
                "--port", str(self.work / "SynthPort.esm"),
                "--spec", str(spec_path),
                "--out", str(out_path),
            ],
            capture_output=True,
            text=True,
        )
        return proc, out_path

    def test_selftest_raw_esm_records_and_true_offsets(self):
        self.assertIn("SELFTEST PASS", self.selftest_stdout)
        out_esm = self.work / "SynthLightOut.esm"
        masters, hdr_flags, recs = walk_all_records(out_esm)

        self.assertEqual(masters, ["SynthStarfield.esm", "SynthPort.esm"])
        self.assertTrue(hdr_flags & esm.ESM)

        # Record diff: ONLY 1 LGTM, 1 IMGS, 2 LIGH, 1 CELL override, 3 REFR (0 WRLD, 0 extras)
        by_sig = {}
        for sig, fid, flags, gtype, rec in recs:
            by_sig.setdefault(sig, []).append((fid, flags, gtype, rec))
        self.assertEqual(sorted(by_sig.keys()), ["CELL", "IMGS", "LGTM", "LIGH", "REFR"])
        self.assertEqual(len(by_sig["LGTM"]), 1)
        self.assertEqual(len(by_sig["IMGS"]), 1)
        self.assertEqual(len(by_sig["LIGH"]), 2)
        self.assertEqual(len(by_sig["CELL"]), 1)
        self.assertEqual(len(by_sig["REFR"]), 3)

        # Verify true 108-byte Starfield LGTM DATA offsets (+0..+92) and 24-byte DALC
        lgtm_fid, _, _, lgtm = by_sig["LGTM"][0]
        self.assertEqual(lgtm_fid, 0x02000800)
        self.assertEqual(lgtm.edid, "Synth_Template")
        ldata = lgtm.get(b"DATA")
        self.assertEqual(len(ldata), 108)
        self.assertEqual(list(ldata[0:4]), [30, 40, 50, 0])          # +0 AmbientColor
        self.assertEqual(list(ldata[8:12]), [10, 20, 30, 0])         # +8 FogNearColor
        self.assertAlmostEqual(struct.unpack_from("<f", ldata, 12)[0], 12.5, places=5)
        self.assertAlmostEqual(struct.unpack_from("<f", ldata, 16)[0], 80.0, places=5)
        self.assertEqual(struct.unpack_from("<i", ldata, 24)[0], 90)
        self.assertAlmostEqual(struct.unpack_from("<f", ldata, 32)[0], 150.0, places=5)
        self.assertAlmostEqual(struct.unpack_from("<f", ldata, 36)[0], 0.85, places=5)
        self.assertEqual(list(ldata[40:44]), [40, 50, 60, 0])        # true +40 FogFarColor
        self.assertAlmostEqual(struct.unpack_from("<f", ldata, 44)[0], 0.65, places=5)   # true +44 FogMax
        self.assertAlmostEqual(struct.unpack_from("<f", ldata, 48)[0], 100.0, places=5)  # true +48 LightFadeBegin
        self.assertAlmostEqual(struct.unpack_from("<f", ldata, 52)[0], 120.0, places=5)  # true +52 LightFadeEnd
        self.assertEqual(struct.unpack_from("<I", ldata, 56)[0], 0x79F)                  # true +56 Flags
        self.assertAlmostEqual(struct.unpack_from("<f", ldata, 64)[0], 100.0, places=5)  # true +64 NearHeightRange
        self.assertEqual(list(ldata[68:72]), [10, 20, 30, 0])        # true +68 FogColorHighNear
        self.assertEqual(list(ldata[72:76]), [40, 50, 60, 0])        # true +72 FogColorHighFar
        self.assertAlmostEqual(struct.unpack_from("<f", ldata, 76)[0], 1.0, places=5)    # true +76 HighDensityScale

        dalc = lgtm.get(b"DALC")
        self.assertEqual(len(dalc), 24)
        self.assertEqual(list(dalc[0:4]), [11, 12, 13, 0])
        self.assertEqual(list(dalc[20:24]), [26, 27, 28, 0])

        # Verify IMGS BETH REFL float patch
        imgs_fid, _, _, imgs = by_sig["IMGS"][0]
        self.assertEqual(imgs_fid, 0x02000801)
        floats = decode_beth_refl_floats(imgs.get(b"REFL"))
        self.assertAlmostEqual(floats["TESImageSpace.Settings.Cinematic.Brightness.Value"], 1.25, places=5)

        # Verify CELL override preserves master FormID/XLCN/XEMP/DATA and sets LTMP/XCIM/XCLL
        cell_fid, _, _, cell = by_sig["CELL"][0]
        self.assertEqual(cell_fid, 0x01000802)
        self.assertEqual(struct.unpack("<I", cell.get(b"LTMP"))[0], 0x02000800)
        self.assertEqual(struct.unpack("<I", cell.get(b"XCIM"))[0], 0x02000801)
        self.assertEqual(struct.unpack("<I", cell.get(b"XLCN"))[0], 0x01000801)
        self.assertEqual(esm.zstring(cell.get(b"XEMP")), "Data\\Textures\\Cubemaps\\SynthCube.dds")
        xcll = cell.get(b"XCLL")
        self.assertEqual(len(xcll), 108)
        self.assertEqual(list(xcll[0:4]), [20, 25, 30, 0])
        self.assertEqual(struct.unpack_from("<I", xcll, 56)[0], 0x7FE)

        # Verify LIGH bases
        ligh_by_edid = {r.edid: (fid, fl, r) for fid, fl, _, r in by_sig["LIGH"]}
        omni_fid, omni_fl, omni = ligh_by_edid["Synth_LightOmni"]
        spot_fid, spot_fl, spot = ligh_by_edid["Synth_LightSpot"]
        self.assertEqual(omni_fl & 0x10000, 0)
        self.assertEqual(spot_fl & 0x10000, 0x10000)
        od2 = omni.get(b"DAT2")
        self.assertEqual(list(od2[8:12]), [200, 180, 160, 0])
        self.assertEqual(struct.unpack_from("<I", od2, 52)[0], 4200)
        self.assertEqual((od2[56], od2[57]), (0, 0))
        sd2 = spot.get(b"DAT2")
        self.assertEqual(struct.unpack_from("<I", sd2, 52)[0], 9000)
        self.assertEqual((sd2[56], sd2[57]), (1, 1))

        # Verify REFRs (1 persistent in GRUP 8, 2 temporary in GRUP 9, XESP, XLIG, XRDS)
        pers = [x for x in by_sig["REFR"] if x[2] == 8]
        temp = [x for x in by_sig["REFR"] if x[2] == 9]
        self.assertEqual((len(pers), len(temp)), (1, 2))
        p_fid, p_fl, _, p_rec = pers[0]
        self.assertEqual(p_fl, 0x500)  # Persistent 0x400 | DoesNotLightWater 0x100
        self.assertEqual(struct.unpack("<I", p_rec.get(b"NAME"))[0], omni_fid)

        xesp_refs = [x for x in temp if x[3].get(b"XESP") is not None]
        self.assertEqual(len(xesp_refs), 1)
        xesp_parent, xesp_flags = struct.unpack_from("<II", xesp_refs[0][3].get(b"XESP"), 0)
        self.assertEqual((xesp_parent, xesp_flags), (p_fid, 0))
        xlig = xesp_refs[0][3].get(b"XLIG")
        self.assertEqual(len(xlig), 32)
        self.assertEqual(xlig[24:], bytes.fromhex("abababab00ababab"))

        dis_refs = [x for x in temp if x[1] & 0x800]
        self.assertEqual(len(dis_refs), 1)
        self.assertEqual(dis_refs[0][1], 0x10800)  # NeverFades 0x10000 | InitiallyDisabled 0x800

    def test_refuses_invalid_specs(self):
        base_spec = json.loads((self.work / "synth_spec.json").read_text(encoding="utf-8"))

        # 1. Missing donor LIGH
        bad = copy.deepcopy(base_spec)
        bad["light_bases"][0]["sf_donor_formid"] = "0x00DEAD01"
        proc, _ = self.run_build(bad, "BadDonor.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        # 2. Unknown base EDID in light_refs
        bad = copy.deepcopy(base_spec)
        bad["light_refs"][0]["sf_base_edid"] = "NonExistentLight"
        proc, _ = self.run_build(bad, "BadBase.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        # 3. Disallowed carried_flags bit
        bad = copy.deepcopy(base_spec)
        bad["light_refs"][0]["carried_flags"] = 0x800
        proc, _ = self.run_build(bad, "BadFlags.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        # 4. Unknown REFL float field path
        bad = copy.deepcopy(base_spec)
        bad["image_space"]["refl_float_patches"]["TESImageSpace.Settings.NoSuchField"] = 1.0
        proc, _ = self.run_build(bad, "BadRefl.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        # 5. Dangling self_light XESP parent
        bad = copy.deepcopy(base_spec)
        bad["light_refs"][1]["xesp"]["parent_fo4_formid"] = "0x00DEAD99"
        proc, _ = self.run_build(bad, "BadXesp.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)

        # 6. Missing target cell
        bad = copy.deepcopy(base_spec)
        bad["cell_override"]["target_cell_local_id"] = "0x00DEAD"
        proc, _ = self.run_build(bad, "BadCell.esm")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("REFUSED", proc.stderr)


if __name__ == "__main__":
    unittest.main()
