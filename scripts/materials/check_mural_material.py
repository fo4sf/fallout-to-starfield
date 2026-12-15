"""Stdlib-only validator for single-layer JSON `.mat` archives and dummy loader `.esm` files.

Verifies:
  1. Target `.mat` entry exists inside a `GNRL` `.ba2` archive and parses as valid JSON.
  2. Zero non-zero `BSMaterial::Offset` components (absent or `(0, 0)`) and zero non-zero
     `Summary.Layer1.UVStream.Offset` values when a `Summary` block is present.
  3. `BSMaterial::AlphaSettingsComponent.AlphaTestThreshold` matches `--expected-alpha`
     within tolerance (default `0.005`).
  4. When `--textures-ba2` is provided, every `BSMaterial::MRTextureFile` `.dds` path
     (at least `--min-textures`, default `4`) resolves inside the texture archive.
  5. When `--esm` is provided, the plugin is a valid master-flagged (`0x01`) `TES4` dummy
     carrying `0` records, `0` groups, `0` overrides, `NextObjectID >= 0x800`, and at least
     one `MAST` entry (matching `--expected-master` if supplied).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HEADER_EXTRA_BYTES = {1: 0, 2: 8, 3: 12, 7: 0, 8: 0}
TES4_MASTER_FLAG = 0x00000001
TES4_COMPRESSED_FLAG = 0x00040000
DEFAULT_ALPHA_TOL = 0.005


class MaterialCheckError(ValueError):
    """Raised when an archive or plugin cannot be structurally parsed."""


@dataclass(frozen=True)
class Ba2EntryInfo:
    name: str
    kind: str
    offset: int = 0
    packed: int = 0
    unpacked: int = 0
    width: int = 0
    height: int = 0
    mips: int = 0
    chunks: int = 0


def norm_archive_path(path: str) -> str:
    s = path.strip().replace("\\", "/").lstrip("/")
    if s.lower().startswith("data/"):
        s = s[5:]
    return s.lower()


def material_id_crc32(path: str) -> int:
    """Path-based CRC32 hash (lowercase archive-relative backslash path, latin-1, init 0, no final xor)."""
    norm = path.strip().replace("/", "\\").lstrip("\\").lower()
    if norm.startswith("data\\"):
        norm = norm[5:]
    return zlib.crc32(norm.encode("latin-1"), 0xFFFFFFFF) ^ 0xFFFFFFFF


def _read_exact(fh, size: int, path: str, what: str) -> bytes:
    buf = fh.read(size)
    if len(buf) != size:
        raise MaterialCheckError(f"{path}: truncated while reading {what} (wanted {size}, got {len(buf)})")
    return buf


def read_ba2_index(ba2_path: str | Path) -> tuple[int, str, int, list[Ba2EntryInfo], dict[str, int]]:
    """Parse a BA2 header, entry table, and trailing name table without unpacking payloads."""
    p = str(ba2_path)
    file_size = os.path.getsize(p)
    with open(p, "rb") as fh:
        hdr = _read_exact(fh, 24, p, "header")
        magic, version, kind_b, count, name_off = struct.unpack("<4sI4sIQ", hdr)
        if magic != b"BTDX":
            raise MaterialCheckError(f"{p}: invalid BA2 magic {magic!r}")
        kind = kind_b.decode("ascii", "replace")
        if kind not in ("GNRL", "DX10"):
            raise MaterialCheckError(f"{p}: unsupported BA2 kind {kind!r}")
        extra = HEADER_EXTRA_BYTES.get(version)
        if extra is None:
            raise MaterialCheckError(f"{p}: unsupported BA2 version {version}")
        extra_bytes = _read_exact(fh, extra, p, "extended header") if extra else b""
        compression = struct.unpack_from("<I", extra_bytes, 8)[0] if version == 3 else 0

        raw_recs: list[tuple[Any, ...]] = []
        min_data_off = 24 + extra
        for idx in range(count):
            if kind == "GNRL":
                rec = _read_exact(fh, 36, p, f"GNRL entry {idx}")
                _nh, _ext, _dh, _fl, off, packed, unpacked, _al = struct.unpack("<I4sIIQIII", rec)
                payload_len = packed or unpacked
                if payload_len > 0 and off < min_data_off:
                    raise MaterialCheckError(f"{p}: GNRL entry {idx} offset {off} overlaps header")
                if off > file_size or off + payload_len > file_size:
                    raise MaterialCheckError(f"{p}: GNRL entry {idx} payload runs past EOF")
                raw_recs.append(("GNRL", off, packed, unpacked))
            else:
                rec = _read_exact(fh, 24, p, f"DX10 entry {idx}")
                _nh, _ext, _dh, _u, nch, _chsz, hgt, wid, mips, _fmt, _fl, _tile = struct.unpack(
                    "<I4sIBBHHHBBBB", rec
                )
                for c_idx in range(nch):
                    ch = _read_exact(fh, 24, p, f"DX10 entry {idx} chunk {c_idx}")
                    c_off, c_pk, c_up, _s, _e, _al = struct.unpack("<QIIHHI", ch)
                    clen = c_pk or c_up
                    if clen > 0 and c_off < min_data_off:
                        raise MaterialCheckError(f"{p}: DX10 entry {idx} chunk {c_idx} offset {c_off} overlaps header")
                    if c_off > file_size or c_off + clen > file_size:
                        raise MaterialCheckError(f"{p}: DX10 entry {idx} chunk {c_idx} runs past EOF")
                raw_recs.append(("DX10", wid, hgt, mips, nch))

        if count > 0 and (name_off < 24 + extra or name_off >= file_size):
            raise MaterialCheckError(f"{p}: invalid name table offset {name_off}")
        names: list[str] = []
        if count > 0:
            fh.seek(name_off)
            for idx in range(count):
                (slen,) = struct.unpack("<H", _read_exact(fh, 2, p, f"name length {idx}"))
                names.append(_read_exact(fh, slen, p, f"name {idx}").decode("utf-8", "replace"))

    entries: list[Ba2EntryInfo] = []
    index: dict[str, int] = {}
    for idx, (name, rec) in enumerate(zip(names, raw_recs)):
        if rec[0] == "GNRL":
            info = Ba2EntryInfo(name=name, kind="GNRL", offset=rec[1], packed=rec[2], unpacked=rec[3])
        else:
            info = Ba2EntryInfo(name=name, kind="DX10", width=rec[1], height=rec[2], mips=rec[3], chunks=rec[4])
        entries.append(info)
        norm_key = norm_archive_path(name)
        if norm_key in index:
            raise MaterialCheckError(f"{p}: duplicate archive entry path {name!r}")
        index[norm_key] = idx
    return version, kind, compression, entries, index


def read_ba2_entry(ba2_path: str | Path, entry_path: str) -> tuple[bytes, int, list[Ba2EntryInfo]]:
    """Read raw bytes of a single GNRL entry from a BA2 archive."""
    version, kind, compression, entries, index = read_ba2_index(ba2_path)
    if kind != "GNRL":
        raise MaterialCheckError(f"{ba2_path}: expected GNRL archive for .mat entry, got {kind}")
    key = norm_archive_path(entry_path)
    idx = index.get(key)
    if idx is None:
        raise KeyError(f"entry {entry_path!r} not found in {ba2_path}")
    info = entries[idx]
    if info.packed and version == 3 and compression == 3:
        raise MaterialCheckError(f"{ba2_path}: LZ4-compressed v3 entry not supported")
    with open(ba2_path, "rb") as fh:
        fh.seek(info.offset)
        raw = _read_exact(fh, info.packed or info.unpacked, str(ba2_path), f"payload {info.name}")
    if info.packed:
        try:
            payload = zlib.decompress(raw)
        except zlib.error as exc:
            raise MaterialCheckError(f"{ba2_path}: corrupt zlib payload in {info.name}: {exc}") from exc
        if info.unpacked and len(payload) != info.unpacked:
            raise MaterialCheckError(
                f"{ba2_path}: unpacked length mismatch in {info.name} ({len(payload)} != {info.unpacked})"
            )
        return payload, len(entries), entries
    return raw, len(entries), entries


def _parse_finite_float(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be numeric, got bool")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{label} is not finite: {value!r}")
    return num


def parse_mat_json(raw_bytes: bytes) -> dict[str, Any]:
    """Decode UTF-8 (BOM-safe) JSON `.mat` document and validate top-level schema."""
    try:
        doc = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MaterialCheckError(f"invalid JSON .mat: {exc}") from exc
    if not isinstance(doc, dict):
        raise MaterialCheckError(".mat root must be a JSON object")
    objs = doc.get("Objects")
    if not isinstance(objs, list) or not objs:
        raise MaterialCheckError(".mat must contain a non-empty 'Objects' list")
    return doc


def _collect_lod_object_ids(objs: list[Any]) -> set[str]:
    """Collect IDs of LODMaterialID sub-objects and any objects owned by them via OuterEdge."""
    lod_ids: set[str] = set()
    for obj in objs:
        if not isinstance(obj, dict) or "ID" in obj:
            continue
        comps = obj.get("Components")
        if not isinstance(comps, list):
            continue
        for comp in comps:
            if isinstance(comp, dict) and comp.get("Type") == "BSMaterial::LODMaterialID":
                data = comp.get("Data")
                lid = data.get("ID") if isinstance(data, dict) else None
                if isinstance(lid, str) and lid and lid != "<this>":
                    lod_ids.add(lid)
    changed = True
    while changed:
        changed = False
        for obj in objs:
            if not isinstance(obj, dict):
                continue
            oid = obj.get("ID")
            if not isinstance(oid, str) or oid in lod_ids:
                continue
            edges = obj.get("Edges")
            if not isinstance(edges, list):
                continue
            for ed in edges:
                if isinstance(ed, dict) and ed.get("Type") == "BSComponentDB2::OuterEdge" and ed.get("To") in lod_ids:
                    lod_ids.add(oid)
                    changed = True
                    break
    return lod_ids


def extract_texture_paths(doc: dict[str, Any]) -> list[tuple[int, str]]:
    """Return sorted list of `(slot_index, FileName)` for non-LOD `BSMaterial::MRTextureFile` entries."""
    objs = doc.get("Objects")
    if not isinstance(objs, list):
        return []
    lod_ids = _collect_lod_object_ids(objs)
    found: list[tuple[int, str]] = []
    for obj in objs:
        if not isinstance(obj, dict):
            continue
        if obj.get("ID") in lod_ids:
            continue
        comps = obj.get("Components")
        if not isinstance(comps, list):
            continue
        for comp in comps:
            if not isinstance(comp, dict) or comp.get("Type") != "BSMaterial::MRTextureFile":
                continue
            slot = comp.get("Index")
            data = comp.get("Data")
            fname = data.get("FileName") if isinstance(data, dict) else None
            valid_slot = isinstance(slot, int) and not isinstance(slot, bool) and slot >= 0
            found.append((int(slot) if valid_slot else -1, str(fname or "")))
    found.sort(key=lambda item: (item[0], item[1]))
    return found


def check_mat_dict(
    doc: dict[str, Any],
    *,
    expected_alpha: float,
    alpha_tol: float = DEFAULT_ALPHA_TOL,
    min_textures: int = 4,
) -> tuple[list[str], dict[str, Any]]:
    """Validate parsed `.mat` dict for Offset, AlphaTestThreshold, and texture slot integrity."""
    errors: list[str] = []
    offsets_found: list[tuple[float, float]] = []
    root_alpha_values: list[float] = []

    try:
        exp_alpha = _parse_finite_float(expected_alpha, "expected_alpha")
        if not (0.0 <= exp_alpha <= 1.0):
            errors.append(f"expected_alpha={exp_alpha:g} out of range [0, 1]")
    except (TypeError, ValueError) as exc:
        errors.append(str(exc))
        exp_alpha = None

    try:
        tol = _parse_finite_float(alpha_tol, "alpha_tol")
        if tol < 0.0:
            errors.append(f"alpha_tol={tol:g} must be non-negative")
    except (TypeError, ValueError) as exc:
        errors.append(str(exc))
        tol = None

    objs = doc.get("Objects")
    if not isinstance(objs, list) or not objs:
        return [*errors, ".mat must contain a non-empty 'Objects' list"], {
            "offsets": [],
            "summary_offset": None,
            "alpha_thresholds": [],
            "texture_slots": [],
        }

    lod_ids = _collect_lod_object_ids(objs)
    root_count = 0
    seen_slots_per_obj: list[set[int]] = []

    for o_idx, obj in enumerate(objs):
        if not isinstance(obj, dict):
            errors.append(f"Objects[{o_idx}] is not a JSON object")
            continue
        is_root = "ID" not in obj
        if is_root:
            root_count += 1
        is_lod = obj.get("ID") in lod_ids
        raw_comps = obj.get("Components")
        if raw_comps is None:
            comps: list[Any] = []
        elif not isinstance(raw_comps, list):
            errors.append(f"Objects[{o_idx}].Components must be a list, got {type(raw_comps).__name__}")
            continue
        else:
            comps = raw_comps

        obj_tex_slots: set[int] = set()
        for c_idx, comp in enumerate(comps):
            if not isinstance(comp, dict):
                errors.append(f"Objects[{o_idx}].Components[{c_idx}] is not a JSON object")
                continue
            ctype = comp.get("Type")
            cdata = comp.get("Data") if isinstance(comp.get("Data"), dict) else {}
            if ctype == "BSMaterial::Offset" and not is_lod:
                val = cdata.get("Value")
                vec = val.get("Data") if isinstance(val, dict) else None
                if not isinstance(vec, dict):
                    errors.append(f"Objects[{o_idx}].Components[{c_idx}]: malformed BSMaterial::Offset")
                    continue
                try:
                    ox = _parse_finite_float(vec.get("x", 0.0), "Offset.x")
                    oy = _parse_finite_float(vec.get("y", 0.0), "Offset.y")
                except (TypeError, ValueError) as exc:
                    errors.append(f"Objects[{o_idx}].Components[{c_idx}]: {exc}")
                    continue
                offsets_found.append((ox, oy))
                if abs(ox) > 1e-6 or abs(oy) > 1e-6:
                    errors.append(
                        f"Objects[{o_idx}]: non-zero BSMaterial::Offset=({ox:g}, {oy:g}); expected absent or (0, 0)"
                    )
            elif ctype == "BSMaterial::AlphaSettingsComponent" and is_root:
                raw_thr = cdata.get("AlphaTestThreshold")
                if raw_thr is None:
                    errors.append(f"Objects[{o_idx}]: AlphaSettingsComponent missing AlphaTestThreshold")
                else:
                    try:
                        root_alpha_values.append(_parse_finite_float(raw_thr, "AlphaTestThreshold"))
                    except (TypeError, ValueError) as exc:
                        errors.append(f"Objects[{o_idx}]: {exc}")
            elif ctype == "BSMaterial::MRTextureFile" and not is_lod:
                slot = comp.get("Index")
                if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0:
                    errors.append(f"Objects[{o_idx}].Components[{c_idx}]: invalid MRTextureFile slot Index {slot!r}")
                elif slot in obj_tex_slots:
                    errors.append(f"Objects[{o_idx}]: duplicate MRTextureFile slot Index {slot}")
                else:
                    obj_tex_slots.add(slot)
        if obj_tex_slots:
            seen_slots_per_obj.append(obj_tex_slots)

    if root_count == 0:
        errors.append(".mat is missing root material object (object without 'ID')")

    # Check Summary.Layer1.UVStream.Offset and Summary.Layer1.Textures consistency when present
    summary = doc.get("Summary")
    sum_offset: tuple[float, float] | None = None
    summary_tex_files: list[str] = []
    if summary is not None and not isinstance(summary, dict):
        errors.append(f"Summary must be a JSON object, got {type(summary).__name__}")
    elif isinstance(summary, dict):
        layer1 = summary.get("Layer1")
        if layer1 is not None and not isinstance(layer1, dict):
            errors.append(f"Summary.Layer1 must be a JSON object, got {type(layer1).__name__}")
        elif isinstance(layer1, dict):
            uvstream = layer1.get("UVStream")
            if uvstream is not None and not isinstance(uvstream, dict):
                errors.append(f"Summary.Layer1.UVStream must be a JSON object, got {type(uvstream).__name__}")
            elif isinstance(uvstream, dict) and "Offset" in uvstream and uvstream["Offset"] is not None:
                so = uvstream["Offset"]
                if not isinstance(so, dict):
                    errors.append(f"Summary.Layer1.UVStream.Offset must be a JSON object, got {type(so).__name__}")
                else:
                    try:
                        sx = _parse_finite_float(so.get("x", 0.0), "Summary.Offset.x")
                        sy = _parse_finite_float(so.get("y", 0.0), "Summary.Offset.y")
                        sum_offset = (sx, sy)
                        if abs(sx) > 1e-6 or abs(sy) > 1e-6:
                            errors.append(
                                f"Summary.Layer1.UVStream.Offset=({sx:g}, {sy:g}) is non-zero; expected (0, 0)"
                            )
                    except (TypeError, ValueError) as exc:
                        errors.append(f"Summary.Layer1.UVStream.Offset invalid: {exc}")
            stex = layer1.get("Textures")
            if isinstance(stex, dict):
                for _tkey, tval in stex.items():
                    if isinstance(tval, dict):
                        tf = tval.get("File")
                        if isinstance(tf, str) and tf.strip():
                            summary_tex_files.append(tf)

    if not root_alpha_values:
        errors.append("missing BSMaterial::AlphaSettingsComponent with AlphaTestThreshold on root object")
    elif exp_alpha is not None and tol is not None:
        for val in root_alpha_values:
            if abs(val - exp_alpha) > tol:
                errors.append(
                    f"AlphaTestThreshold={val:.6g} outside expected {exp_alpha:.6g} +/- {tol:.6g}"
                )

    tex_slots = extract_texture_paths(doc)
    distinct_slots = {slot_idx for slot_idx, _ in tex_slots if slot_idx >= 0}
    if len(distinct_slots) < min_textures:
        errors.append(
            f"found {len(distinct_slots)} distinct MRTextureFile slot(s), expected at least {min_textures}"
        )
    obj_tex_norm: set[str] = set()
    for slot_idx, fname in tex_slots:
        clean_f = fname.strip()
        if not clean_f:
            errors.append(f"MRTextureFile slot {slot_idx} has empty FileName")
        elif not clean_f.lower().endswith(".dds"):
            errors.append(f"MRTextureFile slot {slot_idx} path is not a .dds texture: {fname!r}")
        else:
            obj_tex_norm.add(norm_archive_path(clean_f))

    if summary_tex_files and obj_tex_norm:
        for sf in summary_tex_files:
            if norm_archive_path(sf) not in obj_tex_norm:
                errors.append(f"Summary.Layer1.Textures File {sf!r} does not match any MRTextureFile entry")

    meta = {
        "offsets": offsets_found,
        "summary_offset": sum_offset,
        "alpha_thresholds": root_alpha_values,
        "texture_slots": tex_slots,
    }
    return errors, meta


def check_dummy_esm(esm_path: str | Path, expected_master: str | None = None) -> tuple[list[str], dict[str, Any]]:
    """Validate that an `.esm` is a valid master-flagged empty dummy plugin with 0 overrides."""
    errors: list[str] = []
    meta: dict[str, Any] = {}
    p = str(esm_path)
    if not os.path.isfile(p):
        return [f"ESM file not found: {p}"], meta
    raw = Path(p).read_bytes()
    if len(raw) < 24:
        return [f"{p}: truncated TES4 header ({len(raw)} bytes)"], meta

    sig, data_size, flags, form_id, _vc, form_ver, _unk = struct.unpack_from("<4sIIIIHH", raw, 0)
    meta["size"] = len(raw)
    meta["flags"] = flags
    meta["form_version"] = form_ver
    if sig != b"TES4":
        errors.append(f"{p}: expected TES4 magic, got {sig!r}")
        return errors, meta
    if (flags & TES4_MASTER_FLAG) == 0:
        errors.append(f"{p}: TES4 Master flag (0x01) not set (flags=0x{flags:08X})")
    if (flags & TES4_COMPRESSED_FLAG) != 0:
        errors.append(f"{p}: TES4 header must not have COMPRESSED flag set (flags=0x{flags:08X})")
    if form_id != 0:
        errors.append(f"{p}: TES4 header FormID should be 0, got 0x{form_id:08X}")
    if 24 + data_size > len(raw):
        errors.append(f"{p}: TES4 data_size {data_size} exceeds file length {len(raw)}")
        return errors, meta
    trailing = len(raw) - (24 + data_size)
    meta["trailing_bytes"] = trailing
    if trailing != 0:
        errors.append(f"{p}: expected 0 records/groups after TES4, found {trailing} trailing byte(s)")

    off = 24
    end = 24 + data_size
    hedr_seen = False
    masters: list[str] = []
    seen_masters_low: set[str] = set()
    while off < end:
        if off + 6 > end:
            errors.append(f"{p}: truncated subrecord header at offset {off}")
            break
        st, sl = struct.unpack_from("<4sH", raw, off)
        if off + 6 + sl > end:
            errors.append(f"{p}: subrecord {st!r} at {off} exceeds TES4 bounds")
            break
        sdata = raw[off + 6 : off + 6 + sl]
        off += 6 + sl
        if st == b"HEDR":
            hedr_seen = True
            if sl != 12:
                errors.append(f"{p}: HEDR length {sl} != 12")
            else:
                ver, num_rec, next_id = struct.unpack("<fII", sdata)
                meta["hedr_version"] = round(ver, 4)
                meta["num_records"] = num_rec
                meta["next_object_id"] = next_id
                if not math.isfinite(ver) or ver <= 0.0:
                    errors.append(f"{p}: invalid HEDR version {ver!r}")
                if num_rec != 0:
                    errors.append(f"{p}: HEDR num_records={num_rec}, expected 0")
                if next_id < 0x800:
                    errors.append(f"{p}: HEDR next_object_id=0x{next_id:X} < 0x800")
        elif st == b"MAST":
            if not sdata or not sdata.endswith(b"\x00"):
                errors.append(f"{p}: MAST subrecord is empty or missing NUL terminator")
            else:
                mname = sdata[:-1].split(b"\x00", 1)[0].decode("cp1252", "replace").strip()
                if not mname:
                    errors.append(f"{p}: MAST subrecord contains empty master filename")
                else:
                    mlow = mname.lower()
                    if mlow in seen_masters_low:
                        errors.append(f"{p}: duplicate MAST entry {mname!r}")
                    seen_masters_low.add(mlow)
                    masters.append(mname)
        elif st == b"ONAM":
            errors.append(f"{p}: dummy TES4 must not carry ONAM override list ({sl} bytes)")

    meta["masters"] = masters
    if not hedr_seen:
        errors.append(f"{p}: missing HEDR subrecord")
    if not masters:
        errors.append(f"{p}: missing MAST subrecord")
    elif expected_master is not None:
        if expected_master.lower() not in [m.lower() for m in masters]:
            errors.append(f"{p}: expected master {expected_master!r} not in {masters}")
    return errors, meta


def check_mural_material(
    ba2_path: str | Path,
    entry_path: str,
    *,
    expected_alpha: float,
    alpha_tol: float = DEFAULT_ALPHA_TOL,
    textures_ba2: str | Path | None = None,
    esm_path: str | Path | None = None,
    expected_master: str | None = None,
    max_entries: int | None = None,
    min_textures: int = 4,
    expected_material_id: int | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Run all requested material, texture-archive, and optional dummy-ESM checks."""
    errors: list[str] = []
    report: dict[str, Any] = {"ba2": str(ba2_path), "entry": entry_path}

    if expected_material_id is not None:
        got_id = material_id_crc32(entry_path)
        report["material_id"] = f"0x{got_id:08X}"
        if got_id != expected_material_id:
            errors.append(
                f"MaterialID CRC32 mismatch for {entry_path!r}: got 0x{got_id:08X}, expected 0x{expected_material_id:08X}"
            )

    try:
        raw_mat, entry_count, entries = read_ba2_entry(ba2_path, entry_path)
    except (OSError, KeyError, MaterialCheckError) as exc:
        return [f"BA2 read failed: {exc}"], report

    report["ba2_entry_count"] = entry_count
    report["mat_bytes"] = len(raw_mat)
    if max_entries is not None and entry_count > max_entries:
        errors.append(f"BA2 contains {entry_count} entries, exceeds --max-entries {max_entries}")

    try:
        doc = parse_mat_json(raw_mat)
    except MaterialCheckError as exc:
        return [*errors, str(exc)], report

    mat_errors, mat_meta = check_mat_dict(
        doc,
        expected_alpha=expected_alpha,
        alpha_tol=alpha_tol,
        min_textures=min_textures,
    )
    errors.extend(mat_errors)
    report.update(mat_meta)

    if textures_ba2 is not None:
        try:
            _tv, _tk, _tc, tex_entries, tex_index = read_ba2_index(textures_ba2)
        except (OSError, MaterialCheckError) as exc:
            errors.append(f"textures BA2 read failed: {exc}")
        else:
            resolved_tex: list[str] = []
            for slot_idx, fname in mat_meta["texture_slots"]:
                norm_t = norm_archive_path(fname)
                t_idx = tex_index.get(norm_t)
                if t_idx is None:
                    errors.append(f"texture slot {slot_idx} missing from {textures_ba2}: {fname}")
                    continue
                t_info = tex_entries[t_idx]
                if t_info.kind == "DX10" and (t_info.width <= 0 or t_info.height <= 0 or t_info.chunks <= 0):
                    errors.append(f"texture slot {slot_idx} has invalid DX10 header: {fname}")
                elif t_info.kind == "GNRL" and t_info.unpacked <= 0:
                    errors.append(f"texture slot {slot_idx} is empty in archive: {fname}")
                else:
                    resolved_tex.append(t_info.name)
            report["resolved_textures"] = resolved_tex

    if esm_path is not None:
        esm_errors, esm_meta = check_dummy_esm(esm_path, expected_master=expected_master)
        errors.extend(esm_errors)
        report["esm"] = esm_meta

    return errors, report


# ---------------------------------------------------------------- synthetic helpers for selftest & unit tests
def build_minimal_gnrl_ba2(path: str | Path, files: dict[str, bytes], *, compress: bool = False, version: int = 2) -> None:
    """Write a minimal valid GNRL BA2 archive containing `files` (for synthetic tests)."""
    extra = HEADER_EXTRA_BYTES[version]
    names = list(files.keys())
    count = len(names)
    table_start = 24 + extra
    data_start = table_start + count * 36
    payloads: list[tuple[bytes, int, int]] = []
    for name in names:
        raw = files[name]
        if compress:
            pk = zlib.compress(raw)
            payloads.append((pk, len(pk), len(raw)))
        else:
            payloads.append((raw, 0, len(raw)))

    cur_off = data_start
    rec_chunks: list[bytes] = []
    blob_chunks: list[bytes] = []
    for name, (blob, packed_sz, unpacked_sz) in zip(names, payloads):
        ext = os.path.splitext(name)[1].lstrip(".").encode("ascii", "ignore")[:4].ljust(4, b"\x00")
        rec_chunks.append(struct.pack("<I4sIIQIII", 0, ext, 0, 0x00100100, cur_off, packed_sz, unpacked_sz, 0xBAADF00D))
        blob_chunks.append(blob)
        cur_off += len(blob)

    name_off = cur_off
    nt_chunks = []
    for name in names:
        nb = name.encode("utf-8")
        nt_chunks.append(struct.pack("<H", len(nb)) + nb)

    hdr = struct.pack("<4sI4sIQ", b"BTDX", version, b"GNRL", count, name_off) + (b"\x00" * extra)
    Path(path).write_bytes(hdr + b"".join(rec_chunks) + b"".join(blob_chunks) + b"".join(nt_chunks))


def build_minimal_dx10_ba2(path: str | Path, tex_names: list[str], *, version: int = 2) -> None:
    """Write a minimal valid DX10 BA2 archive with 1 tiny chunk per entry (for synthetic tests)."""
    extra = HEADER_EXTRA_BYTES[version]
    count = len(tex_names)
    table_start = 24 + extra
    data_start = table_start + count * (24 + 24)
    cur_off = data_start
    rec_chunks: list[bytes] = []
    blob_chunks: list[bytes] = []
    dummy_chunk = b"\x00" * 16
    for _name in tex_names:
        rec_chunks.append(struct.pack("<I4sIBBHHHBBBB", 0, b"dds\x00", 0, 0, 1, 24, 4, 4, 1, 72, 0, 8))
        rec_chunks.append(struct.pack("<QIIHHI", cur_off, 0, len(dummy_chunk), 0, 0, 0xBAADF00D))
        blob_chunks.append(dummy_chunk)
        cur_off += len(dummy_chunk)

    name_off = cur_off
    nt_chunks = [struct.pack("<H", len(n.encode("utf-8"))) + n.encode("utf-8") for n in tex_names]
    hdr = struct.pack("<4sI4sIQ", b"BTDX", version, b"DX10", count, name_off) + (b"\x00" * extra)
    Path(path).write_bytes(hdr + b"".join(rec_chunks) + b"".join(blob_chunks) + b"".join(nt_chunks))


def build_minimal_dummy_esm(
    path: str | Path,
    *,
    masters: list[str] | None = None,
    flags: int = TES4_MASTER_FLAG,
    num_records: int = 0,
    next_object_id: int = 0x800,
    trailing: bytes = b"",
) -> None:
    """Write a minimal TES4 dummy plugin (for synthetic tests)."""
    subs: list[bytes] = []
    hedr = struct.pack("<fII", 0.96, num_records, next_object_id)
    subs.append(b"HEDR" + struct.pack("<H", len(hedr)) + hedr)
    for m in masters if masters is not None else ["BaseMaster.esm"]:
        mb = m.encode("cp1252") + b"\x00"
        subs.append(b"MAST" + struct.pack("<H", len(mb)) + mb)
    body = b"".join(subs)
    hdr = struct.pack("<4sIIIIHH", b"TES4", len(body), flags, 0, 0, 576, 0)
    Path(path).write_bytes(hdr + body + trailing)


def make_synthetic_mat(
    *,
    offset: tuple[str, str] | None = None,
    summary_offset: tuple[float, float] = (0.0, 0.0),
    alpha_threshold: str = "0.824",
    textures: list[str] | None = None,
) -> dict[str, Any]:
    """Build a synthetic 4-texture JSON `.mat` fixture with zero game-specific strings."""
    tex_list = textures if textures is not None else [
        r"Data\textures\synth\panel01_color.dds",
        r"Data\textures\synth\panel01_normal.dds",
        r"Data\textures\synth\panel01_opacity.dds",
        r"Data\textures\synth\panel01_rough.dds",
    ]
    uv_comps: list[dict[str, Any]] = [
        {"Data": {"Name": "SynthDecal01_UVStream1"}, "Index": 0, "Type": "BSComponentDB::CTName"}
    ]
    if offset is not None:
        uv_comps.append(
            {
                "Data": {"Value": {"Data": {"x": offset[0], "y": offset[1]}, "Type": "XMFLOAT2"}},
                "Index": 0,
                "Type": "BSMaterial::Offset",
            }
        )
    tex_comps: list[dict[str, Any]] = [
        {"Data": {"Name": "SynthDecal01_TextureSet1"}, "Index": 0, "Type": "BSComponentDB::CTName"}
    ]
    for slot_idx, tpath in enumerate(tex_list):
        tex_comps.append(
            {"Data": {"FileName": tpath}, "Index": slot_idx, "Type": "BSMaterial::MRTextureFile", "Version": 1}
        )
    return {
        "Import": [r"Data\MATERIALS\Layered\ShaderModels\SynthDecalModel.mat"],
        "Objects": [
            {
                "Components": [
                    {"Data": {"Name": "SynthDecal01"}, "Index": 0, "Type": "BSComponentDB::CTName"},
                    {
                        "Data": {"AlphaTestThreshold": alpha_threshold},
                        "Index": 0,
                        "Type": "BSMaterial::AlphaSettingsComponent",
                    },
                    {"Data": {"WriteMask": "567"}, "Index": 0, "Type": "BSMaterial::DecalSettingsComponent"},
                ],
                "Parent": r"Data\MATERIALS\Layered\ShaderModels\SynthDecalModel.mat",
            },
            {"Components": tex_comps, "ID": "res:00000001:00000001:00000001"},
            {"Components": uv_comps, "ID": "res:00000002:00000001:00000001"},
        ],
        "Summary": {
            "Layer1": {
                "UVStream": {
                    "Channel": 0,
                    "Offset": {"x": summary_offset[0], "y": summary_offset[1]},
                    "Scale": {"x": 1, "y": 1},
                }
            }
        },
        "Version": 1,
    }


def run_selftest(work_dir: str | None = None) -> int:
    """Prove PASS on clean synthetic fixtures and FAIL on every planted fault."""
    parent = work_dir or tempfile.gettempdir()
    os.makedirs(parent, exist_ok=True)
    entry = "materials/synth/panel01.mat"
    tex_entries = [
        "textures/synth/panel01_color.dds",
        "textures/synth/panel01_normal.dds",
        "textures/synth/panel01_opacity.dds",
        "textures/synth/panel01_rough.dds",
    ]
    results: list[tuple[str, bool, str]] = []

    with tempfile.TemporaryDirectory(prefix="chk_mural_selftest_", dir=parent) as td:
        tex_ba2 = os.path.join(td, "Synth - Textures.ba2")
        build_minimal_dx10_ba2(tex_ba2, tex_entries)

        clean_esm = os.path.join(td, "SynthClean.esm")
        build_minimal_dummy_esm(clean_esm, masters=["BaseMaster.esm"])

        # Case 1: Clean (Offset absent, Alpha 0.824, 4 textures, clean ESM) -> PASS
        ba2_clean = os.path.join(td, "clean.ba2")
        build_minimal_gnrl_ba2(ba2_clean, {entry: json.dumps(make_synthetic_mat()).encode("utf-8")})
        errs, _ = check_mural_material(
            ba2_clean, entry, expected_alpha=0.824, textures_ba2=tex_ba2, esm_path=clean_esm,
            expected_master="BaseMaster.esm", max_entries=1,
        )
        results.append(("clean_absent_offset_pass", len(errs) == 0, f"errors={len(errs)}"))

        # Case 2: Clean explicit Offset=(0,0) -> PASS
        ba2_zero = os.path.join(td, "zero_offset.ba2")
        build_minimal_gnrl_ba2(
            ba2_zero, {entry: json.dumps(make_synthetic_mat(offset=("0", "0"))).encode("utf-8")}, compress=True
        )
        errs, _ = check_mural_material(ba2_zero, entry, expected_alpha=0.824, textures_ba2=tex_ba2)
        results.append(("clean_zero_offset_compressed_pass", len(errs) == 0, f"errors={len(errs)}"))

        # Case 3: Fault Offset=(1,1) -> FAIL
        ba2_off = os.path.join(td, "bad_offset.ba2")
        build_minimal_gnrl_ba2(
            ba2_off, {entry: json.dumps(make_synthetic_mat(offset=("1", "1"))).encode("utf-8")}
        )
        errs, _ = check_mural_material(ba2_off, entry, expected_alpha=0.824, textures_ba2=tex_ba2)
        results.append(("fault_offset_1_1_fail", any("BSMaterial::Offset" in e for e in errs), f"errors={len(errs)}"))

        # Case 4: Fault Summary UVStream Offset=(1,1) -> FAIL
        ba2_soff = os.path.join(td, "bad_sum_offset.ba2")
        build_minimal_gnrl_ba2(
            ba2_soff, {entry: json.dumps(make_synthetic_mat(summary_offset=(1.0, 1.0))).encode("utf-8")}
        )
        errs, _ = check_mural_material(ba2_soff, entry, expected_alpha=0.824)
        results.append(("fault_summary_offset_fail", any("Summary.Layer1.UVStream.Offset" in e for e in errs), f"errors={len(errs)}"))

        # Case 5: Fault wrong AlphaTestThreshold=0.1 -> FAIL
        ba2_alpha = os.path.join(td, "bad_alpha.ba2")
        build_minimal_gnrl_ba2(
            ba2_alpha, {entry: json.dumps(make_synthetic_mat(alpha_threshold="0.1")).encode("utf-8")}
        )
        errs, _ = check_mural_material(ba2_alpha, entry, expected_alpha=0.824)
        results.append(("fault_alpha_0_1_fail", any("AlphaTestThreshold" in e for e in errs), f"errors={len(errs)}"))

        # Case 6: Fault missing texture in --textures-ba2 -> FAIL
        tex_ba2_short = os.path.join(td, "SynthShort - Textures.ba2")
        build_minimal_dx10_ba2(tex_ba2_short, tex_entries[:3])
        errs, _ = check_mural_material(ba2_clean, entry, expected_alpha=0.824, textures_ba2=tex_ba2_short)
        results.append(("fault_missing_texture_fail", any("missing from" in e for e in errs), f"errors={len(errs)}"))

        # Case 7: Fault ESM missing Master flag -> FAIL
        bad_esm_flag = os.path.join(td, "NoMasterFlag.esm")
        build_minimal_dummy_esm(bad_esm_flag, flags=0)
        errs, _ = check_mural_material(ba2_clean, entry, expected_alpha=0.824, esm_path=bad_esm_flag)
        results.append(("fault_esm_no_master_flag_fail", any("Master flag" in e for e in errs), f"errors={len(errs)}"))

        # Case 8: Fault ESM with trailing GRUP/override -> FAIL
        bad_esm_rec = os.path.join(td, "HasOverride.esm")
        build_minimal_dummy_esm(bad_esm_rec, num_records=1, trailing=b"GRUP" + b"\x00" * 20)
        errs, _ = check_mural_material(ba2_clean, entry, expected_alpha=0.824, esm_path=bad_esm_rec)
        results.append(("fault_esm_override_fail", any("trailing" in e for e in errs), f"errors={len(errs)}"))

        # Case 9: Fault invalid JSON in .mat -> FAIL
        ba2_json = os.path.join(td, "bad_json.ba2")
        build_minimal_gnrl_ba2(ba2_json, {entry: b"{not valid json"})
        errs, _ = check_mural_material(ba2_json, entry, expected_alpha=0.824)
        results.append(("fault_invalid_json_fail", any("invalid JSON" in e for e in errs), f"errors={len(errs)}"))

        # Case 10: Fault duplicate MRTextureFile slot Index -> FAIL
        dup_doc = make_synthetic_mat(alpha_threshold="0.824")
        dup_doc["Objects"][1]["Components"] = [
            {"Data": {"Name": "SynthDecal01_TextureSet1"}, "Index": 0, "Type": "BSComponentDB::CTName"},
            *[{"Data": {"FileName": r"Data\textures\synth\panel01_color.dds"}, "Index": 0,
               "Type": "BSMaterial::MRTextureFile", "Version": 1} for _ in range(4)],
        ]
        ba2_dup = os.path.join(td, "dup_slot.ba2")
        build_minimal_gnrl_ba2(ba2_dup, {entry: json.dumps(dup_doc).encode("utf-8")})
        errs, _ = check_mural_material(ba2_dup, entry, expected_alpha=0.824, textures_ba2=tex_ba2)
        results.append(("fault_duplicate_tex_slot_fail", any("duplicate MRTextureFile" in e for e in errs), f"errors={len(errs)}"))

        # Case 11: Fault ESM empty MAST -> FAIL
        bad_esm_mast = os.path.join(td, "EmptyMast.esm")
        build_minimal_dummy_esm(bad_esm_mast, masters=[""])
        errs, _ = check_mural_material(ba2_clean, entry, expected_alpha=0.824, esm_path=bad_esm_mast)
        results.append(("fault_esm_empty_mast_fail", any("empty master filename" in e for e in errs), f"errors={len(errs)}"))

        # Case 12: Fault non-finite expected_alpha -> FAIL
        errs, _ = check_mural_material(ba2_alpha, entry, expected_alpha=float("nan"))
        results.append(("fault_nan_expected_alpha_fail", any("not finite" in e for e in errs), f"errors={len(errs)}"))

    ok_all = all(ok for _, ok, _ in results)
    for name, ok, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    print(f"SELFTEST: {'PASS' if ok_all else 'FAIL'} ({sum(1 for _, ok, _ in results if ok)}/{len(results)})")
    return 0 if ok_all else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate a JSON .mat entry inside a BA2 and optional dummy .esm.")
    ap.add_argument("--ba2", help="Path to GNRL .ba2 containing the .mat entry")
    ap.add_argument("--entry", help="Archive-relative path to the .mat entry")
    ap.add_argument("--expected-alpha", type=float, help="Expected AlphaTestThreshold float")
    ap.add_argument("--alpha-tol", type=float, default=DEFAULT_ALPHA_TOL, help="Alpha threshold tolerance (default 0.005)")
    ap.add_argument("--textures-ba2", help="Optional .ba2 archive to verify referenced .dds texture paths")
    ap.add_argument("--esm", help="Optional dummy .esm path to verify Master flag and 0 overrides")
    ap.add_argument("--expected-master", help="Optional master plugin name expected inside --esm")
    ap.add_argument("--max-entries", type=int, help="Optional maximum allowed entries in --ba2")
    ap.add_argument("--min-textures", type=int, default=4, help="Minimum MRTextureFile slots required (default 4)")
    ap.add_argument("--expected-material-id", help="Optional hex uint32 MaterialID CRC32 (e.g. 0x12345678)")
    ap.add_argument("--selftest", action="store_true", help="Run synthetic PASS/FAIL self-test")
    ap.add_argument("--work-dir", help="Optional temp parent directory for --selftest")
    args = ap.parse_args(argv)

    if args.selftest:
        return run_selftest(args.work_dir)

    if not args.ba2 or not args.entry or args.expected_alpha is None:
        ap.error("--ba2, --entry, and --expected-alpha are required unless --selftest is set")

    expected_mid = int(args.expected_material_id, 0) if args.expected_material_id else None
    errors, report = check_mural_material(
        args.ba2,
        args.entry,
        expected_alpha=args.expected_alpha,
        alpha_tol=args.alpha_tol,
        textures_ba2=args.textures_ba2,
        esm_path=args.esm,
        expected_master=args.expected_master,
        max_entries=args.max_entries,
        min_textures=args.min_textures,
        expected_material_id=expected_mid,
    )
    if errors:
        print("RESULT: FAIL")
        for err in errors:
            print("  FAIL:", err)
        return 1
    print(
        f"RESULT: PASS (entries={report['ba2_entry_count']}, mat_bytes={report['mat_bytes']}, "
        f"alpha={report['alpha_thresholds']}, offsets={report['offsets'] or 'absent'}, "
        f"textures={len(report['texture_slots'])})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
