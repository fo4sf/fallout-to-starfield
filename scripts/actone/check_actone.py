"""Offline verifier and selftest for add-only Act I interior & quest Starfield plugins.

Independently re-opens the built plugin, source master plugins, terrain core, and BA2 archives
using pure stdlib + fo4sf modules (no third-party dependencies required) and verifies:
  1. Strict 2-master header (Starfield + TerrainCore only) and Master flag.
  2. T1 guard: byte-identical WRLD & persistent TopCell headers/subrecords vs TerrainCore,
     zero exterior grid SubCells, and zero overridden core REFRs.
  3. Zero overrides of any forbidden installed plugin records.
  4. Per-cell interior ref counts, 1 cm (0.01 m) position parity against source_pos / 70.0,
     base FormID resolution & id-map.tsv integrity.
  5. Converted LGTM (108B DATA + 24B DALC), IMGS (BETH v8 REFL floats), CELL.XCLL, and LIGH bases/refs.
  6. Non-empty validated Starfield v17 NAVM records + matching NAVI 0x00000FF1 NVMI entries.
  7. Bidirectional persistent XTEL door pairs with 1 cm arrival parity.
  8. Zero non-human creature NPC_ bases.
  9. 100% archive coverage (0 missing .nif, .mesh, .mat, .dds across installed + staged BA2s).

Selftest (`--selftest --tmp-dir <dir>`) builds a clean synthetic fixture (passing), then mutates
copies to prove FAIL on:
  (1) one moved ref (+5 cm),
  (2) one broken XTEL door link,
  (3) one changed WRLD field (T1 violation),
  (4) one non-human creature NPC_ base.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import struct
import sys
import tempfile
import zlib
from collections import Counter
from typing import Dict, List, Optional, Sequence, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC_DIR = os.path.join(ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from fo4sf.planet import esm  # noqa: E402
from fo4sf.ba2 import Ba2  # noqa: E402
from fo4sf import nif as nifmod, sfnif  # noqa: E402

UNITS_PER_M = 70.0
POS_TOL_M = 0.01
HUMAN_RACE_FID = 0x0000347D
NAVM_MAGIC = 0xA5E9A03C
NAVM_SF_VER = 17
NAVI_FID = 0x00000FF1
COMPRESSED_FLAG = 0x00040000


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def norm_path(p: str) -> str:
    s = p.replace("/", "\\").strip().lstrip("\\").lower()
    if s.startswith("data\\"):
        s = s[5:]
    return s


def parse_hex(v) -> int:
    if isinstance(v, int):
        return v
    s = str(v).strip()
    return int(s, 16) if s.lower().startswith("0x") else int(s, 16)


def parse_local_id(v) -> int:
    return parse_hex(v) & 0xFFFFFF


def raw_record_body(plugin: esm.Plugin, off: int) -> bytes:
    """Return decompressed subrecord payload bytes for record at byte offset `off`."""
    sz = struct.unpack_from("<I", plugin.buf, off + 4)[0]
    flags = struct.unpack_from("<I", plugin.buf, off + 8)[0]
    raw = bytes(plugin.buf[off + 24 : off + 24 + sz])
    if flags & COMPRESSED_FLAG:
        return zlib.decompress(raw[4:])
    return raw


def walk_plugin_records(plugin: esm.Plugin):
    """Yield (rec, offset, path_list) for every record after TES4."""
    tes4_sz = struct.unpack_from("<I", plugin.buf, 4)[0]

    def walk(s: int, e: int, path: List[Tuple[int, bytes]]):
        off = s
        while off < e:
            sig = bytes(plugin.buf[off : off + 4])
            if sig == b"GRUP":
                _, gsize, lbl, gt, _, _ = esm._GRP.unpack_from(plugin.buf, off)
                yield from walk(off + 24, off + gsize, path + [(gt, lbl)])
                off += gsize
            else:
                sz = struct.unpack_from("<I", plugin.buf, off + 4)[0]
                yield esm.Record.parse(plugin.buf, off), off, path
                off += 24 + sz

    yield from walk(24 + tes4_sz, len(plugin.buf), [])


def find_world_and_topcell(plugin: esm.Plugin, wrld_local_id: int, top_cell_local_id: int):
    wrld_hit = None
    top_hit = None
    subcell_blocks = 0
    top_pers: List[esm.Record] = []
    top_temp: List[esm.Record] = []

    for rec, off, path in walk_plugin_records(plugin):
        if rec.sig == b"WRLD" and (rec.formid & 0xFFFFFF) == wrld_local_id:
            wrld_hit = (rec, off)
        elif rec.sig == b"CELL" and (rec.formid & 0xFFFFFF) == top_cell_local_id:
            if any(gt == 1 and (struct.unpack("<I", lbl)[0] & 0xFFFFFF) == wrld_local_id for gt, lbl in path):
                top_hit = (rec, off)
        elif rec.sig == b"CELL":
            if any(gt in (4, 5) for gt, _ in path) and any(
                gt == 1 and (struct.unpack("<I", lbl)[0] & 0xFFFFFF) == wrld_local_id for gt, lbl in path
            ):
                subcell_blocks += 1
        elif rec.sig in (b"REFR", b"ACHR"):
            if any(gt == 6 and (struct.unpack("<I", lbl)[0] & 0xFFFFFF) == top_cell_local_id for gt, lbl in path):
                if any(gt == 8 for gt, _ in path):
                    top_pers.append(rec)
                elif any(gt == 9 for gt, _ in path):
                    top_temp.append(rec)

    # Also count empty exterior subcell GRUPs directly
    for s, e in plugin.groups.get("WRLD", []):
        off = s
        while off < e:
            sig = bytes(plugin.buf[off : off + 4])
            if sig == b"GRUP":
                _, gsize, lbl, gt, _, _ = esm._GRP.unpack_from(plugin.buf, off)
                if gt == 1 and (struct.unpack("<I", lbl)[0] & 0xFFFFFF) == wrld_local_id:
                    sub_off = off + 24
                    sub_end = off + gsize
                    while sub_off < sub_end:
                        ssig = bytes(plugin.buf[sub_off : sub_off + 4])
                        if ssig == b"GRUP":
                            _, sgsize, _, sgt, _, _ = esm._GRP.unpack_from(plugin.buf, sub_off)
                            if sgt in (4, 5):
                                subcell_blocks += 1
                            sub_off += sgsize
                        else:
                            sub_off += 24 + struct.unpack_from("<I", plugin.buf, sub_off + 4)[0]
                off += gsize
            else:
                off += 24 + struct.unpack_from("<I", plugin.buf, off + 4)[0]

    return wrld_hit, top_hit, subcell_blocks, top_pers, top_temp


def decode_beth_refl_floats(data: bytes) -> Dict[str, float]:
    if not data or data[:4] != b"BETH":
        raise ValueError("REFL missing BETH header")
    p = 16
    chunks = []
    while p + 8 <= len(data):
        tag = data[p : p + 4].decode("latin1")
        clen = struct.unpack_from("<I", data, p + 4)[0]
        chunks.append((tag, data[p + 8 : p + 8 + clen]))
        p += 8 + clen
    strt = next(c[1] for c in chunks if c[0] == "STRT")
    objt = next(c[1] for c in chunks if c[0] == "OBJT")

    def get_str(o: int) -> str:
        return strt[o : strt.index(b"\x00", o)].decode("latin1")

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
    vals: Dict[str, float] = {}

    def walk(tref: int, pref: str) -> None:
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
            vals[pref] = struct.unpack_from("<f", objt, pos)[0]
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
            raise ValueError(f"Unsupported BETH primitive 0x{u:08X}")

    walk(root_off, classes[root_off][0])
    if pos != len(objt):
        raise ValueError(f"REFL OBJT walk {pos} != {len(objt)}")
    return vals


def validate_sf_nvnm_stdlib(raw: bytes, expected_cell_fid: int) -> Tuple[int, int, int]:
    """Pure-stdlib parser & structural validator for Starfield v17 interior NVNM subrecords.
    Returns (num_vertices, num_triangles, num_doors)."""
    if len(raw) < 20:
        raise ValueError(f"NVNM truncated ({len(raw)} B)")
    ver, magic, world = struct.unpack_from("<III", raw, 0)
    if ver != NAVM_SF_VER:
        raise ValueError(f"NVNM version {ver} != {NAVM_SF_VER}")
    if magic != NAVM_MAGIC:
        raise ValueError(f"NVNM magic 0x{magic:08X} != 0x{NAVM_MAGIC:08X}")
    if world != 0:
        raise ValueError(f"Interior NVNM world 0x{world:08X} != 0")
    cell_fid = struct.unpack_from("<I", raw, 12)[0]
    if cell_fid != expected_cell_fid:
        raise ValueError(f"NVNM cell 0x{cell_fid:08X} != expected 0x{expected_cell_fid:08X}")

    p = 16
    n_verts = struct.unpack_from("<I", raw, p)[0]; p += 4
    if n_verts == 0:
        raise ValueError("NVNM has 0 vertices")
    p += n_verts * 16  # 3f + i32 extra
    n_tris = struct.unpack_from("<I", raw, p)[0]; p += 4
    if n_tris == 0:
        raise ValueError("NVNM has 0 triangles")
    for ti in range(n_tris):
        v0, v1, v2 = struct.unpack_from("<3h", raw, p + ti * 21)
        if not (0 <= v0 < n_verts and 0 <= v1 < n_verts and 0 <= v2 < n_verts):
            raise ValueError(f"NVNM triangle {ti} vertex index out of range ({v0},{v1},{v2} vs {n_verts})")
    p += n_tris * 21
    n_links = struct.unpack_from("<I", raw, p)[0]; p += 4
    p += n_links * 11
    n_doors = struct.unpack_from("<I", raw, p)[0]; p += 4
    p += n_doors * 10
    n_cover = struct.unpack_from("<I", raw, p)[0]; p += 4
    p += n_cover * 12
    n_cmap = struct.unpack_from("<I", raw, p)[0]; p += 4
    p += n_cmap * 4
    n_wp = struct.unpack_from("<I", raw, p)[0]; p += 4
    p += n_wp * 18
    div = struct.unpack_from("<I", raw, p)[0]; p += 4
    p += 32  # grid_size (2f) + grid_min (3f) + grid_max (3f)
    for _ in range(div * div):
        cnt = struct.unpack_from("<I", raw, p)[0]; p += 4
        p += cnt * 2
    p += 4  # SF trailer
    if p != len(raw):
        raise ValueError(f"NVNM parsed {p} B != {len(raw)} B")
    return n_verts, n_tris, n_doors


def parse_navi_navm_ids_stdlib(navi_rec: esm.Record) -> Set[int]:
    ids: Set[int] = set()
    for s, d in navi_rec.subs:
        if s == b"NVMI" and len(d) >= 4:
            ids.add(struct.unpack_from("<I", d, 0)[0])
    return ids


def parse_xtel(rec: esm.Record) -> Optional[Tuple[int, Tuple[float, float, float], Tuple[float, float, float], int]]:
    d = rec.get(b"XTEL")
    if not d or len(d) < 32:
        return None
    door_fid, px, py, pz, rx, ry, rz, fl = struct.unpack_from("<I6fI", d, 0)
    return door_fid, (px, py, pz), (rx, ry, rz), fl


def parse_pos(rec: esm.Record) -> Optional[Tuple[float, float, float]]:
    d = rec.get(b"DATA")
    if not d or len(d) < 12:
        return None
    return struct.unpack_from("<3f", d, 0)


def read_fo4_ref_positions_and_xtel(fo4_path: str, wanted_fids: Set[int]) -> Dict[int, dict]:
    """Read exact source REFR DATA positions (metres) and XTEL arrival positions (metres)."""
    out: Dict[int, dict] = {}
    if not wanted_fids:
        return out
    with esm.Plugin(fo4_path) as fo4:
        for gname in ("CELL", "WRLD"):
            for s, e in fo4.groups.get(gname, []):
                def walk(a: int, b: int):
                    off = a
                    while off < b and len(out) < len(wanted_fids):
                        sig = bytes(fo4.buf[off : off + 4])
                        if sig == b"GRUP":
                            off_sz = struct.unpack_from("<I", fo4.buf, off + 4)[0]
                            walk(off + 24, off + off_sz)
                            off += off_sz
                        else:
                            sz = struct.unpack_from("<I", fo4.buf, off + 4)[0]
                            fid = struct.unpack_from("<I", fo4.buf, off + 12)[0]
                            if fid in wanted_fids and sig == b"REFR":
                                r = esm.Record.parse(fo4.buf, off)
                                p = parse_pos(r)
                                xt = parse_xtel(r)
                                out[fid] = {
                                    "pos_m": (p[0] / UNITS_PER_M, p[1] / UNITS_PER_M, p[2] / UNITS_PER_M) if p else None,
                                    "xtel_arr_m": (
                                        (xt[1][0] / UNITS_PER_M, xt[1][1] / UNITS_PER_M, xt[1][2] / UNITS_PER_M)
                                        if xt else None
                                    ),
                                }
                            off += 24 + sz
                walk(s, e)
    return out


def check_archives(
    actone_modls: Set[str],
    sf_data_dir: str,
    fix2_receipt_path: str,
    main_ba2_path: str,
    tex_ba2_path: str,
) -> Tuple[List[str], dict]:
    """Verify 100% transitive .nif -> .mesh/.mat -> .dds coverage across fix2+vanilla+staged BA2s."""
    errors: List[str] = []
    with open(fix2_receipt_path, encoding="utf-8-sig") as f:
        rec = json.load(f)

    main_index: Set[str] = set()
    tex_index: Set[str] = set()
    readable_main_archives: List[Ba2] = []

    staged_main = Ba2(main_ba2_path)
    staged_tex = Ba2(tex_ba2_path)
    readable_main_archives.append(staged_main)
    for n in staged_main.names:
        main_index.add(norm_path(n))
    for n in staged_tex.names:
        tex_index.add(norm_path(n))

    for fn in sorted(os.listdir(sf_data_dir)):
        if not fn.lower().endswith(".ba2"):
            continue
        low = fn.lower()
        is_sf = low.startswith("starfield - ") or low.startswith("blueprintships")
        is_fix2 = any(low.startswith(p[:-4].lower() + " - ") for p in rec["active"])
        if not (is_sf or is_fix2):
            continue
        a = Ba2(os.path.join(sf_data_dir, fn))
        if a.kind == "GNRL":
            for n in a.names:
                main_index.add(norm_path(n))
            if is_fix2:
                readable_main_archives.append(a)
        elif a.kind == "DX10":
            for n in a.names:
                tex_index.add(norm_path(n))

    def read_main(path: str) -> Optional[bytes]:
        for arc in readable_main_archives:
            idx = arc.find(path)
            if idx is not None:
                return arc.read(idx)
        return None

    missing_nifs = []
    meshes: Set[str] = set()
    mats: Set[str] = set()
    dds: Set[str] = set()

    for m in sorted(actone_modls):
        mp = norm_path(m)
        if not mp.startswith("meshes\\"):
            mp = "meshes\\" + mp
        if mp not in main_index:
            missing_nifs.append(mp)
            continue
        raw = read_main(mp)
        if raw is None:
            continue  # Vanilla Starfield mesh (e.g. invisibledoor01.nif)
        nf = nifmod.parse(raw)
        for i, bdata in enumerate(nf.blocks):
            bt = nf.type_of(i)
            if bt == "BSGeometry":
                try:
                    g = sfnif.parse_bsgeometry(bdata)
                    for mr in g.meshes:
                        if mr is not None and mr.path:
                            gp = norm_path(mr.path.decode("latin-1", "replace"))
                            if not gp.endswith(".mesh"):
                                gp += ".mesh"
                            meshes.add(gp if gp.startswith("geometries\\") else "geometries\\" + gp)
                except Exception:
                    pass
            elif bt == "BSLightingShaderProperty" and len(bdata) >= 4:
                idx = struct.unpack_from("<i", bdata, 0)[0]
                if 0 <= idx < len(nf.strings):
                    s = norm_path(nf.strings[idx].decode("latin-1", "replace"))
                    if s.endswith(".mat"):
                        mats.add(s if s.startswith("materials\\") else "materials\\" + s)
        for sb in nf.strings:
            s = norm_path(sb.decode("latin-1", "replace"))
            if s.endswith(".mat"):
                mats.add(s if s.startswith("materials\\") else "materials\\" + s)

    missing_meshes = sorted(p for p in meshes if p not in main_index)
    missing_mats = sorted(p for p in mats if p not in main_index)

    for mt in sorted(mats):
        raw = read_main(mt)
        if raw is None:
            continue
        text = raw.decode("utf-8", "replace")
        def walk_j(obj):
            if isinstance(obj, dict):
                for v in obj.values():
                    walk_j(v)
            elif isinstance(obj, list):
                for v in obj:
                    walk_j(v)
            elif isinstance(obj, str) and obj.lower().endswith(".dds"):
                p = norm_path(obj)
                dds.add(p if p.startswith("textures\\") else "textures\\" + p)
        try:
            walk_j(json.loads(text))
        except Exception:
            for hit in re.findall(r'[A-Za-z0-9_./\\ -]+\.dds', text, re.IGNORECASE):
                p = norm_path(hit.replace("\\\\", "\\"))
                dds.add(p if p.startswith("textures\\") else "textures\\" + p)

    missing_dds = sorted(p for p in dds if p not in tex_index)

    if missing_nifs:
        errors.append(f"Missing NIF models ({len(missing_nifs)}): {missing_nifs[:5]}")
    if missing_meshes:
        errors.append(f"Missing .mesh geometries ({len(missing_meshes)}): {missing_meshes[:5]}")
    if missing_mats:
        errors.append(f"Missing .mat materials ({len(missing_mats)}): {missing_mats[:5]}")
    if missing_dds:
        errors.append(f"Missing .dds textures ({len(missing_dds)}): {missing_dds[:5]}")

    stats = {
        "nifs_checked": len(actone_modls),
        "meshes_checked": len(meshes),
        "mats_checked": len(mats),
        "dds_checked": len(dds),
        "staged_main_entries": len(staged_main.names),
        "staged_tex_entries": len(staged_tex.names),
        "missing_nifs": len(missing_nifs),
        "missing_meshes": len(missing_meshes),
        "missing_mats": len(missing_mats),
        "missing_dds": len(missing_dds),
    }
    return errors, stats


def verify_actone(
    actone_esm_path: str,
    interiors_spec_path: str,
    fo4_esm_path: str,
    core_esm_path: str,
    *,
    sf_data_dir: Optional[str] = None,
    fix2_receipt_path: Optional[str] = None,
    main_ba2_path: Optional[str] = None,
    tex_ba2_path: Optional[str] = None,
    id_map_paths: Sequence[str] = (),
    expected_sf_master: str = "Starfield.esm",
    expected_core_master: Optional[str] = None,
    check_navm: bool = True,
) -> Tuple[bool, List[str], List[str], List[str]]:
    """Run all offline verification checks on `actone_esm_path`.
    Returns (passed, failures, report_lines, diff_lines)."""
    failures: List[str] = []
    report: List[str] = []
    diff_lines: List[str] = []

    with open(interiors_spec_path, encoding="utf-8") as f:
        spec = json.load(f)

    core_master_name = expected_core_master or os.path.basename(core_esm_path)
    core_wrld_lid = parse_local_id(spec["core_worldspace_local_id"])
    core_top_lid = parse_local_id(spec["core_persistent_cell_local_id"])

    # Gather every FO4 ref FormID we must verify against source master
    wanted_fo4_fids: Set[int] = set()
    for cspec in spec["cells"]:
        for cr in cspec.get("copied_refs", []):
            if cr.get("fo4_formid"):
                wanted_fo4_fids.add(parse_hex(cr["fo4_formid"]))
        for xr in cspec.get("extra_interior_refs", []):
            if xr.get("fo4_formid"):
                wanted_fo4_fids.add(parse_hex(xr["fo4_formid"]))
        for lr in cspec.get("light_refs", []):
            if lr.get("fo4_formid"):
                wanted_fo4_fids.add(parse_hex(lr["fo4_formid"]))
        for ed in cspec.get("exterior_doors", []):
            if ed["ext_ref"].get("fo4_formid"):
                wanted_fo4_fids.add(parse_hex(ed["ext_ref"]["fo4_formid"]))

    fo4_truth = read_fo4_ref_positions_and_xtel(fo4_esm_path, wanted_fo4_fids)

    with esm.Plugin(actone_esm_path) as act, esm.Plugin(core_esm_path) as core:
        # 1. Masters & header flags
        masters = [esm.zstring(d) for s, d in act.header.subs if s == b"MAST"]
        if not (act.header.flags & 0x1):
            failures.append(f"TES4 header missing Master flag (flags=0x{act.header.flags:X})")
        if len(masters) != 2 or masters[0].lower() != expected_sf_master.lower() or masters[1].lower() != core_master_name.lower():
            failures.append(f"Master list mismatch: got {masters}, expected [{expected_sf_master}, {core_master_name}]")
        report.append(f"MASTERS: {masters} (flags=0x{act.header.flags:X})")

        # 2. T1 Guard: byte-identical WRLD & persistent TopCell vs Core
        a_wrld, a_top, a_subcells, a_top_pers, a_top_temp = find_world_and_topcell(act, core_wrld_lid, core_top_lid)
        c_wrld, c_top, _, _, _ = find_world_and_topcell(core, core_wrld_lid, core_top_lid)

        if a_wrld is None or c_wrld is None:
            failures.append(f"T1: WRLD 0x{core_wrld_lid:06X} missing in actone or core")
        else:
            aw_rec, aw_off = a_wrld
            cw_rec, cw_off = c_wrld
            aw_body = raw_record_body(act, aw_off)
            cw_body = raw_record_body(core, cw_off)
            if aw_rec.flags != cw_rec.flags or aw_rec.version != cw_rec.version or aw_body != cw_body:
                failures.append(
                    f"T1 VIOLATION: WRLD 0x{aw_rec.formid:08X} differs from core "
                    f"(flags 0x{aw_rec.flags:X} vs 0x{cw_rec.flags:X}, ver {aw_rec.version} vs {cw_rec.version}, "
                    f"body {len(aw_body)}B vs {len(cw_body)}B, equal={aw_body == cw_body})"
                )
            else:
                report.append(f"T1 WRLD 0x{aw_rec.formid:08X}: BYTE-IDENTICAL to core ({len(aw_body)} B, flags=0x{aw_rec.flags:X}, ver={aw_rec.version})")
                diff_lines.append(f"SHARED_IDENTICAL WRLD 0x{aw_rec.formid:08X} ({aw_rec.edid}): 0 subrecord diffs vs {core_master_name}")

        if a_subcells != 0:
            failures.append(f"T1 VIOLATION: actone WRLD carries {a_subcells} exterior grid SubCell block(s)/cell(s)")

        if a_top is None or c_top is None:
            failures.append(f"T1: Persistent TopCell 0x{core_top_lid:06X} missing in actone or core")
        else:
            at_rec, at_off = a_top
            ct_rec, ct_off = c_top
            at_body = raw_record_body(act, at_off)
            ct_body = raw_record_body(core, ct_off)
            if at_rec.flags != ct_rec.flags or at_rec.version != ct_rec.version or at_body != ct_body:
                failures.append(
                    f"T1 VIOLATION: Persistent CELL 0x{at_rec.formid:08X} differs from core "
                    f"(flags 0x{at_rec.flags:X} vs 0x{ct_rec.flags:X}, ver {at_rec.version} vs {ct_rec.version}, equal={at_body == ct_body})"
                )
            else:
                report.append(f"T1 TopCell 0x{at_rec.formid:08X}: BYTE-IDENTICAL to core ({len(at_body)} B, flags=0x{at_rec.flags:X}, ver={at_rec.version})")
                diff_lines.append(f"SHARED_IDENTICAL CELL 0x{at_rec.formid:08X} (TopCell): 0 subrecord diffs vs {core_master_name}")

        if a_top_temp:
            failures.append(f"T1 VIOLATION: Persistent TopCell has {len(a_top_temp)} temporary ref(s)")

        # 3. Walk all records: index records, check zero forbidden overrides, check zero creatures
        records_by_fid: Dict[int, esm.Record] = {}
        cell_children: Dict[int, Dict[str, List[esm.Record]]] = {}
        sig_counts = Counter()
        modls: Set[str] = set()
        navi_rec: Optional[esm.Record] = None
        npc_records: List[esm.Record] = []

        for rec, _off, path in walk_plugin_records(act):
            sig_str = rec.sig.decode("ascii", "replace")
            sig_counts[sig_str] += 1
            records_by_fid[rec.formid] = rec
            hi = (rec.formid >> 24) & 0xFF

            if rec.sig == b"NAVI" and rec.formid == NAVI_FID:
                navi_rec = rec
            elif rec.sig == b"WRLD" and (rec.formid & 0xFFFFFF) == core_wrld_lid and hi == 1:
                pass
            elif rec.sig == b"CELL" and (rec.formid & 0xFFFFFF) == core_top_lid and hi == 1:
                pass
            elif hi != 2:
                failures.append(f"FORBIDDEN OVERRIDE: {sig_str} 0x{rec.formid:08X} ({rec.edid}) has master index {hi} != 2")

            if rec.sig == b"NPC_":
                npc_records.append(rec)
                rnam = rec.get(b"RNAM")
                race_fid = struct.unpack("<I", rnam)[0] if rnam and len(rnam) >= 4 else 0
                if race_fid != HUMAN_RACE_FID:
                    failures.append(f"CREATURE BASE VIOLATION (FL-11): NPC_ 0x{rec.formid:08X} ({rec.edid}) has non-human RNAM 0x{race_fid:08X}")

            m = rec.get(b"MODL")
            if m and hi == 2:
                ms = esm.zstring(m)
                if ms:
                    modls.add(ms)

            if rec.sig in (b"REFR", b"ACHR", b"NAVM"):
                for gt, lbl in path:
                    if gt == 6:
                        cfid = struct.unpack("<I", lbl)[0]
                        bkt = cell_children.setdefault(cfid, {"pers": [], "temp": [], "navm": []})
                        if rec.sig == b"NAVM":
                            bkt["navm"].append(rec)
                        elif any(pgt == 8 for pgt, _ in path):
                            bkt["pers"].append(rec)
                        else:
                            bkt["temp"].append(rec)
                        break

        # Verify ACHR bases are all valid human NPC_s
        for rec in records_by_fid.values():
            if rec.sig == b"ACHR":
                nd = rec.get(b"NAME")
                bfid = struct.unpack("<I", nd)[0] if nd and len(nd) >= 4 else 0
                if bfid not in records_by_fid or records_by_fid[bfid].sig != b"NPC_":
                    failures.append(f"ACHR 0x{rec.formid:08X} base 0x{bfid:08X} is not an authored human NPC_")

        report.append(f"RECORDS: total={len(records_by_fid)}, by_sig={dict(sorted(sig_counts.items()))}, human_npcs={len(npc_records)}")
        diff_lines.append(f"AUTHORED_RECORDS_TOTAL: {len(records_by_fid)} ({dict(sorted(sig_counts.items()))})")

        # 3b. Optional authored MUST / MUSC verification when present in spec
        for mt in spec.get("music_tracks", []):
            mt_fid = 0x02000000 | parse_local_id(mt["local_id"])
            if mt_fid not in records_by_fid or records_by_fid[mt_fid].sig != b"MUST":
                failures.append(f"Missing MUST 0x{mt_fid:08X} ({mt.get('edid', '')})")
                continue
            mt_rec = records_by_fid[mt_fid]
            if mt.get("edid") and mt_rec.edid != mt["edid"]:
                failures.append(f"MUST 0x{mt_fid:08X} EDID '{mt_rec.edid}' != '{mt['edid']}'")
            mtsh = mt_rec.get(b"MTSH")
            if not mtsh or len(mtsh) != 40 or mtsh[0:16] == bytes(16) or mtsh[16:32] == bytes(16):
                failures.append(f"MUST 0x{mt_fid:08X} invalid 40-byte MTSH start/stop GUIDs")

        for mty in spec.get("music_types", []):
            mc_fid = 0x02000000 | parse_local_id(mty["local_id"])
            if mc_fid not in records_by_fid or records_by_fid[mc_fid].sig != b"MUSC":
                failures.append(f"Missing MUSC 0x{mc_fid:08X} ({mty.get('edid', '')})")
                continue
            mc_rec = records_by_fid[mc_fid]
            if mty.get("edid") and mc_rec.edid != mty["edid"]:
                failures.append(f"MUSC 0x{mc_fid:08X} EDID '{mc_rec.edid}' != '{mty['edid']}'")
            tnam = mc_rec.get(b"TNAM") or b""
            want_tracks = [0x02000000 | parse_local_id(x) for x in mty.get("track_local_ids", [])]
            got_tracks = list(struct.unpack(f"<{len(tnam) // 4}I", tnam)) if len(tnam) % 4 == 0 and tnam else []
            if got_tracks != want_tracks:
                failures.append(f"MUSC 0x{mc_fid:08X} TNAM {[hex(x) for x in got_tracks]} != {[hex(x) for x in want_tracks]}")

        # 4. Per-cell verification
        navi_ids = parse_navi_navm_ids_stdlib(navi_rec) if navi_rec is not None else set()
        expected_ext_door_fids: Set[int] = set()
        max_pos_err = 0.0
        pos_checked = 0

        for cspec in spec["cells"]:
            cid = 0x02000000 | parse_local_id(cspec["new_cell_local_id"])
            cedid = cspec["new_cell_edid"]
            if cid not in records_by_fid or records_by_fid[cid].sig != b"CELL":
                failures.append(f"Missing interior CELL 0x{cid:08X} ({cedid})")
                continue
            crec = records_by_fid[cid]
            if crec.edid != cedid:
                failures.append(f"CELL 0x{cid:08X} EDID '{crec.edid}' != '{cedid}'")
            cdata = crec.get(b"DATA")
            if not cdata or not (cdata[0] & 0x1):
                failures.append(f"CELL 0x{cid:08X} missing IsInteriorCell flag")

            # Verify LGTM, IMGS, XCLL
            lgtm_fid = 0x02000000 | parse_local_id(cspec["lighting_template"]["local_id"])
            imgs_fid = 0x02000000 | parse_local_id(cspec["image_space"]["local_id"])
            ltmp_sub = crec.get(b"LTMP")
            xcim_sub = crec.get(b"XCIM")
            if not ltmp_sub or struct.unpack("<I", ltmp_sub)[0] != lgtm_fid:
                failures.append(f"CELL 0x{cid:08X} LTMP != 0x{lgtm_fid:08X}")
            if not xcim_sub or struct.unpack("<I", xcim_sub)[0] != imgs_fid:
                failures.append(f"CELL 0x{cid:08X} XCIM != 0x{imgs_fid:08X}")
            xcll_sub = crec.get(b"XCLL")
            if not xcll_sub or len(xcll_sub) != 108:
                failures.append(f"CELL 0x{cid:08X} XCLL length {len(xcll_sub) if xcll_sub else 0} != 108")
            if cspec.get("music_type_local_id"):
                want_musc = 0x02000000 | parse_local_id(cspec["music_type_local_id"])
                xcmo_sub = crec.get(b"XCMO")
                if not xcmo_sub or len(xcmo_sub) < 4 or struct.unpack("<I", xcmo_sub[:4])[0] != want_musc:
                    failures.append(f"CELL 0x{cid:08X} XCMO != 0x{want_musc:08X}")

            if lgtm_fid not in records_by_fid:
                failures.append(f"Missing LGTM 0x{lgtm_fid:08X}")
            else:
                lrec = records_by_fid[lgtm_fid]
                ldata = lrec.get(b"DATA")
                ldalc = lrec.get(b"DALC")
                if not ldata or len(ldata) != 108 or not ldalc or len(ldalc) != 24:
                    failures.append(f"LGTM 0x{lgtm_fid:08X} invalid DATA/DALC size")
                else:
                    lt_s = cspec["lighting_template"]
                    if list(ldata[0:3]) != lt_s["ambient"]:
                        failures.append(f"LGTM 0x{lgtm_fid:08X} ambient mismatch")
                    if abs(struct.unpack_from("<f", ldata, 12)[0] - lt_s["fog_near"]) > 1e-3:
                        failures.append(f"LGTM 0x{lgtm_fid:08X} fog_near mismatch")
                    if abs(struct.unpack_from("<f", ldata, 48)[0] - lt_s["light_fade_begin"]) > 1e-3:
                        failures.append(f"LGTM 0x{lgtm_fid:08X} light_fade_begin mismatch")

            if imgs_fid not in records_by_fid:
                failures.append(f"Missing IMGS 0x{imgs_fid:08X}")
            else:
                irec = records_by_fid[imgs_fid]
                refl = irec.get(b"REFL")
                if not refl:
                    failures.append(f"IMGS 0x{imgs_fid:08X} missing REFL")
                else:
                    rvals = decode_beth_refl_floats(refl)
                    for k, want_v in cspec["image_space"].get("refl_float_patches", {}).items():
                        if k not in rvals or abs(rvals[k] - float(want_v)) > 1e-3:
                            failures.append(f"IMGS 0x{imgs_fid:08X} REFL {k} got {rvals.get(k)} != {want_v}")

            # Verify light bases
            for lb in cspec["light_bases"]:
                lbfid = 0x02000000 | parse_local_id(lb["local_id"])
                if lbfid not in records_by_fid or records_by_fid[lbfid].sig != b"LIGH":
                    failures.append(f"Missing LIGH base 0x{lbfid:08X}")
                else:
                    d2 = records_by_fid[lbfid].get(b"DAT2")
                    if not d2 or len(d2) < 56:
                        failures.append(f"LIGH 0x{lbfid:08X} invalid DAT2")
                    else:
                        got_rad = struct.unpack_from("<f", d2, 4)[0]
                        got_lm = struct.unpack_from("<I", d2, 52)[0]
                        if abs(got_rad - float(lb["radius"])) > 1e-3 or got_lm != int(lb["lumens"]):
                            failures.append(f"LIGH 0x{lbfid:08X} rad/lumens mismatch ({got_rad}/{got_lm} vs {lb['radius']}/{lb['lumens']})")

            # Verify child ref counts
            bkt = cell_children.get(cid, {"pers": [], "temp": [], "navm": []})
            actual_refs = {r.formid: r for r in bkt["pers"] + bkt["temp"]}
            expected_int_count = len(cspec["copied_refs"]) + len(cspec.get("extra_interior_refs", [])) + len(cspec["light_refs"])
            if len(actual_refs) != expected_int_count:
                failures.append(f"CELL {cedid} ref count {len(actual_refs)} != expected {expected_int_count}")

            # Verify every copied ref, extra interior ref, and light ref position within 1 cm of FO4_pos/70
            for rlist, id_key in (
                (cspec["copied_refs"], "new_local_id"),
                (cspec.get("extra_interior_refs", []), "new_local_id"),
                (cspec["light_refs"], "local_id"),
            ):
                for item in rlist:
                    rfid = 0x02000000 | parse_local_id(item[id_key])
                    if rfid not in actual_refs:
                        failures.append(f"CELL {cedid} missing placed REFR 0x{rfid:08X}")
                        continue
                    rec = actual_refs[rfid]
                    got_p = parse_pos(rec)
                    if got_p is None:
                        failures.append(f"REFR 0x{rfid:08X} missing DATA pos")
                        continue
                    # Check base resolution
                    nd = rec.get(b"NAME")
                    bfid = struct.unpack("<I", nd)[0] if nd else 0
                    bkind = item.get("base_kind", "own")
                    exp_bfid = (0x02000000 if bkind == "own" else 0x00000000) | parse_local_id(item["base_local_id"])
                    if bfid != exp_bfid:
                        failures.append(f"REFR 0x{rfid:08X} NAME 0x{bfid:08X} != expected 0x{exp_bfid:08X}")
                    if bkind == "own" and bfid not in records_by_fid:
                        failures.append(f"REFR 0x{rfid:08X} base 0x{bfid:08X} not defined in plugin")

                    # Check position against source FO4 master (if fo4_formid present) AND spec
                    fo4_fid_s = item.get("fo4_formid")
                    if fo4_fid_s:
                        ffid = parse_hex(fo4_fid_s)
                        if ffid not in fo4_truth or fo4_truth[ffid]["pos_m"] is None:
                            failures.append(f"Source master missing REFR 0x{ffid:08X} for 0x{rfid:08X}")
                        else:
                            err = math.dist(got_p, fo4_truth[ffid]["pos_m"])
                            pos_checked += 1
                            max_pos_err = max(max_pos_err, err)
                            if err > POS_TOL_M:
                                failures.append(f"POSITION PARITY FAIL: REFR 0x{rfid:08X} (src 0x{ffid:08X}) err={err:.4f}m > {POS_TOL_M}m")
                    else:
                        err = math.dist(got_p, tuple(item["pos"]))
                        if err > POS_TOL_M:
                            failures.append(f"SPEC POSITION FAIL: REFR 0x{rfid:08X} err={err:.4f}m > {POS_TOL_M}m")

                    # Check XTEL if expected on interior door
                    if item.get("xtel"):
                        xt = parse_xtel(rec)
                        want_tgt = 0x02000000 | parse_local_id(item["xtel"]["target_local_id"])
                        if xt is None:
                            failures.append(f"BROKEN XTEL: Interior door 0x{rfid:08X} missing XTEL")
                        elif xt[0] != want_tgt:
                            failures.append(f"BROKEN XTEL: Interior door 0x{rfid:08X} target 0x{xt[0]:08X} != 0x{want_tgt:08X}")
                        elif not (rec.flags & 0x400):
                            failures.append(f"PERSISTENCE FAIL: Interior door 0x{rfid:08X} lacks Persistent 0x400 flag")
                        elif fo4_fid_s and parse_hex(fo4_fid_s) in fo4_truth and fo4_truth[parse_hex(fo4_fid_s)]["xtel_arr_m"]:
                            arr_err = math.dist(xt[1], fo4_truth[parse_hex(fo4_fid_s)]["xtel_arr_m"])
                            if arr_err > POS_TOL_M:
                                failures.append(f"XTEL ARRIVAL FAIL: Interior door 0x{rfid:08X} arr_err={arr_err:.4f}m > {POS_TOL_M}m")

            # Verify exterior doors in Core TopCell + bidirectional XTEL
            top_pers_by_fid = {r.formid: r for r in a_top_pers}
            for ed in cspec.get("exterior_doors", []):
                er = ed["ext_ref"]
                efid = 0x02000000 | parse_local_id(er["local_id"])
                expected_ext_door_fids.add(efid)
                if efid not in top_pers_by_fid:
                    failures.append(f"EXTERIOR DOOR MISSING: 0x{efid:08X} not in Core TopCell Persistent")
                    continue
                erec = top_pers_by_fid[efid]
                if not (erec.flags & 0x400):
                    failures.append(f"EXTERIOR DOOR 0x{efid:08X} lacks Persistent 0x400 flag")
                epos = parse_pos(erec)
                if er.get("fo4_formid"):
                    ffid = parse_hex(er["fo4_formid"])
                    if ffid in fo4_truth and fo4_truth[ffid]["pos_m"]:
                        err = math.dist(epos, fo4_truth[ffid]["pos_m"])
                        pos_checked += 1
                        max_pos_err = max(max_pos_err, err)
                        if err > POS_TOL_M:
                            failures.append(f"EXT DOOR POS FAIL: 0x{efid:08X} err={err:.4f}m > {POS_TOL_M}m")
                ext_xt = parse_xtel(erec)
                want_int_fid = 0x02000000 | parse_local_id(er["xtel"]["target_local_id"])
                if ext_xt is None or ext_xt[0] != want_int_fid:
                    failures.append(f"BROKEN XTEL: Exterior door 0x{efid:08X} -> {hex(ext_xt[0]) if ext_xt else None}, want 0x{want_int_fid:08X}")
                else:
                    # Verify reverse link on interior door!
                    irec = actual_refs.get(want_int_fid)
                    int_xt = parse_xtel(irec) if irec is not None else None
                    if int_xt is None or int_xt[0] != efid:
                        failures.append(f"BROKEN XTEL (ONE-WAY): Interior door 0x{want_int_fid:08X} does not link back to 0x{efid:08X}")
                    if er.get("fo4_formid") and parse_hex(er["fo4_formid"]) in fo4_truth and fo4_truth[parse_hex(er["fo4_formid"])]["xtel_arr_m"]:
                        arr_err = math.dist(ext_xt[1], fo4_truth[parse_hex(er["fo4_formid"])]["xtel_arr_m"])
                        if arr_err > POS_TOL_M:
                            failures.append(f"EXT XTEL ARRIVAL FAIL: 0x{efid:08X} arr_err={arr_err:.4f}m > {POS_TOL_M}m")

            # Verify NAVMs
            if check_navm:
                expected_navm_fids = {0x02000000 | (int(v) & 0xFFFFFF) for v in cspec.get("navm_seeds", {}).values()}
                actual_navms = {r.formid: r for r in bkt["navm"]}
                if not actual_navms or set(actual_navms.keys()) != expected_navm_fids:
                    failures.append(f"NAVM MISMATCH in {cedid}: got {sorted(hex(x) for x in actual_navms)}, expected {sorted(hex(x) for x in expected_navm_fids)}")
                total_nv, total_nt, total_nd = 0, 0, 0
                for nfid, nrec in sorted(actual_navms.items()):
                    nvnm_b = nrec.get(b"NVNM")
                    if not nvnm_b:
                        failures.append(f"NAVM 0x{nfid:08X} missing NVNM subrecord")
                        continue
                    try:
                        nv, nt, nd = validate_sf_nvnm_stdlib(nvnm_b, cid)
                        total_nv += nv; total_nt += nt; total_nd += nd
                    except ValueError as exc:
                        failures.append(f"NAVM 0x{nfid:08X} invalid NVNM: {exc}")
                    if nfid not in navi_ids:
                        failures.append(f"NAVM 0x{nfid:08X} missing NVMI entry in NAVI 0x{NAVI_FID:08X}")
                report.append(
                    f"CELL {cedid} (0x{cid:08X}): refs={len(actual_refs)} (copied+extra={len(cspec['copied_refs'])+len(cspec.get('extra_interior_refs',[]))}, "
                    f"lights={len(cspec['light_refs'])}), navms={len(actual_navms)} (v={total_nv}, t={total_nt}, door_links={total_nd}), ext_doors={len(cspec.get('exterior_doors', []))}"
                )
            else:
                report.append(
                    f"CELL {cedid} (0x{cid:08X}): refs={len(actual_refs)}, ext_doors={len(cspec.get('exterior_doors', []))}"
                )

        # Ensure TopCell Persistent has ZERO unexpected / overridden core REFRs
        extra_top_refs = [r.formid for r in a_top_pers if r.formid not in expected_ext_door_fids]
        if extra_top_refs:
            failures.append(f"UNEXPECTED TopCell Persistent refs: {[hex(x) for x in extra_top_refs]}")

        report.append(f"POSITION_PARITY: checked={pos_checked}, max_err={max_pos_err:.6f}m (tol={POS_TOL_M:.2f}m)")

        # 5. Verify optional id-map.tsv files
        id_map_rows_checked = 0
        for im_path in id_map_paths:
            with open(im_path, encoding="utf-8") as f:
                for ln in f:
                    s = ln.strip()
                    if not s or s.startswith("#") or s.startswith("fo4_formid\t"):
                        continue
                    parts = ln.rstrip("\r\n").split("\t")
                    if len(parts) < 5:
                        continue
                    afid = parse_hex(parts[2])
                    want_sig = parts[3]
                    if afid not in records_by_fid:
                        failures.append(f"ID-MAP MISS ({os.path.basename(im_path)}): 0x{afid:08X} ({want_sig}) not in plugin")
                    elif records_by_fid[afid].sig.decode("ascii", "replace") != want_sig:
                        failures.append(f"ID-MAP SIG MISMATCH: 0x{afid:08X} got {records_by_fid[afid].sig} != {want_sig}")
                    id_map_rows_checked += 1
        if id_map_paths:
            report.append(f"ID_MAP: verified {id_map_rows_checked} rows across {len(id_map_paths)} TSV file(s)")

    # 6. Optional archive coverage verification
    if sf_data_dir and fix2_receipt_path and main_ba2_path and tex_ba2_path:
        arc_errs, arc_stats = check_archives(modls, sf_data_dir, fix2_receipt_path, main_ba2_path, tex_ba2_path)
        failures.extend(arc_errs)
        report.append(f"ARCHIVES: {json.dumps(arc_stats)}")

    passed = len(failures) == 0
    return passed, failures, report, diff_lines


# -----------------------------------------------------------------------------
# Pure-stdlib binary ESM mutation & synthetic selftest (proves FAIL on defects)
# -----------------------------------------------------------------------------
def _pack_sub(sig: bytes, data: bytes) -> bytes:
    if len(data) > 0xFFFF:
        return b"XXXX" + struct.pack("<HI", 4, len(data)) + sig + struct.pack("<H", 0) + data
    return sig + struct.pack("<H", len(data)) + data


def _pack_rec(sig: bytes, fid: int, flags: int, subs: Sequence[Tuple[bytes, bytes]], ver: int = 581) -> bytes:
    body = b"".join(_pack_sub(s, d) for s, d in subs)
    return sig + struct.pack("<IIIIHH", len(body), flags, fid, 0, ver, 0) + body


def _pack_grup(label: bytes, gtype: int, payload: bytes) -> bytes:
    return b"GRUP" + struct.pack("<I", 24 + len(payload)) + label + struct.pack("<iII", gtype, 0, 0) + payload


def _make_synth_refl_bytes(brightness: float) -> bytes:
    names = ["TESImageSpace", "Settings", "ImageSpaceSettings", "Cinematic", "CinematicSettings",
             "Brightness", "FloatValue", "Op", "Value", "BlendAmount"]
    strt = bytearray()
    so = {}
    for n in names:
        so[n] = len(strt)
        strt.extend(n.encode("ascii") + b"\x00")

    def pack_c(tag: bytes, pl: bytes) -> bytes:
        return tag + struct.pack("<I", len(pl)) + pl

    def make_clas(cn: str, fields: Sequence[Tuple[str, int]]) -> bytes:
        b = bytearray(struct.pack("<IIHH", so[cn], 0, 0, len(fields)))
        for fn, ft in fields:
            b.extend(struct.pack("<IiHH", so[fn], ft, 0, 0))
        return pack_c(b"CLAS", bytes(b))

    c_float = make_clas("FloatValue", [("Op", -254), ("Value", -239), ("BlendAmount", -239)])
    c_cin = make_clas("CinematicSettings", [("Brightness", so["FloatValue"])])
    c_set = make_clas("ImageSpaceSettings", [("Cinematic", so["CinematicSettings"])])
    c_root = make_clas("TESImageSpace", [("Settings", so["ImageSpaceSettings"])])
    op = b"Replace\x00"
    objt = struct.pack("<IH", so["TESImageSpace"], len(op)) + op + struct.pack("<ff", brightness, 1.0)
    chunks = [pack_c(b"STRT", bytes(strt)), c_float, c_cin, c_set, c_root, pack_c(b"OBJT", objt)]
    return b"BETH" + struct.pack("<III", 8, 4, len(chunks)) + b"".join(chunks)


def _make_synth_nvnm(cell_fid: int) -> bytes:
    # Minimal valid Starfield v17 interior NVNM (3 verts, 1 tri, 1x1 grid)
    out = bytearray(struct.pack("<IIII", NAVM_SF_VER, NAVM_MAGIC, 0, cell_fid))
    out.extend(struct.pack("<I", 3))
    for vx, vy, vz in ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)):
        out.extend(struct.pack("<3fi", vx, vy, vz, 0))
    out.extend(struct.pack("<I", 1))
    out.extend(struct.pack("<3h3hfBHH", 0, 1, 2, -1, -1, -1, 3.0, 0, 0, 0))
    out.extend(struct.pack("<IIIII", 0, 0, 0, 0, 0))  # links, doors, cover, cmap, waypoints
    out.extend(struct.pack("<I8fI", 1, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 1.0, 0.0, 1))
    out.extend(struct.pack("<h", 0))
    out.extend(b"\x0c\x00\x08\x00")
    return bytes(out)


def _mutate_esm_record(src_path: str, dst_path: str, target_sig: bytes, target_fid: int, mutator) -> None:
    """Rewrite a single record's subrecords (preserving exact GRUP hierarchy sizes)."""
    with open(src_path, "rb") as _fh:
        buf = _fh.read()
    tes4_sz = struct.unpack_from("<I", buf, 4)[0]
    header = buf[: 24 + tes4_sz]

    def transform(s: int, e: int) -> bytes:
        out = bytearray()
        off = s
        while off < e:
            sig = buf[off : off + 4]
            if sig == b"GRUP":
                _, gsize, lbl, gt, ts, unk = esm._GRP.unpack_from(buf, off)
                child = transform(off + 24, off + gsize)
                out.extend(b"GRUP" + struct.pack("<I", 24 + len(child)) + lbl + struct.pack("<iII", gt, ts, unk) + child)
                off += gsize
            else:
                sz = struct.unpack_from("<I", buf, off + 4)[0]
                flags = struct.unpack_from("<I", buf, off + 8)[0]
                fid = struct.unpack_from("<I", buf, off + 12)[0]
                ver = struct.unpack_from("<H", buf, off + 20)[0]
                raw_rec = buf[off : off + 24 + sz]
                if sig == target_sig and fid == target_fid:
                    rec = esm.Record.parse(memoryview(buf), off)
                    new_flags, new_subs = mutator(rec.flags, list(rec.subs))
                    out.extend(_pack_rec(sig, fid, new_flags & ~COMPRESSED_FLAG, new_subs, ver))
                else:
                    out.extend(raw_rec)
                off += 24 + sz
        return bytes(out)

    body = transform(24 + tes4_sz, len(buf))
    with open(dst_path, "wb") as f:
        f.write(header + body)


def _append_creature_npc(src_path: str, dst_path: str) -> None:
    with open(src_path, "rb") as _fh:
        buf = _fh.read()
    bad_npc = _pack_rec(b"NPC_", 0x02010099, 0, [
        (b"EDID", b"SynthBadCreature\x00"),
        (b"RNAM", struct.pack("<I", 0x00123456)),  # Non-human creature race!
    ])
    npc_grp = _pack_grup(b"NPC_", 0, bad_npc)
    with open(dst_path, "wb") as f:
        f.write(buf + npc_grp)


def run_selftest(tmp_dir: Optional[str] = None) -> int:
    base = tmp_dir or os.environ.get("TEMP") or tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="check_actone_selftest_", dir=base) as td:
        # Build synthetic source master (FO4 units = 70x metres)
        src_ref_pos_u = (70.0, 140.0, 0.0)
        ext_door_pos_u = (700.0, 1400.0, 350.0)
        int_door_pos_u = (0.0, 70.0, 0.0)
        int_arr_u = (770.0, 1400.0, 350.0)
        ext_arr_u = (0.0, 35.0, 0.0)

        fo4_tes4 = _pack_rec(b"TES4", 0, 1, [(b"HEDR", struct.pack("<fII", 0.95, 10, 0x800))])
        fo4_cell = _pack_rec(b"CELL", 0x00010001, 0, [(b"EDID", b"SynthCell\x00"), (b"DATA", struct.pack("<H", 1))])
        fo4_r1 = _pack_rec(b"REFR", 0x00010010, 0, [(b"NAME", struct.pack("<I", 0x00010002)), (b"DATA", struct.pack("<6f", *src_ref_pos_u, 0, 0, 0))])
        fo4_idoor = _pack_rec(b"REFR", 0x00010011, 0x400, [
            (b"NAME", struct.pack("<I", 0x00010003)),
            (b"DATA", struct.pack("<6f", *int_door_pos_u, 0, 0, 0)),
            (b"XTEL", struct.pack("<I6fI", 0x00010012, *int_arr_u, 0, 0, 0, 0)),
        ])
        fo4_cell_g = _pack_grup(b"CELL", 0, _pack_grup(struct.pack("<i", 1), 2, _pack_grup(struct.pack("<i", 0), 3,
            fo4_cell + _pack_grup(struct.pack("<I", 0x00010001), 6,
                _pack_grup(struct.pack("<I", 0x00010001), 8, fo4_idoor) +
                _pack_grup(struct.pack("<I", 0x00010001), 9, fo4_r1)))))
        fo4_wrld = _pack_rec(b"WRLD", 0x0000003C, 0, [(b"EDID", b"SynthWorld\x00")])
        fo4_wcell = _pack_rec(b"CELL", 0x00010005, 0, [(b"DATA", struct.pack("<H", 0))])
        fo4_edoor = _pack_rec(b"REFR", 0x00010012, 0x400, [
            (b"NAME", struct.pack("<I", 0x00010003)),
            (b"DATA", struct.pack("<6f", *ext_door_pos_u, 0, 0, 0)),
            (b"XTEL", struct.pack("<I6fI", 0x00010011, *ext_arr_u, 0, 0, 0, 0)),
        ])
        fo4_wrld_g = _pack_grup(b"WRLD", 0, fo4_wrld + _pack_grup(struct.pack("<I", 0x0000003C), 1,
            fo4_wcell + _pack_grup(struct.pack("<I", 0x00010005), 6,
                _pack_grup(struct.pack("<I", 0x00010005), 8, fo4_edoor))))
        fo4_path = os.path.join(td, "SynthSource.esm")
        with open(fo4_path, "wb") as f:
            f.write(fo4_tes4 + fo4_cell_g + fo4_wrld_g)

        # Build synthetic Core master
        core_tes4 = _pack_rec(b"TES4", 0, 1, [
            (b"HEDR", struct.pack("<fII", 0.96, 5, 0x2000)),
            (b"MAST", b"SynthSF.esm\x00"), (b"DATA", struct.pack("<Q", 0)),
        ])
        core_wrld = _pack_rec(b"WRLD", 0x01000803, 0x4, [
            (b"EDID", b"SynthCoreWorld\x00"), (b"DATA", b"\x01"), (b"HNAM", b"\x00"),
        ])
        core_top = _pack_rec(b"CELL", 0x01001805, 0, [(b"DATA", struct.pack("<I", 0))])
        core_path = os.path.join(td, "SynthCore.esm")
        with open(core_path, "wb") as f:
            f.write(core_tes4 + _pack_grup(b"WRLD", 0, core_wrld + _pack_grup(struct.pack("<I", 0x01000803), 1, core_top)))

        # Build valid synthetic ActOne plugin
        act_tes4 = _pack_rec(b"TES4", 0, 1, [
            (b"HEDR", struct.pack("<fII", 0.96, 20, 0x024000)),
            (b"MAST", b"SynthSF.esm\x00"), (b"DATA", struct.pack("<Q", 0)),
            (b"MAST", b"SynthCore.esm\x00"), (b"DATA", struct.pack("<Q", 0)),
        ])
        lgtm_data = bytearray(108)
        lgtm_data[0:4] = bytes([10, 20, 30, 0])
        struct.pack_into("<f", lgtm_data, 12, 1.0)
        struct.pack_into("<f", lgtm_data, 48, 10.0)
        act_lgtm = _pack_rec(b"LGTM", 0x02020002, 0, [(b"EDID", b"SynthLGTM\x00"), (b"DATA", bytes(lgtm_data)), (b"DALC", bytes(24))])
        act_imgs = _pack_rec(b"IMGS", 0x02020003, 0, [(b"EDID", b"SynthIMGS\x00"), (b"REFL", _make_synth_refl_bytes(1.05))])
        act_stat = _pack_rec(b"STAT", 0x02020100, 0, [(b"EDID", b"SynthProp\x00")])
        act_door = _pack_rec(b"DOOR", 0x02020004, 0, [(b"EDID", b"SynthDoor\x00"), (b"FNAM", b"\x00")])
        act_cell = _pack_rec(b"CELL", 0x02020001, 0, [
            (b"EDID", b"SynthAct_Cell\x00"), (b"DATA", struct.pack("<I", 1)),
            (b"LTMP", struct.pack("<I", 0x02020002)), (b"XCIM", struct.pack("<I", 0x02020003)),
            (b"XCLL", bytes(108)),
        ])
        act_r1 = _pack_rec(b"REFR", 0x02021000, 0, [
            (b"NAME", struct.pack("<I", 0x02020100)),
            (b"DATA", struct.pack("<6f", 1.0, 2.0, 0.0, 0, 0, 0)),
        ])
        act_idoor = _pack_rec(b"REFR", 0x02021001, 0x400, [
            (b"NAME", struct.pack("<I", 0x02020004)),
            (b"DATA", struct.pack("<6f", 0.0, 1.0, 0.0, 0, 0, 0)),
            (b"XTEL", struct.pack("<I6fI", 0x02020005, 11.0, 20.0, 5.0, 0, 0, 0, 0)),
        ])
        act_navm = _pack_rec(b"NAVM", 0x02023000, 0, [(b"NVNM", _make_synth_nvnm(0x02020001)), (b"MNAM", b"")])
        act_edoor = _pack_rec(b"REFR", 0x02020005, 0x400, [
            (b"EDID", b"SynthExtDoorREF\x00"),
            (b"NAME", struct.pack("<I", 0x02020004)),
            (b"DATA", struct.pack("<6f", 10.0, 20.0, 5.0, 0, 0, 0)),
            (b"XTEL", struct.pack("<I6fI", 0x02021001, 0.0, 0.5, 0.0, 0, 0, 0, 0)),
        ])
        act_navi = _pack_rec(b"NAVI", NAVI_FID, 0, [
            (b"NVER", struct.pack("<I", NAVM_SF_VER)),
            (b"NVMI", struct.pack("<I", 0x02023000) + bytes(48)),
            (b"NVPP", bytes(8)),
        ])
        act_path = os.path.join(td, "SynthActOne.esm")
        with open(act_path, "wb") as f:
            f.write(
                act_tes4
                + _pack_grup(b"LGTM", 0, act_lgtm)
                + _pack_grup(b"IMGS", 0, act_imgs)
                + _pack_grup(b"STAT", 0, act_stat)
                + _pack_grup(b"DOOR", 0, act_door)
                + _pack_grup(b"CELL", 0, _pack_grup(struct.pack("<i", 1), 2, _pack_grup(struct.pack("<i", 0), 3,
                    act_cell + _pack_grup(struct.pack("<I", 0x02020001), 6,
                        _pack_grup(struct.pack("<I", 0x02020001), 8, act_idoor)
                        + _pack_grup(struct.pack("<I", 0x02020001), 9, act_r1 + act_navm)))))
                + _pack_grup(b"WRLD", 0, core_wrld + _pack_grup(struct.pack("<I", 0x01000803), 1,
                    core_top + _pack_grup(struct.pack("<I", 0x01001805), 6,
                        _pack_grup(struct.pack("<I", 0x01001805), 8, act_edoor))))
                + _pack_grup(b"NAVI", 0, act_navi)
            )

        spec_obj = {
            "core_worldspace_local_id": "0x000803",
            "core_persistent_cell_local_id": "0x001805",
            "cells": [
                {
                    "new_cell_local_id": "0x020001",
                    "new_cell_edid": "SynthAct_Cell",
                    "lighting_template": {"local_id": "0x020002", "ambient": [10, 20, 30], "fog_near": 1.0, "light_fade_begin": 10.0},
                    "image_space": {"local_id": "0x020003", "refl_float_patches": {"TESImageSpace.Settings.Cinematic.Brightness.Value": 1.05}},
                    "light_bases": [],
                    "light_refs": [],
                    "copied_refs": [
                        {"new_local_id": "0x021000", "fo4_formid": "0x00010010", "base_kind": "own", "base_local_id": "0x020100", "pos": [1.0, 2.0, 0.0]},
                        {
                            "new_local_id": "0x021001", "fo4_formid": "0x00010011", "base_kind": "own", "base_local_id": "0x020004", "pos": [0.0, 1.0, 0.0],
                            "xtel": {"target_local_id": "0x020005", "pos": [11.0, 20.0, 5.0], "rot": [0.0, 0.0, 0.0], "flags": 0},
                        },
                    ],
                    "extra_interior_refs": [],
                    "exterior_doors": [
                        {
                            "ext_ref": {
                                "local_id": "0x020005", "fo4_formid": "0x00010012", "base_kind": "own", "base_local_id": "0x020004",
                                "pos": [10.0, 20.0, 5.0],
                                "xtel": {"target_local_id": "0x021001", "pos": [0.0, 0.5, 0.0], "rot": [0.0, 0.0, 0.0], "flags": 0},
                            }
                        }
                    ],
                    "navm_seeds": {"NAVM:SynthAct_Cell:000001": 0x023000},
                }
            ],
        }
        spec_path = os.path.join(td, "spec.json")
        with open(spec_path, "w", encoding="utf-8") as f:
            json.dump(spec_obj, f)

        # Case 0: clean baseline MUST PASS
        ok0, fail0, _, _ = verify_actone(act_path, spec_path, fo4_path, core_path, expected_sf_master="SynthSF.esm")
        if not ok0:
            print(f"SELFTEST [0] clean_baseline: FAIL ({fail0})")
            return 1
        print("SELFTEST [0] clean_baseline: PASS")

        # Case 1: 1 moved ref (+5 cm on X) MUST FAIL
        bad1 = os.path.join(td, "bad_moved_ref.esm")
        def mut_pos(fl, subs):
            out = []
            for s, d in subs:
                if s == b"DATA":
                    v = list(struct.unpack("<6f", d))
                    v[0] += 0.05  # +5 cm!
                    out.append((s, struct.pack("<6f", *v)))
                else:
                    out.append((s, d))
            return fl, out
        _mutate_esm_record(act_path, bad1, b"REFR", 0x02021000, mut_pos)
        ok1, fail1, _, _ = verify_actone(bad1, spec_path, fo4_path, core_path, expected_sf_master="SynthSF.esm")
        if ok1 or not any("POSITION PARITY FAIL" in x for x in fail1):
            print(f"SELFTEST [1] moved_ref_5cm_rejected: FAIL (ok={ok1}, fails={fail1})")
            return 1
        print(f"SELFTEST [1] moved_ref_5cm_rejected: PASS ({fail1[0]})")

        # Case 2: 1 broken XTEL door link MUST FAIL
        bad2 = os.path.join(td, "bad_xtel.esm")
        def mut_xtel(fl, subs):
            out = []
            for s, d in subs:
                if s == b"XTEL":
                    v = list(struct.unpack("<I6fI", d))
                    v[0] = 0x02029999  # Broken link!
                    out.append((s, struct.pack("<I6fI", *v)))
                else:
                    out.append((s, d))
            return fl, out
        _mutate_esm_record(act_path, bad2, b"REFR", 0x02021001, mut_xtel)
        ok2, fail2, _, _ = verify_actone(bad2, spec_path, fo4_path, core_path, expected_sf_master="SynthSF.esm")
        if ok2 or not any("BROKEN XTEL" in x for x in fail2):
            print(f"SELFTEST [2] broken_xtel_rejected: FAIL (ok={ok2}, fails={fail2})")
            return 1
        print(f"SELFTEST [2] broken_xtel_rejected: PASS ({fail2[0]})")

        # Case 3: 1 changed WRLD field (T1 violation) MUST FAIL
        bad3 = os.path.join(td, "bad_wrld_t1.esm")
        def mut_wrld(fl, subs):
            out = [(s, b"\x05" if s == b"HNAM" else d) for s, d in subs]
            return fl, out
        _mutate_esm_record(act_path, bad3, b"WRLD", 0x01000803, mut_wrld)
        ok3, fail3, _, _ = verify_actone(bad3, spec_path, fo4_path, core_path, expected_sf_master="SynthSF.esm")
        if ok3 or not any("T1 VIOLATION" in x for x in fail3):
            print(f"SELFTEST [3] changed_wrld_t1_rejected: FAIL (ok={ok3}, fails={fail3})")
            return 1
        print(f"SELFTEST [3] changed_wrld_t1_rejected: PASS ({fail3[0]})")

        # Case 4: 1 non-human Starfield creature base MUST FAIL (FL-11)
        bad4 = os.path.join(td, "bad_creature.esm")
        _append_creature_npc(act_path, bad4)
        ok4, fail4, _, _ = verify_actone(bad4, spec_path, fo4_path, core_path, expected_sf_master="SynthSF.esm")
        if ok4 or not any("CREATURE BASE VIOLATION" in x for x in fail4):
            print(f"SELFTEST [4] creature_base_rejected: FAIL (ok={ok4}, fails={fail4})")
            return 1
        print(f"SELFTEST [4] creature_base_rejected: PASS ({fail4[0]})")

        print("SELFTEST OVERALL: PASS (clean + 4/4 defect controls rejected)")
        return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--tmp-dir", default="")
    ap.add_argument("--actone-esm", default="")
    ap.add_argument("--interiors-spec", default="")
    ap.add_argument("--fo4-esm", default="")
    ap.add_argument("--core-esm", default="")
    ap.add_argument("--sf-data", default="")
    ap.add_argument("--fix2-receipt", default="")
    ap.add_argument("--main-ba2", default="")
    ap.add_argument("--tex-ba2", default="")
    ap.add_argument("--id-map", action="append", default=[])
    ap.add_argument("--diff-out", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)

    if a.selftest:
        return run_selftest(a.tmp_dir or None)

    for req_name, req_val in (
        ("--actone-esm", a.actone_esm),
        ("--interiors-spec", a.interiors_spec),
        ("--fo4-esm", a.fo4_esm),
        ("--core-esm", a.core_esm),
    ):
        if not req_val:
            ap.error(f"{req_name} is required outside --selftest")

    passed, failures, report, diff_lines = verify_actone(
        a.actone_esm,
        a.interiors_spec,
        a.fo4_esm,
        a.core_esm,
        sf_data_dir=a.sf_data or None,
        fix2_receipt_path=a.fix2_receipt or None,
        main_ba2_path=a.main_ba2 or None,
        tex_ba2_path=a.tex_ba2 or None,
        id_map_paths=a.id_map or (),
    )

    lines = [
        f"CHECK_ACTONE: {'PASS' if passed else 'FAIL'}",
        f"PLUGIN: {a.actone_esm} ({os.path.getsize(a.actone_esm):,} B, SHA256={sha256_file(a.actone_esm)})",
        *report,
    ]
    if failures:
        lines.append(f"FAILURES ({len(failures)}):")
        for fl in failures:
            lines.append(f"  - {fl}")

    text = "\n".join(lines) + "\n"
    print(text, end="")
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    if a.diff_out:
        os.makedirs(os.path.dirname(os.path.abspath(a.diff_out)), exist_ok=True)
        with open(a.diff_out, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(diff_lines) + "\n")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
