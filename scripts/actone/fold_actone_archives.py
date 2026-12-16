"""Pure-Python non-destructive BA2 overlay folder & verifier for ActOne archives.

Folds a loose asset overlay directory (meshes/, geometries/, materials/, scripts/,
textures/*.dds, etc.) into a pair of Starfield BTDX v2 archives (GNRL Main + DX10
Textures) without mutating the source archives:

  - Base GNRL and DX10 entries not overridden by `--loose-dir` are copied raw from
    the source archives (zero re-compression, streaming payloads cleanly, preserving
    uncompressed audio entries).
  - Non-DDS loose files are folded into the output Main (GNRL v2) archive with
    Bethesda CRC32 name/folder hashes.
  - DX10 DDS loose files under `textures/` (or any `.dds` in `--loose-dir`) are
    folded into the output Textures (DX10 v2) archive with valid mip chunks and
    Bethesda CRC32 name/folder hashes.

Modes:
  --plan-only   Inspect base archives + loose dir and report exact merge plan (0 bytes written).
  --verify-only Verify folded output archives contain all base + loose entries cleanly.
  --selftest    Run pure-Python synthetic fold + verify + negative-control selftests.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fo4sf.ba2 import Ba2, Ba2Error  # noqa: E402

BA2_ALIGN = 0xBAADF00D
BA2_GNRL_FLAGS = 0x00100100
STREAM_CHUNK = 1 << 20
AUDIO_EXTS = (".wem", ".bnk", ".xwm", ".fuz", ".wav")

# Reflected CRC-32 table (poly 0xEDB88320, init 0, no final xor): Bethesda BA2 string hash.
_BS_CRC_TABLE: List[int] = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (0xEDB88320 ^ (_c >> 1)) if (_c & 1) else (_c >> 1)
    _BS_CRC_TABLE.append(_c)

# Bytes-per-4x4-block for BC formats, or bytes-per-pixel for uncompressed DXGI formats.
_DXGI_BC_BLOCK_BYTES: Dict[int, int] = {
    70: 8, 71: 8, 72: 8,         # BC1
    73: 16, 74: 16, 75: 16,      # BC2
    76: 16, 77: 16, 78: 16,      # BC3
    79: 8, 80: 8, 81: 8,         # BC4
    82: 16, 83: 16, 84: 16,      # BC5
    94: 16, 95: 16, 96: 16,      # BC6H
    97: 16, 98: 16, 99: 16,      # BC7
}
_DXGI_UNCOMPRESSED_BPP: Dict[int, int] = {
    28: 4, 29: 4, 87: 4, 88: 4, 91: 4,  # RGBA8 / BGRA8
    49: 2, 51: 2,                        # RG8
    61: 1, 63: 1,                        # R8
}


class FoldError(ValueError):
    """Raised when an input archive, loose file, or verification check fails."""


def bs_crc32(data: bytes) -> int:
    crc = 0
    for b in data:
        crc = _BS_CRC_TABLE[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc


def norm_ba2_rel(rel: str) -> str:
    return rel.replace("/", "\\").lstrip("\\")


def norm_key(rel: str) -> str:
    return norm_ba2_rel(rel).lower()


def ba2_entry_keys(rel: str) -> Tuple[int, bytes, int]:
    norm = norm_ba2_rel(rel)
    p = Path(norm)
    stem = p.stem.lower().encode("ascii")
    ext = p.suffix.lstrip(".").lower().encode("ascii")[:4].ljust(4, b"\0")
    folder = os.path.dirname(norm).lower().encode("ascii")
    return bs_crc32(stem), ext, bs_crc32(folder)


def parse_dx10_dds(data: bytes, label: str = "<dds>") -> Dict[str, Any]:
    """Parse a DX10 DDS file and split its mipmap chain into Starfield DX10 BA2 chunks."""
    if len(data) < 148 or data[:4] != b"DDS ":
        raise FoldError(f"{label}: not a valid DDS file")
    height, width = struct.unpack_from("<II", data, 12)
    mips = max(struct.unpack_from("<I", data, 28)[0], 1)
    fourcc = data[84:88]
    if fourcc != b"DX10":
        raise FoldError(f"{label}: expected DX10 DDS header, got {fourcc!r}")
    dxgi, _dim, misc_flag, array_size, _misc2 = struct.unpack_from("<5I", data, 128)
    cubemap = bool(misc_flag & 0x4)
    body = data[148:]
    if width <= 0 or height <= 0:
        raise FoldError(f"{label}: invalid dimensions {width}x{height}")

    # Compute byte size of each mip level (for non-cubemap 2D textures)
    mip_sizes: List[int] = []
    if not cubemap and array_size <= 1 and (dxgi in _DXGI_BC_BLOCK_BYTES or dxgi in _DXGI_UNCOMPRESSED_BPP):
        w, h = width, height
        for _ in range(mips):
            if dxgi in _DXGI_BC_BLOCK_BYTES:
                sz = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * _DXGI_BC_BLOCK_BYTES[dxgi]
            else:
                sz = w * h * _DXGI_UNCOMPRESSED_BPP[dxgi]
            mip_sizes.append(sz)
            w = max(1, w // 2)
            h = max(1, h // 2)
        if sum(mip_sizes) != len(body):
            mip_sizes = []  # fall back to single chunk if trailing padding/non-standard layout

    chunks: List[Tuple[bytes, int, int]] = []
    if mip_sizes and len(mip_sizes) > 1:
        # Mirror Starfield Archive2 chunking: top mips >= 512 px in separate chunks (max 4 chunks total)
        off = 0
        w, h = width, height
        idx = 0
        while idx < len(mip_sizes) and len(chunks) < 3 and max(w, h) >= 512 and idx < len(mip_sizes) - 1:
            sz = mip_sizes[idx]
            chunks.append((body[off : off + sz], idx, idx))
            off += sz
            w = max(1, w // 2)
            h = max(1, h // 2)
            idx += 1
        chunks.append((body[off:], idx, len(mip_sizes) - 1))
    else:
        chunks.append((body, 0, mips - 1))

    return {
        "width": width,
        "height": height,
        "mips": mips,
        "dxgi": dxgi,
        "cubemap": cubemap,
        "body_size": len(body),
        "chunks": chunks,
    }


def scan_loose_dir(loose_dir: Path) -> Tuple[List[Tuple[str, Path]], List[Tuple[str, Path]]]:
    """Return sorted (main_files, texture_files) as (ba2_rel_path, disk_path) pairs."""
    if not loose_dir.is_dir():
        raise FoldError(f"Loose asset directory not found: {loose_dir}")
    main_files: List[Tuple[str, Path]] = []
    tex_files: List[Tuple[str, Path]] = []
    for dp, _, fns in os.walk(loose_dir):
        for fn in sorted(fns):
            fp = Path(dp) / fn
            rel = norm_ba2_rel(fp.relative_to(loose_dir).as_posix())
            if rel.lower().endswith(".dds"):
                tex_files.append((rel, fp))
            else:
                main_files.append((rel, fp))
    main_files.sort(key=lambda kv: kv[0].lower())
    tex_files.sort(key=lambda kv: kv[0].lower())
    return main_files, tex_files


def _read_raw_gnrl_table(ba2_path: Path) -> Tuple[int, bytes, List[Tuple[str, int, bytes, int, int, int, int, int, int]]]:
    """Read raw GNRL entry metadata directly from `ba2_path` without loading payloads."""
    arc = Ba2(str(ba2_path))
    if arc.kind != "GNRL":
        raise FoldError(f"{ba2_path}: expected GNRL archive, got {arc.kind}")
    with ba2_path.open("rb") as fh:
        hdr = fh.read(24)
        _magic, version, _kind, count, _noff = struct.unpack("<4sI4sIQ", hdr)
        extra_len = {1: 0, 2: 8, 3: 12, 7: 0, 8: 0}[version]
        extra = fh.read(extra_len) if extra_len else b""
        rows = []
        for idx in range(count):
            nh, ext, dh, fl, off, pk, up, al = struct.unpack("<I4sIIQIII", fh.read(36))
            rows.append((arc.names[idx], nh, ext, dh, fl, off, pk, up, al))
    return version, extra, rows


def _read_raw_dx10_table(
    ba2_path: Path,
) -> Tuple[int, bytes, List[Tuple[str, int, bytes, int, int, int, int, int, int, int, int, int, List[Tuple[int, int, int, int, int, int]]]]]:
    """Read raw DX10 entry & chunk metadata directly from `ba2_path` without loading payloads."""
    arc = Ba2(str(ba2_path))
    if arc.kind != "DX10":
        raise FoldError(f"{ba2_path}: expected DX10 archive, got {arc.kind}")
    with ba2_path.open("rb") as fh:
        hdr = fh.read(24)
        _magic, version, _kind, count, _noff = struct.unpack("<4sI4sIQ", hdr)
        extra_len = {1: 0, 2: 8, 3: 12, 7: 0, 8: 0}[version]
        extra = fh.read(extra_len) if extra_len else b""
        rows = []
        for idx in range(count):
            nh, ext, dh, unk, nch, chsz, hgt, wid, mips, fmt, fl, tile = struct.unpack("<I4sIBBHHHBBBB", fh.read(24))
            chunks = [struct.unpack("<QIIHHI", fh.read(24)) for _ in range(nch)]
            rows.append((arc.names[idx], nh, ext, dh, unk, nch, chsz, hgt, wid, mips, fmt, fl, tile, chunks))
    return version, extra, rows


def _copy_span(src_fh, dst_fh, offset: int, length: int) -> None:
    src_fh.seek(offset)
    remaining = length
    while remaining > 0:
        buf = src_fh.read(min(STREAM_CHUNK, remaining))
        if not buf:
            raise FoldError(f"Unexpected EOF copying {length} bytes from offset {offset}")
        dst_fh.write(buf)
        remaining -= len(buf)


def fold_gnrl_ba2(
    base_main: Path,
    loose_main: Sequence[Tuple[str, Path]],
    out_main: Path,
) -> Dict[str, Any]:
    """Fold `loose_main` onto `base_main` into a new v2 GNRL BA2 at `out_main` (non-destructive)."""
    if base_main.resolve() == out_main.resolve():
        raise FoldError("Refusing to overwrite base Main BA2 in place")
    _ver, _ext, base_rows = _read_raw_gnrl_table(base_main)
    loose_map = {norm_key(rel): (rel, fp) for rel, fp in loose_main}

    # Build deterministic ordered entry plan: preserved base entries + new/overridden loose entries
    plan: List[Tuple[str, str, Any]] = []  # (rel, source_kind 'base'|'loose', payload_info)
    overridden = 0
    for row in base_rows:
        rel = row[0]
        k = norm_key(rel)
        if k in loose_map:
            overridden += 1
            continue
        plan.append((rel, "base", row))
    added = 0
    for rel, fp in loose_main:
        k = norm_key(rel)
        if not any(norm_key(r[0]) == k for r in base_rows):
            added += 1
        plan.append((rel, "loose", fp))
    plan.sort(key=lambda item: norm_key(item[0]))

    # Compute exact offsets
    header_size = 32  # v2 header: 24 + 8
    cur_off = header_size + 36 * len(plan)
    entry_records: List[bytes] = []
    copy_ops: List[Tuple[str, Any]] = []
    name_chunks: List[bytes] = []

    for rel, kind, info in plan:
        if kind == "base":
            _r, nh, ext, dh, fl, old_off, pk, up, al = info
            disk_len = pk or up
            entry_records.append(struct.pack("<I4sIIQIII", nh, ext, dh, fl, cur_off, pk, up, al))
            copy_ops.append(("base", (old_off, disk_len)))
            cur_off += disk_len
        else:
            fp: Path = info
            raw_size = fp.stat().st_size
            nh, ext, dh = ba2_entry_keys(rel)
            # Store uncompressed (matches Starfield ActOne Main BA2 and keeps audio streamable)
            entry_records.append(struct.pack("<I4sIIQIII", nh, ext, dh, BA2_GNRL_FLAGS, cur_off, 0, raw_size, BA2_ALIGN))
            copy_ops.append(("loose", fp))
            cur_off += raw_size
        nb = norm_ba2_rel(rel).encode("utf-8")
        name_chunks.append(struct.pack("<H", len(nb)) + nb)

    name_table_off = cur_off
    out_main.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out_main.with_suffix(out_main.suffix + ".tmp")
    try:
        with base_main.open("rb") as src_fh, tmp_out.open("wb") as dst_fh:
            dst_fh.write(struct.pack("<4sI4sIQII", b"BTDX", 2, b"GNRL", len(plan), name_table_off, 1, 0))
            for er in entry_records:
                dst_fh.write(er)
            for op_kind, op_arg in copy_ops:
                if op_kind == "base":
                    _copy_span(src_fh, dst_fh, op_arg[0], op_arg[1])
                else:
                    dst_fh.write(op_arg.read_bytes())
            for nc in name_chunks:
                dst_fh.write(nc)
        os.replace(tmp_out, out_main)
    finally:
        if tmp_out.exists():
            tmp_out.unlink()

    return {
        "kind": "GNRL",
        "base_entries": len(base_rows),
        "added_entries": added,
        "overridden_entries": overridden,
        "output_entries": len(plan),
        "output_size_bytes": out_main.stat().st_size,
    }


def fold_dx10_ba2(
    base_tex: Path,
    loose_tex: Sequence[Tuple[str, Path]],
    out_tex: Path,
    *,
    compress_loose: bool = True,
) -> Dict[str, Any]:
    """Fold `loose_tex` (.dds) onto `base_tex` into a new v2 DX10 BA2 at `out_tex` (non-destructive)."""
    if base_tex.resolve() == out_tex.resolve():
        raise FoldError("Refusing to overwrite base Textures BA2 in place")
    _ver, _ext, base_rows = _read_raw_dx10_table(base_tex)
    loose_map = {norm_key(rel): (rel, fp) for rel, fp in loose_tex}

    plan: List[Tuple[str, str, Any]] = []
    overridden = 0
    for row in base_rows:
        rel = row[0]
        k = norm_key(rel)
        if k in loose_map:
            overridden += 1
            continue
        plan.append((rel, "base", row))

    added = 0
    for rel, fp in loose_tex:
        k = norm_key(rel)
        if not any(norm_key(r[0]) == k for r in base_rows):
            added += 1
        parsed = parse_dx10_dds(fp.read_bytes(), str(fp))
        prepared_chunks = []
        for raw_chunk, smip, emip in parsed["chunks"]:
            if compress_loose:
                packed_bytes = zlib.compress(raw_chunk, level=6)
                if len(packed_bytes) < len(raw_chunk):
                    prepared_chunks.append((packed_bytes, len(packed_bytes), len(raw_chunk), smip, emip))
                else:
                    prepared_chunks.append((raw_chunk, 0, len(raw_chunk), smip, emip))
            else:
                prepared_chunks.append((raw_chunk, 0, len(raw_chunk), smip, emip))
        plan.append((rel, "loose", (parsed, prepared_chunks)))
    plan.sort(key=lambda item: norm_key(item[0]))

    # Header + all entry headers + all chunk headers precede payloads
    table_bytes = 0
    for _rel, kind, info in plan:
        if kind == "base":
            nch = info[5]
        else:
            nch = len(info[1])
        table_bytes += 24 + 24 * nch

    cur_off = 32 + table_bytes
    entry_records: List[bytes] = []
    copy_ops: List[Tuple[str, Any]] = []
    name_chunks: List[bytes] = []

    for rel, kind, info in plan:
        if kind == "base":
            _r, nh, ext, dh, unk, nch, chsz, hgt, wid, mips, fmt, fl, tile, chunks = info
            entry_records.append(struct.pack("<I4sIBBHHHBBBB", nh, ext, dh, unk, nch, chsz, hgt, wid, mips, fmt, fl, tile))
            for old_off, pk, up, smip, emip, al in chunks:
                disk_len = pk or up
                entry_records.append(struct.pack("<QIIHHI", cur_off, pk, up, smip, emip, al))
                copy_ops.append(("base", (old_off, disk_len)))
                cur_off += disk_len
        else:
            parsed, prepared_chunks = info
            nh, ext, dh = ba2_entry_keys(rel)
            fl = 1 if parsed["cubemap"] else 0
            entry_records.append(
                struct.pack(
                    "<I4sIBBHHHBBBB",
                    nh,
                    b"dds\0",
                    dh,
                    0,
                    len(prepared_chunks),
                    24,
                    parsed["height"],
                    parsed["width"],
                    parsed["mips"],
                    parsed["dxgi"],
                    fl,
                    8,
                )
            )
            for payload_bytes, pk_sz, up_sz, smip, emip in prepared_chunks:
                entry_records.append(struct.pack("<QIIHHI", cur_off, pk_sz, up_sz, smip, emip, BA2_ALIGN))
                copy_ops.append(("mem", payload_bytes))
                cur_off += len(payload_bytes)
        nb = norm_ba2_rel(rel).encode("utf-8")
        name_chunks.append(struct.pack("<H", len(nb)) + nb)

    name_table_off = cur_off
    out_tex.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out_tex.with_suffix(out_tex.suffix + ".tmp")
    try:
        with base_tex.open("rb") as src_fh, tmp_out.open("wb") as dst_fh:
            dst_fh.write(struct.pack("<4sI4sIQII", b"BTDX", 2, b"DX10", len(plan), name_table_off, 1, 0))
            for er in entry_records:
                dst_fh.write(er)
            for op_kind, op_arg in copy_ops:
                if op_kind == "base":
                    _copy_span(src_fh, dst_fh, op_arg[0], op_arg[1])
                else:
                    dst_fh.write(op_arg)
            for nc in name_chunks:
                dst_fh.write(nc)
        os.replace(tmp_out, out_tex)
    finally:
        if tmp_out.exists():
            tmp_out.unlink()

    return {
        "kind": "DX10",
        "base_entries": len(base_rows),
        "added_entries": added,
        "overridden_entries": overridden,
        "output_entries": len(plan),
        "output_size_bytes": out_tex.stat().st_size,
    }


def plan_fold(base_main: Path, base_tex: Path, loose_dir: Path) -> Dict[str, Any]:
    """Non-destructive dry-run: inspect base BA2s + loose dir and validate every loose DDS/entry."""
    loose_main, loose_tex = scan_loose_dir(loose_dir)
    m_arc = Ba2(str(base_main))
    t_arc = Ba2(str(base_tex))
    if m_arc.kind != "GNRL":
        raise FoldError(f"{base_main}: expected GNRL, got {m_arc.kind}")
    if t_arc.kind != "DX10":
        raise FoldError(f"{base_tex}: expected DX10, got {t_arc.kind}")

    m_base_keys = {norm_key(n) for n in m_arc.names}
    t_base_keys = {norm_key(n) for n in t_arc.names}

    m_added = [rel for rel, _ in loose_main if norm_key(rel) not in m_base_keys]
    m_over = [rel for rel, _ in loose_main if norm_key(rel) in m_base_keys]
    t_added = [rel for rel, _ in loose_tex if norm_key(rel) not in t_base_keys]
    t_over = [rel for rel, _ in loose_tex if norm_key(rel) in t_base_keys]

    loose_main_bytes = sum(fp.stat().st_size for _, fp in loose_main)
    loose_tex_bytes = 0
    for rel, fp in loose_tex:
        raw = fp.read_bytes()
        parse_dx10_dds(raw, rel)
        loose_tex_bytes += len(raw)

    return {
        "base_main_entries": len(m_arc.entries),
        "base_main_bytes": base_main.stat().st_size,
        "loose_main_count": len(loose_main),
        "loose_main_added": len(m_added),
        "loose_main_overridden": len(m_over),
        "loose_main_bytes": loose_main_bytes,
        "projected_main_entries": len(m_arc.entries) + len(m_added),
        "base_tex_entries": len(t_arc.entries),
        "base_tex_bytes": base_tex.stat().st_size,
        "loose_tex_count": len(loose_tex),
        "loose_tex_added": len(t_added),
        "loose_tex_overridden": len(t_over),
        "loose_tex_bytes": loose_tex_bytes,
        "projected_tex_entries": len(t_arc.entries) + len(t_added),
    }


def verify_folded_archives(
    base_main: Path,
    base_tex: Path,
    loose_dir: Path,
    out_main: Path,
    out_tex: Path,
) -> Tuple[bool, List[str], Dict[str, Any]]:
    """Verify folded Main + Textures BA2 archives contain all base + loose entries with valid hashes & payloads."""
    errors: List[str] = []
    loose_main, loose_tex = scan_loose_dir(loose_dir)

    try:
        base_m = Ba2(str(base_main))
        base_t = Ba2(str(base_tex))
        out_m = Ba2(str(out_main))
        out_t = Ba2(str(out_tex))
    except (OSError, Ba2Error) as exc:
        return False, [f"Failed to open BA2: {exc}"], {}

    if out_m.kind != "GNRL":
        errors.append(f"{out_main.name}: expected GNRL, got {out_m.kind}")
    if out_t.kind != "DX10":
        errors.append(f"{out_tex.name}: expected DX10, got {out_t.kind}")

    # Check Main entry hashes, audio uncompressed rule, base preservation, and loose byte identity
    _, _, out_m_rows = _read_raw_gnrl_table(out_main)
    for rel, nh, ext, dh, _fl, _off, pk, _up, _al in out_m_rows:
        if (nh, ext, dh) != ba2_entry_keys(rel):
            errors.append(f"{out_main.name}: CRC32 hash mismatch on {rel}")
        if rel.lower().endswith(AUDIO_EXTS) and pk != 0:
            errors.append(f"{out_main.name}: audio entry must remain uncompressed: {rel}")

    loose_m_keys = {norm_key(rel) for rel, _ in loose_main}
    for rel in base_m.names:
        if norm_key(rel) in loose_m_keys:
            continue
        if out_m.find(rel) is None:
            errors.append(f"{out_main.name}: missing preserved base entry {rel}")
    for rel, fp in loose_main:
        idx = out_m.find(rel)
        if idx is None:
            errors.append(f"{out_main.name}: missing folded loose entry {rel}")
        else:
            want = fp.read_bytes()
            got = out_m.read(idx)
            if got != want:
                errors.append(f"{out_main.name}: payload mismatch for {rel} (got {len(got)} B != want {len(want)} B)")

    # Check Textures entry hashes, base preservation, and loose DDS header + body identity
    _, _, out_t_rows = _read_raw_dx10_table(out_tex)
    for row in out_t_rows:
        rel, nh, ext, dh = row[0], row[1], row[2], row[3]
        if (nh, ext, dh) != ba2_entry_keys(rel):
            errors.append(f"{out_tex.name}: CRC32 hash mismatch on {rel}")

    loose_t_keys = {norm_key(rel) for rel, _ in loose_tex}
    for rel in base_t.names:
        if norm_key(rel) in loose_t_keys:
            continue
        if out_t.find(rel) is None:
            errors.append(f"{out_tex.name}: missing preserved base texture {rel}")
    for rel, fp in loose_tex:
        idx = out_t.find(rel)
        if idx is None:
            errors.append(f"{out_tex.name}: missing folded loose texture {rel}")
        else:
            want_raw = fp.read_bytes()
            want_p = parse_dx10_dds(want_raw, rel)
            got_raw = out_t.read(idx)
            got_p = parse_dx10_dds(got_raw, f"{out_tex.name}:{rel}")
            if (
                got_p["width"] != want_p["width"]
                or got_p["height"] != want_p["height"]
                or got_p["mips"] != want_p["mips"]
                or got_p["dxgi"] != want_p["dxgi"]
                or got_raw[148:] != want_raw[148:]
            ):
                errors.append(f"{out_tex.name}: DDS mismatch for {rel}")

    metrics = {
        "out_main_entries": len(out_m.entries),
        "out_tex_entries": len(out_t.entries),
        "loose_main_checked": len(loose_main),
        "loose_tex_checked": len(loose_tex),
        "errors": len(errors),
    }
    return len(errors) == 0, errors, metrics


# ---------------------------------------------------------------------------
# Pure-Python synthetic --selftest (FL-13: positive + negative controls)
# ---------------------------------------------------------------------------
def _make_synth_dds(width: int, height: int, mips: int, dxgi: int, seed_byte: int) -> bytes:
    """Create a valid DX10 BC1 (dxgi=72) multi-mip DDS payload."""
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | (0x20000 if mips > 1 else 0)
    caps = 0x1000 | (0x8 | 0x400000 if mips > 1 else 0)
    hdr = b"DDS " + struct.pack("<7I", 124, flags, height, width, 0, 0, mips) + b"\0" * 44
    hdr += struct.pack("<II4sIIIII", 32, 0x4, b"DX10", 0, 0, 0, 0, 0)
    hdr += struct.pack("<5I", caps, 0, 0, 0, 0)
    hdr += struct.pack("<5I", dxgi, 3, 0, 1, 0)
    w, h = width, height
    body = bytearray()
    for m in range(mips):
        sz = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * 8
        body.extend(bytes([(seed_byte + m * 17 + i) & 0xFF for i in range(sz)]))
        w = max(1, w // 2)
        h = max(1, h // 2)
    return hdr + bytes(body)


def _write_synth_base_gnrl(path: Path, items: Sequence[Tuple[str, bytes]]) -> None:
    cur = 32 + 36 * len(items)
    recs, payloads, names = [], [], []
    for rel, raw in items:
        nh, ext, dh = ba2_entry_keys(rel)
        recs.append(struct.pack("<I4sIIQIII", nh, ext, dh, BA2_GNRL_FLAGS, cur, 0, len(raw), BA2_ALIGN))
        payloads.append(raw)
        nb = norm_ba2_rel(rel).encode("utf-8")
        names.append(struct.pack("<H", len(nb)) + nb)
        cur += len(raw)
    path.write_bytes(
        struct.pack("<4sI4sIQII", b"BTDX", 2, b"GNRL", len(items), cur, 1, 0)
        + b"".join(recs)
        + b"".join(payloads)
        + b"".join(names)
    )


def _write_synth_base_dx10(path: Path, items: Sequence[Tuple[str, bytes]]) -> None:
    entries_hdr = []
    payloads = []
    names = []
    # Pre-parse
    parsed_list = [(rel, parse_dx10_dds(dds, rel)) for rel, dds in items]
    table_sz = sum(24 + 24 * len(p["chunks"]) for _, p in parsed_list)
    cur = 32 + table_sz
    for rel, p in parsed_list:
        nh, _ext, dh = ba2_entry_keys(rel)
        entries_hdr.append(
            struct.pack("<I4sIBBHHHBBBB", nh, b"dds\0", dh, 0, len(p["chunks"]), 24, p["height"], p["width"], p["mips"], p["dxgi"], 0, 8)
        )
        for ch_bytes, sm, em in p["chunks"]:
            comp = zlib.compress(ch_bytes, level=6)
            entries_hdr.append(struct.pack("<QIIHHI", cur, len(comp), len(ch_bytes), sm, em, BA2_ALIGN))
            payloads.append(comp)
            cur += len(comp)
        nb = norm_ba2_rel(rel).encode("utf-8")
        names.append(struct.pack("<H", len(nb)) + nb)
    path.write_bytes(
        struct.pack("<4sI4sIQII", b"BTDX", 2, b"DX10", len(items), cur, 1, 0)
        + b"".join(entries_hdr)
        + b"".join(payloads)
        + b"".join(names)
    )


def run_selftest(tmp_dir: Optional[str] = None) -> Tuple[bool, List[str]]:
    base = tmp_dir or os.environ.get("TEMP") or tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)
    lines: List[str] = []
    all_ok = True

    with tempfile.TemporaryDirectory(prefix="fold_actone_st_", dir=base) as td_s:
        td = Path(td_s)
        base_main = td / "SynthActOne - Main.ba2"
        base_tex = td / "SynthActOne - Textures.ba2"
        loose_dir = td / "loose"
        out_main = td / "out" / "SynthActOne - Main.ba2"
        out_tex = td / "out" / "SynthActOne - Textures.ba2"

        _write_synth_base_gnrl(
            base_main,
            [
                ("meshes\\synth\\door.nif", b"NIF_BASE_DOOR_V1"),
                ("sound\\soundbanks\\1001.wem", b"RIFF\x04\x00\x00\x00WAVE"),
            ],
        )
        _write_synth_base_dx10(
            base_tex,
            [
                ("textures\\synth\\base_color.dds", _make_synth_dds(16, 16, 3, 72, 11)),
            ],
        )

        # Loose overlay: 1 new nif, 1 new mesh, 1 new mat, 1 override nif, 1 new multi-mip 512x512 DX10 DDS
        for rel, data in [
            ("meshes/synth/boss_armor.nif", b"NIF_BOSS_ARMOR_DATA"),
            ("geometries/abcd1234/ef567890.mesh", b"MESH_DATA_PAYLOAD"),
            ("materials/synth/boss_armor.mat", b'{"material":"boss"}'),
            ("meshes/synth/door.nif", b"NIF_BASE_DOOR_V2_OVERRIDDEN"),
            ("textures/synth/boss_color.dds", _make_synth_dds(512, 512, 4, 72, 42)),
        ]:
            fp = loose_dir / Path(*rel.split("/"))
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_bytes(data)

        # 1. Plan-only dry run
        plan = plan_fold(base_main, base_tex, loose_dir)
        ok1 = (
            plan["base_main_entries"] == 2
            and plan["loose_main_added"] == 3
            and plan["loose_main_overridden"] == 1
            and plan["projected_main_entries"] == 5
            and plan["base_tex_entries"] == 1
            and plan["loose_tex_added"] == 1
            and plan["projected_tex_entries"] == 2
        )
        all_ok = all_ok and ok1
        lines.append(f"SELFTEST [1] plan_only_counts: {'PASS' if ok1 else 'FAIL'} ({plan})")

        # 2. Fold + verify PASS
        loose_main, loose_tex = scan_loose_dir(loose_dir)
        rep_m = fold_gnrl_ba2(base_main, loose_main, out_main)
        rep_t = fold_dx10_ba2(base_tex, loose_tex, out_tex)
        ok2, errs2, m2 = verify_folded_archives(base_main, base_tex, loose_dir, out_main, out_tex)
        ok2 = ok2 and rep_m["output_entries"] == 5 and rep_t["output_entries"] == 2
        all_ok = all_ok and ok2
        lines.append(f"SELFTEST [2] fold_and_verify_pass: {'PASS' if ok2 else 'FAIL'} (m={m2}, errs={errs2})")

        # 3. Negative control: un-folded base BA2s MUST FAIL verification
        ok3_res, errs3, _ = verify_folded_archives(base_main, base_tex, loose_dir, base_main, base_tex)
        ok3 = (not ok3_res) and any("missing folded loose" in e for e in errs3)
        all_ok = all_ok and ok3
        lines.append(f"SELFTEST [3] neg_missing_loose_entries_rejected: {'PASS' if ok3 else 'FAIL'} ({errs3[0] if errs3 else 'none'})")

        # 4. Negative control: tampered loose file after fold MUST FAIL verification
        (loose_dir / "meshes" / "synth" / "boss_armor.nif").write_bytes(b"TAMPERED_PAYLOAD")
        ok4_res, errs4, _ = verify_folded_archives(base_main, base_tex, loose_dir, out_main, out_tex)
        ok4 = (not ok4_res) and any("payload mismatch" in e for e in errs4)
        all_ok = all_ok and ok4
        lines.append(f"SELFTEST [4] neg_payload_mismatch_rejected: {'PASS' if ok4 else 'FAIL'} ({errs4[0] if errs4 else 'none'})")

    lines.append(f"SELFTEST OVERALL: {'PASS' if all_ok else 'FAIL'}")
    return all_ok, lines


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Non-destructive ActOne BA2 overlay folder & verifier.")
    ap.add_argument("--base-main", type=Path, help="Read-only base Main (GNRL v2) BA2")
    ap.add_argument("--base-textures", type=Path, help="Read-only base Textures (DX10 v2) BA2")
    ap.add_argument("--loose-dir", type=Path, help="Loose asset overlay directory (meshes/, geometries/, materials/, textures/)")
    ap.add_argument("--out-main", type=Path, help="Output folded Main BA2 path")
    ap.add_argument("--out-textures", type=Path, help="Output folded Textures BA2 path")
    ap.add_argument("--plan-only", action="store_true", help="Inspect and print fold plan without writing BA2s")
    ap.add_argument("--verify-only", action="store_true", help="Verify existing --out-main and --out-textures")
    ap.add_argument("--selftest", action="store_true", help="Run synthetic FL-13 fail/pass selftests")
    ap.add_argument("--tmp-dir", default="", help="Optional temp directory for --selftest")
    args = ap.parse_args(argv)

    if args.selftest:
        ok, lines = run_selftest(args.tmp_dir or None)
        print("\n".join(lines))
        return 0 if ok else 1

    if not (args.base_main and args.base_textures and args.loose_dir):
        ap.error("--base-main, --base-textures, and --loose-dir are required unless --selftest is set")

    if args.plan_only:
        plan = plan_fold(args.base_main, args.base_textures, args.loose_dir)
        print(json.dumps(plan, indent=2, sort_keys=True))
        print("FOLD_PLAN: PASS")
        return 0

    if not (args.out_main and args.out_textures):
        ap.error("--out-main and --out-textures are required unless --plan-only or --selftest is set")

    if args.verify_only:
        ok, errs, metrics = verify_folded_archives(
            args.base_main, args.base_textures, args.loose_dir, args.out_main, args.out_textures
        )
        print(json.dumps({"ok": ok, "metrics": metrics, "errors": errs}, indent=2, sort_keys=True))
        print(f"FOLD_VERIFY: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1

    loose_main, loose_tex = scan_loose_dir(args.loose_dir)
    rep_m = fold_gnrl_ba2(args.base_main, loose_main, args.out_main)
    rep_t = fold_dx10_ba2(args.base_textures, loose_tex, args.out_textures)
    ok, errs, metrics = verify_folded_archives(
        args.base_main, args.base_textures, args.loose_dir, args.out_main, args.out_textures
    )
    print(json.dumps({"main": rep_m, "textures": rep_t, "verify": metrics, "errors": errs}, indent=2, sort_keys=True))
    print(f"FOLD_ARCHIVES: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
