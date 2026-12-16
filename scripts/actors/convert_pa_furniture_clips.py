"""Convert Havok furniture rig and animation clips (.hkx) to Starfield (.rig / .af / .afx), optionally packing GNRL v2 BA2.

Spec-driven offline converter: accepts all archive paths, rig/clip specs, and output folders on the CLI so no
game-specific values, FormIDs, or local owner paths live in source control.

Supported clip kinds in the JSON spec:
  - frame:    direct conversion onto the converted custom furniture skeleton (.rig) via hkanim + actor_anim
  - human_3p: 3rd-person human retarget via fo4sf.human_retarget (optional --retarget-src) + actor_anim
  - human_1p: 1st-person human retarget via fo4sf.fp_retarget (optional --retarget-src) + actor_anim

Optional per-clip / per-rig spec controls:
  - afx_flags:       list of .afx <flag> strings (passed to actor_anim.afx(flags=...))
  - afx_rampout:     optional non-negative integer <rampout> (passed to actor_anim.afx(rampout=...))
  - root_scale_mode: 'body_k' (default retargeter hip-height ratio k) or 'frame_1_to_70' (rescale human_3p Root
                     translation by 1.0 / rt.k BEFORE root_cancel_bones so root travel matches 1/70 frame scale)
  - pack_ba2:        boolean (default true; set false or pass --no-ba2 to emit loose files only, zero .ba2 archive)
  - loose_subdir:    output subdirectory for loose files (defaults to 'loose' when pack_ba2 is false, else 'clips')

Does not shorten or alter clip frame counts. Any clip that fails conversion is recorded in unconverted-clips.json
rather than silently dropped or modified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SRC_DIR = REPO / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import fo4sf  # noqa: E402
from fo4sf import actor_anim as aa  # noqa: E402
from fo4sf import handy_race as hr  # noqa: E402
from fo4sf import hkanim  # noqa: E402
from fo4sf.ba2 import Ba2  # noqa: E402

HAVOK_TO_METRES = 1.0 / 70.0
FPS = 30.0
BA2_ALIGN = 0xBAADF00D
BA2_GNRL_FLAGS = 0x00100100
ROOT_SCALE_MODES = ("body_k", "frame_1_to_70")


class ConvertError(ValueError):
    """Raised when spec inputs or archive verification fail."""


def norm_rel(path: str) -> str:
    return path.replace("/", "\\").lstrip("\\").lower()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def yaw_quat(yaw: float) -> Tuple[float, float, float, float]:
    return (0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0))


def rescale_root_translations(
    frames: Sequence[Sequence[Tuple[Tuple[float, float, float], Tuple[float, float, float, float]]]],
    factor: float,
) -> List[List[Tuple[Tuple[float, float, float], Tuple[float, float, float, float]]]]:
    """Return a copy of per-frame bone poses with Root bone (index 0) translation multiplied by `factor`."""
    scale = float(factor)
    if not math.isfinite(scale) or scale <= 0.0:
        raise ConvertError(f"invalid root translation scale factor: {factor!r}")
    out: List[List[Tuple[Tuple[float, float, float], Tuple[float, float, float, float]]]] = []
    for fr in frames:
        if not fr:
            raise ConvertError("empty frame pose list")
        row = list(fr)
        rt_t, rt_q = row[0]
        row[0] = ((float(rt_t[0]) * scale, float(rt_t[1]) * scale, float(rt_t[2]) * scale), rt_q)
        out.append(row)
    return out


def split_annotation_event(text: str) -> Tuple[str, str]:
    """Split a dotted Havok annotation into Starfield .afx (name, payload) pair."""
    if "." in text:
        name, payload = text.split(".", 1)
        return name, payload
    return text, ""


def annotations_to_afx_events(
    annotations: Sequence[Tuple[str, Sequence[Tuple[float, str]]]],
    num_frames: int,
    fps: float = FPS,
) -> List[Tuple[int, str, str]]:
    """Convert decoded hkanim annotations into clamped Starfield .afx (frame, name, payload) tuples."""
    last = max(0, int(num_frames) - 1)
    events: List[Tuple[int, str, str]] = []
    for _track_name, items in annotations:
        for time_s, text in items:
            frame = min(last, max(0, int(round(float(time_s) * fps))))
            name, payload = split_annotation_event(str(text))
            events.append((frame, name, payload))
    events.sort(key=lambda item: (item[0], item[1], item[2]))
    return events


def hkx_events_to_afx_events(
    raw_events: Sequence[Tuple[float, str]],
    num_frames: int,
    fps: float = FPS,
) -> List[Tuple[int, str, str]]:
    """Convert flat [(time_s, text)] event list into clamped Starfield .afx (frame, name, payload) tuples."""
    last = max(0, int(num_frames) - 1)
    events: List[Tuple[int, str, str]] = []
    for time_s, text in raw_events:
        frame = min(last, max(0, int(round(float(time_s) * fps))))
        name, payload = split_annotation_event(str(text))
        events.append((frame, name, payload))
    events.sort(key=lambda item: (item[0], item[1], item[2]))
    return events


def skeleton_to_rig_bones(
    skel: hkanim.Skeleton,
    unit: float = HAVOK_TO_METRES,
    keys: Optional[Dict[str, int]] = None,
) -> List[Dict[str, Any]]:
    """Convert an hkanim.Skeleton to actor_anim.validate_bones input format (metres, unit scale)."""
    key_map = keys or {}
    bones: List[Dict[str, Any]] = []
    for _idx, (name, parent, (t, q, _s)) in enumerate(zip(skel.bones, skel.parents, skel.reference_pose)):
        bones.append(
            {
                "name": name,
                "parent": int(parent),
                "translation": tuple(float(c) * unit for c in t),
                "rotation": aa.q_norm(q),
                "scale": 1.0,
                "mirror": -1,
                "key": key_map.get(name),
            }
        )
    return aa.validate_bones(bones)


def _ba2_entry_keys(rel: str) -> Tuple[int, bytes, int]:
    norm = rel.replace("/", "\\").lstrip("\\")
    stem = Path(norm).stem.lower().encode("ascii")
    ext = Path(norm).suffix.lstrip(".").lower().encode("ascii")[:4].ljust(4, b"\0")
    folder = os.path.dirname(norm).lower().encode("ascii")
    return hr.bs_crc32(stem), ext, hr.bs_crc32(folder)


def verify_ba2_entry_hashes(path: Path) -> int:
    """Verify every BTDX GNRL entry name/extension/folder hash and uncompressed storage."""
    raw = Path(path).read_bytes()
    if len(raw) < 24:
        raise ConvertError(f"{path}: truncated BA2 header")
    magic, version, kind, count, name_off = struct.unpack_from("<4sI4sIQ", raw, 0)
    extra = {1: 0, 2: 8, 3: 12, 7: 0, 8: 0}.get(version)
    if magic != b"BTDX" or kind != b"GNRL" or extra is None:
        raise ConvertError(f"{path}: unsupported BA2 header ({magic!r} v{version} {kind!r})")
    pos = name_off
    names: List[str] = []
    for _ in range(count):
        (slen,) = struct.unpack_from("<H", raw, pos)
        names.append(raw[pos + 2 : pos + 2 + slen].decode("utf-8"))
        pos += 2 + slen
    entry_pos = 24 + extra
    for idx, rel in enumerate(names):
        nh, ext, dh, _fl, _off, packed, _unpacked, _al = struct.unpack_from("<I4sIIQIII", raw, entry_pos)
        entry_pos += 36
        if packed != 0:
            raise ConvertError(f"{path}: entry {rel} is compressed (expected uncompressed)")
        if (nh, ext, dh) != _ba2_entry_keys(rel):
            raise ConvertError(f"{path}: entry {idx} ({rel}) hash mismatch")
    return count


def pack_gnrl_ba2_v2(files: Sequence[Tuple[str, bytes]], out_path: Path) -> Dict[str, Any]:
    """Write an uncompressed Starfield BTDX v2 GNRL archive in pure Python and verify readback."""
    if not files:
        raise ConvertError("cannot pack an empty archive")
    ordered = sorted(
        ((rel.replace("/", "\\").lstrip("\\"), raw) for rel, raw in files),
        key=lambda kv: kv[0].lower(),
    )
    seen: set[str] = set()
    for rel, _raw in ordered:
        key = rel.lower()
        if key in seen:
            raise ConvertError(f"duplicate BA2 entry path: {rel}")
        seen.add(key)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cur = 32 + 36 * len(ordered)
    entries = []
    for rel, raw in ordered:
        nh, ext, dh = _ba2_entry_keys(rel)
        entries.append((nh, ext, dh, BA2_GNRL_FLAGS, cur, 0, len(raw), BA2_ALIGN))
        cur += len(raw)
    with out_path.open("wb") as fh:
        fh.write(struct.pack("<4sI4sIQII", b"BTDX", 2, b"GNRL", len(ordered), cur, 1, 0))
        for ent in entries:
            fh.write(struct.pack("<I4sIIQIII", *ent))
        for _rel, raw in ordered:
            fh.write(raw)
        for rel, _raw in ordered:
            nb = rel.encode("utf-8")
            fh.write(struct.pack("<H", len(nb)) + nb)
    verified_count = verify_ba2_entry_hashes(out_path)
    arc = Ba2(str(out_path))
    if len(arc.entries) != len(ordered):
        raise ConvertError(f"{out_path.name}: {len(arc.entries)} entries != {len(ordered)}")
    for rel, raw in ordered:
        if arc.read(rel) != raw:
            raise ConvertError(f"{out_path.name}: payload mismatch on readback for {rel}")
    return {
        "file": out_path.name,
        "entries": verified_count,
        "size_bytes": out_path.stat().st_size,
        "sha256": sha256_file(out_path),
    }


def write_pack_paths_tsv(
    files: Sequence[Tuple[str, bytes]],
    out_path: Path,
    private_banner: str = "",
) -> int:
    """Write a sorted TSV manifest (archive_path, bytes, sha256) for loose files to be folded into a target BA2."""
    ordered = sorted(
        ((rel.replace("/", "\\").lstrip("\\"), raw) for rel, raw in files),
        key=lambda kv: kv[0].lower(),
    )
    seen: set[str] = set()
    lines: List[str] = []
    if private_banner:
        lines.append(f"# {private_banner}")
    lines.append("archive_path\tbytes\tsha256")
    for rel, raw in ordered:
        key = rel.lower()
        if key in seen:
            raise ConvertError(f"duplicate loose pack path: {rel}")
        seen.add(key)
        lines.append(f"{rel}\t{len(raw)}\t{sha256_bytes(raw)}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return len(ordered)


def _load_retarget_modules(retarget_src: Optional[str]):
    """Load human_retarget and fp_retarget from repo src or an explicit read-only worktree src."""
    if retarget_src:
        pkg_dir = str(Path(retarget_src).resolve() / "fo4sf")
        if pkg_dir not in fo4sf.__path__:
            fo4sf.__path__.append(pkg_dir)
    from fo4sf import fp_retarget as fpr  # noqa: E402
    from fo4sf import human_retarget as hrt  # noqa: E402

    return hrt, fpr


def _convert_frame_clip(
    cal: aa.Calumi,
    fo4a: Ba2,
    frame_skel: hkanim.Skeleton,
    rig_bones: List[Dict[str, Any]],
    rig_path: Path,
    entry: Dict[str, Any],
    clips_root: Path,
    precision: str,
) -> Dict[str, Any]:
    raw = fo4a.read(entry["source_hkx"])
    hf = hkanim.load(raw)
    if not hf.animations:
        raise ConvertError(f"{entry['source_hkx']}: contains no animations")
    an = hf.animations[0]
    bd = hf.bindings[0] if hf.bindings else None
    if bd is not None and bd.blend_hint != 0:
        raise ConvertError(f"{entry['source_hkx']}: unsupported blend_hint {bd.blend_hint_name}")
    if abs(an.fps - FPS) > 1e-3:
        raise ConvertError(f"{entry['source_hkx']}: unsupported fps {an.fps}")

    mapping = bd.transform_track_to_bone if (bd and bd.transform_track_to_bone) else list(range(an.num_transform_tracks))
    poses: Dict[str, List[Tuple[Tuple[float, float, float], Tuple[float, float, float, float]]]] = {}
    for track_idx, bone_idx in enumerate(mapping):
        if 0 <= bone_idx < len(frame_skel.bones):
            bname = frame_skel.bones[bone_idx]
            poses[bname] = [
                (tuple(c * HAVOK_TO_METRES for c in t), aa.q_norm(q))
                for t, q, _s in an.tracks[track_idx]
            ]

    rf = an.reference_frame
    src_root_end_m = (0.0, 0.0, 0.0)
    if rf is not None and len(rf.samples) == an.num_frames:
        has_rm = any(abs(v) > 1e-6 for s in rf.samples for v in s)
        if has_rm:
            poses[frame_skel.bones[0]] = [
                ((x * HAVOK_TO_METRES, y * HAVOK_TO_METRES, z * HAVOK_TO_METRES), yaw_quat(w))
                for x, y, z, w in rf.samples
            ]
            src_root_end_m = tuple(float(c) * HAVOK_TO_METRES for c in rf.samples[-1][:3])

    blocks = aa.build_blocks(rig_bones, poses, an.num_frames, keys_are="local")
    af_path = clips_root / Path(*entry["target_af"].replace("/", "\\").split("\\"))
    afx_path = clips_root / Path(*entry["target_afx"].replace("/", "\\").split("\\"))
    af_path.parent.mkdir(parents=True, exist_ok=True)

    stem = Path(entry["filename"]).stem
    cal.write_clip(rig_bones, blocks, an.num_frames, af_path, name=stem.lower(), precision=precision)
    events = annotations_to_afx_events(an.annotations, an.num_frames, FPS)
    afx_flags = entry.get("afx_flags", ())
    afx_rampout = entry.get("afx_rampout", None)
    afx_bytes = aa.afx(
        entry["tag"],
        entry["filename"],
        is_state=int(entry["is_state"]),
        events=events,
        flags=afx_flags,
        rampout=afx_rampout,
    )
    afx_path.write_bytes(afx_bytes)
    parsed_afx = aa.parse_afx(afx_bytes)

    hdr = aa.read_af_header(af_path.read_bytes())
    rc = cal.read_clip(str(rig_path), str(af_path))
    if rc["frame_count"] != an.num_frames or hdr["frames"] != an.num_frames or hdr["bones"] != len(rig_bones):
        raise ConvertError(f"{entry['source_hkx']}: readback mismatch rc={rc['frame_count']} hdr={hdr}")
    cmp = aa.compare_clips(rig_bones, blocks, rc["blocks"], an.num_frames)
    src_events = [(round(t, 4), txt) for _n, lst in an.annotations for t, txt in lst]
    gap_cm = math.dist(hdr["root_translation"], src_root_end_m) * 100.0
    return {
        "id": entry["id"],
        "kind": "frame",
        "source_hkx": entry["source_hkx"],
        "target_af": entry["target_af"],
        "target_afx": entry["target_afx"],
        "source_frames": an.num_frames,
        "source_duration_s": round(an.duration, 6),
        "source_fps": round(an.fps, 4),
        "source_tracks": an.num_transform_tracks,
        "af_frames": rc["frame_count"],
        "af_duration_s": round((rc["frame_count"] - 1) / FPS, 6),
        "af_header_bones": hdr["bones"],
        "af_bytes": af_path.stat().st_size,
        "afx_bytes": len(afx_bytes),
        "af_sha256": sha256_file(af_path),
        "afx_sha256": sha256_bytes(afx_bytes),
        "afx_flags": parsed_afx["flags"],
        "afx_rampout": parsed_afx["rampout"],
        "blocks": len(blocks),
        "frame_unit_scale": round(HAVOK_TO_METRES, 10),
        "fo4_root_end_1_to_70_m": [round(x, 6) for x in src_root_end_m],
        "root_end_m": [round(float(x), 6) for x in hdr["root_translation"]],
        "root_travel_gap_cm": round(gap_cm, 5),
        "source_events": src_events,
        "afx_events": events,
        "readback_max_trans_mm": round(cmp["max_translation"] * 1000.0, 4),
        "readback_max_rot_deg": round(math.degrees(cmp["max_rotation"]), 4),
    }


def _convert_human_3p_clip(
    cal: aa.Calumi,
    hrt: Any,
    fo4a: Ba2,
    fo4_skel: Any,
    sf_bones: List[Dict[str, Any]],
    sf_cbones: List[Dict[str, Any]],
    sf_skel: Any,
    sf_rig_path: Path,
    sf_precision: str,
    rt: Any,
    extras: Dict[str, Any],
    root_cancel_bones: Sequence[str],
    default_root_scale_mode: str,
    entry: Dict[str, Any],
    clips_root: Path,
) -> Dict[str, Any]:
    root_scale_mode = str(entry.get("root_scale_mode") or default_root_scale_mode)
    if root_scale_mode not in ROOT_SCALE_MODES:
        raise ConvertError(f"{entry['source_hkx']}: unknown root_scale_mode {root_scale_mode!r}")

    raw = fo4a.read(entry["source_hkx"])
    hf = hkanim.load(raw)
    an = hf.animations[0]
    clip = hrt.decode_fo4_clip(raw, fo4_skel)
    rt.ik_miss = []
    frames = hrt.retarget_clip(rt, clip, extras=extras, world_rot={"DirectAt": hrt.IDENTITY})

    if root_scale_mode == "frame_1_to_70":
        frames = rescale_root_translations(frames, 1.0 / rt.k)

    six = sf_skel.index()
    for bname in root_cancel_bones:
        if bname in six:
            idx = six[bname]
            for fr in frames:
                rt_v, rq_v = fr[0]
                inv = aa.q_conj(rq_v)
                fr[idx] = (aa.q_rotate(inv, tuple(-x for x in rt_v)), inv)
    frames = hrt.attach_to(frames, sf_skel, "R_HandIk", "R_Wrist")
    frames = hrt.attach_to(frames, sf_skel, "L_HandIk", "L_Wrist")

    blocks = hrt.blocks_for(sf_bones, frames, clip.n)
    af_path = clips_root / Path(*entry["target_af"].replace("/", "\\").split("\\"))
    afx_path = clips_root / Path(*entry["target_afx"].replace("/", "\\").split("\\"))
    af_path.parent.mkdir(parents=True, exist_ok=True)

    stem = Path(entry["filename"]).stem
    cal.write_clip(sf_cbones, blocks, clip.n, af_path, name=stem.lower(), precision=sf_precision)
    events = hkx_events_to_afx_events(clip.events, clip.n, FPS)
    afx_flags = entry.get("afx_flags", ())
    afx_rampout = entry.get("afx_rampout", None)
    afx_bytes = aa.afx(
        entry["tag"],
        entry["filename"],
        is_state=int(entry["is_state"]),
        events=events,
        flags=afx_flags,
        rampout=afx_rampout,
    )
    afx_path.write_bytes(afx_bytes)
    parsed_afx = aa.parse_afx(afx_bytes)

    hdr = aa.read_af_header(af_path.read_bytes())
    rc = cal.read_clip(str(sf_rig_path), str(af_path))
    if rc["frame_count"] != clip.n or hdr["frames"] != clip.n or hdr["bones"] != len(sf_cbones):
        raise ConvertError(f"{entry['source_hkx']}: readback mismatch rc={rc['frame_count']} hdr={hdr}")
    got = hrt.local_from_offsets(rc["rig"]["bones"], rc["blocks"], rc["frame_count"])
    rb_err = hrt.readback_error(sf_cbones, [fr[: len(sf_cbones)] for fr in frames], [fr[: len(sf_cbones)] for fr in got])
    fk_metrics = hrt.compare(rt, clip, got)
    src_root_end_m = tuple(float(c) for c in clip.root[-1][:3])
    gap_cm = math.dist(hdr["root_translation"], src_root_end_m) * 100.0
    hip_z_delta_cm = (rt.sf_hips_rest[2] - rt.fo4_hips_rest[2]) * 100.0
    return {
        "id": entry["id"],
        "kind": "human_3p",
        "source_hkx": entry["source_hkx"],
        "target_af": entry["target_af"],
        "target_afx": entry["target_afx"],
        "source_frames": an.num_frames,
        "source_duration_s": round(an.duration, 6),
        "source_fps": round(an.fps, 4),
        "source_tracks": an.num_transform_tracks,
        "af_frames": rc["frame_count"],
        "af_duration_s": round((rc["frame_count"] - 1) / FPS, 6),
        "af_header_bones": hdr["bones"],
        "af_bytes": af_path.stat().st_size,
        "afx_bytes": len(afx_bytes),
        "af_sha256": sha256_file(af_path),
        "afx_sha256": sha256_bytes(afx_bytes),
        "afx_flags": parsed_afx["flags"],
        "afx_rampout": parsed_afx["rampout"],
        "blocks": len(blocks),
        "root_scale_mode": root_scale_mode,
        "retarget_k": round(rt.k, 10),
        "frame_unit_scale": round(HAVOK_TO_METRES, 10),
        "fo4_root_end_1_to_70_m": [round(x, 6) for x in src_root_end_m],
        "root_end_m": [round(float(x), 6) for x in hdr["root_translation"]],
        "root_travel_gap_cm": round(gap_cm, 5),
        "body_scale_rest_hip_z_delta_cm": round(hip_z_delta_cm, 4),
        "source_events": [(round(t, 4), txt) for t, txt in clip.events],
        "afx_events": events,
        "readback_vs_written": rb_err,
        "leg_ik_unreached_max_m": round(max(rt.ik_miss or [0.0]), 5),
        "fk_spine_dir_max_deg": fk_metrics.get("spine", {}).get("direction_deg", {}).get("max"),
        "fk_r_arm_dir_max_deg": fk_metrics.get("R_arm", {}).get("direction_deg", {}).get("max"),
        "fk_l_arm_dir_max_deg": fk_metrics.get("L_arm", {}).get("direction_deg", {}).get("max"),
    }


def _convert_human_1p_clip(
    cal: aa.Calumi,
    hrt: Any,
    fpr: Any,
    fo4a: Ba2,
    fo4_skel: Any,
    sf_bones: List[Dict[str, Any]],
    sf_cbones: List[Dict[str, Any]],
    sf_skel: Any,
    sf_rig_path: Path,
    sf_precision: str,
    base_pose: Dict[str, Any],
    entry: Dict[str, Any],
    clips_root: Path,
) -> Dict[str, Any]:
    raw = fo4a.read(entry["source_hkx"])
    hf = hkanim.load(raw)
    an = hf.animations[0]
    clip = hrt.decode_fo4_clip(raw, fo4_skel)
    rt = fpr.FirstPersonRetargeter(fo4_skel, sf_skel, base_pose).prepare()
    frames = rt.retarget(clip.frames)

    blocks = hrt.blocks_for(sf_bones, frames, clip.n)
    af_path = clips_root / Path(*entry["target_af"].replace("/", "\\").split("\\"))
    afx_path = clips_root / Path(*entry["target_afx"].replace("/", "\\").split("\\"))
    af_path.parent.mkdir(parents=True, exist_ok=True)

    stem = Path(entry["filename"]).stem
    cal.write_clip(sf_cbones, blocks, clip.n, af_path, name=stem.lower(), precision=sf_precision)
    events = hkx_events_to_afx_events(clip.events, clip.n, FPS)
    afx_flags = entry.get("afx_flags", ())
    afx_rampout = entry.get("afx_rampout", None)
    afx_bytes = aa.afx(
        entry["tag"],
        entry["filename"],
        is_state=int(entry["is_state"]),
        events=events,
        flags=afx_flags,
        rampout=afx_rampout,
    )
    afx_path.write_bytes(afx_bytes)
    parsed_afx = aa.parse_afx(afx_bytes)

    hdr = aa.read_af_header(af_path.read_bytes())
    rc = cal.read_clip(str(sf_rig_path), str(af_path))
    if rc["frame_count"] != clip.n or hdr["frames"] != clip.n or hdr["bones"] != len(sf_cbones):
        raise ConvertError(f"{entry['source_hkx']}: readback mismatch rc={rc['frame_count']} hdr={hdr}")
    got = hrt.local_from_offsets(rc["rig"]["bones"], rc["blocks"], rc["frame_count"])
    rb_err = hrt.readback_error(sf_cbones, [fr[: len(sf_cbones)] for fr in frames], [fr[: len(sf_cbones)] for fr in got])
    src_root_end_m = tuple(float(c) for c in clip.root[-1][:3])
    gap_cm = math.dist(hdr["root_translation"], src_root_end_m) * 100.0
    return {
        "id": entry["id"],
        "kind": "human_1p",
        "source_hkx": entry["source_hkx"],
        "target_af": entry["target_af"],
        "target_afx": entry["target_afx"],
        "source_frames": an.num_frames,
        "source_duration_s": round(an.duration, 6),
        "source_fps": round(an.fps, 4),
        "source_tracks": an.num_transform_tracks,
        "af_frames": rc["frame_count"],
        "af_duration_s": round((rc["frame_count"] - 1) / FPS, 6),
        "af_header_bones": hdr["bones"],
        "af_bytes": af_path.stat().st_size,
        "afx_bytes": len(afx_bytes),
        "af_sha256": sha256_file(af_path),
        "afx_sha256": sha256_bytes(afx_bytes),
        "afx_flags": parsed_afx["flags"],
        "afx_rampout": parsed_afx["rampout"],
        "blocks": len(blocks),
        "frame_unit_scale": round(HAVOK_TO_METRES, 10),
        "fo4_root_end_1_to_70_m": [round(x, 6) for x in src_root_end_m],
        "root_end_m": [round(float(x), 6) for x in hdr["root_translation"]],
        "root_travel_gap_cm": round(gap_cm, 5),
        "source_events": [(round(t, 4), txt) for t, txt in clip.events],
        "afx_events": events,
        "readback_vs_written": rb_err,
        "k_arm": round(rt.k_arm, 5),
        "k_height": round(rt.k_height, 5),
        "ik_unreached_max_m": round(max(rt.stats["ik_miss_m"] or [0.0]), 5),
    }


def convert_all(
    spec_path: Path,
    fo4_animations_ba2: Path,
    sf_animations_ba2: Path,
    out_dir: Path,
    retarget_src: Optional[str] = None,
    dll: Optional[str] = None,
    pack_ba2: Optional[bool] = None,
    loose_subdir: Optional[str] = None,
    pack_tsv_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run full conversion according to spec JSON, writing loose files, optional GNRL BA2, and conversion-report.json."""
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    private_banner = spec.get("_private", "")
    do_pack = bool(spec.get("pack_ba2", True)) if pack_ba2 is None else bool(pack_ba2)
    subdir_name = loose_subdir or spec.get("loose_subdir") or ("clips" if do_pack else "loose")
    out_dir = out_dir.resolve()
    clips_root = out_dir / subdir_name
    clips_root.mkdir(parents=True, exist_ok=True)

    cal = aa.Calumi(dll)
    fo4a = Ba2(str(fo4_animations_ba2))
    sfa = Ba2(str(sf_animations_ba2))

    # 1. Convert custom frame skeleton (.hkx -> .rig)
    fspec = spec["frame_rig"]
    frame_skel = hkanim.load(fo4a.read(fspec["source_hkx"])).skeletons[0]
    frame_rig_bones = skeleton_to_rig_bones(frame_skel, HAVOK_TO_METRES, fspec.get("keys"))
    frame_rig_path = clips_root / Path(*fspec["target_rig"].replace("/", "\\").split("\\"))
    cal.write_rig(
        frame_rig_bones,
        frame_rig_path,
        name=fspec.get("rig_name", "FO4SF_FurnitureRig"),
        precision=fspec.get("precision", "default"),
    )
    frame_rig_readback = cal.read_rig(str(frame_rig_path))
    rig_cmp = aa.compare_rigs(frame_rig_bones, frame_rig_readback["bones"])
    rig_report = {
        "source_hkx": fspec["source_hkx"],
        "target_rig": fspec["target_rig"],
        "bone_count": len(frame_rig_bones),
        "readback_bone_count": len(frame_rig_readback["bones"]),
        "precision": frame_rig_readback["precision"],
        "unit_scale": round(HAVOK_TO_METRES, 10),
        "rig_bytes": frame_rig_path.stat().st_size,
        "rig_sha256": sha256_file(frame_rig_path),
        "readback_max_trans_mm": round(rig_cmp["max_translation"] * 1000.0, 5),
        "readback_max_rot_deg": round(math.degrees(rig_cmp["max_rotation"]), 5),
    }

    converted: List[Dict[str, Any]] = []
    unconverted: List[Dict[str, Any]] = []
    out_files: List[Tuple[str, bytes]] = [(fspec["target_rig"], frame_rig_path.read_bytes())]

    need_retarget = any(c["kind"] in ("human_3p", "human_1p") for c in spec["clips"])
    hrt = fpr = None
    if need_retarget:
        hrt, fpr = _load_retarget_modules(retarget_src)

    with tempfile.TemporaryDirectory(prefix="pa_clips_work_") as tdir:
        work = Path(tdir)

        # Prepare 3rd-person human retargeter if needed
        h3_ctx = None
        if any(c["kind"] == "human_3p" for c in spec["clips"]):
            h3 = spec["human_3p"]
            sf_3p_rig_path = work / "sf_3p_skeleton.rig"
            sf_3p_rig_path.write_bytes(sfa.read(h3["sf_rig"]))
            sf_3p_base_path = work / "sf_3p_base.af"
            sf_3p_base_path.write_bytes(sfa.read(h3["sf_base_af"]))
            sf_3p_rig = cal.read_rig(str(sf_3p_rig_path))
            sf_3p_bones = sf_3p_rig["bones"]
            sf_3p_cbones = hrt.clip_bones(sf_3p_bones)
            sf_3p_skel = hrt.sf_skeleton(sf_3p_bones)
            rc_base = cal.read_clip(str(sf_3p_rig_path), str(sf_3p_base_path))
            v_frames = hrt.local_from_offsets(sf_3p_bones, rc_base["blocks"], rc_base["frame_count"])
            six = sf_3p_skel.index()
            extras = {b: v_frames[0][six[b]] for b in h3["constant_bones"] if b in six}
            fo4_3p_skel = hrt.fo4_skeleton(fo4a.read(h3["fo4_skeleton_hkx"]))
            rt_3p = hrt.Retargeter(fo4_3p_skel, sf_3p_skel).prepare()
            default_rsm = str(h3.get("root_scale_mode", "body_k"))
            h3_ctx = (
                fo4_3p_skel,
                sf_3p_bones,
                sf_3p_cbones,
                sf_3p_skel,
                sf_3p_rig_path,
                sf_3p_rig["precision"],
                rt_3p,
                extras,
                h3.get("root_cancel_bones", []),
                default_rsm,
            )

        # Prepare 1st-person human retargeter if needed
        h1_ctx = None
        if any(c["kind"] == "human_1p" for c in spec["clips"]):
            h1 = spec["human_1p"]
            sf_1p_rig_path = work / "sf_1p_skeleton.rig"
            sf_1p_rig_path.write_bytes(sfa.read(h1["sf_rig"]))
            sf_1p_base_path = work / "sf_1p_base.af"
            sf_1p_base_path.write_bytes(sfa.read(h1["sf_base_af"]))
            sf_1p_rig = cal.read_rig(str(sf_1p_rig_path))
            sf_1p_bones = sf_1p_rig["bones"]
            sf_1p_cbones = hrt.clip_bones(sf_1p_bones)
            sf_1p_skel = hrt.sf_skeleton(sf_1p_bones)
            rc_base1 = cal.read_clip(str(sf_1p_rig_path), str(sf_1p_base_path))
            v1_frames = hrt.local_from_offsets(sf_1p_bones, rc_base1["blocks"], rc_base1["frame_count"])
            base_1p = {n: v1_frames[0][i] for i, n in enumerate(sf_1p_skel.names)}
            fo4_1p_skel = hrt.fo4_skeleton(fo4a.read(h1["fo4_skeleton_hkx"]))
            h1_ctx = (
                fo4_1p_skel,
                sf_1p_bones,
                sf_1p_cbones,
                sf_1p_skel,
                sf_1p_rig_path,
                sf_1p_rig["precision"],
                base_1p,
            )

        for entry in spec["clips"]:
            kind = entry["kind"]
            try:
                if kind == "frame":
                    res = _convert_frame_clip(
                        cal,
                        fo4a,
                        frame_skel,
                        frame_rig_bones,
                        frame_rig_path,
                        entry,
                        clips_root,
                        fspec.get("precision", "default"),
                    )
                elif kind == "human_3p":
                    assert h3_ctx is not None
                    res = _convert_human_3p_clip(cal, hrt, fo4a, *h3_ctx, entry, clips_root)
                elif kind == "human_1p":
                    assert h1_ctx is not None
                    res = _convert_human_1p_clip(cal, hrt, fpr, fo4a, *h1_ctx, entry, clips_root)
                else:
                    raise ConvertError(f"unknown clip kind {kind!r}")
                converted.append(res)
                af_disk = clips_root / Path(*entry["target_af"].replace("/", "\\").split("\\"))
                afx_disk = clips_root / Path(*entry["target_afx"].replace("/", "\\").split("\\"))
                out_files.append((entry["target_af"], af_disk.read_bytes()))
                out_files.append((entry["target_afx"], afx_disk.read_bytes()))
            except Exception as exc:
                unconverted.append(
                    {
                        "id": entry["id"],
                        "kind": kind,
                        "source_hkx": entry["source_hkx"],
                        "target_af": entry["target_af"],
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )

    ba2_report: Optional[Dict[str, Any]] = None
    if do_pack:
        if not spec.get("output_ba2_rel"):
            raise ConvertError("pack_ba2 is true but spec lacks output_ba2_rel")
        ba2_out = out_dir / "stage" / Path(*spec["output_ba2_rel"].replace("/", "\\").split("\\"))
        ba2_report = pack_gnrl_ba2_v2(out_files, ba2_out)

    tsv_target = pack_tsv_path
    if tsv_target is None and spec.get("pack_paths_tsv"):
        tsv_target = out_dir / spec["pack_paths_tsv"]
    pack_tsv_rows = 0
    if tsv_target is not None:
        pack_tsv_rows = write_pack_paths_tsv(out_files, tsv_target, private_banner=private_banner)

    status = "FIXED-OFFLINE" if not unconverted else "PARTIAL"
    report: Dict[str, Any] = {}
    if private_banner:
        report["_private"] = private_banner
    report.update(
        {
            "status": status,
            "pack_ba2": do_pack,
            "loose_dir": str(clips_root),
            "loose_file_count": len(out_files),
            "pack_tsv_rows": pack_tsv_rows,
            "total_clips_requested": len(spec["clips"]),
            "converted_count": len(converted),
            "unconverted_count": len(unconverted),
            "frame_rig": rig_report,
            "ba2": ba2_report,
            "clips": converted,
            "unconverted": unconverted,
        }
    )
    (out_dir / "conversion-report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    unconv_doc: Dict[str, Any] = {}
    if private_banner:
        unconv_doc["_private"] = private_banner
    unconv_doc.update({"status": status, "unconverted": unconverted})
    (out_dir / "unconverted-clips.json").write_text(
        json.dumps(unconv_doc, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--spec", type=Path, required=True, help="JSON conversion specification file")
    ap.add_argument("--fo4-animations", type=Path, required=True, help="Source animations BA2 archive")
    ap.add_argument("--sf-animations", type=Path, required=True, help="Target game animations BA2 archive")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output folder (outside repo)")
    ap.add_argument("--retarget-src", help="Optional src/ folder providing human_retarget and fp_retarget")
    ap.add_argument("--dll", help="Optional explicit path to CALUMI.Animation.dll")
    ap.add_argument("--no-ba2", action="store_true", help="Emit loose files only (do not pack a standalone .ba2)")
    ap.add_argument("--loose-subdir", help="Subdirectory under --out-dir for loose files (default: loose with --no-ba2, else clips)")
    ap.add_argument("--pack-tsv", type=Path, help="Optional TSV path listing archive-relative paths, sizes, and SHA-256s")
    args = ap.parse_args(argv)

    rep = convert_all(
        spec_path=args.spec,
        fo4_animations_ba2=args.fo4_animations,
        sf_animations_ba2=args.sf_animations,
        out_dir=args.out_dir,
        retarget_src=args.retarget_src,
        dll=args.dll,
        pack_ba2=False if args.no_ba2 else None,
        loose_subdir=args.loose_subdir,
        pack_tsv_path=args.pack_tsv,
    )
    print(
        json.dumps(
            {
                "status": rep["status"],
                "pack_ba2": rep["pack_ba2"],
                "loose_file_count": rep["loose_file_count"],
                "converted": rep["converted_count"],
                "unconverted": rep["unconverted_count"],
                "rig_bones": rep["frame_rig"]["readback_bone_count"],
                "ba2": rep["ba2"],
            },
            indent=2,
        )
    )
    return 0 if rep["unconverted_count"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
