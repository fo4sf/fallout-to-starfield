"""Offline verification gate for plugin-scoped weapon texture BA2 archives.

Resolves weapon NIF models from configured plugin ESM records (excluding models
already owned by earlier weapon plugins), walks every BS-173 NIF -> .mat -> .dds
reference chain directly from the configured BA2 archives, and checks:
  1. Missing .dds paths (--baseline-only fails when textures are unresolved;
     staged mode requires 0 missing .dds paths across all target weapon NIFs);
  2. Zero shadowing of any .dds already present in installed game BA2s, the
     installed receipt, loose Data/textures files, or staged in-flight folders;
  3. Archive byte size strictly within the configured ceiling (default 1 GiB);
  4. Structural and byte-level DX10 BA2 validity for every packed texture entry
     (BTDX v2 DX10 header, BS CRC32 name/dir hashes, zlib decompression, DDS DX10
     header parity, supported block-compressed DXGI format, and exact mip-chain
     byte length).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import PurePosixPath
import struct
import sys
import tempfile
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))

from fo4sf import ba2 as ba2mod  # noqa: E402
from fo4sf import nif as nifmod  # noqa: E402
from fo4sf import sfnif  # noqa: E402

DEFAULT_MAX_BA2_BYTES = 1_073_741_824  # 1 GiB hard ceiling
_BA2_ALIGN = 0xBAADF00D
_REC_HDR = struct.Struct("<4sIII")
_GRP_HDR = struct.Struct("<4sI4si")
_ESM_COMPRESSED = 0x00040000

# Supported Starfield block-compressed DXGI formats -> bytes per 4x4 block
BC_BLOCK_BYTES_DXGI: Dict[int, int] = {
    70: 8,
    71: 8,   # BC1_UNORM
    72: 8,   # BC1_UNORM_SRGB
    73: 16,
    74: 16,  # BC2_UNORM
    75: 16,  # BC2_UNORM_SRGB
    76: 16,
    77: 16,  # BC3_UNORM
    78: 16,  # BC3_UNORM_SRGB
    79: 8,
    80: 8,   # BC4_UNORM
    81: 8,   # BC4_SNORM
    82: 16,
    83: 16,  # BC5_UNORM
    84: 16,  # BC5_SNORM
    94: 16,
    95: 16,  # BC6H_UF16
    96: 16,  # BC6H_SF16
    97: 16,
    98: 16,  # BC7_UNORM
    99: 16,  # BC7_UNORM_SRGB
}

DXGI_NAMES: Dict[int, str] = {
    71: "BC1_UNORM",
    72: "BC1_UNORM_SRGB",
    74: "BC2_UNORM",
    75: "BC2_UNORM_SRGB",
    77: "BC3_UNORM",
    78: "BC3_UNORM_SRGB",
    80: "BC4_UNORM",
    81: "BC4_SNORM",
    83: "BC5_UNORM",
    84: "BC5_SNORM",
    95: "BC6H_UF16",
    96: "BC6H_SF16",
    98: "BC7_UNORM",
    99: "BC7_UNORM_SRGB",
}


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().upper()


def norm_rel(path_str: str) -> str:
    return path_str.strip().replace("\\", "/").lstrip("/").lower()


def bs_crc32(text: str) -> int:
    return zlib.crc32(text.lower().replace("/", "\\").encode("latin-1"), 0xFFFFFFFF) ^ 0xFFFFFFFF


def ba2_hashes(norm_entry: str) -> Tuple[int, bytes, int]:
    clean = norm_rel(norm_entry)
    parts = PurePosixPath(clean).parts
    if not clean or ":" in clean or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Invalid BA2 relative path: {norm_entry!r}")
    bs_path = "/".join(parts).replace("/", "\\")
    parent, _, base = bs_path.rpartition("\\")
    if "." in base:
        stem, _, ext_str = base.rpartition(".")
    else:
        stem, ext_str = base, ""
    ext_bytes = ext_str.lower().encode("ascii", errors="ignore")[:4].ljust(4, b"\x00")
    return bs_crc32(stem), ext_bytes, (bs_crc32(parent) if parent else 0)


def bc_level_bytes(width: int, height: int, level: int, block_bytes: int) -> int:
    w = max(1, width >> level)
    h = max(1, height >> level)
    return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block_bytes


def expected_bc_payload_bytes(width: int, height: int, mips: int, dxgi: int, cubemap: bool = False) -> int:
    bb = BC_BLOCK_BYTES_DXGI.get(dxgi)
    if bb is None:
        raise ValueError(f"Unsupported or non-BC DXGI format: {dxgi}")
    faces = 6 if cubemap else 1
    return faces * sum(bc_level_bytes(width, height, lvl, bb) for lvl in range(mips))


def parse_and_validate_dx10_dds(dds: bytes, label: str = "") -> Dict[str, Any]:
    """Validate a Starfield DX10 DDS binary blob and return its parsed metadata."""
    if len(dds) < 148 or dds[:4] != b"DDS ":
        raise ValueError(f"{label}: missing DDS magic or truncated (<148 B)")
    dw_size, _flags, height, width, _pitch, _depth, mips = struct.unpack_from("<7I", dds, 4)
    if dw_size != 124 or width <= 0 or height <= 0:
        raise ValueError(f"{label}: invalid DDS header dwSize={dw_size} dims={width}x{height}")
    mips = max(int(mips), 1)
    fourcc = dds[84:88]
    if fourcc != b"DX10":
        raise ValueError(f"{label}: expected DX10 fourcc, got {fourcc!r}")
    dxgi, res_dim, misc_flag, array_size, _misc2 = struct.unpack_from("<5I", dds, 128)
    if dxgi not in BC_BLOCK_BYTES_DXGI:
        raise ValueError(f"{label}: unsupported DXGI format {dxgi}")
    if res_dim != 3:
        raise ValueError(f"{label}: expected 2D Texture2D resourceDimension=3, got {res_dim}")
    cubemap = bool(misc_flag & 0x4)
    if not cubemap and array_size not in (0, 1):
        raise ValueError(f"{label}: unexpected Texture2D arraySize={array_size}")
    exp_payload = expected_bc_payload_bytes(width, height, mips, dxgi, cubemap=cubemap)
    body = dds[148:]
    if len(body) != exp_payload:
        raise ValueError(
            f"{label}: DDS pixel payload length {len(body)} != expected mip-chain {exp_payload} "
            f"({width}x{height}, mips={mips}, dxgi={dxgi}, cubemap={cubemap})"
        )
    return {
        "width": int(width),
        "height": int(height),
        "mips": int(mips),
        "dxgi": int(dxgi),
        "dxgi_name": DXGI_NAMES.get(int(dxgi), f"DXGI_{dxgi}"),
        "cubemap": cubemap,
        "header_bytes": 148,
        "payload_bytes": len(body),
        "total_bytes": len(dds),
        "body": body,
    }


def load_json_bom_safe(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8-sig") as fh:
        obj = json.load(fh)
    if not isinstance(obj, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return obj


def _iter_esm_records(esm_path: str) -> Iterable[Tuple[bytes, int, bytes]]:
    with open(esm_path, "rb") as fh:
        data = fh.read()
    if len(data) < 24 or data[:4] != b"TES4":
        raise ValueError(f"{esm_path}: not a TES4 plugin")
    _, t4sz, _, _ = _REC_HDR.unpack_from(data, 0)

    def walk(start: int, end: int) -> Iterable[Tuple[bytes, int, bytes]]:
        off = start
        while off + 24 <= end:
            typ = data[off : off + 4]
            if typ == b"GRUP":
                _, gsz, _label, _gtype = _GRP_HDR.unpack_from(data, off)
                if gsz < 24:
                    raise ValueError(f"{esm_path}: invalid GRUP size {gsz} at {off}")
                yield from walk(off + 24, min(end, off + gsz))
                off += gsz
            else:
                _, sz, flg, fid = _REC_HDR.unpack_from(data, off)
                raw = data[off + 24 : off + 24 + sz]
                if flg & _ESM_COMPRESSED:
                    raw = zlib.decompress(raw[4:])
                yield typ, fid, raw
                off += 24 + sz

    yield from walk(24 + t4sz, len(data))


def _iter_subrecords(payload: bytes) -> Iterable[Tuple[bytes, bytes]]:
    pos, n, big = 0, len(payload), None
    while pos + 6 <= n:
        sig = payload[pos : pos + 4]
        sz = struct.unpack_from("<H", payload, pos + 4)[0]
        pos += 6
        if big is not None:
            sz, big = big, None
        if sig == b"XXXX":
            if pos + 4 <= n:
                big = struct.unpack_from("<I", payload, pos)[0]
            pos += sz
            continue
        yield sig, payload[pos : pos + sz]
        pos += sz


def extract_plugin_weap_nifs(esm_path: str) -> Set[str]:
    """Return normalized `meshes/.../*.nif` weapon model paths from WEAP records in `esm_path`."""
    nifs: Set[str] = set()
    for typ, _fid, raw in _iter_esm_records(esm_path):
        if typ != b"WEAP":
            continue
        for sig, sub in _iter_subrecords(raw):
            if sig == b"MODL":
                txt = sub.split(b"\x00", 1)[0].decode("latin-1", errors="replace").strip()
                if txt.lower().endswith(".nif"):
                    rel = norm_rel(txt)
                    if not rel.startswith("meshes/"):
                        rel = "meshes/" + rel
                    nifs.add(rel)
                break
    return nifs


def resolve_plugin_path(data_dir: str, path_or_name: str) -> str:
    if os.path.isabs(path_or_name) and os.path.isfile(path_or_name):
        return path_or_name
    cand = os.path.join(data_dir, path_or_name)
    if os.path.isfile(cand):
        return cand
    raise FileNotFoundError(f"Plugin ESM not found: {path_or_name} (under {data_dir})")


def discover_target_weapon_nifs(cfg: Mapping[str, Any]) -> List[str]:
    """Discover target-only WEAP NIFs from target_plugin_esm minus exclude_plugin_esms."""
    sf_data = str(cfg["starfield_data_dir"])
    target_esm = resolve_plugin_path(sf_data, str(cfg["target_plugin_esm"]))
    target_nifs = extract_plugin_weap_nifs(target_esm)

    excluded_nifs: Set[str] = set()
    for ex_name in cfg.get("exclude_plugin_esms", []):
        ex_esm = resolve_plugin_path(sf_data, str(ex_name))
        excluded_nifs |= extract_plugin_weap_nifs(ex_esm)

    only_nifs = sorted(target_nifs - excluded_nifs)
    expected = cfg.get("expected_weapon_nifs")
    if expected is not None:
        exp_sorted = sorted(norm_rel(str(x)) for x in expected)
        if only_nifs != exp_sorted:
            raise ValueError(
                f"Target-only WEAP NIFs mismatch: ESM discovery found {len(only_nifs)} ({only_nifs}), "
                f"expected {len(exp_sorted)} ({exp_sorted})"
            )
    if not only_nifs:
        raise ValueError(f"Zero target-only WEAP NIFs discovered from {target_esm}")
    return only_nifs


def extract_nif_material_paths(nif_bytes: bytes, nif_label: str = "") -> List[str]:
    """Parse a Starfield BS-173 NIF and return normalized `materials/.../*.mat` paths."""
    nf = nifmod.parse(nif_bytes)
    if nf.bs_version != 173:
        raise ValueError(f"{nif_label}: expected BS 173 NIF, got {nf.bs_version}")
    mats: List[str] = []
    for bi, blk in enumerate(nf.blocks):
        if nf.type_of(bi) != "BSGeometry":
            continue
        g = sfnif.parse_bsgeometry(blk)
        if not (0 <= g.shader < len(nf.blocks)) or nf.type_of(g.shader) != "BSLightingShaderProperty":
            raise ValueError(f"{nif_label}: BSGeometry [{bi}] missing BSLightingShaderProperty")
        si = struct.unpack_from("<i", nf.blocks[g.shader], 0)[0]
        if not (0 <= si < len(nf.strings)):
            raise ValueError(f"{nif_label}: BSLightingShaderProperty [{g.shader}] has invalid string index {si}")
        mat_raw = nf.strings[si].decode("latin-1")
        if not mat_raw.strip():
            raise ValueError(f"{nif_label}: BSGeometry [{bi}] has empty material path")
        mat_rel = norm_rel(mat_raw)
        if mat_rel.startswith("data/"):
            mat_rel = mat_rel[5:]
        if not mat_rel.startswith("materials/"):
            mat_rel = "materials/" + mat_rel
        mats.append(mat_rel)
    if not mats:
        raise ValueError(f"{nif_label}: NIF contains zero BSGeometry shapes")
    return sorted(set(mats))


def extract_mat_dds_paths(mat_json_text: str) -> List[str]:
    """Extract all unique normalized `textures/.../*.dds` references from a Starfield .mat JSON."""
    data = json.loads(mat_json_text)
    found: Set[str] = set()

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for val in obj.values():
                walk(val)
        elif isinstance(obj, list):
            for val in obj:
                walk(val)
        elif isinstance(obj, str) and obj.strip().lower().endswith(".dds"):
            rel = norm_rel(obj)
            if rel.startswith("data/"):
                rel = rel[5:]
            if not rel.startswith("textures/"):
                rel = "textures/" + rel
            found.add(rel)

    walk(data)
    return sorted(found)


def read_ba2_name_table_fast(ba2_path: str) -> List[str]:
    """Read the trailing BA2 name table without decompressing payloads."""
    with open(ba2_path, "rb") as fh:
        hdr = fh.read(24)
        if len(hdr) < 24 or hdr[:4] != b"BTDX":
            raise ValueError(f"{ba2_path}: invalid BTDX header")
        _ver, _kind, count, name_off = struct.unpack_from("<I4sIQ", hdr, 4)
        if count == 0:
            return []
        if name_off < 24:
            raise ValueError(f"{ba2_path}: invalid name table offset {name_off}")
        fh.seek(name_off)
        out: List[str] = []
        for _ in range(count):
            raw_len = fh.read(2)
            if len(raw_len) < 2:
                raise ValueError(f"{ba2_path}: truncated BA2 name table")
            slen = struct.unpack("<H", raw_len)[0]
            nm = fh.read(slen)
            if len(nm) != slen:
                raise ValueError(f"{ba2_path}: truncated BA2 entry name")
            out.append(norm_rel(nm.decode("utf-8", errors="replace")))
        return out


def collect_baseline_texture_index(
    cfg: Mapping[str, Any],
    *,
    exclude_ba2_path: Optional[str] = None,
) -> Dict[str, List[str]]:
    """Index every .dds across installed Starfield\\Data\\*.ba2, receipt BA2s, loose Data\\textures, and in-flight dirs."""
    sf_data = os.path.abspath(str(cfg["starfield_data_dir"]))
    excl_norm = os.path.normcase(os.path.abspath(exclude_ba2_path)) if exclude_ba2_path else ""
    tex_index: Dict[str, List[str]] = {}
    scanned_ba2_norm: Set[str] = set()

    def index_ba2(path: str, label: str) -> None:
        nc = os.path.normcase(os.path.abspath(path))
        if nc == excl_norm or nc in scanned_ba2_norm:
            return
        scanned_ba2_norm.add(nc)
        for nm in read_ba2_name_table_fast(path):
            if nm.endswith(".dds"):
                tex_index.setdefault(nm, []).append(label)

    # 1. Every .ba2 in Starfield\Data
    if not os.path.isdir(sf_data):
        raise FileNotFoundError(f"starfield_data_dir missing: {sf_data}")
    for fn in sorted(os.listdir(sf_data)):
        if fn.lower().endswith(".ba2"):
            index_ba2(os.path.join(sf_data, fn), f"installed_ba2:{fn}")

    # 2. Every .ba2 referenced in installed_receipt
    receipt_path = cfg.get("installed_receipt")
    if receipt_path:
        rec = load_json_bom_safe(str(receipt_path))
        for item in rec.get("files", []):
            p = str(item.get("path", ""))
            if p.lower().endswith(".ba2"):
                if not os.path.isfile(p):
                    raise FileNotFoundError(f"BA2 pinned in installed_receipt is missing on disk: {p}")
                index_ba2(p, f"receipt_ba2:{os.path.basename(p)}")

    # 3. Loose files under Starfield\Data\textures
    loose_tex = os.path.join(sf_data, "textures")
    if os.path.isdir(loose_tex):
        for dp, dns, fns in os.walk(loose_tex):
            dns[:] = [d for d in sorted(dns) if not os.path.islink(os.path.join(dp, d))]
            for fn in sorted(fns):
                if fn.lower().endswith(".dds"):
                    rel = norm_rel(os.path.relpath(os.path.join(dp, fn), sf_data))
                    tex_index.setdefault(rel, []).append(f"loose_data:{os.path.basename(sf_data)}")

    # 4. All configured in-flight directories (.ba2 and loose Data\textures\*.dds)
    for if_root in cfg.get("in_flight_dirs", []):
        if_abs = os.path.abspath(str(if_root))
        if not os.path.isdir(if_abs):
            raise FileNotFoundError(f"Configured in-flight directory missing: {if_abs}")
        if_label = os.path.basename(if_abs.rstrip("\\/"))
        for dp, dns, fns in os.walk(if_abs):
            dns[:] = [
                d
                for d in sorted(dns)
                if not os.path.islink(os.path.join(dp, d))
                and d.lower() not in ("rehearsal", "backup", "tmp", "tmp_env")
            ]
            for fn in sorted(fns):
                full = os.path.join(dp, fn)
                if os.path.normcase(os.path.abspath(full)) == excl_norm:
                    continue
                fl = fn.lower()
                if fl.endswith(".ba2"):
                    index_ba2(full, f"in_flight_ba2:{if_label}/{fn}")
                elif fl.endswith(".dds"):
                    rel_r = os.path.relpath(full, if_abs).replace("/", "\\")
                    pts = rel_r.split("\\")
                    lpts = [p.lower() for p in pts]
                    if "data" in lpts:
                        drel = norm_rel("/".join(pts[lpts.index("data") + 1 :]))
                        if drel.startswith("textures/"):
                            tex_index.setdefault(drel, []).append(f"in_flight_loose:{if_label}/{drel}")

    return tex_index


def trace_weapon_texture_chain(
    cfg: Mapping[str, Any],
    weapon_nifs: Sequence[str],
) -> Tuple[Dict[str, List[str]], Dict[str, List[str]], Dict[str, Set[str]]]:
    """Resolve weapon_nifs -> .mat -> .dds from nif_and_mat_ba2.

    Returns:
      nif_to_mats: {nif_rel: [mat_rel, ...]}
      mat_to_dds:  {mat_rel: [dds_rel, ...]}
      dds_to_nifs: {dds_rel: {nif_rel, ...}}
    """
    sf_data = str(cfg["starfield_data_dir"])
    main_ba2_path = resolve_plugin_path(sf_data, str(cfg["nif_and_mat_ba2"]))
    main_arc = ba2mod.Ba2(main_ba2_path)

    nif_to_mats: Dict[str, List[str]] = {}
    mat_to_dds: Dict[str, List[str]] = {}
    dds_to_nifs: Dict[str, Set[str]] = {}

    for nif_rel in weapon_nifs:
        idx = main_arc.find(nif_rel)
        if idx is None:
            raise KeyError(f"Weapon NIF {nif_rel} missing from {main_ba2_path}")
        mats = extract_nif_material_paths(main_arc.read(idx), nif_label=nif_rel)
        nif_to_mats[nif_rel] = mats
        for mat_rel in mats:
            if mat_rel not in mat_to_dds:
                m_idx = main_arc.find(mat_rel)
                if m_idx is None:
                    raise KeyError(f"Material {mat_rel} (referenced by {nif_rel}) missing from {main_ba2_path}")
                mat_txt = main_arc.read(m_idx).decode("utf-8-sig")
                dds_paths = extract_mat_dds_paths(mat_txt)
                if not dds_paths:
                    raise ValueError(f"Material {mat_rel} references zero .dds textures")
                mat_to_dds[mat_rel] = dds_paths
            for dds_rel in mat_to_dds[mat_rel]:
                dds_to_nifs.setdefault(dds_rel, set()).add(nif_rel)

    return nif_to_mats, mat_to_dds, dds_to_nifs


def validate_packed_dx10_ba2(
    ba2_path: str,
    *,
    max_ba2_bytes: int = DEFAULT_MAX_BA2_BYTES,
) -> Tuple[Set[str], List[str], Dict[str, Any]]:
    """Verify BA2 size cap, v2 DX10 binary headers, CRC32 hashes, and every decompressed DDS payload."""
    errors: List[str] = []
    if not os.path.isfile(ba2_path):
        return set(), [f"Staged texture BA2 not found: {ba2_path}"], {}

    file_size = os.path.getsize(ba2_path)
    if file_size > max_ba2_bytes:
        errors.append(
            f"STOP: Archive size {file_size:,} B exceeds ceiling {max_ba2_bytes:,} B ({ba2_path})"
        )

    try:
        arc = ba2mod.Ba2(ba2_path)
    except Exception as exc:  # noqa: BLE001
        return set(), [*errors, f"Failed to open BA2 {ba2_path}: {exc}"], {"bytes": file_size}

    if arc.version != 2 or arc.kind != "DX10":
        errors.append(f"{ba2_path}: expected BA2 v2 DX10, got v{arc.version} {arc.kind}")

    # Inspect raw record hashes & mip ranges directly from header table
    raw_records: List[Tuple[int, bytes, int, int, int, int, int, int, int, List[Tuple[int, int, int, int, int, int]]]] = []
    with open(ba2_path, "rb") as fh:
        fh.seek(24)
        if arc.version == 2:
            ext_u0, ext_u1 = struct.unpack("<II", fh.read(8))
            if (ext_u0, ext_u1) != (1, 0):
                errors.append(f"{ba2_path}: unexpected v2 extended header {(ext_u0, ext_u1)}, expected (1, 0)")
        else:
            fh.seek(24 + ba2mod.HEADER_EXTRA_BYTES.get(arc.version, 0))
        for _ in range(len(arc.entries)):
            nh, ext_b, dh, _u, nch, chsz, hgt, wid, mips, fmt, fl, _tile = struct.unpack("<I4sIBBHHHBBBB", fh.read(24))
            if chsz != 24:
                errors.append(f"{ba2_path}: unexpected DX10 chunk header size {chsz} != 24")
            chks = [struct.unpack("<QIIHHI", fh.read(24)) for _ in range(nch)]
            raw_records.append((nh, ext_b, dh, wid, hgt, mips, fmt, fl, nch, chks))

    packed_set: Set[str] = set()
    dxgi_counts: Dict[str, int] = {}

    for i, e in enumerate(arc.entries):
        nrel = norm_rel(e.name)
        if nrel in packed_set:
            errors.append(f"{ba2_path}: duplicate entry {nrel}")
        packed_set.add(nrel)

        nh, ext_b, dh, _wid, _hgt, _mips, _fmt, _fl, _nch, chks = raw_records[i]
        exp_nh, exp_ext, exp_dh = ba2_hashes(nrel)
        if (nh, ext_b, dh) != (exp_nh, exp_ext, exp_dh):
            errors.append(
                f"{ba2_path}: CRC32 hash mismatch on {nrel}: got ({nh}, {ext_b!r}, {dh}), "
                f"expected ({exp_nh}, {exp_ext!r}, {exp_dh})"
            )

        # Verify contiguous mip coverage and sentinel
        next_mip = 0
        unpacked_sum = 0
        for off, pk, up, smip, emip, align in chks:
            if align != _BA2_ALIGN:
                errors.append(f"{ba2_path}: entry {nrel} chunk align 0x{align:08X} != 0x{_BA2_ALIGN:08X}")
            if smip != next_mip or emip < smip:
                errors.append(f"{ba2_path}: entry {nrel} non-contiguous chunk mip range {smip}..{emip} (expected start {next_mip})")
            next_mip = emip + 1
            unpacked_sum += up
        if next_mip != e.mips:
            errors.append(f"{ba2_path}: entry {nrel} chunks end at mip {next_mip - 1}, header says mips={e.mips}")

        # Decompress and validate full DX10 DDS bytes against BA2 DX10 entry header
        try:
            dds_bytes = arc.read(i)
            meta = parse_and_validate_dx10_dds(dds_bytes, label=f"{os.path.basename(ba2_path)}::{nrel}")
            if (meta["width"], meta["height"], meta["mips"], meta["dxgi"], meta["cubemap"]) != (
                e.width,
                e.height,
                e.mips,
                e.dxgi,
                e.cubemap,
            ):
                errors.append(
                    f"{ba2_path}: DDS header mismatch vs BA2 entry on {nrel}: "
                    f"DDS={(meta['width'], meta['height'], meta['mips'], meta['dxgi'])} vs "
                    f"BA2={(e.width, e.height, e.mips, e.dxgi)}"
                )
            if unpacked_sum != meta["payload_bytes"]:
                errors.append(
                    f"{ba2_path}: unpacked chunk sum {unpacked_sum} != expected BC mip bytes {meta['payload_bytes']} on {nrel}"
                )
            dname = str(meta["dxgi_name"])
            dxgi_counts[dname] = dxgi_counts.get(dname, 0) + 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{ba2_path}: invalid DDS/DX10 entry {nrel}: {exc}")

    sha256_hex = sha256_file(ba2_path)
    summary = {
        "path": ba2_path,
        "bytes": file_size,
        "sha256": sha256_hex,
        "version": arc.version,
        "kind": arc.kind,
        "entry_count": len(arc.entries),
        "dxgi_counts": dxgi_counts,
    }
    return packed_set, errors, summary


def evaluate_config(
    cfg: Mapping[str, Any],
    *,
    baseline_only: bool = False,
) -> Tuple[int, Dict[str, Any]]:
    """Run full texture resolution & BA2 gate check. Returns (exit_code, report_dict)."""
    errors: List[str] = []
    out_ba2 = str(cfg["output_ba2"])
    max_bytes = int(cfg.get("max_ba2_bytes", DEFAULT_MAX_BA2_BYTES))

    weapon_nifs = discover_target_weapon_nifs(cfg)
    nif_to_mats, mat_to_dds, dds_to_nifs = trace_weapon_texture_chain(cfg, weapon_nifs)
    baseline_index = collect_baseline_texture_index(cfg, exclude_ba2_path=out_ba2)

    all_required_dds = sorted(dds_to_nifs.keys())
    baseline_present = sorted(d for d in all_required_dds if d in baseline_index)
    baseline_missing = sorted(d for d in all_required_dds if d not in baseline_index)

    if baseline_only:
        if baseline_missing:
            errors.append(
                f"BASELINE MISSING TEXTURES: {len(baseline_missing)} unique .dds path(s) unresolved across "
                f"{len(weapon_nifs)} weapon NIF(s)"
            )
        rep = {
            "mode": "baseline_only",
            "pass": len(errors) == 0,
            "weapon_nif_count": len(weapon_nifs),
            "material_count": len(mat_to_dds),
            "required_dds_total": len(all_required_dds),
            "present_in_baseline": len(baseline_present),
            "missing_count": len(baseline_missing),
            "missing_dds": baseline_missing,
            "errors": errors,
        }
        return (0 if not errors else 1), rep

    packed_entries, ba2_errors, ba2_summary = validate_packed_dx10_ba2(out_ba2, max_ba2_bytes=max_bytes)
    errors.extend(ba2_errors)

    # Check expected entry count if specified
    exp_missing = cfg.get("expected_missing_total")
    if exp_missing is not None and len(packed_entries) != int(exp_missing):
        errors.append(
            f"Archive entry count {len(packed_entries)} != expected_missing_total {int(exp_missing)}"
        )

    # STOP Check: zero shadowed installed / loose / in-flight textures
    shadowed = sorted(d for d in packed_entries if d in baseline_index)
    if shadowed:
        sample = {d: baseline_index[d] for d in shadowed[:5]}
        errors.append(
            f"STOP: {len(shadowed)} packed texture(s) shadow existing installed/loose/in-flight texture(s): {sample}"
        )

    # Check missing .dds after mounting output_ba2
    combined_present = set(baseline_index.keys()) | packed_entries
    still_missing = sorted(d for d in all_required_dds if d not in combined_present)
    if still_missing:
        errors.append(
            f"MISSING TEXTURES: {len(still_missing)} .dds path(s) still unresolved after mounting {os.path.basename(out_ba2)}: "
            f"{still_missing[:10]}"
        )

    # Also check unreferenced extra textures inside output_ba2
    extra_unreferenced = sorted(packed_entries - set(all_required_dds))
    if extra_unreferenced:
        errors.append(
            f"UNREFERENCED TEXTURES: {len(extra_unreferenced)} packed entry/entries not referenced by target NIFs: "
            f"{extra_unreferenced[:5]}"
        )

    per_nif_missing: Dict[str, int] = {}
    for nif_rel, mats in nif_to_mats.items():
        nif_dds = {d for m in mats for d in mat_to_dds[m]}
        per_nif_missing[nif_rel] = len(nif_dds - combined_present)

    rep = {
        "mode": "staged",
        "pass": len(errors) == 0,
        "weapon_nif_count": len(weapon_nifs),
        "material_count": len(mat_to_dds),
        "required_dds_total": len(all_required_dds),
        "present_in_baseline": len(baseline_present),
        "baseline_missing_count": len(baseline_missing),
        "still_missing_count": len(still_missing),
        "shadowed_count": len(shadowed),
        "extra_unreferenced_count": len(extra_unreferenced),
        "per_nif_missing": per_nif_missing,
        "ba2": ba2_summary,
        "errors": errors,
    }
    return (0 if not errors else 1), rep


# ---------------------------------------------------------------------------
# Synthetic Self-Test (--selftest)
# ---------------------------------------------------------------------------


def _make_esm_subrecord(sig: bytes, payload: bytes) -> bytes:
    return sig + struct.pack("<H", len(payload)) + payload


def _make_esm_record(rec_type: bytes, form_id: int, subrecords: Sequence[Tuple[bytes, bytes]]) -> bytes:
    body = b"".join(_make_esm_subrecord(s, p) for s, p in subrecords)
    return _REC_HDR.pack(rec_type, len(body), 0, form_id) + struct.pack("<II", 0, 576) + body


def _make_synthetic_esm(path: str, weap_models: Sequence[Tuple[int, str, str]]) -> None:
    tes4 = _make_esm_record(b"TES4", 0, [(b"HEDR", struct.pack("<fII", 0.96, len(weap_models), 10))])
    weap_recs = b"".join(
        _make_esm_record(
            b"WEAP",
            fid,
            [
                (b"EDID", edid.encode("ascii") + b"\x00"),
                (b"MODL", modl.encode("ascii") + b"\x00"),
            ],
        )
        for fid, edid, modl in weap_models
    )
    grup = _GRP_HDR.pack(b"GRUP", 24 + len(weap_recs), b"WEAP", 0) + struct.pack("<II", 0, 0) + weap_recs
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(tes4 + grup)


def _make_synthetic_dx10_dds(width: int = 4, height: int = 4, dxgi: int = 72, fill: int = 0x5A) -> bytes:
    hdr = ba2mod._dds_header_dx10(width, height, 1, dxgi, False)
    payload_len = expected_bc_payload_bytes(width, height, 1, dxgi, cubemap=False)
    return hdr + bytes([fill]) * payload_len


def _pack_synthetic_gnrl_ba2(entries: Mapping[str, bytes], out_path: str) -> None:
    items = sorted((norm_rel(k), v) for k, v in entries.items())
    extra = struct.pack("<II", 1, 0)
    offset = 24 + len(extra) + 36 * len(items)
    recs: List[bytes] = []
    payloads: List[bytes] = []
    names: List[bytes] = []
    for nrel, raw in items:
        nh, ext_b, dh = ba2_hashes(nrel)
        comp = zlib.compress(raw, 6)
        recs.append(struct.pack("<I4sIIQIII", nh, ext_b, dh, 0x00100100, offset, len(comp), len(raw), _BA2_ALIGN))
        payloads.append(comp)
        enc = nrel.encode("utf-8")
        names.append(struct.pack("<H", len(enc)) + enc)
        offset += len(comp)
    header = struct.pack("<4sI4sIQ", b"BTDX", 2, b"GNRL", len(items), offset)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as fh:
        fh.write(header + extra + b"".join(recs) + b"".join(payloads) + b"".join(names))


def pack_dx10_ba2_bytes(entries: Mapping[str, bytes], out_path: str, *, compress: bool = True) -> Dict[str, Any]:
    """Pack `{rel_dds_path: dx10_dds_bytes}` into a Starfield v2 DX10 BA2 matching repo layout."""
    items = sorted((norm_rel(k), v) for k, v in entries.items())
    if not items:
        raise ValueError("Cannot pack empty DX10 BA2")
    extra = struct.pack("<II", 1, 0)
    offset = 24 + len(extra) + 48 * len(items)
    recs: List[bytes] = []
    payloads: List[bytes] = []
    names: List[bytes] = []
    for nrel, dds in items:
        meta = parse_and_validate_dx10_dds(dds, label=nrel)
        nh, ext_b, dh = ba2_hashes(nrel)
        body = meta["body"]
        chunk = zlib.compress(body, 6) if compress else body
        packed_sz = len(chunk) if compress else 0
        flags = 1 if meta["cubemap"] else 0
        recs.append(
            struct.pack(
                "<I4sIBBHHHBBBB",
                nh,
                ext_b,
                dh,
                0,
                1,
                24,
                meta["height"],
                meta["width"],
                meta["mips"],
                meta["dxgi"],
                flags,
                8,
            )
            + struct.pack("<QIIHHI", offset, packed_sz, len(body), 0, meta["mips"] - 1, _BA2_ALIGN)
        )
        payloads.append(chunk)
        enc = nrel.encode("utf-8")
        names.append(struct.pack("<H", len(enc)) + enc)
        offset += len(chunk)
    header = struct.pack("<4sI4sIQ", b"BTDX", 2, b"DX10", len(items), offset)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    raw_ba2 = header + extra + b"".join(recs) + b"".join(payloads) + b"".join(names)
    with open(out_path, "wb") as fh:
        fh.write(raw_ba2)
    return {
        "path": out_path,
        "entry_count": len(items),
        "bytes": len(raw_ba2),
        "sha256": hashlib.sha256(raw_ba2).hexdigest().upper(),
    }


def _make_synthetic_bs173_nif(material_rel: str) -> bytes:
    sphere, box = sfnif.bounds_from_points([(0.0, 0.0, 0.0), (0.1, 0.2, 0.1)])
    shape = sfnif.StaticShape(
        b"SynthReceiver:0",
        b"0123456789abcdef0123\\456789abcdef01234567",
        3,
        3,
        material_rel.replace("/", "\\"),
        sphere,
        box,
    )
    nf = sfnif.build_static_nif(b"WEAPON", [shape])
    return nifmod.serialize(nf)


def run_selftest(work_dir: Optional[str] = None) -> int:
    parent = work_dir or tempfile.gettempdir()
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix="chk_cv_tex_selftest_") as td:
        sf_data = os.path.join(td, "GameRoot", "Data")
        inflight_dir = os.path.join(td, "inflight_pack")
        stage_dir = os.path.join(td, "stage", "Data")
        os.makedirs(sf_data, exist_ok=True)
        os.makedirs(os.path.join(inflight_dir, "Data"), exist_ok=True)
        os.makedirs(stage_dir, exist_ok=True)

        # Target plugin has 2 weapons (alpha + shared); excluded early plugin owns shared -> only alpha is target-only
        _make_synthetic_esm(
            os.path.join(sf_data, "SynthTarget.esm"),
            [
                (101, "Synth_AlphaGun", r"synthmod\items\alpha_gun.nif"),
                (102, "Synth_SharedGun", r"synthmod\items\shared_gun.nif"),
            ],
        )
        _make_synthetic_esm(
            os.path.join(sf_data, "SynthEarly.esm"),
            [
                (101, "Synth_EarlySharedGun", r"synthmod\items\shared_gun.nif"),
            ],
        )

        tex_installed = "textures/synthmod/items/shared_part_color.dds"
        tex_miss_1 = "textures/synthmod/items/alpha_body_color.dds"
        tex_miss_2 = "textures/synthmod/items/alpha_body_normal.dds"
        tex_miss_3 = "textures/synthmod/items/alpha_body_rough.dds"

        mat_doc = {
            "Version": 1,
            "Summary": {
                "Layer1": {
                    "Textures": {
                        "Albedo": {"File": "Data\\" + tex_miss_1.replace("/", "\\")},
                        "Normal": {"File": "Data\\" + tex_miss_2.replace("/", "\\")},
                        "Roughness": {"File": "Data\\" + tex_miss_3.replace("/", "\\")},
                        "Extra": {"File": "Data\\" + tex_installed.replace("/", "\\")},
                    }
                }
            },
        }
        nif_bytes = _make_synthetic_bs173_nif("materials/synthmod/items/alpha_body.mat")
        main_ba2 = os.path.join(sf_data, "SynthShared - Main.ba2")
        _pack_synthetic_gnrl_ba2(
            {
                "meshes/synthmod/items/alpha_gun.nif": nif_bytes,
                "materials/synthmod/items/alpha_body.mat": json.dumps(mat_doc).encode("utf-8"),
            },
            main_ba2,
        )

        # Installed texture BA2 already holds tex_installed
        inst_tex_ba2 = os.path.join(sf_data, "SynthBase - Textures.ba2")
        pack_dx10_ba2_bytes({tex_installed: _make_synthetic_dx10_dds(4, 4, 72, 0x11)}, inst_tex_ba2)

        # UTF-8 BOM receipt
        rec_path = os.path.join(td, "installed-receipt.json")
        with open(rec_path, "w", encoding="utf-8-sig") as rfh:
            json.dump(
                {
                    "files": [
                        {"path": main_ba2, "size": os.path.getsize(main_ba2)},
                        {"path": inst_tex_ba2, "size": os.path.getsize(inst_tex_ba2)},
                    ]
                },
                rfh,
            )

        out_ba2 = os.path.join(stage_dir, "SynthTarget - Textures.ba2")
        base_cfg: Dict[str, Any] = {
            "starfield_data_dir": sf_data,
            "installed_receipt": rec_path,
            "in_flight_dirs": [inflight_dir],
            "target_plugin_esm": "SynthTarget.esm",
            "exclude_plugin_esms": ["SynthEarly.esm"],
            "nif_and_mat_ba2": "SynthShared - Main.ba2",
            "output_ba2": out_ba2,
            "max_ba2_bytes": DEFAULT_MAX_BA2_BYTES,
            "expected_missing_total": 3,
        }

        # Case 1: --baseline-only MUST FAIL reporting 3 missing textures
        rc_base, rep_base = evaluate_config(base_cfg, baseline_only=True)
        if rc_base == 0 or rep_base["missing_count"] != 3:
            print(f"SELFTEST FAIL [case 1 baseline]: rc={rc_base} rep={rep_base}")
            return 1

        # Case 2: 1 missing texture (only 2 of 3 packed) MUST FAIL
        pack_dx10_ba2_bytes(
            {
                tex_miss_1: _make_synthetic_dx10_dds(4, 4, 72, 0x22),
                tex_miss_2: _make_synthetic_dx10_dds(4, 4, 84, 0x33),
            },
            out_ba2,
        )
        cfg_no_cnt = {k: v for k, v in base_cfg.items() if k != "expected_missing_total"}
        rc_miss1, rep_miss1 = evaluate_config(cfg_no_cnt, baseline_only=False)
        if rc_miss1 == 0 or rep_miss1["still_missing_count"] != 1:
            print(f"SELFTEST FAIL [case 2 missing 1]: rc={rc_miss1} rep={rep_miss1}")
            return 1

        # Case 3: 1 shadowed installed texture MUST FAIL
        pack_dx10_ba2_bytes(
            {
                tex_installed: _make_synthetic_dx10_dds(4, 4, 72, 0x11),
                tex_miss_1: _make_synthetic_dx10_dds(4, 4, 72, 0x22),
                tex_miss_2: _make_synthetic_dx10_dds(4, 4, 84, 0x33),
                tex_miss_3: _make_synthetic_dx10_dds(4, 4, 80, 0x44),
            },
            out_ba2,
        )
        rc_shad, rep_shad = evaluate_config(cfg_no_cnt, baseline_only=False)
        if rc_shad == 0 or rep_shad["shadowed_count"] != 1:
            print(f"SELFTEST FAIL [case 3 shadowed]: rc={rc_shad} rep={rep_shad}")
            return 1

        # Build complete, valid, non-shadowing archive
        pack_dx10_ba2_bytes(
            {
                tex_miss_1: _make_synthetic_dx10_dds(4, 4, 72, 0x22),
                tex_miss_2: _make_synthetic_dx10_dds(4, 4, 84, 0x33),
                tex_miss_3: _make_synthetic_dx10_dds(4, 4, 80, 0x44),
            },
            out_ba2,
        )

        # Case 4: Size cap breach MUST FAIL
        cfg_tiny_cap = {**base_cfg, "max_ba2_bytes": 64}
        rc_cap, rep_cap = evaluate_config(cfg_tiny_cap, baseline_only=False)
        if rc_cap == 0 or not any("exceeds ceiling" in e for e in rep_cap["errors"]):
            print(f"SELFTEST FAIL [case 4 size cap]: rc={rc_cap} rep={rep_cap}")
            return 1

        # Case 5: Corrupt DX10 header/payload mismatch MUST FAIL
        corrupt_ba2 = os.path.join(stage_dir, "Corrupt - Textures.ba2")
        with open(out_ba2, "rb") as fh:
            good_bytes = bytearray(fh.read())
        # Tamper width in entry 0 DX10 record (offset 32 + 16 = 48: <H width)
        struct.pack_into("<H", good_bytes, 48, 32)
        with open(corrupt_ba2, "wb") as fh:
            fh.write(good_bytes)
        rc_corrupt, rep_corrupt = evaluate_config({**base_cfg, "output_ba2": corrupt_ba2}, baseline_only=False)
        if rc_corrupt == 0:
            print(f"SELFTEST FAIL [case 5 corrupt dx10]: rc={rc_corrupt} rep={rep_corrupt}")
            return 1

        # Case 6: Complete valid non-shadowing archive within size cap MUST PASS
        rc_pass, rep_pass = evaluate_config(base_cfg, baseline_only=False)
        if rc_pass != 0 or not rep_pass["pass"]:
            print(f"SELFTEST FAIL [case 6 valid archive]: rc={rc_pass} rep={rep_pass}")
            return 1

    print(
        "SELFTEST PASS: baseline FAIL (3 missing), missing-1 FAIL, shadowed-1 FAIL, "
        "size-cap FAIL, corrupt-DX10 FAIL, and complete non-shadowing DX10 BA2 PASS"
    )
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Verify plugin-scoped weapon texture BA2 completeness and DX10 integrity.")
    ap.add_argument("--config", help="Path to JSON configuration file")
    ap.add_argument(
        "--baseline-only",
        action="store_true",
        help="Check only installed + loose + in-flight baseline without mounting output_ba2",
    )
    ap.add_argument("--selftest", action="store_true", help="Run synthetic planted-fault and pass self-tests")
    ap.add_argument("--work-dir", help="Temporary parent folder for --selftest")
    args = ap.parse_args(argv)

    if args.selftest:
        return run_selftest(args.work_dir)

    if not args.config:
        ap.error("--config is required unless --selftest is specified")

    cfg = load_json_bom_safe(args.config)
    rc, rep = evaluate_config(cfg, baseline_only=args.baseline_only)
    if args.baseline_only:
        print(
            f"BASELINE_CHECK: {'PASS' if rc == 0 else 'FAIL'} "
            f"(nifs={rep['weapon_nif_count']}, mats={rep['material_count']}, "
            f"required_dds={rep['required_dds_total']}, present={rep['present_in_baseline']}, "
            f"missing={rep['missing_count']})"
        )
    else:
        binfo = rep.get("ba2", {})
        print(
            f"STAGED_CHECK: {'PASS' if rc == 0 else 'FAIL'} "
            f"(nifs={rep['weapon_nif_count']}, mats={rep['material_count']}, "
            f"entries={binfo.get('entry_count', 0)}, missing={rep['still_missing_count']}, "
            f"shadowed={rep['shadowed_count']}, bytes={binfo.get('bytes', 0)}, "
            f"sha256={binfo.get('sha256', '')})"
        )
    if rep["errors"]:
        for err in rep["errors"]:
            print(f"  ERROR: {err}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
