"""Offline Starfield stand-in, asset-path, and parity gate for ActOne plugins (D-RULE-11 / FL-11).

Parses a Starfield TES4 plugin (.esm), reads the TES4 MAST table to identify master
index 0 (Starfield.esm) versus non-Starfield masters and own records, and verifies:
  1. Links:
     - ACHR (NAME base NPC, XLKR keyword + target REFR/ACHR with 0 dangling targets)
     - REFR (XLKR keyword + target REFR/ACHR with 0 dangling targets)
     - NPC_ (TPLT, TPTA, DOFT, SOFT, CNTO, INAM, VTCK, CNAM, SNAM, ZNAM CSTY, PKID PACK, DPLT FLST)
     - OTFT (INAM -> own ARMO or own LVLI)
     - LVLI (LVLO entries -> own or non-Starfield master)
     - FLST (LNAM items -> own or non-Starfield master)
     - ARMO (4-byte MODL armature -> own ARMA)
     - FACT (XNAM relations other than engine PlayerFaction 0x0001C21C)
  2. Asset paths inside own records:
     - ARMA MOD2/MOD3/MOD4/MOD5 and ARMO/STAT/WEAP string MODL: FAIL on any Starfield
       vanilla path prefix (clothes\\, spacesuits\\, actors\\human\\, etc.).
     - When --active-ba2 and/or --loose-assets-dir are provided: every own ARMA mesh path
       must resolve inside at least one active BA2 archive or loose assets directory.
  3. Optional source-parity verification (--parity-spec JSON, plus optional --fo4-esm live cross-check):
     - Initial disabled flags on required marker REFRs (e.g. patrol enable marker 0xC00).
     - Effective enabled live actor count, enabled corpse count, and disabled actor count at start.
     - ACHR XLKR count, total XLKR count, and XPRM primitive count in target cell.
     - CLAS PRPS property values (e.g. Health on Citizen class).
     - Distinct boss vs regular outfit checks and exact per-NPC item/count assertions.

Fails (exit code 1) on any unregistered violation or structural/parity error.
Zero hardcoded Fallout 4 FormIDs, names, or owner paths.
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
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fo4sf.ba2 import Ba2  # noqa: E402
from fo4sf.planet import esm  # noqa: E402

PLAYER_FACTION_FID = 0x0001C21C
COMPRESSED_FLAG = 0x00040000

STARFIELD_VANILLA_MESH_PREFIXES: Tuple[str, ...] = (
    "clothes\\",
    "spacesuits\\",
    "actors\\human\\",
    "actors\\character\\",
    "weapons\\",
    "architecture\\",
    "setdressing\\",
    "props\\",
    "furniture\\",
)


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


def _norm_mesh_rel(raw_path: str) -> str:
    p = raw_path.strip().replace("/", "\\").lstrip("\\").lower()
    if p.startswith("meshes\\"):
        p = p[len("meshes\\") :]
    return p


def _is_starfield_vanilla_mesh(raw_path: str) -> Optional[str]:
    norm = _norm_mesh_rel(raw_path)
    for pref in STARFIELD_VANILLA_MESH_PREFIXES:
        if norm.startswith(pref):
            return pref
    return None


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


def index_available_meshes(
    active_ba2s: Sequence[Path],
    loose_dirs: Sequence[Path],
) -> Set[str]:
    """Index normalized mesh paths (relative to meshes\\) from BA2 archives and loose dirs."""
    avail: Set[str] = set()
    for bp in active_ba2s:
        if not bp.is_file():
            raise FileNotFoundError(f"Active BA2 not found: {bp}")
        arc = Ba2(str(bp))
        entries = arc.entries.values() if isinstance(arc.entries, dict) else arc.entries
        for e in entries:
            nl = e.name.replace("/", "\\").lstrip("\\").lower()
            if nl.startswith("meshes\\"):
                avail.add(nl[len("meshes\\") :])
            else:
                avail.add(nl)
    for ld in loose_dirs:
        if not ld.is_dir():
            raise FileNotFoundError(f"Loose assets dir not found: {ld}")
        for fp in ld.rglob("*"):
            if fp.is_file():
                rel = str(fp.relative_to(ld)).replace("/", "\\").lstrip("\\").lower()
                if rel.startswith("meshes\\"):
                    avail.add(rel[len("meshes\\") :])
                else:
                    avail.add(rel)
    return avail


def _walk_plugin_with_cell(pl: esm.Plugin):
    """Yield (record, parent_cell_fid) across all records in TES4 plugin."""
    tes4_sz = struct.unpack_from("<I", pl.buf, 4)[0]

    def walk(s: int, e: int, cur_cell: int = 0):
        off = s
        while off < e:
            sig = bytes(pl.buf[off : off + 4])
            if sig == b"GRUP":
                _, gsz, lbl, gt, _, _ = esm._GRP.unpack_from(pl.buf, off)
                nxt_cell = struct.unpack("<I", lbl)[0] if gt == 6 else cur_cell
                yield from walk(off + 24, off + gsz, nxt_cell)
                off += gsz
            else:
                sz = struct.unpack_from("<I", pl.buf, off + 4)[0]
                yield esm.Record.parse(pl.buf, off), cur_cell
                off += 24 + sz

    yield from walk(24 + tes4_sz, len(pl.buf), 0)


def _decode_str_sub(data: bytes) -> Optional[str]:
    if not data:
        return None
    try:
        s = esm.zstring(data)
    except Exception:
        return None
    if not s or any(ord(ch) < 32 for ch in s):
        return None
    return s


def _parse_clas_prps(rec: esm.Record) -> Dict[int, float]:
    out: Dict[int, float] = {}
    for s, d in rec.subs:
        if s == b"PRPS":
            stride = 12 if (len(d) % 12 == 0 and len(d) >= 12) else 8
            for off in range(0, len(d) - 7, stride):
                av_fid, val = struct.unpack_from("<If", d, off)
                out[av_fid] = float(val)
    return out


def _effective_achr_disabled(achr: esm.Record, placed_by_fid: Dict[int, esm.Record]) -> bool:
    xesp = achr.get(b"XESP")
    if xesp and len(xesp) >= 8:
        pfid, pfl = struct.unpack_from("<II", xesp, 0)
        parent = placed_by_fid.get(pfid)
        if parent is not None:
            p_dis = bool(parent.flags & 0x800)
            return (not p_dis) if (pfl & 0x1) else p_dis
    return bool(achr.flags & 0x800)


def _cross_check_source_esm(
    fo4_esm_path: Path,
    parity_spec: Dict[str, Any],
    *,
    got_live_enabled: int,
    got_achr_xlkr: int,
    got_patrol_disabled: Optional[bool],
    got_citizen_health: Optional[float],
    errors: List[str],
) -> Dict[str, Any]:
    """Optional live cross-check against a source game plugin (parameters supplied via --parity-spec)."""
    info: Dict[str, Any] = {}
    if not fo4_esm_path.is_file():
        errors.append(f"Source ESM not found for parity cross-check: {fo4_esm_path}")
        return info

    src_cell = _parse_hex_u32(parity_spec["source_cell_formid"]) if "source_cell_formid" in parity_spec else None
    src_human_race = _parse_hex_u32(parity_spec["source_human_race_formid"]) if "source_human_race_formid" in parity_spec else None
    src_excluded_bases = {_parse_hex_u32(x) for x in parity_spec.get("source_excluded_npc_bases", [])}
    src_patrol_marker = _parse_hex_u32(parity_spec["source_patrol_marker_formid"]) if "source_patrol_marker_formid" in parity_spec else None
    src_citizen_clas = _parse_hex_u32(parity_spec["source_citizen_class_formid"]) if "source_citizen_class_formid" in parity_spec else None
    src_health_av = _parse_hex_u32(parity_spec["source_health_av_formid"]) if "source_health_av_formid" in parity_spec else None

    with esm.Plugin(str(fo4_esm_path)) as spl:
        npc_race: Dict[int, int] = {}
        if src_human_race is not None:
            for r in spl.records("NPC_", sigs={b"NPC_"}):
                rn = r.get(b"RNAM")
                if rn and len(rn) >= 4:
                    npc_race[r.formid] = struct.unpack_from("<I", rn, 0)[0]

        if src_citizen_clas is not None and src_health_av is not None:
            for r in spl.records("CLAS", sigs={b"CLAS"}):
                if r.formid == src_citizen_clas:
                    # Fallout 4 CLAS PRPS uses 8-byte (formid, float) pairs
                    prps = r.get(b"PRPS") or b""
                    src_hp = None
                    for off in range(0, len(prps) - 7, 8):
                        av, val = struct.unpack_from("<If", prps, off)
                        if av == src_health_av:
                            src_hp = float(val)
                            break
                    info["source_citizen_health"] = src_hp
                    if src_hp is not None and got_citizen_health is not None and abs(src_hp - got_citizen_health) > 1e-3:
                        errors.append(
                            f"Source parity mismatch: citizen class Health={got_citizen_health} != source {src_hp}"
                        )
                    break

        if src_cell is not None:
            cell_refrs: Dict[int, esm.Record] = {}
            cell_achrs: List[esm.Record] = []
            for gs, ge in spl.groups.get("CELL", []):
                def walk_c(a: int, b: int, in_cell: bool = False):
                    off = a
                    while off < b:
                        sig = bytes(spl.buf[off : off + 4])
                        if sig == b"GRUP":
                            _, gsz, lbl, gt, _, _ = esm._GRP.unpack_from(spl.buf, off)
                            if gt == 6:
                                if struct.unpack("<I", lbl)[0] == src_cell:
                                    walk_c(off + 24, off + gsz, True)
                            elif gt in (2, 3):
                                walk_c(off + 24, off + gsz, False)
                            elif gt in (8, 9) and in_cell:
                                walk_c(off + 24, off + gsz, True)
                            off += gsz
                        else:
                            sz = struct.unpack_from("<I", spl.buf, off + 4)[0]
                            if in_cell and sig in (b"REFR", b"ACHR"):
                                rec = esm.Record.parse(spl.buf, off)
                                if sig == b"REFR":
                                    cell_refrs[rec.formid] = rec
                                else:
                                    cell_achrs.append(rec)
                            off += 24 + sz

                walk_c(gs, ge)

            if src_patrol_marker is not None and src_patrol_marker in cell_refrs:
                src_dis = bool(cell_refrs[src_patrol_marker].flags & 0x800)
                info["source_patrol_marker_disabled"] = src_dis
                if got_patrol_disabled is not None and got_patrol_disabled != src_dis:
                    errors.append(
                        f"Source parity mismatch: patrol marker disabled={got_patrol_disabled} != source {src_dis}"
                    )

            if src_human_race is not None:
                src_live_enabled = 0
                src_achr_xlkr = 0
                for a in cell_achrs:
                    nd = a.get(b"NAME")
                    if not nd or len(nd) < 4:
                        continue
                    base = struct.unpack_from("<I", nd, 0)[0]
                    if npc_race.get(base) != src_human_race or base in src_excluded_bases:
                        continue
                    src_achr_xlkr += sum(1 for s, _ in a.subs if s == b"XLKR")
                    if bool(a.flags & 0x200):
                        continue
                    if not _effective_achr_disabled(a, cell_refrs):
                        src_live_enabled += 1
                info["source_live_enabled"] = src_live_enabled
                info["source_achr_xlkr"] = src_achr_xlkr
                if got_live_enabled != src_live_enabled:
                    errors.append(
                        f"Source parity mismatch: live_enabled={got_live_enabled} != source {src_live_enabled}"
                    )
                if got_achr_xlkr != src_achr_xlkr:
                    errors.append(
                        f"Source parity mismatch: achr_xlkr={got_achr_xlkr} != source {src_achr_xlkr}"
                    )
    return info


def verify_plugin(
    esm_path: Path,
    *,
    allowlist: Optional[Set[Tuple[str, int]]] = None,
    player_faction_fid: int = PLAYER_FACTION_FID,
    max_qust: Optional[int] = None,
    expected_placed_achr: Optional[int] = None,
    expected_masters: Optional[Sequence[str]] = None,
    active_ba2s: Sequence[Path] = (),
    loose_assets_dirs: Sequence[Path] = (),
    parity_spec: Optional[Dict[str, Any]] = None,
    fo4_esm: Optional[Path] = None,
) -> Tuple[bool, List[Violation], List[str], Dict[str, Any]]:
    """Inspect `esm_path` for Starfield stand-ins, own asset paths, XLKR integrity, and parity."""
    if not esm_path.is_file():
        return False, [], [f"Missing ESM file: {esm_path}"], {}

    allowed = allowlist or set()
    violations: List[Violation] = []
    errors: List[str] = []

    avail_meshes: Optional[Set[str]] = None
    if active_ba2s or loose_assets_dirs:
        try:
            avail_meshes = index_available_meshes(active_ba2s, loose_assets_dirs)
        except Exception as exc:
            return False, [], [f"Failed indexing active archives/loose dirs: {exc}"], {}

    records_by_fid: Dict[int, esm.Record] = {}
    placed_by_fid: Dict[int, esm.Record] = {}
    cell_achrs: Dict[int, List[esm.Record]] = {}
    cell_refrs: Dict[int, List[esm.Record]] = {}

    achrs: List[esm.Record] = []
    refrs: List[esm.Record] = []
    npcs: List[esm.Record] = []
    otfts: List[esm.Record] = []
    lvlis: List[esm.Record] = []
    flsts: List[esm.Record] = []
    armos: List[esm.Record] = []
    armas: List[esm.Record] = []
    stats: List[esm.Record] = []
    weaps: List[esm.Record] = []
    facts: List[esm.Record] = []
    clases: List[esm.Record] = []
    vtyps: List[esm.Record] = []
    cstys: List[esm.Record] = []
    packs: List[esm.Record] = []
    kywds: List[esm.Record] = []
    qusts: List[esm.Record] = []

    with esm.Plugin(str(esm_path)) as pl:
        masters = [esm.zstring(d) for s, d in pl.header.subs if s == b"MAST"]
        own_idx = len(masters)
        if not (pl.header.flags & 0x1):
            errors.append("TES4 missing Master flag (0x1)")
        if expected_masters is not None:
            got_m = [m.lower() for m in masters]
            want_m = [m.lower() for m in expected_masters]
            if got_m != want_m:
                errors.append(f"Master list {masters} != expected {list(expected_masters)}")

        for rec, parent_cell in _walk_plugin_with_cell(pl):
            records_by_fid[rec.formid] = rec
            if rec.sig == b"ACHR":
                achrs.append(rec)
                placed_by_fid[rec.formid] = rec
                cell_achrs.setdefault(parent_cell, []).append(rec)
            elif rec.sig == b"REFR":
                refrs.append(rec)
                placed_by_fid[rec.formid] = rec
                cell_refrs.setdefault(parent_cell, []).append(rec)
            elif rec.sig == b"NPC_":
                npcs.append(rec)
            elif rec.sig == b"OTFT":
                otfts.append(rec)
            elif rec.sig == b"LVLI":
                lvlis.append(rec)
            elif rec.sig == b"FLST":
                flsts.append(rec)
            elif rec.sig == b"ARMO":
                armos.append(rec)
            elif rec.sig == b"ARMA":
                armas.append(rec)
            elif rec.sig == b"STAT":
                stats.append(rec)
            elif rec.sig == b"WEAP":
                weaps.append(rec)
            elif rec.sig == b"FACT":
                facts.append(rec)
            elif rec.sig == b"CLAS":
                clases.append(rec)
            elif rec.sig == b"VTYP":
                vtyps.append(rec)
            elif rec.sig == b"CSTY":
                cstys.append(rec)
            elif rec.sig == b"PACK":
                packs.append(rec)
            elif rec.sig == b"KYWD":
                kywds.append(rec)
            elif rec.sig == b"QUST":
                qusts.append(rec)

    base_master_name = masters[0] if masters else "master[0]"

    def check_ref(
        category: str,
        rec: esm.Record,
        field: str,
        target_fid: int,
        expected_own_sigs: Optional[Tuple[bytes, ...]] = None,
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
        elif mod_idx >= own_idx and expected_own_sigs is not None:
            tgt = records_by_fid.get(target_fid)
            if tgt is None or tgt.sig not in expected_own_sigs:
                want_s = "/".join(x.decode("latin1") for x in expected_own_sigs)
                errors.append(
                    f"{rec.sig.decode()} 0x{rec.formid:08X} ({rec.edid or '-'}) {field}=0x{target_fid:08X} "
                    f"references missing/wrong own {want_s}"
                )

    # 1. Every ACHR -> NAME (NPC_) and XLKR (KYWD + target REFR/ACHR)
    total_achr_xlkr = 0
    total_refr_xlkr = 0
    dangling_xlkr = 0

    def check_xlkr_list(rec: esm.Record, is_achr: bool) -> None:
        nonlocal total_achr_xlkr, total_refr_xlkr, dangling_xlkr
        idx = 0
        for s, d in rec.subs:
            if s == b"XLKR" and len(d) >= 8:
                kw_fid, tgt_fid = struct.unpack_from("<II", d, 0)
                if is_achr:
                    total_achr_xlkr += 1
                else:
                    total_refr_xlkr += 1
                if kw_fid != 0:
                    check_ref("xlkr_keyword", rec, f"XLKR[{idx}].kw", kw_fid, (b"KYWD",))
                if tgt_fid == 0:
                    dangling_xlkr += 1
                    errors.append(f"{rec.sig.decode()} 0x{rec.formid:08X} ({rec.edid or '-'}) XLKR[{idx}] has null target")
                else:
                    mod_idx = (tgt_fid >> 24) & 0xFF
                    if mod_idx == 0:
                        check_ref("xlkr_target", rec, f"XLKR[{idx}].ref", tgt_fid)
                    elif mod_idx >= own_idx and tgt_fid not in placed_by_fid:
                        dangling_xlkr += 1
                        errors.append(
                            f"{rec.sig.decode()} 0x{rec.formid:08X} ({rec.edid or '-'}) XLKR[{idx}].ref=0x{tgt_fid:08X} "
                            "dangles (target REFR/ACHR missing in plugin)"
                        )
                idx += 1

    for rec in achrs:
        nd = rec.get(b"NAME")
        if nd and len(nd) >= 4:
            base_fid = struct.unpack_from("<I", nd, 0)[0]
            check_ref("achr_npc", rec, "NAME", base_fid, (b"NPC_",))
        check_xlkr_list(rec, is_achr=True)

    for rec in refrs:
        check_xlkr_list(rec, is_achr=False)

    # 2. Every NPC_ -> TPLT, TPTA, DOFT, SOFT, CNTO, INAM, VTCK, CNAM, SNAM, ZNAM, PKID, DPLT
    for rec in npcs:
        for s, d in rec.subs:
            if s == b"TPLT" and len(d) >= 4:
                check_ref("npc_tplt", rec, "TPLT", struct.unpack_from("<I", d, 0)[0], (b"NPC_",))
            elif s == b"TPTA" and len(d) >= 4:
                for off in range(0, len(d) - 3, 4):
                    tfid = struct.unpack_from("<I", d, off)[0]
                    check_ref("npc_tplt", rec, f"TPTA[{off // 4}]", tfid)
            elif s == b"DOFT" and len(d) >= 4:
                check_ref("npc_outfit", rec, "DOFT", struct.unpack_from("<I", d, 0)[0], (b"OTFT",))
            elif s == b"SOFT" and len(d) >= 4:
                check_ref("npc_outfit", rec, "SOFT", struct.unpack_from("<I", d, 0)[0], (b"OTFT",))
            elif s == b"CNTO" and len(d) >= 8:
                check_ref("npc_item", rec, "CNTO", struct.unpack_from("<I", d, 0)[0])
            elif s == b"INAM" and len(d) >= 4:
                check_ref("npc_item", rec, "INAM", struct.unpack_from("<I", d, 0)[0])
            elif s == b"VTCK" and len(d) >= 4:
                check_ref("npc_voice", rec, "VTCK", struct.unpack_from("<I", d, 0)[0], (b"VTYP",))
            elif s == b"CNAM" and len(d) >= 4:
                check_ref("npc_class", rec, "CNAM", struct.unpack_from("<I", d, 0)[0], (b"CLAS",))
            elif s == b"SNAM" and len(d) >= 4:
                check_ref("npc_faction", rec, "SNAM", struct.unpack_from("<I", d, 0)[0], (b"FACT",))
            elif s == b"ZNAM" and len(d) >= 4:
                check_ref("npc_combat_style", rec, "ZNAM", struct.unpack_from("<I", d, 0)[0], (b"CSTY",))
            elif s == b"PKID" and len(d) >= 4:
                check_ref("npc_package", rec, "PKID", struct.unpack_from("<I", d, 0)[0], (b"PACK",))
            elif s == b"DPLT" and len(d) >= 4:
                check_ref("npc_default_pack_list", rec, "DPLT", struct.unpack_from("<I", d, 0)[0], (b"FLST",))

    # 3. Every OTFT -> INAM (own ARMO or own LVLI)
    for rec in otfts:
        for s, d in rec.subs:
            if s == b"INAM" and len(d) >= 4:
                for off in range(0, len(d) - 3, 4):
                    ifid = struct.unpack_from("<I", d, off)[0]
                    check_ref("outfit_item", rec, f"INAM[{off // 4}]", ifid, (b"ARMO", b"LVLI"))

    # 4. Every LVLI -> LVLO entries
    for rec in lvlis:
        idx = 0
        for s, d in rec.subs:
            if s == b"LVLO" and len(d) >= 8:
                ref_fid = struct.unpack_from("<I", d, 4)[0]
                check_ref("lvli_entry", rec, f"LVLO[{idx}]", ref_fid, (b"ARMO", b"LVLI", b"WEAP", b"AMMO"))
                idx += 1

    # 5. Every FLST -> LNAM items
    for rec in flsts:
        idx = 0
        for s, d in rec.subs:
            if s == b"LNAM" and len(d) >= 4:
                it_fid = struct.unpack_from("<I", d, 0)[0]
                check_ref("flst_item", rec, f"LNAM[{idx}]", it_fid)
                idx += 1

    # 6. Every ARMO -> 4-byte MODL (ARMA armature links) and string MODL asset-path check
    for rec in armos:
        armature_idx = 0
        for s, d in rec.subs:
            if s == b"MODL":
                if len(d) == 4:
                    afid = struct.unpack_from("<I", d, 0)[0]
                    check_ref("armor_addon", rec, f"MODL[{armature_idx}]", afid, (b"ARMA",))
                    armature_idx += 1
                else:
                    mpath = _decode_str_sub(d)
                    if mpath:
                        bad_pref = _is_starfield_vanilla_mesh(mpath)
                        if bad_pref is not None:
                            violations.append(
                                Violation(
                                    category="asset_mesh_path",
                                    owner_sig="ARMO",
                                    owner_fid=rec.formid,
                                    owner_edid=rec.edid or "",
                                    field="MODL",
                                    target_fid=0,
                                    detail=f"Starfield vanilla path prefix '{bad_pref}' in '{mpath}'",
                                )
                            )

    # 7. Own ARMA MOD2/MOD3/MOD4/MOD5 asset-path checks (+ optional BA2/loose resolution)
    checked_arma_meshes = 0
    for rec in armas:
        if ((rec.formid >> 24) & 0xFF) < own_idx:
            continue
        for s, d in rec.subs:
            if s in (b"MOD2", b"MOD3", b"MOD4", b"MOD5"):
                mpath = _decode_str_sub(d)
                if not mpath:
                    continue
                checked_arma_meshes += 1
                bad_pref = _is_starfield_vanilla_mesh(mpath)
                if bad_pref is not None:
                    violations.append(
                        Violation(
                            category="asset_mesh_path",
                            owner_sig="ARMA",
                            owner_fid=rec.formid,
                            owner_edid=rec.edid or "",
                            field=s.decode("latin1"),
                            target_fid=0,
                            detail=f"Starfield vanilla path prefix '{bad_pref}' in '{mpath}'",
                        )
                    )
                if avail_meshes is not None:
                    norm = _norm_mesh_rel(mpath)
                    if norm not in avail_meshes:
                        errors.append(
                            f"ARMA 0x{rec.formid:08X} ({rec.edid or '-'}) {s.decode()}='{mpath}' "
                            "does not resolve in any active BA2 or loose assets dir"
                        )

    # 8. Own STAT / WEAP string MODL asset-path checks
    for group_recs in (stats, weaps):
        for rec in group_recs:
            if ((rec.formid >> 24) & 0xFF) < own_idx:
                continue
            for s, d in rec.subs:
                if s == b"MODL":
                    mpath = _decode_str_sub(d)
                    if not mpath:
                        continue
                    bad_pref = _is_starfield_vanilla_mesh(mpath)
                    if bad_pref is not None:
                        violations.append(
                            Violation(
                                category="asset_mesh_path",
                                owner_sig=rec.sig.decode("latin1"),
                                owner_fid=rec.formid,
                                owner_edid=rec.edid or "",
                                field="MODL",
                                target_fid=0,
                                detail=f"Starfield vanilla path prefix '{bad_pref}' in '{mpath}'",
                            )
                        )

    # 9. Every FACT -> XNAM relations (other than engine PlayerFaction 0x0001C21C)
    for rec in facts:
        for s, d in rec.subs:
            if s == b"XNAM" and len(d) >= 4:
                tfid = struct.unpack_from("<I", d, 0)[0]
                if tfid == player_faction_fid:
                    continue
                check_ref("faction_relation", rec, "XNAM", tfid, (b"FACT",))

    # 10. Optional structural counts
    if max_qust is not None and len(qusts) > max_qust:
        errors.append(f"QUST count {len(qusts)} exceeds --max-qust {max_qust}")
    if expected_placed_achr is not None and len(achrs) != expected_placed_achr:
        errors.append(f"Placed ACHR count {len(achrs)} != expected {expected_placed_achr}")

    # 11. Optional source-parity checks (--parity-spec JSON + optional --fo4-esm live cross-check)
    parity_metrics: Dict[str, Any] = {}
    if parity_spec is not None:
        tgt_cell = _parse_hex_u32(parity_spec["target_cell_formid"]) if "target_cell_formid" in parity_spec else None
        c_achrs = cell_achrs.get(tgt_cell, []) if tgt_cell is not None else achrs
        c_refrs = cell_refrs.get(tgt_cell, []) if tgt_cell is not None else refrs
        c_placed = {r.formid: r for r in c_achrs}
        for r in c_refrs:
            c_placed[r.formid] = r

        live_enabled = 0
        corpse_enabled = 0
        disabled_start = 0
        for a in c_achrs:
            if _effective_achr_disabled(a, c_placed):
                disabled_start += 1
            elif bool(a.flags & 0x200):
                corpse_enabled += 1
            else:
                live_enabled += 1

        c_achr_xlkr = sum(sum(1 for s, _ in a.subs if s == b"XLKR") for a in c_achrs)
        c_refr_xlkr = sum(sum(1 for s, _ in r.subs if s == b"XLKR") for r in c_refrs)
        c_xprm = sum(1 for r in c_refrs if r.get(b"XPRM") is not None)

        parity_metrics.update(
            {
                "live_enabled_at_start": live_enabled,
                "corpse_enabled_at_start": corpse_enabled,
                "disabled_at_start": disabled_start,
                "cell_achr_xlkr": c_achr_xlkr,
                "cell_total_xlkr": c_achr_xlkr + c_refr_xlkr,
                "cell_xprm": c_xprm,
            }
        )

        if "expected_enabled_live_actors" in parity_spec:
            want = int(parity_spec["expected_enabled_live_actors"])
            if live_enabled != want:
                errors.append(f"Parity FAIL: enabled live actors at start={live_enabled} != expected {want}")
        if "expected_enabled_corpses" in parity_spec:
            want = int(parity_spec["expected_enabled_corpses"])
            if corpse_enabled != want:
                errors.append(f"Parity FAIL: enabled corpses at start={corpse_enabled} != expected {want}")
        if "expected_disabled_actors" in parity_spec:
            want = int(parity_spec["expected_disabled_actors"])
            if disabled_start != want:
                errors.append(f"Parity FAIL: disabled actors at start={disabled_start} != expected {want}")
        if "expected_achr_xlkr_count" in parity_spec:
            want = int(parity_spec["expected_achr_xlkr_count"])
            if c_achr_xlkr != want:
                errors.append(f"Parity FAIL: cell ACHR XLKR count={c_achr_xlkr} != expected {want}")
        if "expected_total_xlkr_count" in parity_spec:
            want = int(parity_spec["expected_total_xlkr_count"])
            if (c_achr_xlkr + c_refr_xlkr) != want:
                errors.append(
                    f"Parity FAIL: cell total XLKR count={c_achr_xlkr + c_refr_xlkr} != expected {want}"
                )
        if "expected_xprm_count" in parity_spec:
            want = int(parity_spec["expected_xprm_count"])
            if c_xprm != want:
                errors.append(f"Parity FAIL: cell XPRM primitive count={c_xprm} != expected {want}")

        got_patrol_dis: Optional[bool] = None
        for row in parity_spec.get("required_refr_flags", []):
            rfid = _parse_hex_u32(row["form_id"])
            mask = _parse_hex_u32(row["mask"])
            want = _parse_hex_u32(row["expected"])
            lbl = row.get("label", f"0x{rfid:08X}")
            rec = placed_by_fid.get(rfid)
            if rec is None:
                errors.append(f"Parity FAIL: required REFR {lbl} (0x{rfid:08X}) missing")
            else:
                if (rec.flags & mask) != want:
                    errors.append(
                        f"Parity FAIL: REFR {lbl} (0x{rfid:08X}) flags=0x{rec.flags:X} "
                        f"(masked 0x{rec.flags & mask:X} != expected 0x{want:X})"
                    )
                if row.get("is_patrol_marker"):
                    got_patrol_dis = bool(rec.flags & 0x800)

        got_cit_hp: Optional[float] = None
        for row in parity_spec.get("required_class_properties", []):
            cfid = _parse_hex_u32(row["class_form_id"])
            avfid = _parse_hex_u32(row["av_form_id"])
            want = float(row["value"])
            lbl = row.get("label", f"0x{cfid:08X}")
            rec = records_by_fid.get(cfid)
            if rec is None or rec.sig != b"CLAS":
                errors.append(f"Parity FAIL: required CLAS {lbl} (0x{cfid:08X}) missing")
            else:
                props = _parse_clas_prps(rec)
                got = props.get(avfid)
                if row.get("is_citizen_health"):
                    got_cit_hp = got
                if got is None or abs(got - want) > 1e-3:
                    errors.append(
                        f"Parity FAIL: CLAS {lbl} (0x{cfid:08X}) AV 0x{avfid:08X}={got} != expected {want}"
                    )

        for row in parity_spec.get("distinct_outfit_pairs", []):
            bfid = _parse_hex_u32(row["boss_npc_form_id"])
            rfid = _parse_hex_u32(row["regular_npc_form_id"])
            brec = records_by_fid.get(bfid)
            rrec = records_by_fid.get(rfid)
            if brec is None or rrec is None:
                errors.append(f"Parity FAIL: outfit comparison NPC missing (0x{bfid:08X} / 0x{rfid:08X})")
            else:
                bdoft = struct.unpack_from("<I", brec.get(b"DOFT"), 0)[0] if brec.get(b"DOFT") else 0
                rdoft = struct.unpack_from("<I", rrec.get(b"DOFT"), 0)[0] if rrec.get(b"DOFT") else 0
                if bdoft == 0 or rdoft == 0 or bdoft == rdoft:
                    errors.append(
                        f"Parity FAIL: boss NPC 0x{bfid:08X} DOFT=0x{bdoft:08X} must differ from "
                        f"regular NPC 0x{rfid:08X} DOFT=0x{rdoft:08X}"
                    )

        for row in parity_spec.get("required_npc_items", []):
            nfid = _parse_hex_u32(row["npc_form_id"])
            ifid = _parse_hex_u32(row["item_form_id"])
            want_cnt = int(row.get("count", 1))
            nrec = records_by_fid.get(nfid)
            if nrec is None or nrec.sig != b"NPC_":
                errors.append(f"Parity FAIL: required NPC_ 0x{nfid:08X} missing")
            else:
                items = {}
                for s, d in nrec.subs:
                    if s == b"CNTO" and len(d) >= 8:
                        k, c = struct.unpack_from("<Ii", d, 0)
                        items[k] = items.get(k, 0) + c
                if items.get(ifid) != want_cnt:
                    errors.append(
                        f"Parity FAIL: NPC_ 0x{nfid:08X} ({nrec.edid or '-'}) item 0x{ifid:08X} "
                        f"count={items.get(ifid)} != expected {want_cnt}"
                    )

        if fo4_esm is not None:
            parity_metrics["source_cross_check"] = _cross_check_source_esm(
                fo4_esm,
                parity_spec,
                got_live_enabled=live_enabled,
                got_achr_xlkr=c_achr_xlkr,
                got_patrol_disabled=got_patrol_dis,
                got_citizen_health=got_cit_hp,
                errors=errors,
            )

    by_cat = dict(sorted(Counter(v.category for v in violations).items()))
    metrics: Dict[str, Any] = {
        "masters": masters,
        "own_idx": own_idx,
        "total_achr": len(achrs),
        "total_npc": len(npcs),
        "total_otft": len(otfts),
        "total_lvli": len(lvlis),
        "total_flst": len(flsts),
        "total_armo": len(armos),
        "total_arma": len(armas),
        "total_fact": len(facts),
        "total_clas": len(clases),
        "total_vtyp": len(vtyps),
        "total_csty": len(cstys),
        "total_pack": len(packs),
        "total_kywd": len(kywds),
        "total_qust": len(qusts),
        "checked_arma_meshes": checked_arma_meshes,
        "total_achr_xlkr": total_achr_xlkr,
        "total_refr_xlkr": total_refr_xlkr,
        "dangling_xlkr": dangling_xlkr,
        "starfield_violations": len(violations),
        "violations_by_category": by_cat,
        "structural_errors": len(errors),
        "parity": parity_metrics,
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
    npc_znam_fid: Optional[int] = None,
    npc_pkid_fid: Optional[int] = None,
    npc_dplt_fid: Optional[int] = None,
    otft_inam_fid: Optional[int] = None,
    armo_modl_fid: Optional[int] = None,
    arma_mod2_path: str = "synth\\armor\\raider_m.nif",
    fact_extra_xnam_fid: Optional[int] = None,
    xlkr_kw_fid: Optional[int] = None,
    xlkr_tgt_fid: Optional[int] = None,
    clas_health_val: float = 60.0,
    marker_flags: int = 0xC00,
    include_qust: bool = False,
) -> Path:
    """Write a minimal valid TES4 plugin exercising every link, asset, XLKR, and parity check."""
    own = len(masters) << 24
    fact_fid = own | 0x047001
    clas_fid = own | 0x047002
    vtyp_fid = own | 0x047004
    arma_fid = own | 0x047005
    armo_fid = own | 0x047006
    otft_fid = own | 0x047007
    kw_fid = own | 0x047020
    csty_fid = own | 0x047028
    pack_fid = own | 0x047030
    flst_fid = own | 0x047038
    lvli_fid = own | 0x047040
    boss_otft_fid = own | 0x047059
    npc_fid = own | 0x047010
    boss_npc_fid = own | 0x047011
    cell_fid = own | 0x040001
    marker_fid = own | 0x047081
    wp_fid = own | 0x047200
    achr_fid = own | 0x047100
    weap_fid = (2 << 24) | 0x000828

    tes4_subs: List[Tuple[bytes, bytes]] = [
        (b"HEDR", struct.pack("<fII", 0.96, 18, 0x050000)),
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

    clas_rec = _pack_rec(
        b"CLAS",
        clas_fid,
        0,
        [
            (b"EDID", b"SynthCitizenClass\x00"),
            (b"FULL", b"Synth Citizen\x00"),
            (b"PRPS", struct.pack("<IfI", 0x000002D4, clas_health_val, 0)),
        ],
    )
    vtyp_rec = _pack_rec(b"VTYP", vtyp_fid, 0, [(b"EDID", b"SynthRaiderVoice\x00"), (b"DNAM", b"\x00")])
    kw_rec = _pack_rec(b"KYWD", kw_fid, 0, [(b"EDID", b"SynthKwPatrol\x00")])
    csty_rec = _pack_rec(b"CSTY", csty_fid, 0, [(b"EDID", b"SynthOwnCsty\x00")])
    pack_rec = _pack_rec(b"PACK", pack_fid, 0, [(b"EDID", b"SynthOwnPack\x00")])
    flst_rec = _pack_rec(b"FLST", flst_fid, 0, [(b"EDID", b"SynthOwnPackList\x00"), (b"LNAM", struct.pack("<I", pack_fid))])
    arma_rec = _pack_rec(
        b"ARMA",
        arma_fid,
        0,
        [
            (b"EDID", b"SynthRaiderAA\x00"),
            (b"RNAM", struct.pack("<I", 0x0000347D)),
            (b"MOD2", arma_mod2_path.encode("ascii") + b"\x00"),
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
    lvli_rec = _pack_rec(
        b"LVLI",
        lvli_fid,
        0,
        [
            (b"EDID", b"SynthOwnBossLvli\x00"),
            (b"LVLO", struct.pack("<HHIHH", 1, 0, armo_fid, 1, 0)),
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
    boss_otft_rec = _pack_rec(
        b"OTFT",
        boss_otft_fid,
        0,
        [
            (b"EDID", b"SynthBossOtft\x00"),
            (b"INAM", struct.pack("<I", lvli_fid)),
        ],
    )

    npc_subs: List[Tuple[bytes, bytes]] = [
        (b"EDID", b"SynthRaiderNpc\x00"),
        (b"SNAM", struct.pack("<Ib", npc_snam_fid if npc_snam_fid is not None else fact_fid, 0)),
        (b"VTCK", struct.pack("<I", npc_vtck_fid if npc_vtck_fid is not None else vtyp_fid)),
        (b"RNAM", struct.pack("<I", 0x0000347D)),
        (b"COCT", struct.pack("<I", 1)),
        (b"CNTO", struct.pack("<Ii", npc_cnto_fid if npc_cnto_fid is not None else weap_fid, 1)),
        (b"PKID", struct.pack("<I", npc_pkid_fid if npc_pkid_fid is not None else pack_fid)),
        (b"CNAM", struct.pack("<I", npc_cnam_fid if npc_cnam_fid is not None else clas_fid)),
        (b"ZNAM", struct.pack("<I", npc_znam_fid if npc_znam_fid is not None else csty_fid)),
        (b"DOFT", struct.pack("<I", npc_doft_fid if npc_doft_fid is not None else otft_fid)),
        (b"SOFT", struct.pack("<I", npc_soft_fid if npc_soft_fid is not None else otft_fid)),
        (b"DPLT", struct.pack("<I", npc_dplt_fid if npc_dplt_fid is not None else flst_fid)),
    ]
    if npc_tplt_fid is not None:
        npc_subs.insert(1, (b"TPLT", struct.pack("<I", npc_tplt_fid)))
    npc_rec = _pack_rec(b"NPC_", npc_fid, 0, npc_subs)
    boss_npc_rec = _pack_rec(
        b"NPC_",
        boss_npc_fid,
        0,
        [
            (b"EDID", b"SynthBossNpc\x00"),
            (b"SNAM", struct.pack("<Ib", fact_fid, 0)),
            (b"VTCK", struct.pack("<I", vtyp_fid)),
            (b"RNAM", struct.pack("<I", 0x0000347D)),
            (b"CNTO", struct.pack("<Ii", weap_fid, 1)),
            (b"PKID", struct.pack("<I", pack_fid)),
            (b"CNAM", struct.pack("<I", clas_fid)),
            (b"ZNAM", struct.pack("<I", csty_fid)),
            (b"DOFT", struct.pack("<I", boss_otft_fid)),
            (b"SOFT", struct.pack("<I", boss_otft_fid)),
            (b"DPLT", struct.pack("<I", flst_fid)),
        ],
    )

    cell_rec = _pack_rec(b"CELL", cell_fid, 0, [(b"EDID", b"SynthInterior\x00"), (b"DATA", struct.pack("<H", 1))])
    marker_rec = _pack_rec(
        b"REFR",
        marker_fid,
        marker_flags,
        [
            (b"EDID", b"SynthPatrolMarker\x00"),
            (b"NAME", struct.pack("<I", 0x0000003B)),
            (b"DATA", struct.pack("<6f", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
        ],
    )
    wp_rec = _pack_rec(
        b"REFR",
        wp_fid,
        0x400,
        [
            (b"EDID", b"SynthWaypoint\x00"),
            (b"NAME", struct.pack("<I", 0x00002CE2)),
            (b"XPRM", struct.pack("<7fI", 1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 0.35, 1)),
            (b"DATA", struct.pack("<6f", 2.0, 2.0, 0.0, 0.0, 0.0, 0.0)),
        ],
    )
    achr_rec = _pack_rec(
        b"ACHR",
        achr_fid,
        0,
        [
            (b"EDID", b"SynthRaiderRef\x00"),
            (b"NAME", struct.pack("<I", achr_name_fid if achr_name_fid is not None else npc_fid)),
            (
                b"XLKR",
                struct.pack(
                    "<II",
                    xlkr_kw_fid if xlkr_kw_fid is not None else kw_fid,
                    xlkr_tgt_fid if xlkr_tgt_fid is not None else wp_fid,
                ),
            ),
            (b"DATA", struct.pack("<6f", 1.0, 2.0, 0.0, 0.0, 0.0, 0.0)),
        ],
    )
    cell_children = _pack_grup(
        struct.pack("<I", cell_fid),
        6,
        _pack_grup(struct.pack("<I", cell_fid), 8, marker_rec + wp_rec)
        + _pack_grup(struct.pack("<I", cell_fid), 9, achr_rec),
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
        _pack_grup(b"KYWD", 0, kw_rec),
        _pack_grup(b"CLAS", 0, clas_rec),
        _pack_grup(b"FACT", 0, fact_rec),
        _pack_grup(b"VTYP", 0, vtyp_rec),
        _pack_grup(b"CSTY", 0, csty_rec),
        _pack_grup(b"PACK", 0, pack_rec),
        _pack_grup(b"FLST", 0, flst_rec),
        _pack_grup(b"ARMA", 0, arma_rec),
        _pack_grup(b"ARMO", 0, armo_rec),
        _pack_grup(b"LVLI", 0, lvli_rec),
        _pack_grup(b"OTFT", 0, otft_rec + boss_otft_rec),
        _pack_grup(b"NPC_", 0, npc_rec + boss_npc_rec),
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
        loose = td / "loose"
        (loose / "meshes" / "synth" / "armor").mkdir(parents=True, exist_ok=True)
        (loose / "meshes" / "synth" / "armor" / "raider_m.nif").write_bytes(b"SYNTH_NIF")

        synth_parity = {
            "target_cell_formid": "0x03040001",
            "expected_enabled_live_actors": 1,
            "expected_enabled_corpses": 0,
            "expected_disabled_actors": 0,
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

        # 1. Clean synthetic plugin (with loose mesh + parity spec) -> MUST PASS
        clean_p = build_synthetic_plugin(td / "clean.esm")
        ok0, v0, e0, _ = verify_plugin(
            clean_p,
            max_qust=0,
            expected_placed_achr=1,
            loose_assets_dirs=[loose],
            parity_spec=synth_parity,
        )
        all_ok = all_ok and ok0
        lines.append(f"SELFTEST [1] synthetic_clean_pass: {'PASS' if ok0 else 'FAIL'} (violations={len(v0)}, errors={len(e0)})")

        # 2..17. Planted Starfield link & asset-path faults -> each MUST FAIL on its exact category
        cases: List[Tuple[str, Dict[str, Any], str]] = [
            ("planted_sf_achr_npc", {"achr_name_fid": 0x00112233}, "achr_npc"),
            ("planted_sf_npc_tplt", {"npc_tplt_fid": 0x00270255}, "npc_tplt"),
            ("planted_sf_outfit_doft", {"npc_doft_fid": 0x0005B422}, "npc_outfit"),
            ("planted_sf_outfit_soft", {"npc_soft_fid": 0x003D094D}, "npc_outfit"),
            ("planted_sf_weapon_cnto", {"npc_cnto_fid": 0x002984DF}, "npc_item"),
            ("planted_sf_voice_vtck", {"npc_vtck_fid": 0x002BCA3E}, "npc_voice"),
            ("planted_sf_class_cnam", {"npc_cnam_fid": 0x00010B2F}, "npc_class"),
            ("planted_sf_faction_snam", {"npc_snam_fid": 0x0027BB8C}, "npc_faction"),
            ("planted_sf_csty_znam", {"npc_znam_fid": 0x000545F1}, "npc_combat_style"),
            ("planted_sf_pack_pkid", {"npc_pkid_fid": 0x00107AEA}, "npc_package"),
            ("planted_sf_dplt_flst", {"npc_dplt_fid": 0x002C55CA}, "npc_default_pack_list"),
            ("planted_sf_xlkr_kw", {"xlkr_kw_fid": 0x0003F76F}, "xlkr_keyword"),
            ("planted_sf_otft_inam", {"otft_inam_fid": 0x00228826}, "outfit_item"),
            ("planted_sf_armo_modl", {"armo_modl_fid": 0x00012204}, "armor_addon"),
            ("planted_sf_fact_xnam", {"fact_extra_xnam_fid": 0x0027BB8C}, "faction_relation"),
            ("planted_sf_arma_mesh", {"arma_mod2_path": "clothes\\spacer\\spacer_m.nif"}, "asset_mesh_path"),
        ]
        for idx, (label, kw, expect_cat) in enumerate(cases, 2):
            bad_p = build_synthetic_plugin(td / f"{label}.esm", **kw)
            ok_b, v_b, _e_b, _ = verify_plugin(bad_p)
            hit = (not ok_b) and any(v.category == expect_cat for v in v_b)
            all_ok = all_ok and hit
            sample = v_b[0].format() if v_b else "none"
            lines.append(f"SELFTEST [{idx}] {label}_rejected: {'PASS' if hit else 'FAIL'} ({sample})")

        # 18. Dangling XLKR target -> MUST FAIL
        p_dang = build_synthetic_plugin(td / "dangling_xlkr.esm", xlkr_tgt_fid=0x03047999)
        ok_d, _v_d, e_d, _ = verify_plugin(p_dang)
        c_d = (not ok_d) and any("dangles" in e for e in e_d)
        all_ok = all_ok and c_d
        lines.append(f"SELFTEST [18] dangling_xlkr_rejected: {'PASS' if c_d else 'FAIL'} ({e_d[0] if e_d else 'none'})")

        # 19. Missing mesh in active archive/loose dir -> MUST FAIL
        p_miss = build_synthetic_plugin(td / "missing_mesh.esm", arma_mod2_path="synth\\armor\\missing.nif")
        ok_m, _v_m, e_m, _ = verify_plugin(p_miss, loose_assets_dirs=[loose])
        c_m = (not ok_m) and any("does not resolve" in e for e in e_m)
        all_ok = all_ok and c_m
        lines.append(f"SELFTEST [19] unresolved_arma_mesh_rejected: {'PASS' if c_m else 'FAIL'} ({e_m[0] if e_m else 'none'})")

        # 20. Parity faults (CLAS Health=0 and marker enabled 0x400) -> MUST FAIL
        p_par = build_synthetic_plugin(td / "parity_bad.esm", clas_health_val=0.0, marker_flags=0x400)
        ok_p, _v_p, e_p, _ = verify_plugin(p_par, parity_spec=synth_parity)
        c_p = (not ok_p) and any("citizen_hp" in e for e in e_p) and any("patrol_marker" in e for e in e_p)
        all_ok = all_ok and c_p
        lines.append(f"SELFTEST [20] parity_health_and_marker_rejected: {'PASS' if c_p else 'FAIL'} (errors={len(e_p)})")

        # 21. Allowlist accepts ONLY exact (category, form_id) and rejects unlisted fault
        allow_p = td / "allow.json"
        allow_p.write_text(
            json.dumps({"allowed": [{"category": "npc_outfit", "form_id": "0x0005B422"}]}),
            encoding="utf-8",
        )
        al = load_allowlist(allow_p)
        p_al = build_synthetic_plugin(td / "allow_outfit.esm", npc_doft_fid=0x0005B422)
        ok_al, _v_al, _e_al, _ = verify_plugin(p_al, allowlist=al)
        p_al_bad = build_synthetic_plugin(td / "allow_other.esm", npc_doft_fid=0x0005B422, npc_vtck_fid=0x002BCA3E)
        ok_al_bad, v_al_bad, _, _ = verify_plugin(p_al_bad, allowlist=al)
        c_al = ok_al and (not ok_al_bad) and len(v_al_bad) == 1 and v_al_bad[0].category == "npc_voice"
        all_ok = all_ok and c_al
        lines.append(
            f"SELFTEST [21] proposed_standin_allowlist_scoped: {'PASS' if c_al else 'FAIL'} "
            f"(listed_ok={ok_al}, unlisted_rejected={not ok_al_bad})"
        )

        # 22. Duplicate QUST rejected when max_qust=0
        p_qust = build_synthetic_plugin(td / "with_qust.esm", include_qust=True)
        ok_q, _v_q, e_q, _ = verify_plugin(p_qust, max_qust=0)
        c_q = (not ok_q) and any("QUST count" in e for e in e_q)
        all_ok = all_ok and c_q
        lines.append(f"SELFTEST [22] duplicate_qust_rejected: {'PASS' if c_q else 'FAIL'} ({e_q[0] if e_q else 'none'})")

    next_idx = 23
    if fail_control_esm is not None:
        ok_fc, v_fc, _e_fc, m_fc = verify_plugin(fail_control_esm)
        c_fc = (not ok_fc) and len(v_fc) > 0
        all_ok = all_ok and c_fc
        lines.append(
            f"SELFTEST [{next_idx}] external_fail_control_rejected: {'PASS' if c_fc else 'FAIL'} "
            f"(file={fail_control_esm.name}, violations={len(v_fc)}, cats={m_fc.get('violations_by_category')})"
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
    ap = argparse.ArgumentParser(description="Verify ActOne plugin links, own asset paths, XLKR integrity, and parity.")
    ap.add_argument("--esm", help="Path to Starfield TES4 plugin (.esm) to inspect")
    ap.add_argument("--proposed-standins", help="Optional JSON allowlist of approved/proposed (category, form_id) entries")
    ap.add_argument("--max-qust", type=int, default=None, help="Optional maximum allowed QUST record count")
    ap.add_argument("--expected-placed-achr", type=int, default=None, help="Optional exact expected ACHR count")
    ap.add_argument("--expected-masters", default="", help="Optional comma-separated master list in exact order")
    ap.add_argument("--active-ba2", action="append", default=[], help="Active BA2 archive to check own ARMA mesh resolution")
    ap.add_argument("--loose-assets-dir", action="append", default=[], help="Loose assets directory to check own ARMA mesh resolution")
    ap.add_argument("--parity-spec", default="", help="Optional external JSON specifying parity assertions")
    ap.add_argument("--fo4-esm", default="", help="Optional source game ESM for live parity cross-check")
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
    parity_spec = json.loads(Path(args.parity_spec).read_text(encoding="utf-8-sig")) if args.parity_spec else None
    fo4_esm_p = Path(args.fo4_esm) if args.fo4_esm else None

    ok, violations, errors, metrics = verify_plugin(
        Path(args.esm),
        allowlist=allowlist,
        max_qust=args.max_qust,
        expected_placed_achr=args.expected_placed_achr,
        expected_masters=exp_masters,
        active_ba2s=[Path(p) for p in args.active_ba2],
        loose_assets_dirs=[Path(p) for p in args.loose_assets_dir],
        parity_spec=parity_spec,
        fo4_esm=fo4_esm_p,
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
                "total_lvli",
                "total_flst",
                "total_armo",
                "total_arma",
                "total_fact",
                "total_clas",
                "total_vtyp",
                "total_csty",
                "total_pack",
                "total_kywd",
                "total_qust",
                "checked_arma_meshes",
                "total_achr_xlkr",
                "total_refr_xlkr",
                "dangling_xlkr",
                "starfield_violations",
                "structural_errors",
            )
        )
    )
    out_lines.append(f"VIOLATIONS_BY_CATEGORY: {json.dumps(metrics.get('violations_by_category', {}), sort_keys=True)}")
    if metrics.get("parity"):
        out_lines.append(f"PARITY_METRICS: {json.dumps(metrics['parity'], sort_keys=True)}")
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
