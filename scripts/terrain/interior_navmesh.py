"""Convert Fallout 4 interior NAVM records into Starfield v17 NAVM + NAVI/NVMI records.

Reads Fallout 4 interior NAVM records directly from Fallout4.esm (and optional extra master/DLC
plugins in load order), converts every interior cell's navmesh(es) to Starfield v17 NVNM + NVMI
(preserving both single-NAVM and multi-NAVM intra-cell portal links and remapping door triangles
to converted Starfield DOOR references by 3D proximity), inserts the NAVM records into each
cell's temporary children group, creates or losslessly merges NAVI 0x00000FF1, validates every
converted cell with `fo4sf.navmesh.validate`, and writes the updated plugin + formids.json
atomically without mutating hard-linked inputs.

Ported from branch `gemini/prep-interiors-port` (`scripts/terrain/interior_navmesh.py`).

Usage:
  python scripts/terrain/interior_navmesh.py --port <port_dir> --fo4-esm <Fallout4.esm>
         [--extra-esm <DLC.esm> ...] [--plugin-name FO4Port.esm] [--edid-prefix FO4Port]
         [--cells CellA,CellB] [--out-report <navmesh_report.json>]
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import math
import mmap
import os
from pathlib import Path
import struct
import sys
import sysconfig
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple
import zlib

try:
    import numpy as np
except ModuleNotFoundError:
    _user_purelib = sysconfig.get_path("purelib", f"{os.name}_user")
    if _user_purelib and os.path.isdir(_user_purelib) and _user_purelib not in sys.path:
        sys.path.append(_user_purelib)
    import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (os.path.join(ROOT, "src"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fo4sf import fo4land, navmesh as navm  # noqa: E402
import vmad_patch  # noqa: E402

UNITS_PER_METRE = 70.0
COMPRESSED_FLAG = 0x00040000
DELETED_FLAG = 0x00000020
CELL_INTERIOR_FLAG = 0x0001
NAVI_FID = 0x00000FF1
NAVM_VERSION = 581
GROUP_CELL_CHILDREN = 6
GROUP_PERSISTENT = 8
GROUP_TEMPORARY = 9


def _iter_subrecords(raw: bytes) -> Iterable[Tuple[bytes, bytes]]:
    pos = 0
    end = len(raw)
    large: Optional[int] = None
    while pos + 6 <= end:
        sig = raw[pos : pos + 4]
        sz = struct.unpack_from("<H", raw, pos + 4)[0]
        pos += 6
        if sig == b"XXXX" and sz == 4 and pos + 4 <= end:
            large = struct.unpack_from("<I", raw, pos)[0]
            pos += 4
            continue
        if large is not None:
            sz = large
            large = None
        if pos + sz > end:
            raise ValueError(f"truncated subrecord {sig!r} ({sz} B at {pos}/{end})")
        yield sig, raw[pos : pos + sz]
        pos += sz


def _pack_subrecord(sig: bytes, payload: bytes) -> bytes:
    if len(payload) > 0xFFFF:
        return (
            b"XXXX"
            + struct.pack("<HI", 4, len(payload))
            + sig
            + struct.pack("<H", 0)
            + payload
        )
    return sig + struct.pack("<H", len(payload)) + payload


def _pack_subrecords(subs: Sequence[Tuple[bytes, bytes]]) -> bytes:
    return b"".join(_pack_subrecord(s, d) for s, d in subs)


def _decompressed_body(rec: vmad_patch.Record) -> bytes:
    if rec.flags & COMPRESSED_FLAG:
        return zlib.decompress(rec.data[4:])
    return rec.data


def _record_edid(rec: vmad_patch.Record) -> str:
    for s, d in _iter_subrecords(_decompressed_body(rec)):
        if s == b"EDID":
            return d.rstrip(b"\x00").decode("cp1252", errors="replace")
    return ""


def _record_pos(rec: vmad_patch.Record) -> Optional[Tuple[float, float, float]]:
    for s, d in _iter_subrecords(_decompressed_body(rec)):
        if s == b"DATA" and len(d) >= 24:
            x, y, z = struct.unpack_from("<3f", d, 0)
            return (float(x), float(y), float(z))
    return None


def _record_name(rec: vmad_patch.Record) -> Optional[int]:
    for s, d in _iter_subrecords(_decompressed_body(rec)):
        if s == b"NAME" and len(d) >= 4:
            return struct.unpack_from("<I", d, 0)[0]
    return None


def _record_has_xtel(rec: vmad_patch.Record) -> bool:
    for s, _d in _iter_subrecords(_decompressed_body(rec)):
        if s == b"XTEL":
            return True
    return False


def _make_record(sig: bytes, fid: int, flags: int, subs: Sequence[Tuple[bytes, bytes]], version: int = NAVM_VERSION) -> vmad_patch.Record:
    body = _pack_subrecords(subs)
    hdr = sig + struct.pack("<IIIIHH", len(body), flags, fid, 0, version, 0)
    return vmad_patch.Record(hdr, body)


def read_fo4_interior_navmeshes(
    esm_paths: Sequence[str],
    wanted_cells_casefold: Optional[Set[str]] = None,
) -> Dict[str, Dict]:
    """Read FO4 interior CELL NAVM NVNM blobs and REFR positions (metres) in plugin load order.

    Returns `{cell_edid_lower: {"edid": str, "navms": {fo4_navm_fid: nvnm_bytes}, "refr_pos_m": {fo4_refr_fid: (x,y,z)}}}`.
    Later plugins override earlier NAVMs / REFRs; records flagged Deleted (0x20) are removed.
    """
    cells_by_fid: Dict[int, str] = {}
    out: Dict[str, Dict] = {}

    for path in esm_paths:
        if not path or not os.path.isfile(path):
            raise FileNotFoundError(f"FO4 plugin not found: {path}")
        with open(path, "rb") as f:
            mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                mv = memoryview(mm)
                if len(mv) < 24 or bytes(mv[:4]) != b"TES4":
                    raise ValueError(f"{path}: not a TES4 plugin")
                tsize = struct.unpack_from("<I", mv, 4)[0]
                end = len(mv)

                def walk(start: int, stop: int, cur_cell_key: Optional[str] = None) -> None:
                    p = start
                    ck = cur_cell_key
                    while p + 24 <= stop:
                        sig = bytes(mv[p : p + 4])
                        sz = struct.unpack_from("<I", mv, p + 4)[0]
                        if sig == b"GRUP":
                            lbl = bytes(mv[p + 8 : p + 12])
                            gt = struct.unpack_from("<i", mv, p + 12)[0]
                            gend = p + sz
                            if gt == 0:
                                if lbl == b"CELL":
                                    walk(p + 24, gend, None)
                            elif gt in (2, 3):
                                walk(p + 24, gend, None)
                            elif gt == 6:
                                cfid = struct.unpack_from("<I", lbl, 0)[0]
                                ckey = cells_by_fid.get(cfid)
                                if ckey is not None:
                                    walk(p + 24, gend, ckey)
                            elif gt in (8, 9) and ck is not None:
                                walk(p + 24, gend, ck)
                            p = gend
                            continue

                        flags = struct.unpack_from("<I", mv, p + 8)[0]
                        fid = struct.unpack_from("<I", mv, p + 12)[0]
                        rend = p + 24 + sz
                        if sig == b"CELL":
                            if flags & DELETED_FLAG:
                                old_k = cells_by_fid.pop(fid, None)
                                if old_k:
                                    out.pop(old_k, None)
                                ck = None
                            else:
                                raw = bytes(mv[p + 24 : rend])
                                body = zlib.decompress(raw[4:]) if (flags & COMPRESSED_FLAG) else raw
                                edid = ""
                                cflags = 0
                                for ss, sd in _iter_subrecords(body):
                                    if ss == b"EDID":
                                        edid = sd.rstrip(b"\x00").decode("cp1252", errors="replace")
                                    elif ss == b"DATA" and len(sd) >= 2:
                                        cflags = struct.unpack_from("<H", sd, 0)[0]
                                if (cflags & CELL_INTERIOR_FLAG) and edid:
                                    el = edid.casefold()
                                    if wanted_cells_casefold is None or el in wanted_cells_casefold:
                                        cells_by_fid[fid] = el
                                        out.setdefault(el, {"edid": edid, "navms": {}, "refr_pos_m": {}})
                                        ck = el
                                    else:
                                        ck = None
                                else:
                                    ck = None
                        elif ck is not None:
                            entry = out[ck]
                            if sig == b"NAVM":
                                if flags & DELETED_FLAG:
                                    entry["navms"].pop(fid, None)
                                else:
                                    raw = bytes(mv[p + 24 : rend])
                                    body = zlib.decompress(raw[4:]) if (flags & COMPRESSED_FLAG) else raw
                                    for ss, sd in _iter_subrecords(body):
                                        if ss == b"NVNM":
                                            entry["navms"][fid] = sd
                                            break
                            elif sig == b"REFR":
                                if flags & DELETED_FLAG:
                                    entry["refr_pos_m"].pop(fid, None)
                                else:
                                    raw = bytes(mv[p + 24 : rend])
                                    body = zlib.decompress(raw[4:]) if (flags & COMPRESSED_FLAG) else raw
                                    for ss, sd in _iter_subrecords(body):
                                        if ss == b"DATA" and len(sd) >= 24:
                                            x, y, z = struct.unpack_from("<3f", sd, 0)
                                            entry["refr_pos_m"][fid] = (
                                                x / UNITS_PER_METRE,
                                                y / UNITS_PER_METRE,
                                                z / UNITS_PER_METRE,
                                            )
                                            break
                        p = rend

                walk(24 + tsize, end)
                mv.release()
            finally:
                mm.close()

    return out


def convert_cell_fo4_navms(
    fo4_navms: Dict[int, bytes],
    navm_fid_map: Dict[int, int],
    new_cell_fid: int,
    fo4_refr_positions_m: Dict[int, Tuple[float, float, float]],
    sf_door_refs: Sequence[Tuple[int, Tuple[float, float, float]]],
    door_match_tol_m: float = 0.5,
) -> Tuple[Dict[int, navm.Nvnm], Dict[int, navm.Nvmi], dict]:
    """Convert all FO4 v15 interior NAVMs of a single cell into validated Starfield v17 NVNM + NVMI.

    Supports both single-NAVM and multi-NAVM cells, remapping all symmetric intra-cell links
    across `navm_fid_map`, scaling coordinates/heights/waypoints by 1/70, matching door triangles
    to converted Starfield DOOR references, and validating the complete cell navmesh graph.
    """
    parsed_fo4: Dict[int, navm.Nvnm] = {}
    for fo4_fid, raw in sorted(fo4_navms.items()):
        m = navm.parse(raw, layout="fo4")
        if m.world != 0:
            raise ValueError(f"expected interior FO4 NAVM (world=0), got 0x{m.world:08X} for 0x{fo4_fid:08X}")
        parsed_fo4[fo4_fid] = m

    # Precompute symmetric intra-cell link edges: keep edge (fo4_fid, ti, k) iff target navmesh
    # is in this cell and target's (t2, k2) links back to (fo4_fid, ti, k).
    valid_edge_links: Dict[Tuple[int, int, int], Tuple[int, int, int, int]] = {}
    for fo4_fid, m in parsed_fo4.items():
        nt = len(m.triangles)
        for ti in range(nt):
            fl = int(m.triangles["flags"][ti])
            for k in range(3):
                if not (fl & navm.EDGE_LINK_BITS[k]):
                    continue
                li = int(m.triangles["e"][ti][k])
                if not (0 <= li < len(m.links)):
                    continue
                L = m.links[li]
                tgt_fo4 = int(L["navmesh"])
                if tgt_fo4 not in parsed_fo4:
                    continue
                other = parsed_fo4[tgt_fo4]
                t2, k2 = int(L["tri"]), int(L["edge"])
                if not (0 <= t2 < len(other.triangles) and 0 <= k2 < 3):
                    continue
                f2 = int(other.triangles["flags"][t2])
                if not (f2 & navm.EDGE_LINK_BITS[k2]):
                    continue
                li2 = int(other.triangles["e"][t2][k2])
                if not (0 <= li2 < len(other.links)):
                    continue
                B = other.links[li2]
                if (int(B["navmesh"]), int(B["tri"]), int(B["edge"])) == (fo4_fid, ti, k):
                    valid_edge_links[(fo4_fid, ti, k)] = (int(L["type"]), navm_fid_map[tgt_fo4], t2, k2)

    sf_navs: Dict[int, navm.Nvnm] = {}
    sf_nvmis: Dict[int, navm.Nvmi] = {}
    per_navm_info: List[dict] = []
    max_ledge_gap = 0.0
    has_ledge = False

    for fo4_fid, fo4 in parsed_fo4.items():
        new_navm_fid = navm_fid_map[fo4_fid]
        sf_verts = (fo4.vertices / UNITS_PER_METRE).astype(np.float32).astype(np.float64)
        nt = len(fo4.triangles)
        sf_tris = fo4.triangles.copy()

        heights = sf_tris["height"].astype(np.float64)
        finite_mask = heights < navm.NO_CEILING
        heights[finite_mask] = heights[finite_mask] / UNITS_PER_METRE
        sf_tris["height"] = np.where(finite_mask, heights.astype(np.float32), np.float32(navm.FLT_MAX))
        sf_tris["cover"] = 0

        kept_links: List[Tuple[int, int, int, int]] = []
        vertex_extra = np.zeros(len(sf_verts), np.int32)
        for ti in range(nt):
            fl = int(sf_tris["flags"][ti])
            vv = sf_tris["v"][ti]
            for k in range(3):
                bit = navm.EDGE_LINK_BITS[k]
                e = int(sf_tris["e"][ti][k])
                if fl & bit:
                    mapped = valid_edge_links.get((fo4_fid, ti, k))
                    if mapped is not None:
                        sf_tris["e"][ti][k] = len(kept_links)
                        kept_links.append(mapped)
                        if mapped[0] in (1, 2):
                            has_ledge = True
                    else:
                        fl &= ~bit
                        sf_tris["e"][ti][k] = -1
                        vertex_extra[int(vv[k])] = 1
                        vertex_extra[int(vv[(k + 1) % 3])] = 1
                elif e == -1:
                    vertex_extra[int(vv[k])] = 1
                    vertex_extra[int(vv[(k + 1) % 3])] = 1
            sf_tris["flags"][ti] = fl

        sf_links = np.zeros(len(kept_links), navm.LINK_DTYPE)
        for i, item in enumerate(kept_links):
            sf_links[i] = item

        # Match FO4 door triangles to converted Starfield DOOR references by 3D proximity.
        matched_doors: List[Tuple[int, int, int]] = []
        door_report: List[dict] = []
        matched_tris: Set[int] = set()
        for row in fo4.doors:
            tri_idx = int(row["tri"])
            extra = int(row["extra"])
            fo4_door_fid = int(row["door"])
            if not (0 <= tri_idx < nt):
                continue
            target_pos = fo4_refr_positions_m.get(fo4_door_fid)
            best: Optional[Tuple[float, int, Tuple[float, float, float]]] = None
            if target_pos is not None:
                for sf_rfid, sf_pos in sf_door_refs:
                    d = math.dist(target_pos, sf_pos)
                    if best is None or d < best[0]:
                        best = (d, sf_rfid, sf_pos)
            if best is not None and best[0] <= door_match_tol_m:
                matched_doors.append((tri_idx, extra, best[1]))
                matched_tris.add(tri_idx)
                sf_tris["flags"][tri_idx] |= navm.F_DOOR
                door_report.append({
                    "tri": tri_idx,
                    "fo4_door_fid": f"0x{fo4_door_fid:08X}",
                    "sf_door_fid": f"0x{best[1]:08X}",
                    "distance_m": round(best[0], 5),
                })
        # Clear F_DOOR on any triangle not backed by a matched door entry.
        for ti in range(nt):
            if (int(sf_tris["flags"][ti]) & navm.F_DOOR) and ti not in matched_tris:
                sf_tris["flags"][ti] = int(sf_tris["flags"][ti]) & (~navm.F_DOOR & 0xFFFF)

        sf_doors = np.zeros(len(matched_doors), navm.DOOR_DTYPE)
        for i, item in enumerate(matched_doors):
            sf_doors[i] = item

        if len(fo4.waypoints):
            valid_wp = (fo4.waypoints["tri"] >= 0) & (fo4.waypoints["tri"] < nt)
            sf_wps = fo4.waypoints[valid_wp].copy()
            if len(sf_wps):
                sf_wps["pos"] = (sf_wps["pos"].astype(np.float64) / UNITS_PER_METRE).astype(np.float32)
        else:
            sf_wps = np.zeros(0, navm.WAYPOINT_DTYPE)

        div, gsize, gmin, gmax, glists = navm.build_grid(sf_verts, sf_tris)
        sf_nvnm = navm.Nvnm(
            version=navm.SF_VERSION,
            magic=navm.MAGIC,
            world=0,
            grid=None,
            cell=new_cell_fid,
            vertices=sf_verts,
            vertex_extra=vertex_extra,
            triangles=sf_tris,
            links=sf_links,
            doors=sf_doors,
            cover=[],
            cover_map=np.zeros(0, navm.COVERMAP_DTYPE),
            waypoints=sf_wps,
            grid_divisor=div,
            grid_size=gsize,
            grid_min=gmin,
            grid_max=gmax,
            grid_lists=glists,
            trailer=navm.SF_TRAILER,
        )

        # NVMI merged-to list MUST follow link-appearance order (navm.validate requirement).
        merged: List[int] = []
        for L in sf_links:
            t_id = int(L["navmesh"])
            if t_id not in merged:
                merged.append(t_id)

        loc = tuple(float(x) for x in sf_verts.astype(np.float32).mean(0, dtype=np.float32)) if len(sf_verts) else (0.0, 0.0, 0.0)
        nvmi_doors = [(int(d["extra"]), int(d["door"])) for d in sf_doors]
        sf_nvmi = navm.Nvmi(
            navmesh=new_navm_fid,
            flags=0,
            location=loc,
            unknown_f=0.0,
            merged=merged,
            preferred=[],
            doors=nvmi_doors,
            traversals=[],
            outline=None,
            world=0,
            grid=None,
            cell=new_cell_fid,
            border=0,
        )

        # Round-trip encode & decode to guarantee wire-format fidelity.
        rt_nvnm = navm.parse(navm.write_sf(sf_nvnm), layout="sf")
        rt_nvmi = navm.parse_nvmi(navm.write_nvmi(sf_nvmi))
        sf_navs[new_navm_fid] = rt_nvnm
        sf_nvmis[new_navm_fid] = rt_nvmi
        per_navm_info.append({
            "fo4_navm_fid": f"0x{fo4_fid:08X}",
            "sf_navm_fid": f"0x{new_navm_fid:08X}",
            "vertices": len(rt_nvnm.vertices),
            "triangles": len(rt_nvnm.triangles),
            "links": len(rt_nvnm.links),
            "doors_matched": len(door_report),
            "doors_fo4": len(fo4.doors),
            "waypoints": len(rt_nvnm.waypoints),
            "grid_divisor": rt_nvnm.grid_divisor,
        })

    # Measure flat vs ledge link gaps before calling navm.validate so flat links stay strictly <= 0.5 m.
    for fid, m in sf_navs.items():
        for ti in range(len(m.triangles)):
            fl = int(m.triangles["flags"][ti])
            vv = m.triangles["v"][ti]
            for k in range(3):
                if fl & navm.EDGE_LINK_BITS[k]:
                    L = m.links[int(m.triangles["e"][ti][k])]
                    other = sf_navs[int(L["navmesh"])]
                    t2, k2 = int(L["tri"]), int(L["edge"])
                    v2 = other.triangles["v"][t2]
                    a = (m.vertices[int(vv[k])], m.vertices[int(vv[(k + 1) % 3])])
                    b = (other.vertices[int(v2[k2])], other.vertices[int(v2[(k2 + 1) % 3])])
                    gap = navm.segment_gap(a, b)
                    if int(L["type"]) in (1, 2):
                        max_ledge_gap = max(max_ledge_gap, gap)
                    elif gap > 0.5:
                        raise ValueError(
                            f"flat interior portal link gap {gap:.3f} m > 0.5 m on NAVM 0x{fid:08X} tri {ti} edge {k}"
                        )

    portal_tol = max(0.5, max_ledge_gap + 0.05) if has_ledge else 0.5
    val = navm.validate(sf_navs, sf_nvmis, world=0, portal_tol=portal_tol)
    if val["errors"]:
        raise ValueError(f"converted interior navmesh validation failed: {val['errors'][:5]}")

    summary = {
        "sf_cell_fid": f"0x{new_cell_fid:08X}",
        "navm_count": len(sf_navs),
        "vertices": val["vertices"],
        "triangles": val["triangles"],
        "links": val["links"],
        "links_symmetric": val["links_symmetric"],
        "internal_edges": val["internal_edges"],
        "open_edges": val["open_edges"],
        "doors_matched": val["doors"],
        "waypoints": val["waypoints"],
        "validation_errors": 0,
        "navmeshes": per_navm_info,
    }
    return sf_navs, sf_nvmis, summary


def _build_navm_record(navm_fid: int, nvnm: navm.Nvnm) -> vmad_patch.Record:
    return _make_record(b"NAVM", navm_fid, 0, [(b"NVNM", navm.write_sf(nvnm)), (b"MNAM", b"")], NAVM_VERSION)


def _build_navi_record(nvmis: Sequence[navm.Nvmi]) -> vmad_patch.Record:
    # Emit NVER + NVMI only (no NVPP subrecord) so loading after earlier plugins
    # merges interior NVMI entries incrementally without overwriting prior path maps.
    subs: List[Tuple[bytes, bytes]] = [(b"NVER", struct.pack("<I", navm.SF_VERSION))]
    for item in nvmis:
        subs.append((b"NVMI", navm.write_nvmi(item)))
    return _make_record(b"NAVI", NAVI_FID, 0, subs, NAVM_VERSION)


def _merge_navi_record(
    base_navi: vmad_patch.Record,
    extra_nvmis: Sequence[navm.Nvmi],
    *,
    strip_nvpp: bool = False,
) -> vmad_patch.Record:
    existing_ids: Set[int] = set()
    prefix: List[Tuple[bytes, bytes]] = []
    suffix: List[Tuple[bytes, bytes]] = []
    in_suffix = False
    for ss, sd in _iter_subrecords(_decompressed_body(base_navi)):
        if strip_nvpp and ss == b"NVPP":
            continue
        if not in_suffix and ss in (b"NVPP", b"NVSI"):
            in_suffix = True
        if in_suffix:
            suffix.append((ss, sd))
        else:
            if ss == b"NVMI":
                existing_ids.add(navm.parse_nvmi(sd).navmesh)
            prefix.append((ss, sd))
    added: List[Tuple[bytes, bytes]] = []
    for item in extra_nvmis:
        if item.navmesh in existing_ids:
            raise ValueError(f"NAVM 0x{item.navmesh:08X} already present in NAVI 0x{base_navi.fid:08X}")
        added.append((b"NVMI", navm.write_nvmi(item)))
    ver = struct.unpack_from("<H", base_navi.header, 20)[0]
    return _make_record(b"NAVI", base_navi.fid, base_navi.flags & ~COMPRESSED_FLAG, prefix + added + suffix, ver)


def _count_tree_items(items) -> int:
    total = 0
    for it in items:
        total += 1
        if isinstance(it, vmad_patch.Group):
            total += _count_tree_items(it.children)
    return total


def add_interior_navmeshes(
    port_dir: str,
    fo4_esms: Sequence[str],
    *,
    plugin_name: str = "FO4Port.esm",
    edid_prefix: str = "FO4Port",
    only_cells: Optional[Iterable[str]] = None,
    door_match_tol_m: float = 0.5,
) -> dict:
    """Convert FO4 interior NAVM records into `port_dir/<plugin_name>` and update `formids.json`.

    Every pre-existing record keeps its exact FormID and bytes (only NAVM records + NAVI 0x00000FF1
    are added/merged, and TES4 HEDR counts/next_id are updated).
    """
    esm_path = os.path.join(port_dir, plugin_name)
    fids_path = os.path.join(port_dir, "formids.json")
    if not os.path.isfile(esm_path):
        raise FileNotFoundError(f"port plugin not found: {esm_path}")
    if not os.path.isfile(fids_path):
        raise FileNotFoundError(f"formids.json not found: {fids_path}")

    plugin = vmad_patch.Plugin.read(esm_path)
    with open(fids_path, encoding="utf-8-sig") as f:
        ids: Dict[str, int] = json.load(f)

    own_index = len(plugin.masters())
    own_hi = own_index << 24
    _ver, _nrec_before, next_id = plugin.hedr()
    next_id = max(next_id, plugin.own_max(own_index) + 1, max((int(v) for v in ids.values()), default=0x7FF) + 1)

    # Identify all DOOR base FormIDs in the port plugin.
    door_bases: Set[int] = set()
    for rec, _path in plugin.walk():
        if rec.sig == b"DOOR":
            door_bases.add(rec.fid)

    # Map every interior CELL in the port plugin by source FO4 cell EDID (stripping `<edid_prefix>_`).
    prefix_tok = edid_prefix + "_"
    only_set = {c.strip().casefold() for c in only_cells if c and c.strip()} if only_cells else None

    sf_cells: Dict[str, Tuple[int, str]] = {}  # fo4_edid_lower -> (sf_cell_fid, sf_cell_edid)
    cell_existing_navm: Dict[int, int] = defaultdict(int)
    cell_door_refs: Dict[int, List[Tuple[int, Tuple[float, float, float]]]] = defaultdict(list)

    for rec, path in plugin.walk():
        if rec.sig == b"CELL":
            edid = _record_edid(rec)
            if not edid:
                continue
            src_edid = edid[len(prefix_tok):] if edid.casefold().startswith(prefix_tok.casefold()) else edid
            if only_set is not None and src_edid.casefold() not in only_set and edid.casefold() not in only_set:
                continue
            sf_cells[src_edid.casefold()] = (rec.fid, edid)
        elif rec.sig == b"NAVM":
            for gt, lbl in path:
                if gt == GROUP_CELL_CHILDREN:
                    cell_existing_navm[struct.unpack("<I", lbl)[0]] += 1
        elif rec.sig == b"REFR":
            base_fid = _record_name(rec)
            if base_fid in door_bases or _record_has_xtel(rec):
                pos = _record_pos(rec)
                if pos is not None:
                    for gt, lbl in path:
                        if gt == GROUP_CELL_CHILDREN:
                            cell_door_refs[struct.unpack("<I", lbl)[0]].append((rec.fid, pos))
                            break

    fo4_data = read_fo4_interior_navmeshes(fo4_esms, set(sf_cells.keys()))

    taken_local: Set[int] = {
        rec.fid & 0xFFFFFF for rec, _p in plugin.walk() if (rec.fid >> 24) == own_index
    }
    reserved_local: Set[int] = set(taken_local) | {int(v) for v in ids.values()}
    all_new_nvmis: List[navm.Nvmi] = []
    cells_report: Dict[str, dict] = {}
    skipped_existing: List[str] = []
    cells_without_fo4_navm: List[str] = []
    total_navms_added = 0

    for src_lower, (sf_cell_fid, sf_cell_edid) in sorted(sf_cells.items()):
        if cell_existing_navm.get(sf_cell_fid, 0) > 0:
            skipped_existing.append(sf_cell_edid)
            continue
        fcell = fo4_data.get(src_lower)
        if not fcell or not fcell["navms"]:
            cells_without_fo4_navm.append(sf_cell_edid)
            continue

        navm_fid_map: Dict[int, int] = {}
        for fo4_navm_fid in sorted(fcell["navms"].keys()):
            key = f"NAVM:{sf_cell_edid}:{fo4_navm_fid & 0xFFFFFF:06X}"
            if key in ids and int(ids[key]) not in taken_local:
                local_id = int(ids[key])
            else:
                while next_id in reserved_local:
                    next_id += 1
                local_id = next_id
                next_id += 1
                ids[key] = local_id
            taken_local.add(local_id)
            reserved_local.add(local_id)
            next_id = max(next_id, local_id + 1)
            navm_fid_map[fo4_navm_fid] = own_hi | local_id

        sf_navs, sf_nvmis, summary = convert_cell_fo4_navms(
            fcell["navms"],
            navm_fid_map,
            sf_cell_fid,
            fcell["refr_pos_m"],
            sorted(cell_door_refs.get(sf_cell_fid, []), key=lambda item: item[0]),
            door_match_tol_m=door_match_tol_m,
        )

        # Insert NAVM records into the cell's GROUP_TEMPORARY (type 9) children group.
        cg = plugin.cell_children(sf_cell_fid)
        temp_g = next((c for c in cg.children if isinstance(c, vmad_patch.Group) and c.gtype == GROUP_TEMPORARY), None)
        if temp_g is None:
            like = next((c for c in cg.children if isinstance(c, vmad_patch.Group)), None)
            temp_g = vmad_patch.Group(cg.label, GROUP_TEMPORARY, like.tail if like else bytes(8), [])
            cg.children.append(temp_g)

        for sf_navm_fid in sorted(sf_navs.keys()):
            temp_g.children.append(_build_navm_record(sf_navm_fid, sf_navs[sf_navm_fid]))
            all_new_nvmis.append(sf_nvmis[sf_navm_fid])
            total_navms_added += 1
        cells_report[sf_cell_edid] = summary

    navi_merged = False
    if all_new_nvmis:
        navi_grp = next(
            (it for it in plugin.items if isinstance(it, vmad_patch.Group) and it.gtype == 0 and it.label == b"NAVI"),
            None,
        )
        if navi_grp is None:
            navi_rec = _build_navi_record(all_new_nvmis)
            plugin.items.append(vmad_patch.Group(b"NAVI", 0, bytes(8), [navi_rec]))
        else:
            existing_idx = next(
                (i for i, c in enumerate(navi_grp.children) if isinstance(c, vmad_patch.Record) and c.sig == b"NAVI" and c.fid == NAVI_FID),
                None,
            )
            if existing_idx is not None:
                navi_grp.children[existing_idx] = _merge_navi_record(navi_grp.children[existing_idx], all_new_nvmis)
                navi_merged = True
            else:
                navi_grp.children.append(_build_navi_record(all_new_nvmis))

        total_items = _count_tree_items(plugin.items)
        plugin.set_hedr(total_items, next_id)
        vmad_patch.write_output(esm_path, plugin.serialize())
        ordered_ids = dict(sorted(ids.items(), key=lambda kv: (int(kv[1]), kv[0])))
        vmad_patch.write_output(fids_path, (json.dumps(ordered_ids, indent=1) + "\n").encode("utf-8"))

    return {
        "plugin": plugin_name,
        "cells_targeted": len(sf_cells),
        "cells_converted": len(cells_report),
        "cells_skipped_existing": skipped_existing,
        "cells_without_fo4_navm": cells_without_fo4_navm,
        "navms_added": total_navms_added,
        "nvmis_added": len(all_new_nvmis),
        "navi_merged": navi_merged,
        "next_id_after": f"{next_id:06X}",
        "cells": cells_report,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", required=True, help="port staging folder holding FO4Port.esm and formids.json")
    ap.add_argument("--fo4-esm", required=True, help="path to Fallout4.esm")
    ap.add_argument("--extra-esm", action="append", default=[], help="optional extra FO4 DLC plugin(s) in load order")
    ap.add_argument("--plugin-name", default="FO4Port.esm")
    ap.add_argument("--edid-prefix", default="FO4Port")
    ap.add_argument("--cells", action="append", default=[], help="optional comma-separated cell filter")
    ap.add_argument("--door-tol-m", type=float, default=0.5)
    ap.add_argument("--out-report", default="", help="optional JSON report path")
    a = ap.parse_args(argv)

    cell_filter: List[str] = []
    for raw in a.cells or []:
        cell_filter.extend(tok.strip() for tok in raw.split(",") if tok.strip())

    rep = add_interior_navmeshes(
        a.port,
        [a.fo4_esm, *(a.extra_esm or [])],
        plugin_name=a.plugin_name,
        edid_prefix=a.edid_prefix,
        only_cells=cell_filter or None,
        door_match_tol_m=a.door_tol_m,
    )
    if a.out_report:
        os.makedirs(os.path.dirname(os.path.abspath(a.out_report)), exist_ok=True)
        vmad_patch.write_output(a.out_report, (json.dumps(rep, indent=1) + "\n").encode("utf-8"))
    print(json.dumps({k: v for k, v in rep.items() if k != "cells"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
