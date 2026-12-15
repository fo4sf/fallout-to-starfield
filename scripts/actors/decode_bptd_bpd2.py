"""Decode Starfield BPTD records and 34-byte BPD2 body-part subrecords from ESM/ESP plugins.

Stdlib-only binary parser and validator. Supports Starfield 34-byte ``BPD2`` subrecords
(and legacy 101-byte ``BPND`` subrecords when encountered) with optional validation checks
for head-node assignment and required ``PartType`` coverage.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import struct
import sys
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

COMPRESSED_RECORD_FLAG = 0x00040000
LOCALIZED_PLUGIN_FLAG = 0x00000080

BPD2_STRUCT = struct.Struct("<fBBBIBIIIIfBB")
BPD2_SIZE = BPD2_STRUCT.size  # 34 bytes
BPND_MIN_SIZE = 72  # legacy 101-byte subrecord header + targeting fields

# Canonical Starfield BodyPart.PartType enum (BPD2 offset 5)
PART_TYPE_NAMES: Dict[int, str] = {
    0x00: "Torso",
    0x01: "Head1",
    0x02: "Eye",
    0x03: "LookAt",
    0x04: "FlyGrab",
    0x05: "Head2",
    0x06: "LeftArm1",
    0x07: "LeftArm2",
    0x08: "RightArm1",
    0x09: "RightArm2",
    0x0A: "LeftLeg1",
    0x0B: "LeftLeg2",
    0x0C: "LeftLeg3",
    0x0D: "RightLeg1",
    0x0E: "RightLeg2",
    0x0F: "RightLeg3",
    0x10: "Brain",
    0x11: "Weapon",
    0x12: "Root",
    0x13: "COM",
    0x14: "Pelvis",
    0x15: "Camera",
    0x16: "OffsetRoot",
    0x17: "LeftFoot",
    0x18: "RightFoot",
    0x19: "FaceTargetSource",
}

PART_TYPE_ALIASES: Dict[str, int] = {
    **{name.lower(): code for code, name in PART_TYPE_NAMES.items()},
    "head": 0x01,
    "neck": 0x03,
    "eye/lookat/neck": 0x03,
    "leftarm": 0x06,
    "rightarm": 0x08,
    "leftleg": 0x0A,
    "rightleg": 0x0D,
}

# Canonical Starfield BodyPart.Flag bitmask (BPD2 offset 4)
BPD2_FLAG_NAMES: Tuple[Tuple[int, str], ...] = (
    (0x01, "Severable"),
    (0x02, "HitReaction"),
    (0x04, "HitReactionDefault"),
    (0x08, "Explodable"),
    (0x10, "CutMeatCapSever"),
    (0x20, "OnCripple"),
    (0x40, "ExplodableAbsoluteChance"),
    (0x80, "ShowCrippleGeometry"),
)


def part_type_name(code: int) -> str:
    return PART_TYPE_NAMES.get(code, f"Unknown(0x{code:02X})")


def decode_flags(flags: int) -> List[str]:
    return [name for bit, name in BPD2_FLAG_NAMES if flags & bit]


def resolve_part_type(spec: str) -> int:
    """Resolve a PartType specified as hex ('0x03'), decimal ('3'), or name ('LookAt')."""
    token = spec.strip()
    if not token:
        raise ValueError("empty part type specification")
    low = token.lower()
    if low in PART_TYPE_ALIASES:
        return PART_TYPE_ALIASES[low]
    try:
        value = int(token, 16) if low.startswith("0x") else int(token, 10)
    except ValueError as exc:
        raise ValueError(f"unknown part type {spec!r}") from exc
    if not (0 <= value <= 0xFF):
        raise ValueError(f"part type out of byte range (0..255): {value}")
    return value


@dataclass
class DecodedBodyPartData:
    subrecord: str  # "BPD2" or "BPND"
    byte_length: int
    damage_mult: float
    flags: int
    flag_names: List[str]
    part_type: int
    part_type_name: str
    health_percent: int
    actor_value_form_id: int
    to_hit_chance: int
    on_cripple_art_object: int = 0
    on_cripple_debris: int = 0
    on_cripple_explosion: int = 0
    on_cripple_impact_data: int = 0
    on_cripple_debris_scale: float = 0.0
    on_cripple_debris_count: int = 0
    on_cripple_decal_count: int = 0
    raw_hex: str = ""


@dataclass
class BodyPartEntry:
    index: int
    bptn: str
    bpnn: str
    bpnt: str
    bpni: str
    nam4: str
    enam: str
    fnam: str
    data: Optional[DecodedBodyPartData]


@dataclass
class BptdRecord:
    form_id: int
    edid: str
    model: str
    flags: int
    version: int
    localized: bool
    parts: List[BodyPartEntry] = field(default_factory=list)


def parse_bpd2(raw: bytes) -> DecodedBodyPartData:
    """Decode a 34-byte Starfield BPD2 subrecord."""
    if len(raw) != BPD2_SIZE:
        raise ValueError(f"BPD2 must be exactly {BPD2_SIZE} bytes, got {len(raw)}")
    (
        damage_mult,
        flags,
        part_type,
        health_percent,
        actor_value_form_id,
        to_hit_chance,
        on_cripple_art_object,
        on_cripple_debris,
        on_cripple_explosion,
        on_cripple_impact_data,
        on_cripple_debris_scale,
        on_cripple_debris_count,
        on_cripple_decal_count,
    ) = BPD2_STRUCT.unpack(raw)
    return DecodedBodyPartData(
        subrecord="BPD2",
        byte_length=len(raw),
        damage_mult=round(float(damage_mult), 6),
        flags=flags,
        flag_names=decode_flags(flags),
        part_type=part_type,
        part_type_name=part_type_name(part_type),
        health_percent=health_percent,
        actor_value_form_id=actor_value_form_id,
        to_hit_chance=to_hit_chance,
        on_cripple_art_object=on_cripple_art_object,
        on_cripple_debris=on_cripple_debris,
        on_cripple_explosion=on_cripple_explosion,
        on_cripple_impact_data=on_cripple_impact_data,
        on_cripple_debris_scale=round(float(on_cripple_debris_scale), 6),
        on_cripple_debris_count=on_cripple_debris_count,
        on_cripple_decal_count=on_cripple_decal_count,
        raw_hex=raw.hex(),
    )


def parse_bpnd(raw: bytes) -> DecodedBodyPartData:
    """Decode core fields of a legacy 101-byte BPND subrecord."""
    if len(raw) < BPND_MIN_SIZE:
        raise ValueError(f"BPND must be at least {BPND_MIN_SIZE} bytes, got {len(raw)}")
    (damage_mult,) = struct.unpack_from("<f", raw, 0)
    flags, part_type, health_percent, actor_value_form_id, to_hit_chance = struct.unpack_from(
        "<BBBIB", raw, 64
    )
    return DecodedBodyPartData(
        subrecord="BPND",
        byte_length=len(raw),
        damage_mult=round(float(damage_mult), 6),
        flags=flags,
        flag_names=decode_flags(flags),
        part_type=part_type,
        part_type_name=part_type_name(part_type),
        health_percent=health_percent,
        actor_value_form_id=actor_value_form_id,
        to_hit_chance=to_hit_chance,
        raw_hex=raw.hex(),
    )


def _decode_zstring(raw: bytes) -> str:
    if not raw:
        return ""
    if raw.endswith(b"\x00"):
        raw = raw[:-1]
    return raw.decode("utf-8", errors="replace")


def _decode_bptn(raw: bytes, localized: bool) -> str:
    if not raw:
        return ""
    if localized and len(raw) == 4:
        (str_id,) = struct.unpack("<I", raw)
        return f"strid:0x{str_id:08X}"
    if len(raw) == 4 and b"\x00" not in raw:
        # Unmarked 4-byte binary string ID fallback
        (str_id,) = struct.unpack("<I", raw)
        if not all(32 <= b < 127 for b in raw):
            return f"strid:0x{str_id:08X}"
    return _decode_zstring(raw)


def _parse_subrecords(payload: bytes) -> List[Tuple[bytes, bytes]]:
    subs: List[Tuple[bytes, bytes]] = []
    pos = 0
    total = len(payload)
    next_extended_size: Optional[int] = None
    while pos + 6 <= total:
        sig = payload[pos : pos + 4]
        (size,) = struct.unpack_from("<H", payload, pos + 4)
        pos += 6
        if sig == b"XXXX" and size == 4 and pos + 4 <= total:
            (next_extended_size,) = struct.unpack_from("<I", payload, pos)
            pos += 4
            continue
        if next_extended_size is not None:
            size = next_extended_size
            next_extended_size = None
        if pos + size > total:
            raise ValueError(f"truncated subrecord {sig!r}: need {size} bytes, {total - pos} left")
        subs.append((sig, payload[pos : pos + size]))
        pos += size
    if pos != total:
        raise ValueError(f"truncated subrecord header: {total - pos} trailing byte(s) left")
    if next_extended_size is not None:
        raise ValueError(f"dangling XXXX extended-size subrecord ({next_extended_size} bytes) at end of record")
    return subs


def _decode_bptd_record(
    form_id: int, flags: int, version: int, payload: bytes, localized: bool
) -> BptdRecord:
    subs = _parse_subrecords(payload)
    edid = ""
    model = ""
    raw_blocks: List[List[Tuple[bytes, bytes]]] = []
    block_sigs: List[set[bytes]] = []
    for sig, data in subs:
        if sig == b"BPTN":
            raw_blocks.append([(sig, data)])
            block_sigs.append({sig})
        elif sig == b"BPNN" and (
            not raw_blocks or bool(block_sigs[-1] & {b"BPNN", b"BPD2", b"BPND"})
        ):
            # Defensive start of a new part block if a record omits BPTN before BPNN.
            raw_blocks.append([(sig, data)])
            block_sigs.append({sig})
        elif raw_blocks:
            raw_blocks[-1].append((sig, data))
            block_sigs[-1].add(sig)
        else:
            if sig == b"EDID":
                edid = _decode_zstring(data)
            elif sig == b"MODL":
                model = _decode_zstring(data)

    parts: List[BodyPartEntry] = []
    for idx, block in enumerate(raw_blocks):
        fields: Dict[bytes, bytes] = {}
        for sig, data in block:
            if sig not in fields:
                fields[sig] = data
        decoded_data: Optional[DecodedBodyPartData] = None
        if b"BPD2" in fields:
            decoded_data = parse_bpd2(fields[b"BPD2"])
        elif b"BPND" in fields:
            decoded_data = parse_bpnd(fields[b"BPND"])
        parts.append(
            BodyPartEntry(
                index=idx,
                bptn=_decode_bptn(fields.get(b"BPTN", b""), localized),
                bpnn=_decode_zstring(fields.get(b"BPNN", b"")),
                bpnt=_decode_zstring(fields.get(b"BPNT", b"")),
                bpni=_decode_zstring(fields.get(b"BPNI", b"")),
                nam4=_decode_zstring(fields.get(b"NAM4", b"")),
                enam=_decode_zstring(fields.get(b"ENAM", b"")),
                fnam=_decode_zstring(fields.get(b"FNAM", b"")),
                data=decoded_data,
            )
        )

    return BptdRecord(
        form_id=form_id,
        edid=edid,
        model=model,
        flags=flags,
        version=version,
        localized=localized,
        parts=parts,
    )


def _decompress_payload(payload: bytes, form_id: int, context: str = "") -> bytes:
    prefix = f"{context}: " if context else ""
    if len(payload) < 4:
        raise ValueError(f"{prefix}truncated compressed BPTD 0x{form_id:08X}")
    (expected_len,) = struct.unpack_from("<I", payload, 0)
    try:
        out = zlib.decompress(payload[4:])
    except zlib.error as exc:
        raise ValueError(f"{prefix}corrupt zlib stream in BPTD 0x{form_id:08X}: {exc}") from exc
    if expected_len != len(out):
        raise ValueError(
            f"{prefix}compressed BPTD 0x{form_id:08X} size mismatch: declared {expected_len}, got {len(out)}"
        )
    return out


def read_bptd_records(esm_path: str | Path) -> List[BptdRecord]:
    """Read and decode all BPTD records from a TES4-format ESM/ESP plugin."""
    path = Path(esm_path)
    records: List[BptdRecord] = []
    file_size = path.stat().st_size
    with path.open("rb") as fh:
        tes4 = fh.read(24)
        if len(tes4) < 24 or tes4[:4] != b"TES4":
            raise ValueError(f"{path}: missing TES4 header")
        tes4_size, tes4_flags = struct.unpack_from("<II", tes4, 4)
        if 24 + tes4_size > file_size:
            raise ValueError(f"{path}: truncated TES4 header (declared {24 + tes4_size}, file {file_size})")
        localized = bool(tes4_flags & LOCALIZED_PLUGIN_FLAG)
        fh.seek(24 + tes4_size)

        while fh.tell() < file_size:
            rem = file_size - fh.tell()
            if rem < 24:
                raise ValueError(f"{path}: truncated top-level header ({rem} trailing byte(s))")
            hdr = fh.read(24)
            sig = hdr[:4]
            (size,) = struct.unpack_from("<I", hdr, 4)
            if sig == b"GRUP":
                label = hdr[8:12]
                (group_type,) = struct.unpack_from("<I", hdr, 12)
                if size < 24:
                    raise ValueError(f"{path}: invalid GRUP size {size}")
                body_len = size - 24
                if fh.tell() + body_len > file_size:
                    raise ValueError(
                        f"{path}: truncated GRUP {label!r} (need {body_len}, left {file_size - fh.tell()})"
                    )
                if group_type == 0 and label == b"BPTD":
                    group_body = fh.read(body_len)
                    records.extend(_walk_bptd_group(group_body, localized))
                else:
                    fh.seek(body_len, 1)
            elif sig == b"BPTD":
                rec_flags, form_id = struct.unpack_from("<II", hdr, 8)
                (version,) = struct.unpack_from("<H", hdr, 20)
                if fh.tell() + size > file_size:
                    raise ValueError(
                        f"{path}: truncated BPTD 0x{form_id:08X} (need {size}, left {file_size - fh.tell()})"
                    )
                payload = fh.read(size)
                if rec_flags & COMPRESSED_RECORD_FLAG:
                    payload = _decompress_payload(payload, form_id, str(path))
                records.append(_decode_bptd_record(form_id, rec_flags, version, payload, localized))
            else:
                if fh.tell() + size > file_size:
                    raise ValueError(
                        f"{path}: truncated top-level record {sig!r} (need {size}, left {file_size - fh.tell()})"
                    )
                fh.seek(size, 1)
    return records


def _walk_bptd_group(buf: bytes, localized: bool) -> List[BptdRecord]:
    out: List[BptdRecord] = []
    pos = 0
    end = len(buf)
    while pos < end:
        if pos + 24 > end:
            raise ValueError(f"truncated record header in BPTD group ({end - pos} trailing byte(s))")
        sig = buf[pos : pos + 4]
        (size,) = struct.unpack_from("<I", buf, pos + 4)
        if sig == b"GRUP":
            if size < 24 or pos + size > end:
                raise ValueError(f"truncated nested GRUP in BPTD group (size={size})")
            out.extend(_walk_bptd_group(buf[pos + 24 : pos + size], localized))
            pos += size
        else:
            rec_flags, form_id = struct.unpack_from("<II", buf, pos + 8)
            (version,) = struct.unpack_from("<H", buf, pos + 20)
            rec_end = pos + 24 + size
            if rec_end > end:
                raise ValueError(f"truncated record {sig!r} 0x{form_id:08X}")
            if sig == b"BPTD":
                payload = buf[pos + 24 : rec_end]
                if rec_flags & COMPRESSED_RECORD_FLAG:
                    payload = _decompress_payload(payload, form_id)
                out.append(_decode_bptd_record(form_id, rec_flags, version, payload, localized))
            pos = rec_end
    return out


def filter_bptd_records(
    records: Sequence[BptdRecord],
    form_ids: Sequence[str] = (),
    edids: Sequence[str] = (),
) -> List[BptdRecord]:
    parsed_ids: List[Tuple[int, bool]] = []
    for raw in form_ids:
        clean = raw.strip().lower().removeprefix("0x")
        val = int(clean, 16)
        local_match = len(clean) <= 6
        parsed_ids.append((val, local_match))
    edid_set = {e.strip().lower() for e in edids if e.strip()}

    if not parsed_ids and not edid_set:
        return list(records)

    out: List[BptdRecord] = []
    for rec in records:
        id_ok = not parsed_ids or any(
            (rec.form_id == val) or (local_match and (rec.form_id & 0xFFFFFF) == val)
            for val, local_match in parsed_ids
        )
        edid_ok = not edid_set or rec.edid.lower() in edid_set
        if id_ok and edid_ok:
            out.append(rec)
    return out


def validate_bptd_records(
    records: Sequence[BptdRecord],
    no_head_on_nodes: Sequence[str] = (),
    require_part_types: Sequence[int] = (),
    require_node_part_types: Sequence[Tuple[str, int]] = (),
    require_unique_part_types: bool = False,
) -> List[str]:
    """Validate decoded BPTD records against node/part-type invariants. Returns error list."""
    errors: List[str] = []
    if not records:
        return ["no matching BPTD records found"]

    forbidden_head_nodes = {n.strip().lower() for n in no_head_on_nodes if n.strip()}
    for rec in records:
        label = f"BPTD 0x{rec.form_id:08X} ({rec.edid or '<no-edid>'})"
        seen_types = {p.data.part_type for p in rec.parts if p.data is not None}
        nodes_by_type: Dict[int, List[str]] = {}

        for part in rec.parts:
            if part.data is None:
                errors.append(f"{label} part[{part.index}] {part.bpnn!r}: missing BPD2/BPND data")
                continue
            nodes_by_type.setdefault(part.data.part_type, []).append(part.bpnn or f"part[{part.index}]")
            node_keys = {part.bpnn.lower(), part.bpnt.lower()} - {""}
            if part.data.part_type == 0x01 and (node_keys & forbidden_head_nodes):
                errors.append(
                    f"{label} part[{part.index}] BPNN={part.bpnn!r} BPNT={part.bpnt!r} "
                    f"carries forbidden PartType=0x01 ({part.data.part_type_name})"
                )

        if require_unique_part_types:
            for ptype, nodes in sorted(nodes_by_type.items()):
                if len(nodes) > 1:
                    errors.append(
                        f"{label} assigns duplicate PartType=0x{ptype:02X} ({part_type_name(ptype)}) "
                        f"to multiple parts: {nodes}"
                    )

        for req_type in require_part_types:
            if req_type not in seen_types:
                errors.append(
                    f"{label} lacks required PartType=0x{req_type:02X} ({part_type_name(req_type)})"
                )

        for req_node, req_type in require_node_part_types:
            target = req_node.strip().lower()
            matched = [
                p
                for p in rec.parts
                if p.data is not None
                and (p.bpnn.lower() == target or p.bpnt.lower() == target)
                and p.data.part_type == req_type
            ]
            if not matched:
                errors.append(
                    f"{label} lacks node {req_node!r} with PartType=0x{req_type:02X} ({part_type_name(req_type)})"
                )

    return errors


def format_table(records: Sequence[BptdRecord]) -> str:
    lines: List[str] = []
    for rec in records:
        lines.append(
            f"BPTD 0x{rec.form_id:08X} {rec.edid} (parts={len(rec.parts)}, model={rec.model!r})"
        )
        for p in rec.parts:
            if p.data is None:
                lines.append(
                    f"  [{p.index:2d}] BPTN={p.bptn!r} BPNN={p.bpnn!r} BPNT={p.bpnt!r} BPNI={p.bpni!r} <no BPD2/BPND>"
                )
            else:
                d = p.data
                flags_str = "|".join(d.flag_names) if d.flag_names else "None"
                lines.append(
                    f"  [{p.index:2d}] BPNN={p.bpnn!r:20s} BPNT={p.bpnt!r:20s} "
                    f"BPTN={p.bptn!r:18s} {d.subrecord} type=0x{d.part_type:02X}({d.part_type_name:<16s}) "
                    f"dmg={d.damage_mult:.2f} hp={d.health_percent:3d}% hit={d.to_hit_chance:3d}% "
                    f"flags=0x{d.flags:02X}({flags_str}) av=0x{d.actor_value_form_id:08X}"
                )
    return "\n".join(lines)


def format_tsv(records: Sequence[BptdRecord]) -> str:
    buf = io.StringIO()
    cols = [
        "form_id",
        "edid",
        "part_index",
        "bptn",
        "bpnn",
        "bpnt",
        "bpni",
        "subrecord",
        "part_type_hex",
        "part_type_name",
        "damage_mult",
        "health_percent",
        "to_hit_chance",
        "flags_hex",
        "flags_names",
        "actor_value_form_id",
        "on_cripple_art_object",
        "on_cripple_debris",
        "on_cripple_explosion",
        "on_cripple_impact_data",
        "on_cripple_debris_scale",
        "on_cripple_debris_count",
        "on_cripple_decal_count",
        "nam4",
        "enam",
        "fnam",
        "raw_hex",
    ]
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n")
    writer.writerow(cols)
    for rec in records:
        for p in rec.parts:
            d = p.data
            writer.writerow(
                [
                    f"0x{rec.form_id:08X}",
                    rec.edid,
                    p.index,
                    p.bptn,
                    p.bpnn,
                    p.bpnt,
                    p.bpni,
                    d.subrecord if d else "",
                    f"0x{d.part_type:02X}" if d else "",
                    d.part_type_name if d else "",
                    f"{d.damage_mult:.4f}" if d else "",
                    d.health_percent if d else "",
                    d.to_hit_chance if d else "",
                    f"0x{d.flags:02X}" if d else "",
                    "|".join(d.flag_names) if d else "",
                    f"0x{d.actor_value_form_id:08X}" if d else "",
                    f"0x{d.on_cripple_art_object:08X}" if d else "",
                    f"0x{d.on_cripple_debris:08X}" if d else "",
                    f"0x{d.on_cripple_explosion:08X}" if d else "",
                    f"0x{d.on_cripple_impact_data:08X}" if d else "",
                    f"{d.on_cripple_debris_scale:.4f}" if d else "",
                    d.on_cripple_debris_count if d else "",
                    d.on_cripple_decal_count if d else "",
                    p.nam4,
                    p.enam,
                    p.fnam,
                    d.raw_hex if d else "",
                ]
            )
    return buf.getvalue().rstrip("\n")


def format_json(records: Sequence[BptdRecord]) -> str:
    payload = []
    for rec in records:
        item = asdict(rec)
        item["form_id_hex"] = f"0x{rec.form_id:08X}"
        payload.append(item)
    return json.dumps(payload, indent=2)


def _parse_node_type_pair(spec: str) -> Tuple[str, int]:
    if "=" not in spec:
        raise ValueError(f"expected <node>=<type>, got {spec!r}")
    node, tspec = spec.split("=", 1)
    node = node.strip()
    if not node:
        raise ValueError(f"empty node name in {spec!r}")
    return node, resolve_part_type(tspec)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Decode Starfield BPTD/BPD2 body-part records from an ESM/ESP plugin."
    )
    ap.add_argument("esm", help="Path to ESM/ESP plugin file")
    ap.add_argument("--form-id", action="append", default=[], help="Filter by FormID hex (repeatable)")
    ap.add_argument("--edid", action="append", default=[], help="Filter by EditorID (repeatable)")
    ap.add_argument(
        "--format", choices=("table", "tsv", "json"), default="table", help="Output format"
    )
    ap.add_argument(
        "--check-no-head-on-node",
        action="append",
        default=[],
        help="Fail if PartType=0x01 (Head1) is assigned to this BPNN/BPNT node (repeatable)",
    )
    ap.add_argument(
        "--require-part-type",
        action="append",
        default=[],
        help="Fail if matched BPTD lacks a part with this PartType (hex, int, or name; repeatable)",
    )
    ap.add_argument(
        "--require-node-part-type",
        action="append",
        default=[],
        help="Fail if matched BPTD lacks <node>=<type> assignment (repeatable)",
    )
    ap.add_argument(
        "--check-unique-part-types",
        action="store_true",
        help="Fail if any matched BPTD assigns the same PartType byte to more than one part",
    )
    ap.add_argument("--quiet", action="store_true", help="Suppress decoded output (validation only)")
    args = ap.parse_args(argv)

    records = read_bptd_records(args.esm)
    matched = filter_bptd_records(records, form_ids=args.form_id, edids=args.edid)

    if not args.quiet:
        if args.format == "table":
            print(format_table(matched))
        elif args.format == "tsv":
            print(format_tsv(matched))
        else:
            print(format_json(matched))

    has_checks = bool(
        args.check_no_head_on_node
        or args.require_part_type
        or args.require_node_part_type
        or args.check_unique_part_types
    )
    if has_checks:
        req_types = [resolve_part_type(s) for s in args.require_part_type]
        req_pairs = [_parse_node_type_pair(s) for s in args.require_node_part_type]
        errors = validate_bptd_records(
            matched,
            no_head_on_nodes=args.check_no_head_on_node,
            require_part_types=req_types,
            require_node_part_types=req_pairs,
            require_unique_part_types=args.check_unique_part_types,
        )
        if errors:
            for err in errors:
                print(f"VALIDATION FAIL: {err}", file=sys.stderr)
            return 1
        print(f"VALIDATION PASS: {len(matched)} BPTD record(s) verified", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
