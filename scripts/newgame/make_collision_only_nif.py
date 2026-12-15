"""Strip renderable geometry from a Starfield NIF while preserving Havok collision.

Stdlib-only converter and verifier for Starfield (Gamebryo 20.2.0.7, BS version >= 170)
NIF containers. Removes all visible geometry shapes (BSGeometry and legacy tri-shape
blocks), their shader/material/alpha/skin blocks, geometry-only extra data, and any
non-root child nodes that hold no collision, while preserving:
  - Root NiNode / BSFadeNode (and any collision-bearing descendant NiNodes),
  - BSXFlags and node-attached extra data (NiStringExtraData / NiIntegerExtraData),
  - bhkNPCollisionObject (with remapped target and data block indices),
  - bhkPhysicsSystem (100% byte-identical Havok physics payload).

All block indices, block type tables, string indices, max_string_len, and footer root
indices are compacted and rewritten cleanly with the exact Gamebryo File Format header.

Usage:
  make_collision_only_nif.py <input.nif> <output.nif>
  make_collision_only_nif.py --check <file.nif>
  make_collision_only_nif.py --inspect <file.nif> [--json]
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

NIF_MAGIC = b"Gamebryo File Format, Version 20.2.0.7\n"
NIF_VERSION = 0x14020007
MIN_STARFIELD_BS_VERSION = 170

NODE_BLOCK_TYPES = frozenset({"NiNode", "BSFadeNode"})
GEOMETRY_BLOCK_TYPES = frozenset({
    "BSGeometry",
    "BSTriShape",
    "BSSubIndexTriShape",
    "BSMeshLODTriShape",
    "BSDynamicTriShape",
    "BSLODTriShape",
    "NiTriShape",
    "NiTriStrips",
})
EXTRA_DATA_NAME_ONLY_TYPES = frozenset({
    "BSXFlags",
    "NiIntegerExtraData",
    "NiBooleanExtraData",
    "NiFloatExtraData",
    "NiBinaryExtraData",
})
EXTRA_DATA_STRING_VAL_TYPES = frozenset({"NiStringExtraData"})
COLLISION_OBJECT_TYPES = frozenset({"bhkNPCollisionObject"})
PHYSICS_SYSTEM_TYPES = frozenset({"bhkPhysicsSystem"})
ANIMATED_FORBIDDEN_TYPES = frozenset({
    "NiControllerManager",
    "BSBehaviorGraphExtraData",
})
ALLOWED_COLLISION_ONLY_TYPES = (
    NODE_BLOCK_TYPES
    | EXTRA_DATA_NAME_ONLY_TYPES
    | EXTRA_DATA_STRING_VAL_TYPES
    | COLLISION_OBJECT_TYPES
    | PHYSICS_SYSTEM_TYPES
)


class NifFormatError(ValueError):
    """Raised when input bytes are not a valid Starfield NIF with collision."""


@dataclass
class ParsedNif:
    endian: int
    user_version: int
    bs_version: int
    author: bytes
    unknown_int: int
    export_script: bytes
    sf_data: bytes
    block_types: List[str] = field(default_factory=list)
    block_type_index: List[int] = field(default_factory=list)
    strings: List[bytes] = field(default_factory=list)
    max_string_len: int = 0
    groups: List[int] = field(default_factory=list)
    blocks: List[bytes] = field(default_factory=list)
    footer: bytes = b""

    def type_of(self, idx: int) -> str:
        return self.block_types[self.block_type_index[idx]]


def _read_shortstring(buf: bytes, pos: int) -> Tuple[bytes, int]:
    if pos >= len(buf):
        raise NifFormatError("unexpected EOF reading shortstring length")
    ln = buf[pos]
    end = pos + 1 + ln
    if end > len(buf):
        raise NifFormatError("unexpected EOF reading shortstring bytes")
    return buf[pos + 1 : end], end


def _write_shortstring(val: bytes) -> bytes:
    if len(val) > 255:
        raise NifFormatError(f"shortstring exceeds 255 bytes ({len(val)})")
    return bytes([len(val)]) + val


def parse_starfield_nif(data: bytes) -> ParsedNif:
    """Parse a Starfield (BS >= 170) Gamebryo 20.2.0.7 NIF container."""
    if not data.startswith(NIF_MAGIC):
        raise NifFormatError("missing Gamebryo File Format 20.2.0.7 header")
    p = len(NIF_MAGIC)
    if p + 17 > len(data):
        raise NifFormatError("truncated NIF header")
    version, endian, user_version, nblocks, bs_version = struct.unpack_from("<IBIII", data, p)
    p += 17
    if version != NIF_VERSION:
        raise NifFormatError(f"unsupported NIF version 0x{version:08X}")
    if endian != 1:
        raise NifFormatError(f"unsupported NIF endianness {endian}")
    if bs_version < MIN_STARFIELD_BS_VERSION:
        raise NifFormatError(f"expected Starfield bs_version >= {MIN_STARFIELD_BS_VERSION}, got {bs_version}")

    author, p = _read_shortstring(data, p)
    if p + 4 > len(data):
        raise NifFormatError("truncated unknown_int in header")
    (unknown_int,) = struct.unpack_from("<I", data, p)
    p += 4
    export_script, p = _read_shortstring(data, p)
    sf_data, p = _read_shortstring(data, p)

    if p + 2 > len(data):
        raise NifFormatError("truncated block type count")
    (ntypes,) = struct.unpack_from("<H", data, p)
    p += 2
    block_types: List[str] = []
    for _ in range(ntypes):
        if p + 4 > len(data):
            raise NifFormatError("truncated block type length")
        (ln,) = struct.unpack_from("<I", data, p)
        p += 4
        if p + ln > len(data):
            raise NifFormatError("truncated block type string")
        block_types.append(data[p : p + ln].decode("ascii"))
        p += ln

    if p + 6 * nblocks > len(data):
        raise NifFormatError("truncated block type indices or sizes")
    block_type_index = list(struct.unpack_from(f"<{nblocks}H", data, p))
    p += 2 * nblocks
    block_sizes = struct.unpack_from(f"<{nblocks}I", data, p)
    p += 4 * nblocks

    for bi, ti in enumerate(block_type_index):
        if ti >= ntypes:
            raise NifFormatError(f"block {bi} type index {ti} out of range (ntypes={ntypes})")

    if p + 8 > len(data):
        raise NifFormatError("truncated string table header")
    nstr, max_string_len = struct.unpack_from("<II", data, p)
    p += 8
    strings: List[bytes] = []
    for _ in range(nstr):
        if p + 4 > len(data):
            raise NifFormatError("truncated string length")
        (ln,) = struct.unpack_from("<I", data, p)
        p += 4
        if p + ln > len(data):
            raise NifFormatError("truncated string payload")
        strings.append(data[p : p + ln])
        p += ln

    if p + 4 > len(data):
        raise NifFormatError("truncated group count")
    (ngroups,) = struct.unpack_from("<I", data, p)
    p += 4
    if p + 4 * ngroups > len(data):
        raise NifFormatError("truncated groups array")
    groups = list(struct.unpack_from(f"<{ngroups}I", data, p))
    p += 4 * ngroups

    blocks: List[bytes] = []
    for bi, sz in enumerate(block_sizes):
        if p + sz > len(data):
            raise NifFormatError(f"block {bi} size {sz} runs past EOF")
        blocks.append(data[p : p + sz])
        p += sz

    footer = data[p:]
    return ParsedNif(
        endian=endian,
        user_version=user_version,
        bs_version=bs_version,
        author=author,
        unknown_int=unknown_int,
        export_script=export_script,
        sf_data=sf_data,
        block_types=block_types,
        block_type_index=block_type_index,
        strings=strings,
        max_string_len=max_string_len,
        groups=groups,
        blocks=blocks,
        footer=footer,
    )


def serialize_starfield_nif(nf: ParsedNif) -> bytes:
    """Serialize a ParsedNif back to a Starfield Gamebryo 20.2.0.7 NIF."""
    if len(nf.blocks) != len(nf.block_type_index):
        raise NifFormatError("blocks and block_type_index length mismatch")
    max_len = max((len(s) for s in nf.strings), default=0)
    out = [
        NIF_MAGIC,
        struct.pack("<IBIII", NIF_VERSION, nf.endian, nf.user_version, len(nf.blocks), nf.bs_version),
        _write_shortstring(nf.author),
        struct.pack("<I", nf.unknown_int),
        _write_shortstring(nf.export_script),
        _write_shortstring(nf.sf_data),
        struct.pack("<H", len(nf.block_types)),
    ]
    for t in nf.block_types:
        tb = t.encode("ascii")
        out.append(struct.pack("<I", len(tb)) + tb)
    out.append(struct.pack(f"<{len(nf.blocks)}H", *nf.block_type_index))
    out.append(struct.pack(f"<{len(nf.blocks)}I", *(len(b) for b in nf.blocks)))
    out.append(struct.pack("<II", len(nf.strings), max_len))
    for s in nf.strings:
        out.append(struct.pack("<I", len(s)) + s)
    out.append(struct.pack("<I", len(nf.groups)))
    if nf.groups:
        out.append(struct.pack(f"<{len(nf.groups)}I", *nf.groups))
    out.extend(nf.blocks)
    out.append(nf.footer)
    return b"".join(out)


@dataclass
class _NiNodeView:
    name_idx: int
    extra_refs: List[int]
    controller: int
    flags: int
    transform_bytes: bytes
    collision_ref: int
    children: List[int]
    tail: bytes


def _parse_ninode(blk: bytes) -> _NiNodeView:
    if len(blk) < 8:
        raise NifFormatError("truncated NiNode header")
    name_idx, nextra = struct.unpack_from("<iI", blk, 0)
    p = 8
    if p + 4 * nextra + 8 + 52 + 8 > len(blk):
        raise NifFormatError("truncated NiNode body")
    extra_refs = list(struct.unpack_from(f"<{nextra}i", blk, p))
    p += 4 * nextra
    controller, flags = struct.unpack_from("<iI", blk, p)
    p += 8
    transform_bytes = blk[p : p + 52]
    p += 52
    collision_ref, nchildren = struct.unpack_from("<iI", blk, p)
    p += 8
    if p + 4 * nchildren > len(blk):
        raise NifFormatError("truncated NiNode children array")
    children = list(struct.unpack_from(f"<{nchildren}i", blk, p))
    p += 4 * nchildren
    tail = blk[p:]
    return _NiNodeView(name_idx, extra_refs, controller, flags, transform_bytes, collision_ref, children, tail)


def _build_ninode(view: _NiNodeView) -> bytes:
    parts = [
        struct.pack("<iI", view.name_idx, len(view.extra_refs)),
        struct.pack(f"<{len(view.extra_refs)}i", *view.extra_refs) if view.extra_refs else b"",
        struct.pack("<iI", view.controller, view.flags),
        view.transform_bytes,
        struct.pack("<iI", view.collision_ref, len(view.children)),
        struct.pack(f"<{len(view.children)}i", *view.children) if view.children else b"",
        view.tail,
    ]
    return b"".join(parts)


def _parse_bhk_collision_object(blk: bytes) -> Tuple[int, int, int, int, bytes]:
    if len(blk) < 14:
        raise NifFormatError(f"truncated bhkNPCollisionObject ({len(blk)} B)")
    target, flags, data_ref, body_id = struct.unpack_from("<iHiI", blk, 0)
    return target, flags, data_ref, body_id, blk[14:]


def _build_bhk_collision_object(target: int, flags: int, data_ref: int, body_id: int, tail: bytes) -> bytes:
    return struct.pack("<iHiI", target, flags, data_ref, body_id) + tail


def _validate_physics_block(blk: bytes, idx: int) -> Optional[str]:
    if len(blk) < 4:
        return f"bhkPhysicsSystem block {idx} truncated ({len(blk)} B)"
    (payload_sz,) = struct.unpack_from("<I", blk, 0)
    if payload_sz == 0:
        return f"bhkPhysicsSystem block {idx} has empty 0-byte Havok payload"
    if payload_sz + 4 != len(blk):
        return f"bhkPhysicsSystem block {idx} length prefix {payload_sz} + 4 != block size {len(blk)}"
    return None


def _parse_footer_roots(nf: ParsedNif) -> Tuple[List[int], bytes]:
    if len(nf.footer) < 4:
        return ([0] if nf.blocks else []), b""
    (count,) = struct.unpack_from("<I", nf.footer, 0)
    if count > 1024 or 4 + 4 * count > len(nf.footer):
        raise NifFormatError(f"invalid NIF footer root count {count}")
    roots = list(struct.unpack_from(f"<{count}i", nf.footer, 4))
    tail = nf.footer[4 + 4 * count :]
    valid_roots = [r for r in roots if 0 <= r < len(nf.blocks)]
    return valid_roots, tail


def strip_geometry_to_collision_only(data: bytes) -> bytes:
    """Return a valid Starfield NIF with all visible geometry stripped and collision preserved."""
    nf = parse_starfield_nif(data)
    if not nf.blocks:
        raise NifFormatError("NIF contains 0 blocks")

    for i in range(len(nf.blocks)):
        bt = nf.type_of(i)
        if bt in ANIMATED_FORBIDDEN_TYPES:
            raise NifFormatError(f"animated/controller NIF block {i} ({bt}) is not supported")

    roots, footer_tail = _parse_footer_roots(nf)
    if not roots:
        raise NifFormatError("NIF has no valid scene root")

    nblocks = len(nf.blocks)
    node_views: Dict[int, _NiNodeView] = {}
    for i in range(nblocks):
        if nf.type_of(i) in NODE_BLOCK_TYPES:
            node_views[i] = _parse_ninode(nf.blocks[i])

    # Determine which NiNodes carry collision directly or in any descendant.
    has_coll_memo: Dict[int, bool] = {}

    def subtree_has_collision(idx: int, visiting: Set[int]) -> bool:
        if idx in has_coll_memo:
            return has_coll_memo[idx]
        if idx in visiting or idx not in node_views:
            return False
        visiting.add(idx)
        nv = node_views[idx]
        found = False
        if 0 <= nv.collision_ref < nblocks and nf.type_of(nv.collision_ref) in COLLISION_OBJECT_TYPES:
            _tgt, _fl, data_ref, _bid, _tl = _parse_bhk_collision_object(nf.blocks[nv.collision_ref])
            if 0 <= data_ref < nblocks and nf.type_of(data_ref) in PHYSICS_SYSTEM_TYPES:
                found = True
        for ch in nv.children:
            if 0 <= ch < nblocks and ch in node_views and subtree_has_collision(ch, visiting):
                found = True
        visiting.remove(idx)
        has_coll_memo[idx] = found
        return found

    kept_set: Set[int] = set()
    kept_nodes: Set[int] = set()
    root_set = set(roots)

    def collect_node(idx: int) -> None:
        if idx in kept_nodes or idx not in node_views:
            return
        if idx not in root_set and not subtree_has_collision(idx, set()):
            return
        nv = node_views[idx]
        if nv.controller >= 0:
            ctrl_type = nf.type_of(nv.controller) if nv.controller < nblocks else "out-of-range"
            raise NifFormatError(
                f"kept {nf.type_of(idx)} block {idx} has attached controller {nv.controller} ({ctrl_type})"
            )
        if nv.tail:
            raise NifFormatError(
                f"kept {nf.type_of(idx)} block {idx} has unexpected trailing bytes ({len(nv.tail)} B)"
            )
        kept_nodes.add(idx)
        kept_set.add(idx)
        for ex in nv.extra_refs:
            if 0 <= ex < nblocks:
                et = nf.type_of(ex)
                if et in EXTRA_DATA_NAME_ONLY_TYPES or et in EXTRA_DATA_STRING_VAL_TYPES:
                    kept_set.add(ex)
        if 0 <= nv.collision_ref < nblocks and nf.type_of(nv.collision_ref) in COLLISION_OBJECT_TYPES:
            kept_set.add(nv.collision_ref)
            tgt, _fl, data_ref, _bid, _tl = _parse_bhk_collision_object(nf.blocks[nv.collision_ref])
            if tgt != idx:
                raise NifFormatError(
                    f"bhkNPCollisionObject block {nv.collision_ref} target {tgt} != owning node {idx}"
                )
            if 0 <= data_ref < nblocks and nf.type_of(data_ref) in PHYSICS_SYSTEM_TYPES:
                phys_err = _validate_physics_block(nf.blocks[data_ref], data_ref)
                if phys_err:
                    raise NifFormatError(phys_err)
                kept_set.add(data_ref)
        for ch in nv.children:
            if 0 <= ch < nblocks and ch in node_views and subtree_has_collision(ch, set()):
                collect_node(ch)

    for r in roots:
        if r not in node_views:
            raise NifFormatError(f"root block {r} is {nf.type_of(r)}, expected NiNode/BSFadeNode")
        collect_node(r)

    kept_ordered = sorted(kept_set)
    coll_count = sum(1 for i in kept_ordered if nf.type_of(i) in COLLISION_OBJECT_TYPES)
    phys_count = sum(1 for i in kept_ordered if nf.type_of(i) in PHYSICS_SYSTEM_TYPES)
    if coll_count == 0 or phys_count == 0:
        raise NifFormatError(
            f"input NIF lacks required Havok collision blocks (bhkNPCollisionObject={coll_count}, bhkPhysicsSystem={phys_count})"
        )

    block_remap: Dict[int, int] = {old: new for new, old in enumerate(kept_ordered)}

    # Collect referenced strings in original index order.
    used_str_indices: Set[int] = set()

    def mark_str(si: int) -> None:
        if 0 <= si < len(nf.strings):
            used_str_indices.add(si)

    for old_i in kept_ordered:
        bt = nf.type_of(old_i)
        blk = nf.blocks[old_i]
        if bt in NODE_BLOCK_TYPES:
            mark_str(node_views[old_i].name_idx)
        elif bt in EXTRA_DATA_NAME_ONLY_TYPES:
            if len(blk) >= 4:
                mark_str(struct.unpack_from("<i", blk, 0)[0])
        elif bt in EXTRA_DATA_STRING_VAL_TYPES:
            if len(blk) >= 8:
                n_i, v_i = struct.unpack_from("<ii", blk, 0)
                mark_str(n_i)
                mark_str(v_i)

    str_old_ordered = sorted(used_str_indices)
    str_remap: Dict[int, int] = {old: new for new, old in enumerate(str_old_ordered)}
    new_strings = [nf.strings[i] for i in str_old_ordered]

    def remap_str(si: int) -> int:
        if si < 0:
            return -1
        if si not in str_remap:
            raise NifFormatError(f"unmapped string index {si}")
        return str_remap[si]

    def remap_blk(bi: int) -> int:
        if bi < 0:
            return -1
        return block_remap.get(bi, -1)

    new_types: List[str] = []
    new_type_indices: List[int] = []
    new_blocks: List[bytes] = []

    for old_i in kept_ordered:
        bt = nf.type_of(old_i)
        blk = nf.blocks[old_i]
        if bt in NODE_BLOCK_TYPES:
            nv = node_views[old_i]
            new_nv = _NiNodeView(
                name_idx=remap_str(nv.name_idx),
                extra_refs=[block_remap[e] for e in nv.extra_refs if e in block_remap],
                controller=-1,
                flags=nv.flags,
                transform_bytes=nv.transform_bytes,
                collision_ref=remap_blk(nv.collision_ref),
                children=[block_remap[c] for c in nv.children if c in block_remap],
                tail=nv.tail,
            )
            rebuilt = _build_ninode(new_nv)
        elif bt in EXTRA_DATA_NAME_ONLY_TYPES:
            if len(blk) < 4:
                raise NifFormatError(f"truncated {bt} block {old_i}")
            old_ni = struct.unpack_from("<i", blk, 0)[0]
            rebuilt = struct.pack("<i", remap_str(old_ni)) + blk[4:]
        elif bt in EXTRA_DATA_STRING_VAL_TYPES:
            if len(blk) < 8:
                raise NifFormatError(f"truncated {bt} block {old_i}")
            old_ni, old_vi = struct.unpack_from("<ii", blk, 0)
            rebuilt = struct.pack("<ii", remap_str(old_ni), remap_str(old_vi)) + blk[8:]
        elif bt in COLLISION_OBJECT_TYPES:
            tgt, fl, data_ref, body_id, tail = _parse_bhk_collision_object(blk)
            new_tgt = remap_blk(tgt)
            new_data = remap_blk(data_ref)
            if new_tgt < 0 or new_data < 0:
                raise NifFormatError(f"bhkNPCollisionObject block {old_i} lost target or physics data")
            rebuilt = _build_bhk_collision_object(new_tgt, fl, new_data, body_id, tail)
        elif bt in PHYSICS_SYSTEM_TYPES:
            phys_err = _validate_physics_block(blk, old_i)
            if phys_err:
                raise NifFormatError(phys_err)
            rebuilt = blk
        else:
            raise NifFormatError(f"unexpected kept block type {bt}")

        if bt not in new_types:
            new_types.append(bt)
        new_type_indices.append(new_types.index(bt))
        new_blocks.append(rebuilt)

    new_roots = [block_remap[r] for r in roots if r in block_remap]
    new_footer = struct.pack("<I", len(new_roots)) + struct.pack(f"<{len(new_roots)}i", *new_roots) + footer_tail

    out_nif = ParsedNif(
        endian=nf.endian,
        user_version=nf.user_version,
        bs_version=nf.bs_version,
        author=nf.author,
        unknown_int=nf.unknown_int,
        export_script=nf.export_script,
        sf_data=nf.sf_data,
        block_types=new_types,
        block_type_index=new_type_indices,
        strings=new_strings,
        max_string_len=max((len(s) for s in new_strings), default=0),
        groups=list(nf.groups),
        blocks=new_blocks,
        footer=new_footer,
    )
    post_errs = validate_collision_only_nif(out_nif)
    if post_errs:
        raise NifFormatError(f"post-strip validation failed: {'; '.join(post_errs)}")
    return serialize_starfield_nif(out_nif)


def validate_collision_only_nif(nf: ParsedNif) -> List[str]:
    """Validate full structural invariants of a collision-only Starfield NIF."""
    errs: List[str] = []
    nblocks = len(nf.blocks)
    nstr = len(nf.strings)
    if nblocks == 0:
        return ["NIF contains 0 blocks"]

    want_max_str = max((len(s) for s in nf.strings), default=0)
    if nf.max_string_len != want_max_str:
        errs.append(f"header max_string_len {nf.max_string_len} != actual {want_max_str}")

    try:
        roots, _ = _parse_footer_roots(nf)
    except NifFormatError as exc:
        return [str(exc)]
    if not roots:
        errs.append("NIF has no valid scene root in footer")

    coll_count = 0
    phys_count = 0
    for i in range(nblocks):
        bt = nf.type_of(i)
        if bt in GEOMETRY_BLOCK_TYPES:
            errs.append(f"block {i} is visible geometry ({bt})")
        elif bt not in ALLOWED_COLLISION_ONLY_TYPES:
            errs.append(f"block {i} has disallowed non-collision type ({bt})")
        if bt in COLLISION_OBJECT_TYPES:
            coll_count += 1
        elif bt in PHYSICS_SYSTEM_TYPES:
            phys_count += 1

    if coll_count == 0 or phys_count == 0:
        errs.append(f"missing Havok collision blocks (bhkNPCollisionObject={coll_count}, bhkPhysicsSystem={phys_count})")

    def check_str_idx(si: int, label: str) -> None:
        if si < -1 or si >= nstr:
            errs.append(f"{label} string index {si} out of range (-1..{nstr - 1})")

    reachable: Set[int] = set()
    active_path: Set[int] = set()

    def walk_node(idx: int) -> None:
        if idx in active_path:
            errs.append(f"cycle detected at node block {idx}")
            return
        if idx in reachable:
            return
        bt = nf.type_of(idx)
        if bt not in NODE_BLOCK_TYPES:
            errs.append(f"expected NiNode/BSFadeNode at block {idx}, got {bt}")
            return
        reachable.add(idx)
        active_path.add(idx)
        try:
            nv = _parse_ninode(nf.blocks[idx])
        except NifFormatError as exc:
            errs.append(f"block {idx}: {exc}")
            active_path.remove(idx)
            return
        check_str_idx(nv.name_idx, f"{bt}[{idx}].name")
        if nv.controller != -1:
            errs.append(f"{bt}[{idx}] has non-empty controller ref {nv.controller}")
        if nv.tail:
            errs.append(f"{bt}[{idx}] has unexpected trailing bytes ({len(nv.tail)} B)")
        for ex in nv.extra_refs:
            if not (0 <= ex < nblocks):
                errs.append(f"{bt}[{idx}] extra_ref {ex} out of bounds")
                continue
            et = nf.type_of(ex)
            if et in EXTRA_DATA_NAME_ONLY_TYPES:
                reachable.add(ex)
                if len(nf.blocks[ex]) < 4:
                    errs.append(f"{et}[{ex}] truncated ({len(nf.blocks[ex])} B)")
                else:
                    check_str_idx(struct.unpack_from("<i", nf.blocks[ex], 0)[0], f"{et}[{ex}].name")
            elif et in EXTRA_DATA_STRING_VAL_TYPES:
                reachable.add(ex)
                if len(nf.blocks[ex]) < 8:
                    errs.append(f"{et}[{ex}] truncated ({len(nf.blocks[ex])} B)")
                else:
                    n_i, v_i = struct.unpack_from("<ii", nf.blocks[ex], 0)
                    check_str_idx(n_i, f"{et}[{ex}].name")
                    check_str_idx(v_i, f"{et}[{ex}].value")
            else:
                errs.append(f"{bt}[{idx}] extra_ref {ex} has disallowed type {et}")
        if nv.collision_ref != -1:
            if not (0 <= nv.collision_ref < nblocks):
                errs.append(f"{bt}[{idx}] collision_ref {nv.collision_ref} out of bounds")
            elif nf.type_of(nv.collision_ref) not in COLLISION_OBJECT_TYPES:
                errs.append(f"{bt}[{idx}] collision_ref {nv.collision_ref} is {nf.type_of(nv.collision_ref)}, expected bhkNPCollisionObject")
            else:
                reachable.add(nv.collision_ref)
                try:
                    tgt, _fl, data_ref, _bid, _tl = _parse_bhk_collision_object(nf.blocks[nv.collision_ref])
                except NifFormatError as exc:
                    errs.append(f"bhkNPCollisionObject[{nv.collision_ref}]: {exc}")
                else:
                    if tgt != idx:
                        errs.append(f"bhkNPCollisionObject[{nv.collision_ref}] target {tgt} != owning node {idx}")
                    if not (0 <= data_ref < nblocks):
                        errs.append(f"bhkNPCollisionObject[{nv.collision_ref}] data_ref {data_ref} out of bounds")
                    elif nf.type_of(data_ref) not in PHYSICS_SYSTEM_TYPES:
                        errs.append(f"bhkNPCollisionObject[{nv.collision_ref}] data_ref {data_ref} is {nf.type_of(data_ref)}, expected bhkPhysicsSystem")
                    else:
                        reachable.add(data_ref)
                        phys_err = _validate_physics_block(nf.blocks[data_ref], data_ref)
                        if phys_err:
                            errs.append(phys_err)
        for ch in nv.children:
            if not (0 <= ch < nblocks):
                errs.append(f"{bt}[{idx}] child ref {ch} out of bounds")
            else:
                walk_node(ch)
        active_path.remove(idx)

    for r in roots:
        walk_node(r)

    orphans = [i for i in range(nblocks) if i not in reachable]
    if orphans:
        errs.append(f"orphaned/unreachable block(s): {[(i, nf.type_of(i)) for i in orphans]}")
    return errs


def inspect_nif(data: bytes) -> dict:
    """Return a structured summary of a Starfield NIF for verification."""
    nf = parse_starfield_nif(data)
    type_counts: Dict[str, int] = {}
    physics_sizes: List[int] = []
    for i in range(len(nf.blocks)):
        bt = nf.type_of(i)
        type_counts[bt] = type_counts.get(bt, 0) + 1
        if bt in PHYSICS_SYSTEM_TYPES:
            physics_sizes.append(len(nf.blocks[i]))
    roots, _ = _parse_footer_roots(nf)
    geom_count = sum(type_counts.get(t, 0) for t in GEOMETRY_BLOCK_TYPES)
    coll_count = sum(type_counts.get(t, 0) for t in COLLISION_OBJECT_TYPES)
    phys_count = sum(type_counts.get(t, 0) for t in PHYSICS_SYSTEM_TYPES)
    validation_errors = validate_collision_only_nif(nf)
    return {
        "size": len(data),
        "bs_version": nf.bs_version,
        "block_count": len(nf.blocks),
        "block_types": list(nf.block_types),
        "type_counts": type_counts,
        "string_count": len(nf.strings),
        "strings": [s.decode("latin-1") for s in nf.strings],
        "roots": roots,
        "geometry_blocks": geom_count,
        "collision_objects": coll_count,
        "physics_systems": phys_count,
        "physics_block_sizes": physics_sizes,
        "validation_errors": validation_errors,
        "is_collision_only": (len(validation_errors) == 0),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Strip visible geometry from a Starfield NIF, keeping collision.")
    ap.add_argument("input", type=Path, help="Input Starfield .nif path")
    ap.add_argument("output", type=Path, nargs="?", help="Output collision-only .nif path")
    ap.add_argument("--check", action="store_true", help="Verify input is a valid collision-only NIF (exit 0/1)")
    ap.add_argument("--inspect", action="store_true", help="Print NIF block summary")
    ap.add_argument("--json", action="store_true", help="Format output as JSON")
    args = ap.parse_args(argv)

    raw = args.input.read_bytes()
    if args.check:
        try:
            info = inspect_nif(raw)
        except NifFormatError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(info, indent=2))
        if not info["is_collision_only"]:
            detail = "; ".join(info["validation_errors"])
            print(
                f"FAIL: not a valid collision-only NIF (geometry_blocks={info['geometry_blocks']}, "
                f"collision_objects={info['collision_objects']}, physics_systems={info['physics_systems']}): {detail}",
                file=sys.stderr,
            )
            return 1
        if not args.json:
            print(
                f"PASS: collision-only NIF ({info['block_count']} blocks, 0 geometry, "
                f"{info['physics_systems']} bhkPhysicsSystem {info['physics_block_sizes']} B)"
            )
        return 0

    if args.inspect:
        info = inspect_nif(raw)
        print(json.dumps(info, indent=2) if args.json else info)
        return 0

    if args.output is None:
        ap.error("output path is required unless --check or --inspect is specified")

    stripped = strip_geometry_to_collision_only(raw)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(stripped)
    info = inspect_nif(stripped)
    if args.json:
        print(json.dumps(info, indent=2))
    else:
        print(
            f"wrote {args.output} ({len(stripped)} B, {info['block_count']} blocks, "
            f"0 geometry, {info['physics_systems']} bhkPhysicsSystem {info['physics_block_sizes']} B)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
