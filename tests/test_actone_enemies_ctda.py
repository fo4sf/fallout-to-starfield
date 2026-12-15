"""Synthetic unit tests for dotnet/ActOne interior_actors + QuestLogEntry CTDA + parity_run reconciliation.

Uses purely synthetic plugins and JSON specs inside temporary directories with zero
game files or proprietary strings, and compiles dotnet/ActOne strictly out-of-tree.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_SRC = REPO_ROOT / "src"
ACTONE_PROJECT = REPO_ROOT / "dotnet" / "ActOne"
ACTONE_CSPROJ = ACTONE_PROJECT / "ActOne.csproj"
PARITY_RUN_PATH = REPO_ROOT / "scripts" / "actone" / "parity_run.py"
HAS_DOTNET = shutil.which("dotnet") is not None

if str(REPO_SRC) not in sys.path:
    sys.path.insert(0, str(REPO_SRC))

from fo4sf.planet import esm  # noqa: E402


def _load_parity_run():
    spec = importlib.util.spec_from_file_location("parity_run", str(PARITY_RUN_PATH))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["parity_run"] = mod
    spec.loader.exec_module(mod)
    return mod


parity_run = _load_parity_run()


def _pack_sub(sig: bytes, data: bytes) -> bytes:
    return sig + struct.pack("<H", len(data)) + data


def _pack_rec(sig: bytes, fid: int, flags: int, subs: Sequence[Tuple[bytes, bytes]], ver: int = 581) -> bytes:
    body = b"".join(_pack_sub(s, d) for s, d in subs)
    return sig + struct.pack("<IIIIHH", len(body), flags, fid, 0, ver, 0) + body


def _pack_grup(label: bytes, gtype: int, payload: bytes) -> bytes:
    return b"GRUP" + struct.pack("<I", 24 + len(payload)) + label + struct.pack("<iII", gtype, 0, 0) + payload


def _walk_records(esm_path: Path):
    with esm.Plugin(str(esm_path)) as pl:
        tes4_sz = struct.unpack_from("<I", pl.buf, 4)[0]

        def walk(s: int, e: int, path: List[Tuple[int, bytes]]):
            off = s
            while off < e:
                sig = bytes(pl.buf[off : off + 4])
                if sig == b"GRUP":
                    _, gsz, lbl, gt, _, _ = esm._GRP.unpack_from(pl.buf, off)
                    yield from walk(off + 24, off + gsz, path + [(gt, lbl)])
                    off += gsz
                else:
                    sz = struct.unpack_from("<I", pl.buf, off + 4)[0]
                    yield esm.Record.parse(pl.buf, off), path
                    off += 24 + sz

        yield from walk(24 + tes4_sz, len(pl.buf), [])


@unittest.skipUnless(HAS_DOTNET, ".NET SDK not installed")
class TestActOneEnemiesAndCtdaDotnet(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        prebuilt = os.environ.get("ACTONE_DLL", "")
        if prebuilt and os.path.isfile(prebuilt):
            cls.dll = Path(prebuilt)
            cls._tmp = None
            return
        cls._tmp = tempfile.TemporaryDirectory(prefix="fo4sf-actone-en-build-")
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
            "-c",
            "Release",
            f"-p:BaseIntermediateOutputPath={obj_dir}{os.sep}",
            "-p:UseSharedCompilation=false",
            "-o",
            str(bin_dir),
            "/nr:false",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"dotnet build ActOne failed:\n{res.stdout}\n{res.stderr}")
        cls.dll = bin_dir / "ActOne.dll"
        if not cls.dll.is_file():
            raise RuntimeError(f"Missing built assembly: {cls.dll}")

    def _run_actone(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["dotnet", "exec", str(self.dll), *args], capture_output=True, text=True)

    def _make_seed_masters(self, td: Path) -> Tuple[Path, Path, Path, Path, Path]:
        """Run ActOne --selftest into td/seed to reuse its valid synthetic masters & specs."""
        seed = td / "seed"
        r = self._run_actone("--selftest", "--work-dir", str(seed))
        self.assertEqual(r.returncode, 0, msg=r.stdout + r.stderr)
        return (
            seed / "SynthSF.esm",
            seed / "SynthCore.esm",
            seed / "SynthPort.esm",
            seed / "interiors.json",
            seed / "quest.json",
        )

    def test_out_of_tree_build_leaves_zero_in_tree_bin_obj(self) -> None:
        self.assertFalse((ACTONE_PROJECT / "bin").exists(), "In-tree bin/ created under dotnet/ActOne")
        self.assertFalse((ACTONE_PROJECT / "obj").exists(), "In-tree obj/ created under dotnet/ActOne")

    def test_interior_actors_ctdas_or_flag_and_double_build_determinism(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_actone_en_ctda_") as td_s:
            td = Path(td_s)
            sf_esm, core_esm, b10_esm, i_spec_p, q_spec_p = self._make_seed_masters(td)

            i_spec = json.loads(i_spec_p.read_text(encoding="utf-8"))
            q_spec = json.loads(q_spec_p.read_text(encoding="utf-8"))

            # Extend synthetic interior_actors with persistent + temporary + StartsDead + XESP opposite-state
            cell0 = i_spec["cells"][0]
            cell0["interior_actors"] = [
                {
                    "new_local_id": "0x027100",
                    "edid": "SynthBossLead",
                    "npc_local_id": "0x027010",
                    "persistent": False,
                    "disabled": False,
                    "starts_dead": False,
                    "level_mod": 2,
                    "pos": [3.5, 4.5, 0.0],
                    "rot": [0.0, 0.0, 1.25],
                    "enable_parent": {"parent_kind": "own", "parent_local_id": "0x027080", "flags": 0},
                },
                {
                    "new_local_id": "0x027101",
                    "edid": "SynthBossReset",
                    "npc_local_id": "0x027010",
                    "persistent": False,
                    "disabled": False,
                    "starts_dead": False,
                    "level_mod": 2,
                    "pos": [4.0, 4.5, 0.0],
                    "rot": [0.0, 0.0, 0.0],
                    "enable_parent": {"parent_kind": "own", "parent_local_id": "0x027080", "flags": 1},
                },
                {
                    "new_local_id": "0x027102",
                    "edid": "SynthPersistentPatrol",
                    "npc_local_id": "0x027010",
                    "persistent": True,
                    "disabled": False,
                    "starts_dead": False,
                    "level_mod": 1,
                    "pos": [1.0, -2.0, 0.0],
                    "rot": [0.0, 0.0, 3.0],
                },
                {
                    "new_local_id": "0x027103",
                    "edid": "SynthDeadHuman",
                    "npc_local_id": "0x027010",
                    "persistent": False,
                    "disabled": False,
                    "starts_dead": True,
                    "pos": [-2.5, 1.5, 0.0],
                    "rot": [0.5, 0.0, 1.0],
                },
            ]

            # Add multi-condition Stage 100 log entries testing GetStageDone + GetGlobalValue + OR-flag 0x01 + operators
            q_spec["quest"]["stages"][1]["log_entries"] = [
                {
                    "flags": 0,
                    "text": "Branch A",
                    "conditions": [
                        {"function": "GetStageDone", "stage": 10, "operator": "==", "value": 1.0, "or": False},
                        {"function": "GetGlobalValue", "global_kind": "own", "global_local_id": "0x010090", "operator": "==", "value": 1.0, "or": True},
                        {"function": "GetGlobalValue", "global_kind": "own", "global_local_id": "0x010001", "operator": ">=", "value": 0.0, "or": False},
                    ],
                },
                {
                    "flags": 1,
                    "text": "Branch B",
                    "conditions": [
                        {"function": "GetStageDone", "quest_kind": "own", "quest_local_id": "0x010002", "stage": 10, "operator": "!=", "value": 0.0, "or": False},
                    ],
                },
            ]

            i_spec_out = td / "i_spec.json"
            q_spec_out = td / "q_spec.json"
            i_spec_out.write_text(json.dumps(i_spec, indent=2), encoding="utf-8")
            q_spec_out.write_text(json.dumps(q_spec, indent=2), encoding="utf-8")

            out1 = td / "Build1.esm"
            out2 = td / "Build2.esm"
            fids = td / "formids.json"
            for out_p in (out1, out2):
                res = self._run_actone(
                    "build",
                    "--starfield", str(sf_esm),
                    "--core", str(core_esm),
                    "--b10-port", str(b10_esm),
                    "--interiors-spec", str(i_spec_out),
                    "--quest-spec", str(q_spec_out),
                    "--out", str(out_p),
                    "--formids", str(fids),
                )
                self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
                summary = json.loads(res.stdout)
                self.assertEqual(summary["InteriorActorCount"], 4)
                self.assertEqual(summary["QuestLogConditionCount"], 4)

            # Double-build byte-identical determinism check
            self.assertEqual(out1.read_bytes(), out2.read_bytes(), "Double-build outputs must be byte-identical")

            # Inspect binary ESM directly via fo4sf.planet.esm
            achrs_in_cell: Dict[int, Tuple[esm.Record, bool]] = {}
            qust_rec = None
            globs: Dict[int, Tuple[str, float]] = {}
            facts: Dict[int, esm.Record] = {}
            npcs: Dict[int, esm.Record] = {}
            with esm.Plugin(str(out1)) as pl:
                masters = [esm.zstring(d) for s, d in pl.header.subs if s == b"MAST"]
                self.assertEqual(masters, ["SynthSF.esm", "SynthCore.esm"])

            for rec, path in _walk_records(out1):
                if rec.sig == b"QUST":
                    qust_rec = rec
                elif rec.sig == b"GLOB":
                    fltv = rec.get(b"FLTV")
                    globs[rec.formid] = (rec.edid, struct.unpack_from("<f", fltv, 0)[0] if fltv else -999.0)
                elif rec.sig == b"FACT":
                    facts[rec.formid] = rec
                elif rec.sig == b"NPC_":
                    npcs[rec.formid] = rec
                elif rec.sig == b"ACHR":
                    for gt, lbl in path:
                        if gt == 6 and struct.unpack("<I", lbl)[0] == 0x02020001:
                            is_pers = any(pgt == 8 for pgt, _ in path)
                            achrs_in_cell[rec.formid] = (rec, is_pers)
                            break

            # Verify NPC_ PRPS properties updated and stale donor SHRT/LNAM cleared
            self.assertIn(0x02027010, npcs)
            npc0 = npcs[0x02027010]
            self.assertIsNone(npc0.get(b"SHRT"), "Stale donor SHRT must be cleared when full_name is set")
            self.assertIsNone(npc0.get(b"LNAM"), "Stale donor LNAM must be cleared when full_name is set")
            prps = npc0.get(b"PRPS") or b""
            prps_map = {
                struct.unpack_from("<I", prps, off)[0]: struct.unpack_from("<f", prps, off + 4)[0]
                for off in range(0, len(prps) - 11, 12)
            }
            self.assertAlmostEqual(prps_map.get(0x00000810, -1.0), 65.0, places=4)
            self.assertAlmostEqual(prps_map.get(0x00000811, -1.0), 1.0, places=4)

            # Verify 4 interior ACHRs + flags + XESP
            self.assertEqual(set(achrs_in_cell.keys()), {0x02027100, 0x02027101, 0x02027102, 0x02027103})
            lead_rec, lead_pers = achrs_in_cell[0x02027100]
            reset_rec, reset_pers = achrs_in_cell[0x02027101]
            patrol_rec, patrol_pers = achrs_in_cell[0x02027102]
            dead_rec, dead_pers = achrs_in_cell[0x02027103]

            self.assertFalse(lead_pers)
            self.assertFalse(reset_pers)
            self.assertTrue(patrol_pers)
            self.assertTrue(bool(patrol_rec.flags & 0x400))
            self.assertFalse(dead_pers)
            self.assertTrue(bool(dead_rec.flags & 0x200))

            lead_xesp = struct.unpack_from("<II", lead_rec.get(b"XESP"), 0)
            reset_xesp = struct.unpack_from("<II", reset_rec.get(b"XESP"), 0)
            self.assertEqual(lead_xesp, (0x02027080, 0))
            self.assertEqual((reset_xesp[0], reset_xesp[1] & 0x1), (0x02027080, 1))

            # Verify FACT Enemy relation to PlayerFaction (0x0001C21C)
            self.assertIn(0x02027001, facts)
            xnam_pairs = [
                (struct.unpack_from("<I", d, 0)[0], struct.unpack_from("<i", d, 8)[0])
                for s, d in facts[0x02027001].subs
                if s == b"XNAM" and len(d) >= 12
            ]
            self.assertIn((0x0001C21C, 1), xnam_pairs)  # Enemy = 1

            # Verify GLOB SynthIntroFlag == 0.0
            self.assertEqual(globs[0x02010090], ("SynthIntroFlag", 0.0))

            # Verify all 4 raw 32-byte CTDA subrecords on QUST Stage 100
            self.assertIsNotNone(qust_rec)
            ctdas = []
            cur_st = None
            log_idx = -1
            for s, d in qust_rec.subs:
                if s == b"INDX":
                    cur_st = struct.unpack_from("<H", d, 0)[0]
                    log_idx = -1
                elif s == b"QSDT":
                    log_idx += 1
                elif s == b"CTDA" and cur_st == 100:
                    self.assertEqual(len(d), 32)
                    op = d[0]
                    val = struct.unpack_from("<f", d, 4)[0]
                    fn = struct.unpack_from("<H", d, 8)[0]
                    p1, p2 = struct.unpack_from("<II", d, 12)
                    ctdas.append((log_idx, op, val, fn, p1, p2))

            self.assertEqual(len(ctdas), 4)
            # Log 0 CTDA 0: GetStageDone(self=0x02010002, 10) == 1.0, AND (op=0x00)
            self.assertEqual(ctdas[0], (0, 0x00, 1.0, 59, 0x02010002, 10))
            # Log 0 CTDA 1: GetGlobalValue(0x02010090) == 1.0, OR (op=0x01)
            self.assertEqual(ctdas[1], (0, 0x01, 1.0, 74, 0x02010090, 0))
            # Log 0 CTDA 2: GetGlobalValue(0x02010001) >= 0.0, AND (op=0x60: GreaterThanOrEqualTo=3<<5)
            self.assertEqual(ctdas[2], (0, 0x60, 0.0, 74, 0x02010001, 0))
            # Log 1 CTDA 0: GetStageDone(0x02010002, 10) != 0.0, AND (op=0x20: NotEqualTo=1<<5)
            self.assertEqual(ctdas[3], (1, 0x20, 0.0, 59, 0x02010002, 10))

    def test_refuses_non_human_actor_template_fl11(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_actone_fl11_refuse_") as td_s:
            td = Path(td_s)
            sf_esm, core_esm, b10_esm, i_spec_p, q_spec_p = self._make_seed_masters(td)

            # Mutate the existing SynthSF.esm NPC_ 0x0001169C RNAM to a non-human race 0x00099999
            bad_dir = td / "bad_sf"
            bad_dir.mkdir()
            sf_bad = bad_dir / "SynthSF.esm"
            hits = parity_run.mutate_esm_records(
                sf_esm,
                sf_bad,
                [(b"NPC_", lambda r: r.formid == 0x0001169C, parity_run._mut_set_creature_race)],
            )
            self.assertEqual(hits, [1])

            res = self._run_actone(
                "build",
                "--starfield", str(sf_bad),
                "--core", str(core_esm),
                "--b10-port", str(b10_esm),
                "--interiors-spec", str(i_spec_p),
                "--quest-spec", str(q_spec_p),
                "--out", str(td / "OutBad.esm"),
            )
            self.assertEqual(res.returncode, 1, msg=res.stdout + res.stderr)
            self.assertIn("non-human", res.stderr.lower())

    def test_refuses_unknown_npc_in_interior_actors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_actone_unk_npc_") as td_s:
            td = Path(td_s)
            sf_esm, core_esm, b10_esm, i_spec_p, q_spec_p = self._make_seed_masters(td)
            i_spec = json.loads(i_spec_p.read_text(encoding="utf-8"))
            i_spec["cells"][0]["interior_actors"][0]["npc_local_id"] = "0x029999"
            i_spec_bad = td / "i_spec_unk.json"
            i_spec_bad.write_text(json.dumps(i_spec), encoding="utf-8")
            res = self._run_actone(
                "build",
                "--starfield", str(sf_esm),
                "--core", str(core_esm),
                "--b10-port", str(b10_esm),
                "--interiors-spec", str(i_spec_bad),
                "--quest-spec", str(q_spec_p),
                "--out", str(td / "OutUnk.esm"),
            )
            self.assertEqual(res.returncode, 1, msg=res.stdout + res.stderr)
            self.assertIn("unknown", res.stderr.lower())

    def test_refuses_unknown_own_enable_parent_and_quest_ctda(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_actone_dangling_") as td_s:
            td = Path(td_s)
            sf_esm, core_esm, b10_esm, i_spec_p, q_spec_p = self._make_seed_masters(td)

            # 1. Unknown own enable_parent REFR must be refused
            i_spec = json.loads(i_spec_p.read_text(encoding="utf-8"))
            i_spec["cells"][0]["interior_actors"][0]["enable_parent"]["parent_local_id"] = "0x029999"
            i_bad = td / "i_bad_ep.json"
            i_bad.write_text(json.dumps(i_spec), encoding="utf-8")
            r1 = self._run_actone(
                "build",
                "--starfield", str(sf_esm),
                "--core", str(core_esm),
                "--b10-port", str(b10_esm),
                "--interiors-spec", str(i_bad),
                "--quest-spec", str(q_spec_p),
                "--out", str(td / "OutBadEp.esm"),
            )
            self.assertEqual(r1.returncode, 1, msg=r1.stdout + r1.stderr)
            self.assertIn("enable_parent", r1.stderr.lower())

            # 2. Unknown own QUST in GetStageDone CTDA must be refused
            q_spec = json.loads(q_spec_p.read_text(encoding="utf-8"))
            q_spec["quest"]["stages"][1]["log_entries"][0]["conditions"][0]["quest_kind"] = "own"
            q_spec["quest"]["stages"][1]["log_entries"][0]["conditions"][0]["quest_local_id"] = "0x019999"
            q_bad = td / "q_bad_qust.json"
            q_bad.write_text(json.dumps(q_spec), encoding="utf-8")
            r2 = self._run_actone(
                "build",
                "--starfield", str(sf_esm),
                "--core", str(core_esm),
                "--b10-port", str(b10_esm),
                "--interiors-spec", str(i_spec_p),
                "--quest-spec", str(q_bad),
                "--out", str(td / "OutBadQust.esm"),
            )
            self.assertEqual(r2.returncode, 1, msg=r2.stdout + r2.stderr)
            self.assertIn("unknown own qust", r2.stderr.lower())


class TestParityRunInteriorActors(unittest.TestCase):
    def test_parity_run_accepts_valid_interior_actors_and_rejects_defects(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_prun_int_act_") as td_s:
            root = Path(td_s)
            cfg = parity_run.build_synthetic_suite(root)
            assert cfg.source_esm and cfg.actone_esm and cfg.interiors_spec

            # Append a matching synthetic source ACHR 0x00010090 at (210, 280, 0) u = (3.0, 4.0, 0.0) m into SynthSource.esm
            src_achr = _pack_rec(
                b"ACHR",
                0x00010090,
                0,
                [(b"NAME", struct.pack("<I", 0x00010009)), (b"DATA", struct.pack("<6f", 210.0, 280.0, 0.0, 0.0, 0.0, 1.0))],
                ver=131,
            )
            # Inject into CELL 0x00010001 temporary subgroup of SynthSource.esm via simple appended cell child block?
            # Easier: append an interior CELL GRUP block with the ACHR so _read_source_achr_positions finds it!
            src_extra = _pack_grup(
                b"CELL",
                0,
                _pack_grup(struct.pack("<I", 0x00010001), 6, _pack_grup(struct.pack("<I", 0x00010001), 9, src_achr)),
            )
            cfg.source_esm.write_bytes(cfg.source_esm.read_bytes() + src_extra)

            # Inject matching placed ACHR 0x02027100 inside CELL 0x02020001 Temporary GRUP of SynthActOne.esm
            buf = cfg.actone_esm.read_bytes()
            tes4_sz = struct.unpack_from("<I", buf, 4)[0]
            act_achr = _pack_rec(
                b"ACHR",
                0x02027100,
                0,
                [
                    (b"EDID", b"SynthIntRaider\x00"),
                    (b"NAME", struct.pack("<I", 0x02010020)),
                    (b"DATA", struct.pack("<6f", 3.0, 4.0, 0.0, 0.0, 0.0, 1.0)),
                ],
            )

            def inject_temp_achr(s: int, e: int) -> bytes:
                out = bytearray()
                off = s
                while off < e:
                    sig = buf[off : off + 4]
                    if sig == b"GRUP":
                        _, gsz, lbl, gt, ts, unk = esm._GRP.unpack_from(buf, off)
                        child = inject_temp_achr(off + 24, off + gsz)
                        if gt == 9 and struct.unpack("<I", lbl)[0] == 0x02020001:
                            child = child + act_achr
                        out.extend(b"GRUP" + struct.pack("<I", 24 + len(child)) + lbl + struct.pack("<iII", gt, ts, unk) + child)
                        off += gsz
                    else:
                        sz = struct.unpack_from("<I", buf, off + 4)[0]
                        out.extend(buf[off : off + 24 + sz])
                        off += 24 + sz
                return bytes(out)

            act_with_actor = root / "SynthActOne_WithActor.esm"
            act_with_actor.write_bytes(buf[: 24 + tes4_sz] + inject_temp_achr(24 + tes4_sz, len(buf)))

            spec_doc = json.loads(cfg.interiors_spec.read_text(encoding="utf-8"))
            spec_doc["cells"][0]["interior_actors"] = [
                {
                    "new_local_id": "0x027100",
                    "fo4_formid": "0x00010090",
                    "edid": "SynthIntRaider",
                    "npc_local_id": "0x010020",
                    "persistent": False,
                    "pos": [3.0, 4.0, 0.0],
                    "rot": [0.0, 0.0, 1.0],
                }
            ]
            spec_with_actor = root / "spec_with_actor.json"
            spec_with_actor.write_text(json.dumps(spec_doc, indent=2), encoding="utf-8")

            # 1. Valid interior actor MUST PASS
            rows_ok = parity_run.run_all_checks(
                parity_run._clone_cfg(cfg, actone_esm=act_with_actor, interiors_spec=spec_with_actor)
            )
            ok1, _t, _g, b1, s1 = parity_run.evaluate_rows(rows_ok)
            self.assertTrue(ok1, msg="\n".join(parity_run.format_report(rows_ok)[1]))
            self.assertEqual((b1, s1), (0, 0))
            pos_row = next(r for r in rows_ok if r.row_id == "actone.positions")
            self.assertEqual(pos_row.metrics.get("interior_actors"), 1)

            # 2. Moved interior actor (+0.05 m) MUST FAIL actone.positions
            moved_esm = root / "SynthActOne_MovedActor.esm"
            hits = parity_run.mutate_esm_records(
                act_with_actor,
                moved_esm,
                [(b"ACHR", lambda r: r.formid == 0x02027100, parity_run._mut_shift_ref_x)],
            )
            self.assertEqual(hits, [1])
            rows_bad = parity_run.run_all_checks(
                parity_run._clone_cfg(cfg, actone_esm=moved_esm, interiors_spec=spec_with_actor)
            )
            ok2, _t, _g, b2, s2 = parity_run.evaluate_rows(rows_bad)
            self.assertFalse(ok2)
            self.assertEqual((b2, s2), (1, 0))
            self.assertEqual([r.row_id for r in rows_bad if not r.effective_ok], ["actone.positions"])

            # 3. Missing StartsDead 0x200 flag when spec requires starts_dead=True MUST FAIL actone.positions
            spec_dead = json.loads(spec_with_actor.read_text(encoding="utf-8"))
            spec_dead["cells"][0]["interior_actors"][0]["starts_dead"] = True
            spec_dead_p = root / "spec_starts_dead.json"
            spec_dead_p.write_text(json.dumps(spec_dead, indent=2), encoding="utf-8")
            rows_dead = parity_run.run_all_checks(
                parity_run._clone_cfg(cfg, actone_esm=act_with_actor, interiors_spec=spec_dead_p)
            )
            ok3, _t, _g, b3, s3 = parity_run.evaluate_rows(rows_dead)
            self.assertFalse(ok3, "Missing StartsDead 0x200 flag must fail actone.positions")
            self.assertEqual((b3, s3), (1, 0))
            self.assertEqual([r.row_id for r in rows_dead if not r.effective_ok], ["actone.positions"])

            # 4. Dropped REFR while interior ACHR remains intact MUST FAIL (suppression must NOT mask REFR drop)
            dropped_refr_esm = root / "SynthActOne_DroppedRefr.esm"
            buf_w = act_with_actor.read_bytes()
            tes4_w = struct.unpack_from("<I", buf_w, 4)[0]

            def drop_first_temp_refr(s: int, e: int) -> Tuple[bytes, int]:
                out = bytearray()
                off = s
                dropped = 0
                while off < e:
                    sig = buf_w[off : off + 4]
                    if sig == b"GRUP":
                        _, gsz, lbl, gt, ts, unk = esm._GRP.unpack_from(buf_w, off)
                        ch, dc = drop_first_temp_refr(off + 24, off + gsz)
                        dropped += dc
                        out.extend(b"GRUP" + struct.pack("<I", 24 + len(ch)) + lbl + struct.pack("<iII", gt, ts, unk) + ch)
                        off += gsz
                    else:
                        sz = struct.unpack_from("<I", buf_w, off + 4)[0]
                        if sig == b"REFR" and struct.unpack_from("<I", buf_w, off + 12)[0] == 0x02021000:
                            dropped += 1
                        else:
                            out.extend(buf_w[off : off + 24 + sz])
                        off += 24 + sz
                return bytes(out), dropped

            body_d, dcnt = drop_first_temp_refr(24 + tes4_w, len(buf_w))
            self.assertEqual(dcnt, 1)
            dropped_refr_esm.write_bytes(buf_w[: 24 + tes4_w] + body_d)
            rows_drop = parity_run.run_all_checks(
                parity_run._clone_cfg(cfg, actone_esm=dropped_refr_esm, interiors_spec=spec_with_actor)
            )
            ok4, _t, _g, b4, s4 = parity_run.evaluate_rows(rows_drop)
            self.assertFalse(ok4, "Dropped REFR with intact interior ACHR must fail actone.positions")
            self.assertIn("actone.positions", [r.row_id for r in rows_drop if not r.effective_ok])


if __name__ == "__main__":
    unittest.main()
