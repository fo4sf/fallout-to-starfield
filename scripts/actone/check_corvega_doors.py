"""Offline reachability, door-pair, music-wiring, and zero-actor verifier with selftest.

Re-opens the door table JSON, target interior plugin ESM, installed + staged ESMs,
and optional general BA2 archive using pure stdlib + fo4sf readers to verify:
  1. Complete door table pair count and bidirectional table reciprocity.
  2. Every door reference exists in the target plugin ESM with the Persistent (0x400)
     flag, expected base DOOR FormID, 1 cm local position match, attached VMAD
     handler entry, and reciprocal binary XTEL link.
  3. Every door's parent CELL and target CELL resolve to real CELL records across
     the union of installed and staged ESM plugins (canonical master + 24-bit local ID).
  4. Target interior CELL carries XCMO pointing to an authored MUSC record whose TNAM
     references the expected number of authored MUST track records (each with valid
     40-byte MTSH start/stop GUIDs), plus uncompressed Wwise v140 .bnk/.json/.wem
     and compiled door .pex entries in the staged Main BA2 when configured.
  5. Target interior CELL contains the expected placed ACHR actor count (0).

Selftest (`--selftest`) builds a synthetic multi-plugin + BA2 fixture and proves:
  - FAIL (rc=1) when one door pair is removed from the plugin ESM,
  - FAIL (rc=1) when one door is removed from the table (broken reciprocal pair),
  - FAIL (rc=1) when a target CELL is missing across installed + staged plugins,
  - FAIL (rc=1) when target CELL music XCMO / MUST tracks are missing,
  - FAIL (rc=1) when a placed ACHR actor is present inside the target interior CELL,
  - PASS (rc=0) on the complete valid set.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC_DIR = os.path.join(ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from fo4sf.ba2 import Ba2  # noqa: E402
from fo4sf.planet import esm  # noqa: E402

POS_TOL_M = 0.01
PERSISTENT_FLAG = 0x00000400
WWISE_BANK_VERSION = 140


def parse_hex_int(val: Any) -> int:
    if isinstance(val, int):
        return val
    s = str(val).strip()
    return int(s, 16) if s.lower().startswith("0x") else int(s, 16)


def resolve_cfg_path(base_dir: Path, raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (base_dir / p).resolve()


def plugin_masters(plugin: esm.Plugin) -> List[str]:
    return [esm.zstring(d) for s, d in plugin.header.subs if s == b"MAST"]


def canonical_form_key(fid: int, masters: Sequence[str], self_name: str) -> Tuple[str, int]:
    """Map raw 32-bit FormID to (defining_plugin_filename_lower, 24bit_local_id)."""
    mod_idx = (fid >> 24) & 0xFF
    local_id = fid & 0xFFFFFF
    if mod_idx < len(masters):
        owner = os.path.basename(masters[mod_idx]).lower()
    else:
        owner = os.path.basename(self_name).lower()
    return owner, local_id


def index_plugin_cells_fast(esm_path: Path) -> Set[Tuple[str, int]]:
    """Index all CELL records in `esm_path` as canonical (owner_lower, local_id) keys,
    skipping GRUP type 6+ cell-children blocks for fast traversal of large masters."""
    found: Set[Tuple[str, int]] = set()
    self_name = esm_path.name.lower()
    with esm.Plugin(str(esm_path)) as pl:
        masters = plugin_masters(pl)

        def walk_range(s: int, e: int) -> None:
            off = s
            buf = pl.buf
            while off < e:
                sig = bytes(buf[off : off + 4])
                if sig == b"GRUP":
                    _, gsize, _lbl, gt, _, _ = esm._GRP.unpack_from(buf, off)
                    if gt in (0, 1, 2, 3, 4, 5):
                        walk_range(off + 24, off + gsize)
                    off += gsize
                else:
                    sz = struct.unpack_from("<I", buf, off + 4)[0]
                    if sig == b"CELL":
                        fid = struct.unpack_from("<I", buf, off + 12)[0]
                        found.add(canonical_form_key(fid, masters, self_name))
                    off += 24 + sz

        for gname in ("CELL", "WRLD"):
            for gs, ge in pl.groups.get(gname, []):
                walk_range(gs, ge)
    return found


def parse_vmad_handler_names(vmad_bytes: bytes) -> List[str]:
    """Extract attached Papyrus handler names from a v5/v6 VMAD subrecord header."""
    if len(vmad_bytes) < 6:
        return []
    ver, obj_fmt, count = struct.unpack_from("<hhh", vmad_bytes, 0)
    if ver < 1 or obj_fmt not in (1, 2) or count <= 0:
        return []
    p = 6
    names: List[str] = []
    # For single-handler door VMADs, the first handler name immediately follows the 6-byte header.
    if p + 2 <= len(vmad_bytes):
        nlen = struct.unpack_from("<H", vmad_bytes, p)[0]
        p += 2
        if p + nlen <= len(vmad_bytes):
            names.append(vmad_bytes[p : p + nlen].decode("utf-8", "replace"))
    return names


def inspect_target_plugin(esm_path: Path) -> Dict[str, Any]:
    """Walk the target interior plugin ESM completely and index records + cell memberships."""
    self_name = esm_path.name.lower()
    records: Dict[int, esm.Record] = {}
    refr_parent_cell: Dict[int, int] = {}
    cell_achrs: Dict[int, List[int]] = {}
    cells_canonical: Set[Tuple[str, int]] = set()

    with esm.Plugin(str(esm_path)) as pl:
        masters = plugin_masters(pl)
        tes4_sz = struct.unpack_from("<I", pl.buf, 4)[0]

        def walk(s: int, e: int, path: List[Tuple[int, bytes]]) -> None:
            off = s
            buf = pl.buf
            while off < e:
                sig = bytes(buf[off : off + 4])
                if sig == b"GRUP":
                    _, gsize, lbl, gt, _, _ = esm._GRP.unpack_from(buf, off)
                    walk(off + 24, off + gsize, path + [(gt, lbl)])
                    off += gsize
                else:
                    sz = struct.unpack_from("<I", buf, off + 4)[0]
                    rec = esm.Record.parse(buf, off)
                    records[rec.formid] = rec
                    if sig == b"CELL":
                        cells_canonical.add(canonical_form_key(rec.formid, masters, self_name))
                    elif sig in (b"REFR", b"ACHR"):
                        for gt, lbl in reversed(path):
                            if gt == 6:
                                cfid = struct.unpack("<I", lbl)[0]
                                refr_parent_cell[rec.formid] = cfid
                                if sig == b"ACHR":
                                    cell_achrs.setdefault(cfid, []).append(rec.formid)
                                break
                    off += 24 + sz

        walk(24 + tes4_sz, len(pl.buf), [])

    return {
        "self_name": self_name,
        "masters": masters,
        "records": records,
        "refr_parent_cell": refr_parent_cell,
        "cell_achrs": cell_achrs,
        "cells_canonical": cells_canonical,
    }


def verify_door_gate(config_path: Path) -> Tuple[bool, List[str], Dict[str, Any]]:
    """Run all door-table, target-cell, music, BA2, and zero-actor checks from `config_path`."""
    errors: List[str] = []
    cfg_dir = config_path.resolve().parent
    cfg = json.loads(config_path.read_text(encoding="utf-8"))

    door_table_path = resolve_cfg_path(cfg_dir, cfg["door_table_json"])
    plugin_esm_path = resolve_cfg_path(cfg_dir, cfg["plugin_esm"])
    installed_paths = [resolve_cfg_path(cfg_dir, p) for p in cfg.get("installed_esms", [])]
    staged_paths = [resolve_cfg_path(cfg_dir, p) for p in cfg.get("staged_esms", [])]
    main_ba2_raw = cfg.get("main_ba2", "")
    main_ba2_path = resolve_cfg_path(cfg_dir, main_ba2_raw) if main_ba2_raw else None

    expected_pairs = int(cfg.get("expected_pair_count", 8))
    target_cell_fid = parse_hex_int(cfg["target_cell_formid"])
    expected_tracks = int(cfg.get("expected_track_count", 8))
    expected_actors = int(cfg.get("expected_actor_count", 0))
    expected_handler = str(cfg.get("expected_door_handler_name", "")).strip()
    expected_pex = str(cfg.get("expected_door_pex", "")).strip()

    for label, p in [("door_table_json", door_table_path), ("plugin_esm", plugin_esm_path)]:
        if not p.is_file():
            return False, [f"Missing required input {label}: {p.name}"], {}

    for p in installed_paths:
        if not p.is_file():
            errors.append(f"Missing installed ESM: {p.name}")
    for p in staged_paths:
        if not p.is_file():
            errors.append(f"Missing staged ESM: {p.name}")
    if main_ba2_path is not None and not main_ba2_path.is_file():
        errors.append(f"Missing main BA2 archive: {main_ba2_path.name}")
    if errors:
        return False, errors, {}

    # 1. Load door table and verify pair structure
    dtable = json.loads(door_table_path.read_text(encoding="utf-8"))
    doors: List[Dict[str, Any]] = list(dtable.get("doors", []))
    if len(doors) != expected_pairs * 2:
        errors.append(f"Door count {len(doors)} != expected {expected_pairs * 2} ({expected_pairs} pairs)")

    by_pair: Dict[int, Dict[str, Dict[str, Any]]] = {}
    by_door_fid: Dict[int, Dict[str, Any]] = {}
    for row in doors:
        pnum = int(row.get("pair", row.get("pair_number")))
        direction = str(row["direction"])
        dfid = parse_hex_int(row["actone_door_refr_formid"])
        if dfid in by_door_fid:
            errors.append(f"Duplicate door REFR 0x{dfid:08X} in door table")
        by_door_fid[dfid] = row
        slot = by_pair.setdefault(pnum, {})
        if direction in slot:
            errors.append(f"Pair {pnum} has duplicate direction '{direction}'")
        slot[direction] = row

    if len(by_pair) != expected_pairs:
        errors.append(f"Distinct pair count {len(by_pair)} != expected {expected_pairs}")

    for pnum, slot in sorted(by_pair.items()):
        if "in" not in slot or "out" not in slot:
            errors.append(f"Pair {pnum} incomplete directions: {sorted(slot.keys())}")
            continue
        in_fid = parse_hex_int(slot["in"]["actone_door_refr_formid"])
        in_rec = parse_hex_int(slot["in"]["actone_reciprocal_refr_formid"])
        out_fid = parse_hex_int(slot["out"]["actone_door_refr_formid"])
        out_rec = parse_hex_int(slot["out"]["actone_reciprocal_refr_formid"])
        if in_rec != out_fid or out_rec != in_fid:
            errors.append(
                f"Pair {pnum} non-reciprocal table links: in 0x{in_fid:08X}->0x{in_rec:08X}, "
                f"out 0x{out_fid:08X}->0x{out_rec:08X}"
            )

    # 2. Index CELLs across all installed + staged plugins
    tgt = inspect_target_plugin(plugin_esm_path)
    universe_cells: Set[Tuple[str, int]] = set(tgt["cells_canonical"])
    for p in installed_paths + staged_paths:
        if p.resolve() == plugin_esm_path.resolve():
            continue
        universe_cells.update(index_plugin_cells_fast(p))

    records: Dict[int, esm.Record] = tgt["records"]
    refr_parent: Dict[int, int] = tgt["refr_parent_cell"]
    masters: List[str] = tgt["masters"]
    self_name: str = tgt["self_name"]

    # 3. Verify every door REFR in plugin_esm + parent/target CELL existence
    verified_doors = 0
    for row in doors:
        dfid = parse_hex_int(row["actone_door_refr_formid"])
        rfid = parse_hex_int(row["actone_reciprocal_refr_formid"])
        want_base = parse_hex_int(row["actone_base_door_formid"])
        want_parent_cell = parse_hex_int(row.get("parent_cell_formid", row.get("actone_parent_cell_formid")))
        want_target_cell = parse_hex_int(row.get("target_cell_formid", row.get("actone_target_cell_formid")))

        parent_key = canonical_form_key(want_parent_cell, masters, self_name)
        target_key = canonical_form_key(want_target_cell, masters, self_name)
        if parent_key not in universe_cells:
            errors.append(f"Door 0x{dfid:08X} parent CELL 0x{want_parent_cell:08X} ({parent_key[0]}:0x{parent_key[1]:06X}) missing from installed+staged plugins")
        if target_key not in universe_cells:
            errors.append(f"Door 0x{dfid:08X} target CELL 0x{want_target_cell:08X} ({target_key[0]}:0x{target_key[1]:06X}) missing from installed+staged plugins")

        rec = records.get(dfid)
        if rec is None or rec.sig != b"REFR":
            errors.append(f"Door REFR 0x{dfid:08X} missing in {plugin_esm_path.name}")
            continue
        if not (rec.flags & PERSISTENT_FLAG):
            errors.append(f"Door REFR 0x{dfid:08X} missing Persistent 0x400 flag")

        actual_parent = refr_parent.get(dfid)
        if actual_parent != want_parent_cell:
            errors.append(
                f"Door REFR 0x{dfid:08X} placed in CELL {hex(actual_parent) if actual_parent else None} "
                f"!= table parent 0x{want_parent_cell:08X}"
            )

        nd = rec.get(b"NAME")
        got_base = struct.unpack_from("<I", nd, 0)[0] if nd and len(nd) >= 4 else 0
        if got_base != want_base:
            errors.append(f"Door REFR 0x{dfid:08X} base 0x{got_base:08X} != expected 0x{want_base:08X}")
        if ((want_base >> 24) & 0xFF) == len(masters):
            brec = records.get(want_base)
            if brec is None or brec.sig != b"DOOR":
                errors.append(f"Door REFR 0x{dfid:08X} authored base DOOR 0x{want_base:08X} missing in {plugin_esm_path.name}")

        dd = rec.get(b"DATA")
        if not dd or len(dd) < 12:
            errors.append(f"Door REFR 0x{dfid:08X} missing DATA position")
        else:
            got_pos = struct.unpack_from("<3f", dd, 0)
            want_pos = tuple(float(v) for v in row.get("local_pos_m", row.get("actone_local_pos_m")))
            pos_err = math.dist(got_pos, want_pos)
            if pos_err > POS_TOL_M:
                errors.append(f"Door REFR 0x{dfid:08X} position error {pos_err:.4f}m > {POS_TOL_M:.2f}m")

        xt = rec.get(b"XTEL")
        if not xt or len(xt) < 32:
            errors.append(f"Door REFR 0x{dfid:08X} missing 32-byte XTEL subrecord")
        else:
            xt_tgt = struct.unpack_from("<I", xt, 0)[0]
            if xt_tgt != rfid:
                errors.append(f"Door REFR 0x{dfid:08X} XTEL target 0x{xt_tgt:08X} != expected 0x{rfid:08X}")

        recip_rec = records.get(rfid)
        if recip_rec is None or recip_rec.sig != b"REFR":
            errors.append(f"Door REFR 0x{dfid:08X} reciprocal REFR 0x{rfid:08X} missing in {plugin_esm_path.name}")
        else:
            rxt = recip_rec.get(b"XTEL")
            rxt_tgt = struct.unpack_from("<I", rxt, 0)[0] if rxt and len(rxt) >= 32 else 0
            if rxt_tgt != dfid:
                errors.append(f"Reciprocal REFR 0x{rfid:08X} XTEL target 0x{rxt_tgt:08X} does not point back to 0x{dfid:08X}")
            recip_parent = refr_parent.get(rfid)
            if recip_parent != want_target_cell:
                errors.append(
                    f"Door REFR 0x{dfid:08X} target CELL 0x{want_target_cell:08X} != "
                    f"reciprocal parent {hex(recip_parent) if recip_parent else None}"
                )

        if expected_handler:
            vmad = rec.get(b"VMAD")
            if not vmad:
                errors.append(f"Door REFR 0x{dfid:08X} missing VMAD handler attachment")
            else:
                hnames = [n.lower() for n in parse_vmad_handler_names(vmad)]
                if expected_handler.lower() not in hnames:
                    errors.append(f"Door REFR 0x{dfid:08X} VMAD handlers {hnames} missing '{expected_handler}'")

        verified_doors += 1

    # 4. Target interior CELL: XCMO -> MUSC -> MUST tracks + 0 placed ACHR actors
    tcell = records.get(target_cell_fid)
    track_fids: List[int] = []
    musc_fid = 0
    actor_count = len(tgt["cell_achrs"].get(target_cell_fid, []))

    if tcell is None or tcell.sig != b"CELL":
        errors.append(f"Target interior CELL 0x{target_cell_fid:08X} missing in {plugin_esm_path.name}")
    else:
        cdata = tcell.get(b"DATA")
        if not cdata or not (cdata[0] & 0x1):
            errors.append(f"Target CELL 0x{target_cell_fid:08X} lacks Interior flag")
        xcmo = tcell.get(b"XCMO")
        if not xcmo or len(xcmo) < 4:
            errors.append(f"Target CELL 0x{target_cell_fid:08X} missing XCMO music subrecord")
        else:
            musc_fid = struct.unpack_from("<I", xcmo, 0)[0]
            if ((musc_fid >> 24) & 0xFF) != len(masters):
                errors.append(f"Target CELL 0x{target_cell_fid:08X} XCMO 0x{musc_fid:08X} is not an authored record in {plugin_esm_path.name}")
            mrec = records.get(musc_fid)
            if mrec is None or mrec.sig != b"MUSC":
                errors.append(f"Target CELL 0x{target_cell_fid:08X} XCMO 0x{musc_fid:08X} missing MUSC record")
            else:
                tnam = mrec.get(b"TNAM") or b""
                if len(tnam) % 4 != 0:
                    errors.append(f"MUSC 0x{musc_fid:08X} malformed TNAM length {len(tnam)}")
                else:
                    track_fids = list(struct.unpack(f"<{len(tnam) // 4}I", tnam)) if tnam else []
                    if len(track_fids) != expected_tracks or len(set(track_fids)) != expected_tracks:
                        errors.append(
                            f"MUSC 0x{musc_fid:08X} track count {len(track_fids)} "
                            f"(unique={len(set(track_fids))}) != expected {expected_tracks}"
                        )
                    for tfid in track_fids:
                        trec = records.get(tfid)
                        if trec is None or trec.sig != b"MUST":
                            errors.append(f"MUSC 0x{musc_fid:08X} references missing MUST 0x{tfid:08X}")
                            continue
                        cnam = trec.get(b"CNAM")
                        mtsh = trec.get(b"MTSH")
                        if not cnam or len(cnam) != 4:
                            errors.append(f"MUST 0x{tfid:08X} missing 4-byte CNAM track type")
                        if not mtsh or len(mtsh) != 40 or mtsh[0:16] == bytes(16) or mtsh[16:32] == bytes(16):
                            errors.append(f"MUST 0x{tfid:08X} invalid 40-byte MTSH start/stop Wwise GUIDs")

        if actor_count != expected_actors:
            errors.append(f"Target CELL 0x{target_cell_fid:08X} has {actor_count} placed ACHR record(s) != expected {expected_actors}")

    # 5. Optional Main BA2 Wwise soundbank (.bnk/.json/.wem) & door .pex check
    ba2_stats: Dict[str, int] = {}
    if main_ba2_path is not None:
        arc = Ba2(str(main_ba2_path))
        bnk_entries = [e for e in arc.entries if e.name.replace("\\", "/").lower().startswith("sound/soundbanks/") and e.name.lower().endswith(".bnk")]
        json_entries = [e for e in arc.entries if e.name.replace("\\", "/").lower().startswith("sound/soundbanks/") and e.name.lower().endswith(".json")]
        wem_entries = [e for e in arc.entries if e.name.replace("\\", "/").lower().startswith("sound/soundbanks/") and e.name.lower().endswith(".wem")]
        ba2_stats = {
            "total_entries": len(arc.entries),
            "bnk_count": len(bnk_entries),
            "json_count": len(json_entries),
            "wem_count": len(wem_entries),
        }
        if len(bnk_entries) < 1:
            errors.append(f"{main_ba2_path.name} missing sound/soundbanks/*.bnk")
        else:
            braw = arc.read(bnk_entries[0].name)
            if len(braw) < 36 or braw[:4] != b"BKHD" or struct.unpack_from("<I", braw, 8)[0] != WWISE_BANK_VERSION or b"HIRC" not in braw:
                errors.append(f"{main_ba2_path.name} soundbank {bnk_entries[0].name} lacks valid v{WWISE_BANK_VERSION} BKHD/HIRC")
        if len(json_entries) < 1:
            errors.append(f"{main_ba2_path.name} missing sound/soundbanks/*.json")
        if len(wem_entries) < expected_tracks:
            errors.append(f"{main_ba2_path.name} .wem count {len(wem_entries)} < expected {expected_tracks}")
        compressed_audio = [e.name for e in (bnk_entries + wem_entries) if e.packed != 0]
        if compressed_audio:
            errors.append(f"{main_ba2_path.name} audio entries must be uncompressed (packed==0) for streaming: {compressed_audio[:3]}")
        if expected_pex and arc.find(expected_pex) is None:
            errors.append(f"{main_ba2_path.name} missing compiled door handler '{expected_pex}'")

    metrics = {
        "pairs_checked": len(by_pair),
        "doors_checked": verified_doors,
        "universe_cells": len(universe_cells),
        "musc_formid": f"0x{musc_fid:08X}" if musc_fid else "NONE",
        "must_tracks": len(track_fids),
        "placed_actors": actor_count,
        **ba2_stats,
    }
    return len(errors) == 0, errors, metrics


# -----------------------------------------------------------------------------
# Pure-stdlib synthetic fixture builder & --selftest
# -----------------------------------------------------------------------------
def _pack_sub(sig: bytes, data: bytes) -> bytes:
    return sig + struct.pack("<H", len(data)) + data


def _pack_rec(sig: bytes, fid: int, flags: int, subs: Sequence[Tuple[bytes, bytes]], ver: int = 581) -> bytes:
    body = b"".join(_pack_sub(s, d) for s, d in subs)
    return sig + struct.pack("<IIIIHH", len(body), flags, fid, 0, ver, 0) + body


def _pack_grup(label: bytes, gtype: int, payload: bytes) -> bytes:
    return b"GRUP" + struct.pack("<I", 24 + len(payload)) + label + struct.pack("<iII", gtype, 0, 0) + payload


def _pack_vmad_minimal(handler_name: str) -> bytes:
    nb = handler_name.encode("utf-8")
    return struct.pack("<hhhH", 6, 2, 1, len(nb)) + nb + struct.pack("<BBH", 0, 0, 0)


def _write_synth_ba2_gnrl(path: Path, files: Sequence[Tuple[str, bytes]]) -> None:
    count = len(files)
    data_start = 32 + 36 * count
    entries_buf = bytearray()
    payload_buf = bytearray()
    names_buf = bytearray()
    cur_off = data_start
    for name, data in files:
        nb = name.encode("utf-8")
        entries_buf.extend(struct.pack("<I4sIIQIII", 0, b"\x00\x00\x00\x00", 0, 0, cur_off, 0, len(data), 0xBAADF00D))
        payload_buf.extend(data)
        names_buf.extend(struct.pack("<H", len(nb)) + nb)
        cur_off += len(data)
    header = struct.pack("<4sI4sIQ", b"BTDX", 2, b"GNRL", count, cur_off) + bytes(8)
    path.write_bytes(header + bytes(entries_buf) + bytes(payload_buf) + bytes(names_buf))


def build_synthetic_fixture(
    td: Path,
    *,
    omit_esm_pair2: bool = False,
    omit_table_one_door: bool = False,
    broken_target_cell: bool = False,
    omit_music: bool = False,
    inject_actor: bool = False,
) -> Path:
    """Create a 100% synthetic 2-pair + 8-track + 0-actor fixture in `td` and return config.json."""
    base_esm = td / "SynthBase.esm"
    base_tes4 = _pack_rec(b"TES4", 0, 1, [(b"HEDR", struct.pack("<fII", 0.96, 2, 0x800))])
    base_door = _pack_rec(b"DOOR", 0x00000100, 0, [(b"EDID", b"SynthInvisibleDoor\x00")])
    base_esm.write_bytes(base_tes4 + _pack_grup(b"DOOR", 0, base_door))

    core_esm = td / "SynthWorldCore.esm"
    core_tes4 = _pack_rec(
        b"TES4",
        0,
        1,
        [
            (b"HEDR", struct.pack("<fII", 0.96, 3, 0x800)),
            (b"MAST", b"SynthBase.esm\x00"),
            (b"DATA", struct.pack("<Q", 0)),
        ],
    )
    core_wrld = _pack_rec(b"WRLD", 0x01000010, 0, [(b"EDID", b"SynthWorld\x00")])
    core_top_cell = _pack_rec(b"CELL", 0x01000020, 0, [(b"DATA", struct.pack("<I", 0))])
    core_esm.write_bytes(
        core_tes4 + _pack_grup(b"WRLD", 0, core_wrld + _pack_grup(struct.pack("<I", 0x01000010), 1, core_top_cell))
    )

    # 8 synthetic MUST records + 1 MUSC record
    must_recs = bytearray()
    must_fids: List[int] = []
    for idx in range(8):
        mfid = 0x02005010 + idx
        must_fids.append(mfid)
        mtsh = bytes([idx + 1]) * 16 + bytes([idx + 0x21]) * 16 + bytes(8)
        must_recs.extend(
            _pack_rec(
                b"MUST",
                mfid,
                0,
                [
                    (b"EDID", f"SynthTrack_{idx:02d}\x00".encode("ascii")),
                    (b"CNAM", struct.pack("<I", 0x6ED7E048)),
                    (b"MTSH", mtsh),
                ],
            )
        )
    musc_fid = 0x02005001
    musc_rec = _pack_rec(
        b"MUSC",
        musc_fid,
        0,
        [
            (b"EDID", b"SynthDungeonMusic\x00"),
            (b"TNAM", struct.pack(f"<{len(must_fids)}I", *must_fids)),
        ],
    )

    cell_subs = [(b"EDID", b"SynthTargetInterior\x00"), (b"DATA", struct.pack("<I", 1))]
    if not omit_music:
        cell_subs.append((b"XCMO", struct.pack("<I", musc_fid)))
    int_cell_fid = 0x02001001
    int_cell = _pack_rec(b"CELL", int_cell_fid, 0, cell_subs)

    vmad_blob = _pack_vmad_minimal("SynthDoorHandler")
    own_door_base = _pack_rec(b"DOOR", 0x02001002, 0, [(b"EDID", b"SynthOwnDoor\x00")])

    # Pair 1: 0x02001010 (ext in) <-> 0x02001011 (int out)
    ext_d1 = _pack_rec(
        b"REFR",
        0x02001010,
        PERSISTENT_FLAG,
        [
            (b"VMAD", vmad_blob),
            (b"NAME", struct.pack("<I", 0x00000100)),
            (b"XTEL", struct.pack("<I6fI", 0x02001011, 1.0, 2.0, 0.0, 0.0, 0.0, 0.0, 0)),
            (b"DATA", struct.pack("<6f", 10.0, 20.0, 3.0, 0.0, 0.0, 0.0)),
        ],
    )
    int_d1 = _pack_rec(
        b"REFR",
        0x02001011,
        PERSISTENT_FLAG,
        [
            (b"VMAD", vmad_blob),
            (b"NAME", struct.pack("<I", 0x02001002)),
            (b"XTEL", struct.pack("<I6fI", 0x02001010, 11.0, 20.0, 3.0, 0.0, 0.0, 0.0, 0)),
            (b"DATA", struct.pack("<6f", 0.0, 2.0, 0.0, 0.0, 0.0, 0.0)),
        ],
    )
    # Pair 2: 0x02001012 (ext in) <-> 0x02001013 (int out)
    ext_d2 = _pack_rec(
        b"REFR",
        0x02001012,
        PERSISTENT_FLAG,
        [
            (b"VMAD", vmad_blob),
            (b"NAME", struct.pack("<I", 0x02001002)),
            (b"XTEL", struct.pack("<I6fI", 0x02001013, 5.0, 6.0, 0.0, 0.0, 0.0, 0.0, 0)),
            (b"DATA", struct.pack("<6f", 30.0, 40.0, 3.0, 0.0, 0.0, 0.0)),
        ],
    )
    int_d2 = _pack_rec(
        b"REFR",
        0x02001013,
        PERSISTENT_FLAG,
        [
            (b"VMAD", vmad_blob),
            (b"NAME", struct.pack("<I", 0x02001002)),
            (b"XTEL", struct.pack("<I6fI", 0x02001012, 31.0, 40.0, 3.0, 0.0, 0.0, 0.0, 0)),
            (b"DATA", struct.pack("<6f", 5.0, 5.0, 0.0, 0.0, 0.0, 0.0)),
        ],
    )

    int_pers_payload = int_d1 if omit_esm_pair2 else (int_d1 + int_d2)
    ext_pers_payload = ext_d1 if omit_esm_pair2 else (ext_d1 + ext_d2)
    int_temp_payload = b""
    if inject_actor:
        int_temp_payload = _pack_rec(
            b"ACHR",
            0x02001099,
            0,
            [(b"NAME", struct.pack("<I", 0x02001098)), (b"DATA", struct.pack("<6f", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0))],
        )

    int_children = _pack_grup(struct.pack("<I", int_cell_fid), 8, int_pers_payload)
    if int_temp_payload:
        int_children += _pack_grup(struct.pack("<I", int_cell_fid), 9, int_temp_payload)

    plug_tes4 = _pack_rec(
        b"TES4",
        0,
        1,
        [
            (b"HEDR", struct.pack("<fII", 0.96, 20, 0x800)),
            (b"MAST", b"SynthBase.esm\x00"),
            (b"DATA", struct.pack("<Q", 0)),
            (b"MAST", b"SynthWorldCore.esm\x00"),
            (b"DATA", struct.pack("<Q", 0)),
        ],
    )
    plug_esm = td / "SynthActPlugin.esm"
    plug_bytes = (
        plug_tes4
        + _pack_grup(b"DOOR", 0, own_door_base)
        + (b"" if omit_music else (_pack_grup(b"MUST", 0, bytes(must_recs)) + _pack_grup(b"MUSC", 0, musc_rec)))
        + _pack_grup(
            b"CELL",
            0,
            _pack_grup(
                struct.pack("<i", 1),
                2,
                _pack_grup(
                    struct.pack("<i", 0),
                    3,
                    int_cell + _pack_grup(struct.pack("<I", int_cell_fid), 6, int_children),
                ),
            ),
        )
        + _pack_grup(
            b"WRLD",
            0,
            core_wrld
            + _pack_grup(
                struct.pack("<I", 0x01000010),
                1,
                core_top_cell
                + _pack_grup(
                    struct.pack("<I", 0x01000020),
                    6,
                    _pack_grup(struct.pack("<I", 0x01000020), 8, ext_pers_payload),
                ),
            ),
        )
    )
    plug_esm.write_bytes(plug_bytes)

    # Synthetic BA2 with v140 BKHD+HIRC .bnk, .json, 8 uncompressed .wem files, and compiled .pex
    bnk_payload = b"BKHD" + struct.pack("<IIII", 16, WWISE_BANK_VERSION, 12345, 1) + bytes(8) + b"HIRC" + struct.pack("<II", 4, 0)
    ba2_files: List[Tuple[str, bytes]] = [
        ("scripts\\synthdoorhandler.pex", b"\xFA\x57\xC0\xDE\x00\x00\x00\x00"),
        ("sound\\soundbanks\\12345.bnk", bnk_payload),
        ("sound\\soundbanks\\12345.json", b'{"SoundBanksInfo":{}}'),
    ]
    for idx in range(8):
        ba2_files.append((f"sound\\soundbanks\\{1000 + idx}.wem", b"RIFF\x04\x00\x00\x00WAVE"))
    main_ba2 = td / "SynthActPlugin - Main.ba2"
    _write_synth_ba2_gnrl(main_ba2, ba2_files)

    tgt_cell_p2 = "0x02999999" if broken_target_cell else "0x02001001"
    table_doors = [
        {
            "pair": 1,
            "direction": "in",
            "actone_door_refr_formid": "0x02001010",
            "actone_reciprocal_refr_formid": "0x02001011",
            "actone_base_door_formid": "0x00000100",
            "parent_cell_formid": "0x01000020",
            "target_cell_formid": "0x02001001",
            "local_pos_m": [10.0, 20.0, 3.0],
        },
        {
            "pair": 1,
            "direction": "out",
            "actone_door_refr_formid": "0x02001011",
            "actone_reciprocal_refr_formid": "0x02001010",
            "actone_base_door_formid": "0x02001002",
            "parent_cell_formid": "0x02001001",
            "target_cell_formid": "0x01000020",
            "local_pos_m": [0.0, 2.0, 0.0],
        },
        {
            "pair": 2,
            "direction": "in",
            "actone_door_refr_formid": "0x02001012",
            "actone_reciprocal_refr_formid": "0x02001013",
            "actone_base_door_formid": "0x02001002",
            "parent_cell_formid": "0x01000020",
            "target_cell_formid": tgt_cell_p2,
            "local_pos_m": [30.0, 40.0, 3.0],
        },
        {
            "pair": 2,
            "direction": "out",
            "actone_door_refr_formid": "0x02001013",
            "actone_reciprocal_refr_formid": "0x02001012",
            "actone_base_door_formid": "0x02001002",
            "parent_cell_formid": "0x02001001",
            "target_cell_formid": "0x01000020",
            "local_pos_m": [5.0, 5.0, 0.0],
        },
    ]
    if omit_table_one_door:
        table_doors = table_doors[:2]

    table_path = td / "door_table.json"
    table_path.write_text(json.dumps({"doors": table_doors}, indent=2), encoding="utf-8")

    cfg_path = td / "gate_config.json"
    cfg_path.write_text(
        json.dumps(
            {
                "door_table_json": str(table_path),
                "plugin_esm": str(plug_esm),
                "main_ba2": str(main_ba2),
                "installed_esms": [str(base_esm), str(core_esm)],
                "staged_esms": [str(plug_esm)],
                "expected_pair_count": 2,
                "target_cell_formid": "0x02001001",
                "expected_track_count": 8,
                "expected_actor_count": 0,
                "expected_door_handler_name": "SynthDoorHandler",
                "expected_door_pex": "scripts/synthdoorhandler.pex",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return cfg_path


def run_selftest(tmp_dir: Optional[str] = None) -> int:
    base = tmp_dir or os.environ.get("TEMP") or tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)
    controls = [
        ("neg_removed_esm_door_pair", {"omit_esm_pair2": True}, False, "missing in"),
        ("neg_removed_table_door_pair", {"omit_table_one_door": True}, False, "Door count"),
        ("neg_missing_target_cell", {"broken_target_cell": True}, False, "target CELL"),
        ("neg_missing_music_xcmo", {"omit_music": True}, False, "XCMO"),
        ("neg_placed_actor_in_cell", {"inject_actor": True}, False, "placed ACHR"),
        ("pos_complete_valid_set", {}, True, ""),
    ]
    for cname, kwargs, want_ok, want_substr in controls:
        with tempfile.TemporaryDirectory(prefix=f"door_gate_{cname}_", dir=base) as td:
            cfg_p = build_synthetic_fixture(Path(td), **kwargs)
            ok, errs, _metrics = verify_door_gate(cfg_p)
            if ok != want_ok or (not want_ok and want_substr and not any(want_substr in e for e in errs)):
                print(f"SELFTEST [{cname}]: FAIL (got ok={ok}, want={want_ok}, errs={errs})")
                return 1
            detail = "0 errors" if ok else errs[0]
            print(f"SELFTEST [{cname}]: PASS ({detail})")
    print("SELFTEST OVERALL: PASS (5/5 negative controls rejected + complete set accepted)")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true", help="Run synthetic fail/pass selftest controls")
    ap.add_argument("--tmp-dir", default="", help="Optional temp directory for --selftest")
    ap.add_argument("--config", default="", help="Path to JSON gate configuration")
    ap.add_argument("--out", default="", help="Optional path to write verification report")
    args = ap.parse_args(argv)

    if args.selftest:
        return run_selftest(args.tmp_dir or None)

    if not args.config:
        ap.error("--config is required when not running --selftest")

    ok, errs, metrics = verify_door_gate(Path(args.config))
    kv = " ".join(f"{k}={v}" for k, v in metrics.items())
    lines = [
        f"CHECK_CORVEGA_DOORS: {'PASS' if ok else 'FAIL'}",
        f"METRICS: {kv}",
    ]
    if errs:
        lines.append(f"ERRORS ({len(errs)}):")
        for e in errs:
            lines.append(f"  - {e}")
    report_txt = "\n".join(lines) + "\n"
    print(report_txt, end="")
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(report_txt, encoding="utf-8", newline="\n")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
