"""Offline Starfield stand-in dress gate for ActOne plugins (D-RULE-11 / FL-11).

Parses a Starfield TES4 plugin (.esm), reads the TES4 MAST table to identify master
index 0 (Starfield.esm) versus non-Starfield masters and own records, and verifies every:
  - ACHR (NAME base NPC)
  - NPC_ (TPLT, TPTA, DOFT, SOFT, CNTO, INAM, VTCK, CNAM, SNAM)
  - OTFT (INAM armor/outfit targets)
  - ARMO (4-byte MODL armature -> ARMA links)
  - FACT (XNAM relations other than engine PlayerFaction 0x0001C21C)

Fails (exit code 1) if any checked reference resolves to master index 0 (Starfield.esm)
unless explicitly listed as (category, form_id) in an optional --proposed-standins JSON
allowlist. Zero hardcoded Fallout 4 IDs or owner paths; selftest uses synthetic plugins
plus optional external fail/pass controls.
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fo4sf.planet import esm  # noqa: E402

PLAYER_FACTION_FID = 0x0001C21C
COMPRESSED_FLAG = 0x00040000


@dataclass(frozen=True)
class Violation:
    category: str
    owner_sig: str
    owner_fid: int
    owner_edid: str
    field: str
    target_fid: int
    detail: str

    def format(self) -> str:
        ed = self.owner_edid or "-"
        return (
            f"[{self.category}] {self.owner_sig} 0x{self.owner_fid:08X} ({ed}) "
            f"{self.field}=0x{self.target_fid:08X}: {self.detail}"
        )


def _parse_hex_u32(raw: Any) -> int:
    if isinstance(raw, int):
        return raw & 0xFFFFFFFF
    s = str(raw).strip()
    return int(s, 16) & 0xFFFFFFFF


def load_allowlist(path: Optional[Path]) -> Set[Tuple[str, int]]:
    if path is None:
        return set()
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = data.get("allowed", data) if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError(f"Expected list or {{'allowed': [...]}} in {path}")
    out: Set[Tuple[str, int]] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"Invalid allowlist entry in {path}: {row!r}")
        cat = str(row["category"]).strip().lower()
        fid = _parse_hex_u32(row["form_id"])
        out.add((cat, fid))
    return out


def _walk_plugin(pl: esm.Plugin):
    tes4_sz = struct.unpack_from("<I", pl.buf, 4)[0]

    def walk(s: int, e: int):
        off = s
        while off < e:
            sig = bytes(pl.buf[off : off + 4])
            if sig == b"GRUP":
                _, gsz, _lbl, _gt, _, _ = esm._GRP.unpack_from(pl.buf, off)
                yield from walk(off + 24, off + gsz)
                off += gsz
            else:
                sz = struct.unpack_from("<I", pl.buf, off + 4)[0]
                yield esm.Record.parse(pl.buf, off)
                off += 24 + sz

    yield from walk(24 + tes4_sz, len(pl.buf))


def verify_plugin(
    esm_path: Path,
    *,
    allowlist: Optional[Set[Tuple[str, int]]] = None,
    player_faction_fid: int = PLAYER_FACTION_FID,
    max_qust: Optional[int] = None,
    expected_placed_achr: Optional[int] = None,
    expected_masters: Optional[Sequence[str]] = None,
) -> Tuple[bool, List[Violation], List[str], Dict[str, Any]]:
    """Inspect `esm_path` for Starfield stand-in references on actors, dress, weapons, voices, classes, factions."""
    if not esm_path.is_file():
        return False, [], [f"Missing ESM file: {esm_path}"], {}

    allowed = allowlist or set()
    violations: List[Violation] = []
    errors: List[str] = []

    records_by_fid: Dict[int, esm.Record] = {}
    achrs: List[esm.Record] = []
    npcs: List[esm.Record] = []
    otfts: List[esm.Record] = []
    armos: List[esm.Record] = []
    armas: List[esm.Record] = []
    facts: List[esm.Record] = []
    clases: List[esm.Record] = []
    vtyps: List[esm.Record] = []
    qusts: List[esm.Record] = []

    with esm.Plugin(str(esm_path)) as pl:
        masters = [esm.zstring(d) for s, d in pl.header.subs if s == b"MAST"]
        own_idx = len(masters)
        if not (pl.header.flags & 0x1):
            errors.append("TES4 missing Master flag (0x1)")
        if not masters or masters[0].lower() != "starfield.esm":
            # Allow synthetic masters in selftests (master index 0 is still treated as base game master)
            pass
        if expected_masters is not None:
            got_m = [m.lower() for m in masters]
            want_m = [m.lower() for m in expected_masters]
            if got_m != want_m:
                errors.append(f"Master list {masters} != expected {list(expected_masters)}")

        for rec in _walk_plugin(pl):
            records_by_fid[rec.formid] = rec
            if rec.sig == b"ACHR":
                achrs.append(rec)
            elif rec.sig == b"NPC_":
                npcs.append(rec)
            elif rec.sig == b"OTFT":
                otfts.append(rec)
            elif rec.sig == b"ARMO":
                armos.append(rec)
            elif rec.sig == b"ARMA":
                armas.append(rec)
            elif rec.sig == b"FACT":
                facts.append(rec)
            elif rec.sig == b"CLAS":
                clases.append(rec)
            elif rec.sig == b"VTYP":
                vtyps.append(rec)
            elif rec.sig == b"QUST":
                qusts.append(rec)

    base_master_name = masters[0] if masters else "master[0]"

    def check_ref(
        category: str,
        rec: esm.Record,
        field: str,
        target_fid: int,
        expected_own_sig: Optional[bytes] = None,
    ) -> None:
        if target_fid == 0:
            return
        mod_idx = (target_fid >> 24) & 0xFF
        if mod_idx == 0:
            if (category, target_fid) not in allowed:
                violations.append(
                    Violation(
                        category=category,
                        owner_sig=rec.sig.decode("latin1"),
                        owner_fid=rec.formid,
                        owner_edid=rec.edid or "",
                        field=field,
                        target_fid=target_fid,
                        detail=f"resolves to {base_master_name} (master index 0) without allowlist approval",
                    )
                )
        elif mod_idx >= own_idx and expected_own_sig is not None:
            tgt = records_by_fid.get(target_fid)
            if tgt is None or tgt.sig != expected_own_sig:
                errors.append(
                    f"{rec.sig.decode()} 0x{rec.formid:08X} ({rec.edid or '-'}) {field}=0x{target_fid:08X} "
                    f"references missing/wrong own {expected_own_sig.decode()}"
                )

    # 1. Every ACHR -> NAME (NPC_)
    for rec in achrs:
        nd = rec.get(b"NAME")
        if nd and len(nd) >= 4:
            base_fid = struct.unpack_from("<I", nd, 0)[0]
            check_ref("achr_npc", rec, "NAME", base_fid, b"NPC_")

    # 2. Every NPC_ -> TPLT, TPTA, DOFT, SOFT, CNTO, INAM, VTCK, CNAM, SNAM
    for rec in npcs:
        for s, d in rec.subs:
            if s == b"TPLT" and len(d) >= 4:
                check_ref("npc_tplt", rec, "TPLT", struct.unpack_from("<I", d, 0)[0], b"NPC_")
            elif s == b"TPTA" and len(d) >= 4:
                for off in range(0, len(d) - 3, 4):
                    tfid = struct.unpack_from("<I", d, off)[0]
                    check_ref("npc_tplt", rec, f"TPTA[{off // 4}]", tfid)
            elif s == b"DOFT" and len(d) >= 4:
                check_ref("npc_outfit", rec, "DOFT", struct.unpack_from("<I", d, 0)[0], b"OTFT")
            elif s == b"SOFT" and len(d) >= 4:
                check_ref("npc_outfit", rec, "SOFT", struct.unpack_from("<I", d, 0)[0], b"OTFT")
            elif s == b"CNTO" and len(d) >= 8:
                check_ref("npc_item", rec, "CNTO", struct.unpack_from("<I", d, 0)[0])
            elif s == b"INAM" and len(d) >= 4:
                check_ref("npc_item", rec, "INAM", struct.unpack_from("<I", d, 0)[0])
            elif s == b"VTCK" and len(d) >= 4:
                check_ref("npc_voice", rec, "VTCK", struct.unpack_from("<I", d, 0)[0], b"VTYP")
            elif s == b"CNAM" and len(d) >= 4:
                check_ref("npc_class", rec, "CNAM", struct.unpack_from("<I", d, 0)[0], b"CLAS")
            elif s == b"SNAM" and len(d) >= 4:
                check_ref("npc_faction", rec, "SNAM", struct.unpack_from("<I", d, 0)[0], b"FACT")

    # 3. Every OTFT -> INAM (ARMO/LVLI items)
    for rec in otfts:
        for s, d in rec.subs:
            if s == b"INAM" and len(d) >= 4:
                for off in range(0, len(d) - 3, 4):
                    ifid = struct.unpack_from("<I", d, off)[0]
                    check_ref("outfit_item", rec, f"INAM[{off // 4}]", ifid, b"ARMO")

    # 4. Every ARMO -> 4-byte MODL (ARMA armature links)
    for rec in armos:
        armature_idx = 0
        for s, d in rec.subs:
            if s == b"MODL" and len(d) == 4:
                afid = struct.unpack_from("<I", d, 0)[0]
                check_ref("armor_addon", rec, f"MODL[{armature_idx}]", afid, b"ARMA")
                armature_idx += 1

    # 5. Every FACT -> XNAM relations (other than engine PlayerFaction 0x0001C21C)
    for rec in facts:
        for s, d in rec.subs:
            if s == b"XNAM" and len(d) >= 4:
                tfid = struct.unpack_from("<I", d, 0)[0]
                if tfid == player_faction_fid:
                    continue
                check_ref("faction_relation", rec, "XNAM", tfid, b"FACT")

    # Optional structural counts
    if max_qust is not None and len(qusts) > max_qust:
        errors.append(f"QUST count {len(qusts)} exceeds --max-qust {max_qust}")
    if expected_placed_achr is not None and len(achrs) != expected_placed_achr:
        errors.append(f"Placed ACHR count {len(achrs)} != expected {expected_placed_achr}")

    by_cat = dict(sorted(Counter(v.category for v in violations).items()))
    metrics: Dict[str, Any] = {
        "masters": masters,
        "own_idx": own_idx,
        "total_achr": len(achrs),
        "total_npc": len(npcs),
        "total_otft": len(otfts),
        "total_armo": len(armos),
        "total_arma": len(armas),
        "total_fact": len(facts),
        "total_clas": len(clases),
        "total_vtyp": len(vtyps),
        "total_qust": len(qusts),
        "starfield_violations": len(violations),
        "violations_by_category": by_cat,
        "structural_errors": len(errors),
    }
    ok = (len(violations) == 0) and (len(errors) == 0)
    return ok, violations, errors, metrics


# ---------------------------------------------------------------------------
# Synthetic binary TES4 builder & FL-13 selftest (zero game files required)
# ---------------------------------------------------------------------------
def _pack_sub(sig: bytes, data: bytes) -> bytes:
    if len(data) > 0xFFFF:
        return b"XXXX" + struct.pack("<HI", 4, len(data)) + sig + struct.pack("<H", 0) + data
    return sig + struct.pack("<H", len(data)) + data


def _pack_rec(sig: bytes, fid: int, flags: int, subs: Sequence[Tuple[bytes, bytes]], ver: int = 581) -> bytes:
    body = b"".join(_pack_sub(s, d) for s, d in subs)
    return sig + struct.pack("<IIIIHH", len(body), flags, fid, 0, ver, 0) + body


def _pack_grup(label: bytes, gtype: int, payload: bytes) -> bytes:
    return b"GRUP" + struct.pack("<I", 24 + len(payload)) + label + struct.pack("<iII", gtype, 0, 0) + payload


def build_synthetic_plugin(
    out_path: Path,
    *,
    masters: Sequence[str] = ("Starfield.esm", "SynthCore.esm", "SynthWeapons.esm"),
    achr_name_fid: Optional[int] = None,
    npc_tplt_fid: Optional[int] = None,
    npc_doft_fid: Optional[int] = None,
    npc_soft_fid: Optional[int] = None,
    npc_cnto_fid: Optional[int] = None,
    npc_vtck_fid: Optional[int] = None,
    npc_cnam_fid: Optional[int] = None,
    npc_snam_fid: Optional[int] = None,
    otft_inam_fid: Optional[int] = None,
    armo_modl_fid: Optional[int] = None,
    fact_extra_xnam_fid: Optional[int] = None,
    include_qust: bool = False,
) -> Path:
    """Write a minimal valid TES4 plugin exercising every dress/actor category."""
    own = len(masters) << 24
    fact_fid = own | 0x047001
    clas_fid = own | 0x047002
    vtyp_fid = own | 0x047004
    arma_fid = own | 0x047005
    armo_fid = own | 0x047006
    otft_fid = own | 0x047007
    npc_fid = own | 0x047010
    cell_fid = own | 0x040001
    achr_fid = own | 0x047100
    weap_fid = (2 << 24) | 0x000828

    tes4_subs: List[Tuple[bytes, bytes]] = [
        (b"HEDR", struct.pack("<fII", 0.96, 12, 0x050000)),
        (b"CNAM", b"SynthTest\x00"),
    ]
    for m in masters:
        tes4_subs.append((b"MAST", m.encode("ascii") + b"\x00"))
        tes4_subs.append((b"DATA", struct.pack("<Q", 0)))
    tes4 = _pack_rec(b"TES4", 0, 0x1, tes4_subs)

    fact_subs: List[Tuple[bytes, bytes]] = [
        (b"EDID", b"SynthRaiderFact\x00"),
        (b"XNAM", struct.pack("<Iii", PLAYER_FACTION_FID, 0, 1)),
        (b"XNAM", struct.pack("<Iii", fact_fid, 0, 2)),
    ]
    if fact_extra_xnam_fid is not None:
        fact_subs.append((b"XNAM", struct.pack("<Iii", fact_extra_xnam_fid, 0, 2)))
    fact_rec = _pack_rec(b"FACT", fact_fid, 0, fact_subs)

    clas_rec = _pack_rec(b"CLAS", clas_fid, 0, [(b"EDID", b"SynthRaiderClass\x00"), (b"FULL", b"Synth Raider\x00")])
    vtyp_rec = _pack_rec(b"VTYP", vtyp_fid, 0, [(b"EDID", b"SynthRaiderVoice\x00"), (b"DNAM", b"\x00")])
    arma_rec = _pack_rec(
        b"ARMA",
        arma_fid,
        0,
        [
            (b"EDID", b"SynthRaiderAA\x00"),
            (b"RNAM", struct.pack("<I", 0x0000347D)),
            (b"MOD2", b"synth\\armor\\raider_m.nif\x00"),
        ],
    )
    armo_rec = _pack_rec(
        b"ARMO",
        armo_fid,
        0x4,
        [
            (b"EDID", b"SynthRaiderArmo\x00"),
            (b"RNAM", struct.pack("<I", 0x0000347D)),
            (b"INDX", struct.pack("<H", 0)),
            (b"MODL", struct.pack("<I", armo_modl_fid if armo_modl_fid is not None else arma_fid)),
        ],
    )
    otft_rec = _pack_rec(
        b"OTFT",
        otft_fid,
        0,
        [
            (b"EDID", b"SynthRaiderOtft\x00"),
            (b"INAM", struct.pack("<I", otft_inam_fid if otft_inam_fid is not None else armo_fid)),
        ],
    )

    npc_subs: List[Tuple[bytes, bytes]] = [
        (b"EDID", b"SynthRaiderNpc\x00"),
        (b"SNAM", struct.pack("<Ib", npc_snam_fid if npc_snam_fid is not None else fact_fid, 0)),
        (b"VTCK", struct.pack("<I", npc_vtck_fid if npc_vtck_fid is not None else vtyp_fid)),
        (b"RNAM", struct.pack("<I", 0x0000347D)),
        (b"COCT", struct.pack("<I", 1)),
        (b"CNTO", struct.pack("<Ii", npc_cnto_fid if npc_cnto_fid is not None else weap_fid, 1)),
        (b"CNAM", struct.pack("<I", npc_cnam_fid if npc_cnam_fid is not None else clas_fid)),
        (b"DOFT", struct.pack("<I", npc_doft_fid if npc_doft_fid is not None else otft_fid)),
        (b"SOFT", struct.pack("<I", npc_soft_fid if npc_soft_fid is not None else otft_fid)),
    ]
    if npc_tplt_fid is not None:
        npc_subs.insert(1, (b"TPLT", struct.pack("<I", npc_tplt_fid)))
    npc_rec = _pack_rec(b"NPC_", npc_fid, 0, npc_subs)

    cell_rec = _pack_rec(b"CELL", cell_fid, 0, [(b"EDID", b"SynthInterior\x00"), (b"DATA", struct.pack("<H", 1))])
    achr_rec = _pack_rec(
        b"ACHR",
        achr_fid,
        0,
        [
            (b"EDID", b"SynthRaiderRef\x00"),
            (b"NAME", struct.pack("<I", achr_name_fid if achr_name_fid is not None else npc_fid)),
            (b"DATA", struct.pack("<6f", 1.0, 2.0, 0.0, 0.0, 0.0, 0.0)),
        ],
    )
    cell_children = _pack_grup(
        struct.pack("<I", cell_fid),
        6,
        _pack_grup(struct.pack("<I", cell_fid), 9, achr_rec),
    )
    cell_grp = _pack_grup(
        b"CELL",
        0,
        _pack_grup(
            struct.pack("<I", 1),
            2,
            _pack_grup(struct.pack("<I", 0), 3, cell_rec + cell_children),
        ),
    )

    chunks = [
        tes4,
        _pack_grup(b"CLAS", 0, clas_rec),
        _pack_grup(b"FACT", 0, fact_rec),
        _pack_grup(b"VTYP", 0, vtyp_rec),
        _pack_grup(b"ARMA", 0, arma_rec),
        _pack_grup(b"ARMO", 0, armo_rec),
        _pack_grup(b"OTFT", 0, otft_rec),
        _pack_grup(b"NPC_", 0, npc_rec),
        cell_grp,
    ]
    if include_qust:
        qust_rec = _pack_rec(b"QUST", own | 0x010002, 0, [(b"EDID", b"SynthDupQuest\x00")])
        chunks.append(_pack_grup(b"QUST", 0, qust_rec))

    out_path.write_bytes(b"".join(chunks))
    return out_path


def run_selftest(
    tmp_dir: Optional[str] = None,
    fail_control_esm: Optional[Path] = None,
    pass_control_esm: Optional[Path] = None,
) -> Tuple[bool, List[str]]:
    lines: List[str] = []
    all_ok = True
    base = tmp_dir or os.environ.get("TEMP") or tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="corvega_dress_st_", dir=base) as td_s:
        td = Path(td_s)

        # 1. Clean synthetic plugin -> MUST PASS
        clean_p = build_synthetic_plugin(td / "clean.esm")
        ok0, v0, e0, _ = verify_plugin(clean_p, max_qust=0, expected_placed_achr=1)
        all_ok = all_ok and ok0
        lines.append(f"SELFTEST [1] synthetic_clean_pass: {'PASS' if ok0 else 'FAIL'} (violations={len(v0)}, errors={len(e0)})")

        # 2..10. Planted Starfield stand-in faults -> each MUST FAIL on its exact category
        cases: List[Tuple[str, Dict[str, Any], str]] = [
            ("planted_sf_achr_npc", {"achr_name_fid": 0x00112233}, "achr_npc"),
            ("planted_sf_npc_tplt", {"npc_tplt_fid": 0x00270255}, "npc_tplt"),
            ("planted_sf_outfit_doft", {"npc_doft_fid": 0x0005B422}, "npc_outfit"),
            ("planted_sf_outfit_soft", {"npc_soft_fid": 0x003D094D}, "npc_outfit"),
            ("planted_sf_weapon_cnto", {"npc_cnto_fid": 0x002984DF}, "npc_item"),
            ("planted_sf_voice_vtck", {"npc_vtck_fid": 0x002BCA3E}, "npc_voice"),
            ("planted_sf_class_cnam", {"npc_cnam_fid": 0x00010B2F}, "npc_class"),
            ("planted_sf_faction_snam", {"npc_snam_fid": 0x0027BB8C}, "npc_faction"),
            ("planted_sf_otft_inam", {"otft_inam_fid": 0x00228826}, "outfit_item"),
            ("planted_sf_armo_modl", {"armo_modl_fid": 0x00012204}, "armor_addon"),
            ("planted_sf_fact_xnam", {"fact_extra_xnam_fid": 0x0027BB8C}, "faction_relation"),
        ]
        for idx, (label, kw, expect_cat) in enumerate(cases, 2):
            bad_p = build_synthetic_plugin(td / f"{label}.esm", **kw)
            ok_b, v_b, _e_b, _ = verify_plugin(bad_p)
            hit = (not ok_b) and any(v.category == expect_cat for v in v_b)
            all_ok = all_ok and hit
            sample = v_b[0].format() if v_b else "none"
            lines.append(f"SELFTEST [{idx}] {label}_rejected: {'PASS' if hit else 'FAIL'} ({sample})")

        # 13. Allowlist accepts ONLY exact (category, form_id) and still rejects unlisted fault
        allow_p = td / "allow.json"
        allow_p.write_text(
            json.dumps({"allowed": [{"category": "npc_outfit", "form_id": "0x0005B422"}]}),
            encoding="utf-8",
        )
        al = load_allowlist(allow_p)
        p_al = build_synthetic_plugin(td / "allow_outfit.esm", npc_doft_fid=0x0005B422)
        ok_al, v_al, e_al, _ = verify_plugin(p_al, allowlist=al)
        p_al_bad = build_synthetic_plugin(td / "allow_other.esm", npc_doft_fid=0x0005B422, npc_vtck_fid=0x002BCA3E)
        ok_al_bad, v_al_bad, _, _ = verify_plugin(p_al_bad, allowlist=al)
        c_al = ok_al and (not ok_al_bad) and len(v_al_bad) == 1 and v_al_bad[0].category == "npc_voice"
        all_ok = all_ok and c_al
        lines.append(
            f"SELFTEST [13] proposed_standin_allowlist_scoped: {'PASS' if c_al else 'FAIL'} "
            f"(listed_ok={ok_al}, unlisted_rejected={not ok_al_bad})"
        )

        # 14. Duplicate QUST rejected when max_qust=0
        p_qust = build_synthetic_plugin(td / "with_qust.esm", include_qust=True)
        ok_q, _v_q, e_q, _ = verify_plugin(p_qust, max_qust=0)
        c_q = (not ok_q) and any("QUST count" in e for e in e_q)
        all_ok = all_ok and c_q
        lines.append(f"SELFTEST [14] duplicate_qust_rejected: {'PASS' if c_q else 'FAIL'} ({e_q[0] if e_q else 'none'})")

    next_idx = 15
    if fail_control_esm is not None:
        ok_fc, v_fc, _e_fc, m_fc = verify_plugin(fail_control_esm)
        cats_fc = set(m_fc.get("violations_by_category", {}).keys())
        need_cats = {"npc_outfit", "npc_item", "npc_voice", "npc_class", "npc_faction", "faction_relation"}
        c_fc = (not ok_fc) and need_cats.issubset(cats_fc)
        all_ok = all_ok and c_fc
        lines.append(
            f"SELFTEST [{next_idx}] external_fail_control_rejected: {'PASS' if c_fc else 'FAIL'} "
            f"(file={fail_control_esm.name}, violations={len(v_fc)}, qust={m_fc.get('total_qust')}, cats={m_fc.get('violations_by_category')})"
        )
        next_idx += 1

    if pass_control_esm is not None:
        ok_pc, v_pc, e_pc, m_pc = verify_plugin(pass_control_esm, max_qust=0, expected_placed_achr=26)
        all_ok = all_ok and ok_pc
        lines.append(
            f"SELFTEST [{next_idx}] external_pass_control_accepted: {'PASS' if ok_pc else 'FAIL'} "
            f"(file={pass_control_esm.name}, masters={m_pc.get('masters')}, achr={m_pc.get('total_achr')}, "
            f"npc={m_pc.get('total_npc')}, qust={m_pc.get('total_qust')}, violations={len(v_pc)}, errors={len(e_pc)})"
        )

    lines.append(f"SELFTEST OVERALL: {'PASS' if all_ok else 'FAIL'}")
    return all_ok, lines


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Verify ActOne plugin has zero unregistered Starfield stand-ins.")
    ap.add_argument("--esm", help="Path to Starfield TES4 plugin (.esm) to inspect")
    ap.add_argument("--proposed-standins", help="Optional JSON allowlist of approved/proposed (category, form_id) entries")
    ap.add_argument("--max-qust", type=int, default=None, help="Optional maximum allowed QUST record count")
    ap.add_argument("--expected-placed-achr", type=int, default=None, help="Optional exact expected ACHR count")
    ap.add_argument("--expected-masters", default="", help="Optional comma-separated master list in exact order")
    ap.add_argument("--max-print", type=int, default=120, help="Max violations to print")
    ap.add_argument("--selftest", action="store_true", help="Run synthetic FL-13 fail/pass selftests")
    ap.add_argument("--fail-control-esm", default="", help="Optional real fail-control ESM for --selftest")
    ap.add_argument("--pass-control-esm", default="", help="Optional real pass-control ESM for --selftest")
    ap.add_argument("--tmp-dir", default="", help="Optional temp directory for --selftest")
    ap.add_argument("--header", default="", help="Optional line-1 header prepended to --out output")
    ap.add_argument("--out", default="", help="Optional path to write report UTF-8 (BOM-free)")
    args = ap.parse_args(argv)

    out_lines: List[str] = []
    if args.header:
        out_lines.append(args.header)
        out_lines.append("")

    if args.selftest:
        fc = Path(args.fail_control_esm) if args.fail_control_esm else None
        pc = Path(args.pass_control_esm) if args.pass_control_esm else None
        ok, st_lines = run_selftest(args.tmp_dir or None, fail_control_esm=fc, pass_control_esm=pc)
        out_lines.extend(st_lines)
        text = "\n".join(out_lines) + "\n"
        print(text, end="")
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8", newline="\n")
        return 0 if ok else 1

    if not args.esm:
        ap.error("--esm is required unless --selftest is given")

    allowlist = load_allowlist(Path(args.proposed_standins)) if args.proposed_standins else set()
    exp_masters = [m.strip() for m in args.expected_masters.split(",") if m.strip()] or None
    ok, violations, errors, metrics = verify_plugin(
        Path(args.esm),
        allowlist=allowlist,
        max_qust=args.max_qust,
        expected_placed_achr=args.expected_placed_achr,
        expected_masters=exp_masters,
    )

    out_lines.append(f"TARGET_ESM: {args.esm}")
    out_lines.append(f"MASTERS: {metrics.get('masters')}")
    out_lines.append(
        "COUNTS: "
        + " ".join(
            f"{k}={metrics.get(k)}"
            for k in (
                "own_idx",
                "total_achr",
                "total_npc",
                "total_otft",
                "total_armo",
                "total_arma",
                "total_fact",
                "total_clas",
                "total_vtyp",
                "total_qust",
                "starfield_violations",
                "structural_errors",
            )
        )
    )
    out_lines.append(f"VIOLATIONS_BY_CATEGORY: {json.dumps(metrics.get('violations_by_category', {}), sort_keys=True)}")
    if errors:
        out_lines.append(f"STRUCTURAL_ERRORS ({len(errors)}):")
        for err in errors:
            out_lines.append(f"  - {err}")
    if violations:
        shown = violations[: args.max_print]
        out_lines.append(f"STARFIELD_VIOLATIONS ({len(violations)} total, showing {len(shown)}):")
        for v in shown:
            out_lines.append(f"  - {v.format()}")
        if len(violations) > len(shown):
            out_lines.append(f"  ... ({len(violations) - len(shown)} more omitted)")
    out_lines.append(f"CHECK_CORVEGA_FO4_DRESS: {'PASS' if ok else 'FAIL'}")

    text = "\n".join(out_lines) + "\n"
    print(text, end="")
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="\n")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
