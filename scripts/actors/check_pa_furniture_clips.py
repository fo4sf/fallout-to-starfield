"""Verification gate and self-test for converted furniture & actor animation clips (.rig / .af / .afx).

Supports both loose-file delivery (--loose-dir, zero standalone .ba2 allowed) and legacy GNRL BA2 (--ba2).

Checks:
  1. Stage structural integrity:
     - Loose mode: 0 standalone .ba2 files in loose stage (and optional --no-ba2-root), exact 1-to-1 file set.
     - BA2 mode: BTDX GNRL header and Bethesda CRC-32 entry hash verification, exact 1-to-1 entry set.
  2. Source-folder completeness (when spec lists source_clip_folders): every animation .hkx in those folders is mapped.
  3. Custom skeleton .rig read-back (bone count, bone names, parent indices) against source skeleton .hkx.
  4. Per-clip .af header AND CALUMI read-back frame count == source .hkx num_frames, and 30 fps duration within 1 frame.
  5. Per-clip .af header root travel within tolerance (default <= 0.1 cm) of source .hkx reference_frame at 1/70 scale.
  6. Non-empty .afx sidecar matching filename, tag, is_state, preserving source .hkx annotation events, and matching
     vanilla Starfield .afx flag rules read live from Starfield - Animations.ba2 (requiring 'Animation Driven' on
     moving 3rd-person enter/exit clips and rejecting it on static 1st-person / non-actor frame clips).
  7. Zero archive entry-path collisions against installed Starfield Data *.ba2 archives, receipt BA2s, and in-flight BA2s.
  8. Optional pack-paths TSV (--pack-tsv), fact-sheet tag discipline (--fact-sheet), and clip-table cross-check (--table).

All paths are supplied via CLI arguments; no game-specific values, FormIDs, or local owner paths live in this module.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
for _p in (str(REPO / "src"), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import convert_pa_furniture_clips as conv  # noqa: E402
from fo4sf import actor_anim as aa  # noqa: E402
from fo4sf import hkanim  # noqa: E402
from fo4sf.ba2 import Ba2  # noqa: E402

FPS = 30.0
HAVOK_TO_METRES = 1.0 / 70.0
DURATION_TOL_S = (1.0 / FPS) + 1e-4
DEFAULT_ROOT_TRAVEL_TOL_CM = 0.1
MOVING_ROOT_THRESHOLD_M = 0.05
VANILLA_MAJORITY_THRESHOLD = 0.90
FORBIDDEN_TAG_RE = re.compile(r"\bASSUMED\b", re.IGNORECASE)
TWIST_KEY_MIN, TWIST_KEY_MAX = 142, 156


def norm_rel(path: str) -> str:
    return path.replace("/", "\\").lstrip("\\").lower()


def norm_posix(path: str) -> str:
    return path.replace("\\", "/").lstrip("/").lower()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


class _StageSource:
    """Uniform read-only view over either a loose directory tree or a BA2 archive."""

    def __init__(self, names: Sequence[str], reader) -> None:
        self.names = list(names)
        self._by_norm = {norm_rel(n): n for n in self.names}
        self._reader = reader

    def find(self, rel: str) -> Optional[str]:
        return self._by_norm.get(norm_rel(rel))

    def read(self, rel: str) -> bytes:
        key = self.find(rel)
        if key is None:
            raise KeyError(rel)
        return self._reader(key)


def _open_loose_source(loose_dir: Path) -> Tuple[_StageSource, List[str]]:
    rel_paths: List[str] = []
    ba2_hits: List[str] = []
    by_rel: Dict[str, Path] = {}
    for dp, _dnames, fnames in os.walk(loose_dir):
        for fn in fnames:
            full = Path(dp) / fn
            rel = str(full.relative_to(loose_dir)).replace("/", "\\")
            if fn.lower().endswith(".ba2"):
                ba2_hits.append(rel)
                continue
            rel_paths.append(rel)
            by_rel[rel] = full
    rel_paths.sort(key=str.lower)
    return _StageSource(rel_paths, lambda k: by_rel[k].read_bytes()), sorted(ba2_hits)


def _open_ba2_source(arc: Ba2) -> _StageSource:
    return _StageSource(arc.names, lambda k: arc.read(k))


def find_standalone_ba2s(root_dir: Path) -> List[str]:
    """Return sorted relative paths of any .ba2 files found under root_dir."""
    hits: List[str] = []
    if not root_dir.is_dir():
        return hits
    for dp, dnames, fnames in os.walk(root_dir):
        dnames[:] = [d for d in dnames if d.lower() not in ("tmp_env",)]
        for fn in fnames:
            if fn.lower().endswith(".ba2"):
                hits.append(str((Path(dp) / fn).relative_to(root_dir)))
    return sorted(hits)


def read_ba2_name_table(ba2_path: Path) -> List[str]:
    """Read entry paths from a BTDX BA2 name table without extracting payloads."""
    with ba2_path.open("rb") as fh:
        hdr = fh.read(24)
        if len(hdr) < 24 or hdr[:4] != b"BTDX":
            return []
        _ver, _kind, count, name_off = struct.unpack_from("<I4sIQ", hdr, 4)
        if count == 0 or name_off == 0:
            return []
        fh.seek(name_off)
        names: List[str] = []
        for _ in range(count):
            raw_len = fh.read(2)
            if len(raw_len) < 2:
                break
            (slen,) = struct.unpack("<H", raw_len)
            names.append(fh.read(slen).decode("latin1", "replace"))
        return names


def collect_collision_ba2_paths(
    install_fit_config: Optional[Path] = None,
    sf_data_dir: Optional[Path] = None,
) -> List[Path]:
    """Gather installed Starfield Data *.ba2 archives, receipt BA2s, and in-flight BA2s."""
    seen: set[str] = set()
    ba2s: List[Path] = []

    def add(p: Path) -> None:
        if p.is_file() and p.suffix.lower() == ".ba2":
            k = os.path.normcase(str(p.resolve()))
            if k not in seen:
                seen.add(k)
                ba2s.append(p)

    if sf_data_dir is not None and sf_data_dir.is_dir():
        for match in sorted(sf_data_dir.glob("*.ba2")):
            add(match)

    if install_fit_config is not None:
        cfg = json.loads(install_fit_config.read_text(encoding="utf-8-sig"))
        rec_path = cfg.get("installed_receipt")
        if rec_path and Path(rec_path).is_file():
            rec = json.loads(Path(rec_path).read_text(encoding="utf-8-sig"))
            for item in rec.get("files", []):
                p = item.get("path")
                if p and str(p).lower().endswith(".ba2"):
                    add(Path(p))

        sf_root = cfg.get("game_roots", {}).get("Starfield")
        if sf_root:
            sf_data = Path(sf_root) / "Data"
            if sf_data.is_dir():
                for match in sorted(sf_data.glob("*.ba2")):
                    add(match)

        for root in cfg.get("in_flight_dirs", []):
            rpath = Path(root)
            if not rpath.is_dir():
                continue
            for dp, dnames, fnames in os.walk(rpath):
                dnames[:] = [d for d in dnames if d.lower() not in ("rehearsal", "backup", "tmp", "tmp_env")]
                for fn in fnames:
                    if fn.lower().endswith(".ba2"):
                        add(Path(dp) / fn)
    return ba2s


def check_ba2_collisions(
    staged_entries: Sequence[str],
    other_ba2s: Sequence[Path],
    self_ba2_path: Optional[Path] = None,
) -> List[str]:
    """Return error strings for any staged entry path that already exists in another BA2."""
    staged_set = {norm_rel(n) for n in staged_entries}
    self_key = os.path.normcase(str(self_ba2_path.resolve())) if self_ba2_path else None
    errors: List[str] = []
    for other in other_ba2s:
        if self_key and os.path.normcase(str(other.resolve())) == self_key:
            continue
        other_names = read_ba2_name_table(other)
        overlap = sorted(staged_set & {norm_rel(n) for n in other_names})
        if overlap:
            errors.append(f"BA2 path collision with {other.name}: {overlap[:10]}")
    return errors


def measure_vanilla_afx_baseline(sf_arc: Ba2) -> Dict[str, Any]:
    """Scan Starfield - Animations.ba2 .afx/.af pairs to derive live flag rules per furniture clip kind."""
    stats: Dict[str, Dict[str, int]] = {
        "human_3p_moving_enter_exit": {"total": 0, "animation_driven": 0},
        "human_3p_idle": {"total": 0, "animation_driven": 0},
        "human_1p_static_furniture": {"total": 0, "animation_driven": 0},
        "frame_non_actor_furniture": {"total": 0, "animation_driven": 0},
    }

    for name in sf_arc.names:
        low = norm_posix(name)
        if not low.endswith(".afx"):
            continue
        bucket: Optional[str] = None
        need_dist = False
        if low.startswith("meshes/furniture/"):
            bucket = "frame_non_actor_furniture"
        elif low.startswith("meshes/actors/human/_1stperson/") and "/furniture/" in low:
            bucket = "human_1p_static_furniture"
            need_dist = True
        elif low.startswith("meshes/actors/human/animations/furniture/"):
            base = low.rsplit("/", 1)[-1]
            if any(tok in base for tok in ("enterfromstand", "exittostand", "quickexittostand")):
                bucket = "human_3p_moving_enter_exit"
                need_dist = True
            elif "idle" in base:
                bucket = "human_3p_idle"
        if bucket is None:
            continue

        dist: Optional[float] = None
        if need_dist:
            af_name = name[:-4] + ".af"
            if sf_arc.find(af_name) is None:
                continue
            try:
                hdr = aa.read_af_header(sf_arc.read(af_name))
                rt = hdr["root_translation"]
                dist = math.sqrt(rt[0] ** 2 + rt[1] ** 2 + rt[2] ** 2)
            except Exception:
                continue
            if bucket == "human_3p_moving_enter_exit" and dist <= MOVING_ROOT_THRESHOLD_M:
                continue
            if bucket == "human_1p_static_furniture" and dist > MOVING_ROOT_THRESHOLD_M:
                continue

        try:
            root = ET.fromstring(sf_arc.read(name))
        except Exception:
            continue
        flags = [f.text.strip() for f in root.findall("./flags/flag") if f.text and f.text.strip()]
        stats[bucket]["total"] += 1
        if "Animation Driven" in flags:
            stats[bucket]["animation_driven"] += 1

    m3 = stats["human_3p_moving_enter_exit"]
    s1 = stats["human_1p_static_furniture"]
    nf = stats["frame_non_actor_furniture"]
    return {
        "counts": stats,
        "require_animation_driven_on_moving_3p": (
            m3["total"] > 0 and (m3["animation_driven"] / m3["total"]) >= VANILLA_MAJORITY_THRESHOLD
        ),
        "forbid_animation_driven_on_static_1p": (s1["total"] > 0 and s1["animation_driven"] == 0),
        "forbid_animation_driven_on_frame": (nf["total"] > 0 and nf["animation_driven"] == 0),
    }


def check_fact_sheet_text(text: str, label: str = "fact-sheet") -> List[str]:
    """Verify fact sheet is non-empty and contains zero forbidden speculative tags."""
    errors: List[str] = []
    if not text.strip():
        errors.append(f"{label}: empty fact sheet")
        return errors
    for lineno, line in enumerate(text.splitlines(), 1):
        if FORBIDDEN_TAG_RE.search(line):
            errors.append(f"{label}:{lineno}: contains disallowed speculative tag ({line.strip()[:120]})")
    return errors


def _clip_bone_count(rig_bones: Sequence[Dict[str, Any]]) -> int:
    twist = [
        i for i, b in enumerate(rig_bones)
        if b.get("key") is not None and TWIST_KEY_MIN <= int(b["key"]) <= TWIST_KEY_MAX
    ]
    return min(twist) if twist else len(rig_bones)


def check_af_against_source(
    af_bytes: bytes,
    afx_bytes: bytes,
    src_frames: int,
    src_duration_s: float,
    src_events: Sequence[Tuple[float, str]],
    expected_filename: str,
    expected_tag: str,
    expected_is_state: int,
    expected_bones: Optional[int] = None,
    calumi_frames: Optional[int] = None,
    expected_flags: Optional[Sequence[str]] = None,
    require_animation_driven: bool = False,
    forbid_animation_driven: bool = False,
    src_root_end_m: Optional[Tuple[float, float, float]] = None,
    root_travel_tol_cm: float = DEFAULT_ROOT_TRAVEL_TOL_CM,
    label: str = "clip",
) -> List[str]:
    """Pure verification of one converted (.af, .afx) pair against its source animation properties and vanilla flag rule."""
    errors: List[str] = []
    try:
        hdr = aa.read_af_header(af_bytes)
    except Exception as exc:
        return [f"{label}: invalid .af header: {exc}"]

    if hdr["version"] != aa.AF_VERSION or hdr["kind"] != aa.AF_KIND_FULL:
        errors.append(f"{label}: unexpected .af header version={hdr['version']} kind={hdr['kind']}")
    if expected_bones is not None and hdr["bones"] != expected_bones:
        errors.append(f"{label}: header bones {hdr['bones']} != expected {expected_bones}")
    if hdr["frames"] != src_frames:
        errors.append(f"{label}: .af header frames {hdr['frames']} != source frames {src_frames}")
    if calumi_frames is not None and calumi_frames != src_frames:
        errors.append(f"{label}: CALUMI read-back frames {calumi_frames} != source frames {src_frames}")

    af_dur = max(0, hdr["frames"] - 1) / FPS
    if abs(af_dur - src_duration_s) > DURATION_TOL_S:
        errors.append(
            f"{label}: duration {af_dur:.6f}s differs from source {src_duration_s:.6f}s by > 1 frame"
        )

    if src_root_end_m is not None:
        gap_cm = math.dist(hdr["root_translation"], src_root_end_m) * 100.0
        if gap_cm > root_travel_tol_cm:
            af_rt = tuple(round(float(v), 5) for v in hdr["root_translation"])
            src_rt = tuple(round(float(v), 5) for v in src_root_end_m)
            errors.append(
                f"{label}: root travel gap {gap_cm:.4f} cm > {root_travel_tol_cm:.2f} cm "
                f"(af={af_rt} vs source_1_to_70={src_rt})"
            )

    if not afx_bytes or not afx_bytes.strip():
        errors.append(f"{label}: empty .afx sidecar")
        return errors
    try:
        side = aa.parse_afx(afx_bytes)
    except Exception as exc:
        errors.append(f"{label}: invalid .afx XML: {exc}")
        return errors

    if not side["filename"] or side["filename"].lower() != expected_filename.lower():
        errors.append(f"{label}: .afx filename {side['filename']!r} != {expected_filename!r}")
    if side["tag"] != expected_tag:
        errors.append(f"{label}: .afx tag {side['tag']!r} != {expected_tag!r}")
    if int(side["is_state"]) != int(expected_is_state):
        errors.append(f"{label}: .afx is_state {side['is_state']} != {expected_is_state}")

    got_flags = list(side.get("flags", []))
    if require_animation_driven and "Animation Driven" not in got_flags:
        errors.append(
            f"{label}: .afx missing required 'Animation Driven' flag (got {got_flags!r})"
        )
    if forbid_animation_driven and "Animation Driven" in got_flags:
        errors.append(
            f"{label}: .afx carries disallowed 'Animation Driven' flag on static/non-actor clip (got {got_flags!r})"
        )
    if expected_flags is not None:
        want_flags = [str(f).strip() for f in expected_flags if str(f).strip()]
        if got_flags != want_flags:
            errors.append(f"{label}: .afx flags {got_flags!r} != spec expected {want_flags!r}")

    expected_events = conv.hkx_events_to_afx_events(src_events, src_frames, FPS)
    got_events = sorted((int(f), str(n), str(p)) for f, n, p in side["events"])
    if len(got_events) != len(expected_events):
        errors.append(f"{label}: .afx event count {len(got_events)} != source {len(expected_events)}")
    else:
        for (ef, en, ep), (gf, gn, gp) in zip(expected_events, got_events):
            if en != gn or ep != gp or abs(ef - gf) > 1:
                errors.append(
                    f"{label}: .afx event mismatch got=({gf},{gn!r},{gp!r}) want=({ef},{en!r},{ep!r})"
                )
    return errors


def check_pack_paths_tsv(tsv_path: Path, stage: _StageSource) -> List[str]:
    """Verify pa-port-pack-paths.tsv matches every staged file path, byte size, and SHA-256."""
    errors: List[str] = []
    lines = [
        ln for ln in tsv_path.read_text(encoding="utf-8-sig").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    if len(lines) < 2:
        return [f"{tsv_path.name}: missing header or rows"]
    rows = list(csv.DictReader(lines, delimiter="\t"))
    expected = {norm_rel(n) for n in stage.names}
    seen: set[str] = set()
    for idx, row in enumerate(rows, 1):
        rel = row.get("archive_path", "")
        nk = norm_rel(rel)
        if not nk:
            errors.append(f"{tsv_path.name}: row {idx} has empty archive_path")
            continue
        if nk in seen:
            errors.append(f"{tsv_path.name}: duplicate archive_path {rel}")
            continue
        seen.add(nk)
        if stage.find(rel) is None:
            errors.append(f"{tsv_path.name}: lists path absent from stage: {rel}")
            continue
        raw = stage.read(rel)
        if int(row.get("bytes", -1)) != len(raw):
            errors.append(f"{tsv_path.name}: {rel} bytes {row.get('bytes')} != {len(raw)}")
        got_sha = sha256_bytes(raw)
        if row.get("sha256", "").upper() != got_sha:
            errors.append(f"{tsv_path.name}: {rel} sha256 {row.get('sha256')} != {got_sha}")
    missing = sorted(expected - seen)
    if missing:
        errors.append(f"{tsv_path.name}: missing {len(missing)} staged path(s): {missing[:10]}")
    return errors


def check_tsv_table(
    tsv_path: Path,
    spec_clips: Sequence[Dict[str, Any]],
    stage: _StageSource,
    src_meta: Dict[int, Tuple[int, float]],
) -> List[str]:
    """Cross-check pa-clips-table.tsv rows against spec, source HKX counts, and staged SHA-256 digests."""
    errors: List[str] = []
    lines = [
        ln for ln in tsv_path.read_text(encoding="utf-8-sig").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    if len(lines) < 2:
        return [f"{tsv_path.name}: missing header or rows"]
    rows = list(csv.DictReader(lines, delimiter="\t"))
    if len(rows) != len(spec_clips):
        errors.append(f"{tsv_path.name}: row count {len(rows)} != spec clip count {len(spec_clips)}")
    by_id = {int(r["id"]): r for r in rows if r.get("id", "").isdigit()}
    for entry in spec_clips:
        cid = int(entry["id"])
        row = by_id.get(cid)
        if row is None:
            errors.append(f"{tsv_path.name}: missing clip id {cid}")
            continue
        if norm_rel(row["source_hkx"]) != norm_rel(entry["source_hkx"]):
            errors.append(f"{tsv_path.name} id={cid}: source_hkx mismatch")
        if norm_rel(row["target_af"]) != norm_rel(entry["target_af"]):
            errors.append(f"{tsv_path.name} id={cid}: target_af mismatch")
        if cid in src_meta:
            sf, _sd = src_meta[cid]
            if int(row["src_frames"]) != sf or int(row["af_frames"]) != sf:
                errors.append(f"{tsv_path.name} id={cid}: frame counts {row['src_frames']}/{row['af_frames']} != {sf}")
        if stage.find(entry["target_af"]) is not None:
            got_sha = sha256_bytes(stage.read(entry["target_af"]))
            if row["af_sha256"].upper() != got_sha:
                errors.append(f"{tsv_path.name} id={cid}: af_sha256 mismatch")
        if stage.find(entry["target_afx"]) is not None:
            got_sha = sha256_bytes(stage.read(entry["target_afx"]))
            if row["afx_sha256"].upper() != got_sha:
                errors.append(f"{tsv_path.name} id={cid}: afx_sha256 mismatch")
    return errors


def _check_source_folder_completeness(
    fo4a: Ba2,
    spec_clips: Sequence[Dict[str, Any]],
    folders: Sequence[str],
) -> List[str]:
    """Verify every animation .hkx under spec source_clip_folders is included in spec_clips."""
    errors: List[str] = []
    folder_norms = {norm_rel(f).rstrip("\\") for f in folders if f}
    spec_sources = {norm_rel(c["source_hkx"]) for c in spec_clips}
    for name in fo4a.names:
        nk = norm_rel(name)
        if not nk.endswith(".hkx"):
            continue
        parent = nk.rsplit("\\", 1)[0] if "\\" in nk else ""
        if parent not in folder_norms:
            continue
        if nk in spec_sources:
            continue
        try:
            hf = hkanim.load(fo4a.read(name))
        except Exception:
            continue
        if hf.animations:
            errors.append(f"source clip in {parent} omitted from spec: {name}")
    return errors


def verify_stage(
    spec_path: Path,
    fo4_animations_ba2: Path,
    sf_animations_ba2: Path,
    ba2_path: Optional[Path] = None,
    loose_dir: Optional[Path] = None,
    no_ba2_root: Optional[Path] = None,
    fact_sheet_path: Optional[Path] = None,
    table_path: Optional[Path] = None,
    pack_tsv_path: Optional[Path] = None,
    install_fit_config: Optional[Path] = None,
    sf_data_dir: Optional[Path] = None,
    extra_collision_ba2s: Sequence[Path] = (),
    root_travel_tol_cm: float = DEFAULT_ROOT_TRAVEL_TOL_CM,
    dll: Optional[str] = None,
    work_dir: Optional[Path] = None,
    vanilla_baseline: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run all offline verification checks on a loose directory or staged BA2 archive."""
    if (ba2_path is None) == (loose_dir is None):
        raise ValueError("pass exactly one of ba2_path or loose_dir")

    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    errors: List[str] = []
    mode = "loose" if loose_dir is not None else "ba2"
    standalone_ba2s: List[str] = []

    if loose_dir is not None:
        if not loose_dir.is_dir():
            return {"ok": False, "mode": mode, "errors": [f"loose dir missing: {loose_dir}"], "clips_checked": 0}
        stage, loose_ba2s = _open_loose_source(loose_dir)
        if loose_ba2s:
            standalone_ba2s.extend(loose_ba2s)
            errors.append(f"standalone .ba2 found in loose stage ({len(loose_ba2s)}): {loose_ba2s}")
        if no_ba2_root is not None:
            root_ba2s = find_standalone_ba2s(no_ba2_root)
            if root_ba2s:
                standalone_ba2s.extend(p for p in root_ba2s if p not in standalone_ba2s)
                errors.append(f"standalone .ba2 found under item root ({len(root_ba2s)}): {root_ba2s}")
    else:
        assert ba2_path is not None
        if not ba2_path.is_file():
            return {"ok": False, "mode": mode, "errors": [f"staged BA2 missing: {ba2_path}"], "clips_checked": 0}
        try:
            conv.verify_ba2_entry_hashes(ba2_path)
        except Exception as exc:
            errors.append(f"BA2 hash verification failed: {exc}")
        try:
            arc = Ba2(str(ba2_path))
        except Exception as exc:
            return {"ok": False, "mode": mode, "errors": errors + [f"BA2 open failed: {exc}"], "clips_checked": 0}
        stage = _open_ba2_source(arc)

    fo4a = Ba2(str(fo4_animations_ba2))
    sfa = Ba2(str(sf_animations_ba2))
    cal = aa.Calumi(dll)

    if vanilla_baseline is None:
        vanilla_baseline = measure_vanilla_afx_baseline(sfa)

    # 1. Exact 1-to-1 entry set check (1 rig + N .af + N .afx)
    expected_entries: set[str] = {norm_rel(spec["frame_rig"]["target_rig"])}
    for c in spec["clips"]:
        expected_entries.add(norm_rel(c["target_af"]))
        expected_entries.add(norm_rel(c["target_afx"]))
    actual_entries = {norm_rel(n) for n in stage.names}
    missing = sorted(expected_entries - actual_entries)
    extra = sorted(actual_entries - expected_entries)
    if missing:
        errors.append(f"missing expected stage entries ({len(missing)}): {missing}")
    if extra:
        errors.append(f"unexpected extra stage entries ({len(extra)}): {extra}")

    # 1b. Source folder completeness (when listed in spec)
    if spec.get("source_clip_folders"):
        errors.extend(_check_source_folder_completeness(fo4a, spec["clips"], spec["source_clip_folders"]))

    # 2. Collision check against installed Starfield Data *.ba2 + receipt + in-flight BA2s
    inferred_sf_data = sf_data_dir
    if inferred_sf_data is None and sf_animations_ba2.parent.is_dir():
        inferred_sf_data = sf_animations_ba2.parent
    other_ba2s = list(collect_collision_ba2_paths(install_fit_config, sf_data_dir=inferred_sf_data)) + list(
        extra_collision_ba2s
    )
    # Deduplicate preserving order
    dedup_ba2s: List[Path] = []
    seen_ba2: set[str] = set()
    for p in other_ba2s:
        if p.is_file():
            k = os.path.normcase(str(p.resolve()))
            if k not in seen_ba2:
                seen_ba2.add(k)
                dedup_ba2s.append(p)
    errors.extend(check_ba2_collisions(stage.names, dedup_ba2s, self_ba2_path=ba2_path))

    # 3. Rig & clip readback via CALUMI + source HKX + vanilla .afx flags + root travel comparison
    tmp_parent = str(work_dir) if work_dir else None
    if tmp_parent:
        Path(tmp_parent).mkdir(parents=True, exist_ok=True)
    src_meta: Dict[int, Tuple[int, float]] = {}
    clip_summaries: List[Dict[str, Any]] = []
    clips_checked = 0

    with tempfile.TemporaryDirectory(prefix="chk_pa_clips_", dir=tmp_parent) as td:
        tmp = Path(td)
        rig_paths: Dict[str, Path] = {}
        rig_clip_bones: Dict[str, int] = {}

        fspec = spec["frame_rig"]
        if stage.find(fspec["target_rig"]) is not None:
            fr_path = tmp / "frame_skeleton.rig"
            fr_path.write_bytes(stage.read(fspec["target_rig"]))
            try:
                fr_info = cal.read_rig(str(fr_path))
                src_sk = hkanim.load(fo4a.read(fspec["source_hkx"])).skeletons[0]
                got_names = [b["name"] for b in fr_info["bones"]]
                got_parents = [b["parent"] for b in fr_info["bones"]]
                if got_names != src_sk.bones or got_parents != src_sk.parents:
                    errors.append(
                        f"frame skeleton.rig mismatch: bones={len(got_names)} vs source {len(src_sk.bones)}"
                    )
                rig_paths["frame"] = fr_path
                rig_clip_bones["frame"] = len(fr_info["bones"])
            except Exception as exc:
                errors.append(f"frame skeleton.rig CALUMI read failed: {exc}")

        if "human_3p" in spec:
            h3_rig = tmp / "sf_3p_skeleton.rig"
            h3_rig.write_bytes(sfa.read(spec["human_3p"]["sf_rig"]))
            h3_info = cal.read_rig(str(h3_rig))
            rig_paths["human_3p"] = h3_rig
            rig_clip_bones["human_3p"] = _clip_bone_count(h3_info["bones"])

        if "human_1p" in spec:
            h1_rig = tmp / "sf_1p_skeleton.rig"
            h1_rig.write_bytes(sfa.read(spec["human_1p"]["sf_rig"]))
            h1_info = cal.read_rig(str(h1_rig))
            rig_paths["human_1p"] = h1_rig
            rig_clip_bones["human_1p"] = _clip_bone_count(h1_info["bones"])

        for entry in spec["clips"]:
            cid = int(entry["id"])
            kind = entry["kind"]
            label = f"clip[{cid}:{Path(entry['target_af']).name}]"
            hf = hkanim.load(fo4a.read(entry["source_hkx"]))
            an = hf.animations[0]
            src_events = sorted((t, txt) for _n, lst in an.annotations for t, txt in lst)
            src_meta[cid] = (an.num_frames, an.duration)
            rf = an.reference_frame
            if rf is not None and len(rf.samples) == an.num_frames:
                src_root_end_m = tuple(float(c) * HAVOK_TO_METRES for c in rf.samples[-1][:3])
            else:
                src_root_end_m = (0.0, 0.0, 0.0)
            src_root_dist_m = math.sqrt(sum(c * c for c in src_root_end_m))

            if stage.find(entry["target_af"]) is None:
                errors.append(f"{label}: missing .af in stage ({entry['target_af']})")
                continue
            if stage.find(entry["target_afx"]) is None:
                errors.append(f"{label}: missing .afx in stage ({entry['target_afx']})")
                continue

            af_bytes = stage.read(entry["target_af"])
            afx_bytes = stage.read(entry["target_afx"])
            calumi_frames: Optional[int] = None
            if kind in rig_paths:
                tmp_af = tmp / f"clip_{cid}.af"
                tmp_af.write_bytes(af_bytes)
                try:
                    rc = cal.read_clip(str(rig_paths[kind]), str(tmp_af))
                    calumi_frames = int(rc["frame_count"])
                except Exception as exc:
                    errors.append(f"{label}: CALUMI read_clip failed: {exc}")

            # Derive live vanilla flag requirement by clip kind + root travel
            req_ad = False
            forbid_ad = False
            if kind == "human_3p" and src_root_dist_m > MOVING_ROOT_THRESHOLD_M:
                req_ad = bool(vanilla_baseline.get("require_animation_driven_on_moving_3p", True))
            elif kind == "human_1p" and src_root_dist_m <= MOVING_ROOT_THRESHOLD_M:
                forbid_ad = bool(vanilla_baseline.get("forbid_animation_driven_on_static_1p", True))
            elif kind == "frame" and src_root_dist_m <= MOVING_ROOT_THRESHOLD_M:
                forbid_ad = bool(vanilla_baseline.get("forbid_animation_driven_on_frame", True))

            clip_errs = check_af_against_source(
                af_bytes=af_bytes,
                afx_bytes=afx_bytes,
                src_frames=an.num_frames,
                src_duration_s=an.duration,
                src_events=src_events,
                expected_filename=entry["filename"],
                expected_tag=entry["tag"],
                expected_is_state=int(entry["is_state"]),
                expected_bones=rig_clip_bones.get(kind),
                calumi_frames=calumi_frames,
                expected_flags=entry.get("afx_flags"),
                require_animation_driven=req_ad,
                forbid_animation_driven=forbid_ad,
                src_root_end_m=src_root_end_m,
                root_travel_tol_cm=root_travel_tol_cm,
                label=label,
            )
            errors.extend(clip_errs)
            hdr = aa.read_af_header(af_bytes)
            side = aa.parse_afx(afx_bytes)
            gap_cm = math.dist(hdr["root_translation"], src_root_end_m) * 100.0
            clip_summaries.append(
                {
                    "id": cid,
                    "kind": kind,
                    "target_af": entry["target_af"],
                    "frames": hdr["frames"],
                    "afx_flags": side["flags"],
                    "af_root_m": [round(float(x), 6) for x in hdr["root_translation"]],
                    "src_root_1_to_70_m": [round(x, 6) for x in src_root_end_m],
                    "root_gap_cm": round(gap_cm, 5),
                    "ok": len(clip_errs) == 0,
                }
            )
            clips_checked += 1

    # 4. Optional pack-paths TSV check
    if pack_tsv_path is not None:
        if not pack_tsv_path.is_file():
            errors.append(f"pack TSV missing: {pack_tsv_path}")
        else:
            errors.extend(check_pack_paths_tsv(pack_tsv_path, stage))

    # 5. Fact sheet check (zero disallowed speculative tags)
    if fact_sheet_path is not None:
        if not fact_sheet_path.is_file():
            errors.append(f"fact sheet missing: {fact_sheet_path}")
        else:
            errors.extend(
                check_fact_sheet_text(fact_sheet_path.read_text(encoding="utf-8-sig"), fact_sheet_path.name)
            )

    # 6. TSV table check
    if table_path is not None:
        if not table_path.is_file():
            errors.append(f"table missing: {table_path}")
        else:
            errors.extend(check_tsv_table(table_path, spec["clips"], stage, src_meta))

    return {
        "ok": len(errors) == 0,
        "mode": mode,
        "stage_path": str(loose_dir if loose_dir is not None else ba2_path),
        "clips_checked": clips_checked,
        "stage_entries": len(stage.names),
        "standalone_ba2s_found": standalone_ba2s,
        "collision_ba2s_checked": len(dedup_ba2s),
        "root_travel_tol_cm": root_travel_tol_cm,
        "vanilla_afx_baseline": vanilla_baseline,
        "clip_summaries": clip_summaries,
        "errors": errors,
    }


def _repack_ba2_modified(
    src_ba2: Path,
    dst_ba2: Path,
    drop_paths: Sequence[str] = (),
    mutate_bytes: Optional[Dict[str, bytes]] = None,
) -> None:
    arc = Ba2(str(src_ba2))
    drop = {norm_rel(p) for p in drop_paths}
    muts = {norm_rel(k): v for k, v in (mutate_bytes or {}).items()}
    items: List[Tuple[str, bytes]] = []
    for name in arc.names:
        nk = norm_rel(name)
        if nk in drop:
            continue
        raw = muts[nk] if nk in muts else arc.read(name)
        items.append((name, raw))
    conv.pack_gnrl_ba2_v2(items, dst_ba2)


def _clone_loose_modified(
    src_loose: Path,
    dst_loose: Path,
    drop_paths: Sequence[str] = (),
    mutate_bytes: Optional[Dict[str, bytes]] = None,
    extra_files: Optional[Dict[str, bytes]] = None,
) -> None:
    drop = {norm_rel(p) for p in drop_paths}
    muts = {norm_rel(k): v for k, v in (mutate_bytes or {}).items()}
    dst_loose.mkdir(parents=True, exist_ok=True)
    for dp, _dnames, fnames in os.walk(src_loose):
        for fn in fnames:
            full = Path(dp) / fn
            rel = str(full.relative_to(src_loose)).replace("/", "\\")
            nk = norm_rel(rel)
            if nk in drop:
                continue
            target = dst_loose / Path(*rel.split("\\"))
            target.parent.mkdir(parents=True, exist_ok=True)
            if nk in muts:
                target.write_bytes(muts[nk])
            else:
                shutil.copyfile(full, target)
    for rel, raw in (extra_files or {}).items():
        target = dst_loose / Path(*rel.replace("/", "\\").split("\\"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)


def run_selftest(
    spec_path: Path,
    fo4_animations_ba2: Path,
    sf_animations_ba2: Path,
    ba2_path: Optional[Path] = None,
    loose_dir: Optional[Path] = None,
    no_ba2_root: Optional[Path] = None,
    fact_sheet_path: Optional[Path] = None,
    table_path: Optional[Path] = None,
    pack_tsv_path: Optional[Path] = None,
    install_fit_config: Optional[Path] = None,
    sf_data_dir: Optional[Path] = None,
    dll: Optional[str] = None,
    work_dir: Optional[Path] = None,
) -> int:
    """FL-13 fail/pass self-test on the real stage + planted failure clones."""
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    first_clip = spec["clips"][0]
    moving_clip = next(
        (c for c in spec["clips"] if c.get("kind") == "human_3p" and "Animation Driven" in c.get("afx_flags", [])),
        first_clip,
    )
    tmp_parent = str(work_dir) if work_dir else None
    if tmp_parent:
        Path(tmp_parent).mkdir(parents=True, exist_ok=True)

    sfa = Ba2(str(sf_animations_ba2))
    baseline = measure_vanilla_afx_baseline(sfa)

    rows: List[Tuple[str, str, str, str, str]] = []
    ok_all = True

    def _run_one(**kwargs) -> Dict[str, Any]:
        return verify_stage(
            spec_path=spec_path,
            fo4_animations_ba2=fo4_animations_ba2,
            sf_animations_ba2=sf_animations_ba2,
            install_fit_config=install_fit_config,
            sf_data_dir=sf_data_dir,
            dll=dll,
            vanilla_baseline=baseline,
            **kwargs,
        )

    # Case 1: Real stage -> PASS
    r_real = _run_one(
        ba2_path=ba2_path,
        loose_dir=loose_dir,
        no_ba2_root=no_ba2_root,
        fact_sheet_path=fact_sheet_path,
        table_path=table_path,
        pack_tsv_path=pack_tsv_path,
        work_dir=work_dir,
    )
    ok1 = bool(r_real["ok"])
    ok_all &= ok1
    rows.append(
        (
            "real_stage_pass",
            "PASS",
            "PASS" if r_real["ok"] else "FAIL",
            "PASS" if ok1 else "FAIL",
            f"clips={r_real['clips_checked']} entries={r_real['stage_entries']} ba2s={r_real['collision_ba2s_checked']} errs={len(r_real['errors'])}",
        )
    )

    if loose_dir is not None:
        orig_stage, _ = _open_loose_source(loose_dir)
    else:
        assert ba2_path is not None
        orig_stage = _open_ba2_source(Ba2(str(ba2_path)))

    with tempfile.TemporaryDirectory(prefix="pa_clips_selftest_", dir=tmp_parent) as td:
        tmp = Path(td)

        def _make_variant(name: str, drop=(), mut=None, extra=None) -> Dict[str, Any]:
            if loose_dir is not None:
                vdir = tmp / name
                _clone_loose_modified(loose_dir, vdir, drop_paths=drop, mutate_bytes=mut, extra_files=extra)
                return {"loose_dir": vdir}
            assert ba2_path is not None
            vba2 = tmp / f"{name}.ba2"
            _repack_ba2_modified(ba2_path, vba2, drop_paths=drop, mutate_bytes=mut)
            return {"ba2_path": vba2}

        # Case 2: 1 clip removed -> MUST FAIL
        v2 = _make_variant("missing_one_clip", drop=[first_clip["target_af"], first_clip["target_afx"]])
        r2 = _run_one(**v2, work_dir=tmp)
        ok2 = (not r2["ok"]) and any("missing" in e.lower() for e in r2["errors"])
        ok_all &= ok2
        rows.append(
            (
                "planted_clip_removed_fail",
                "FAIL",
                "PASS" if r2["ok"] else "FAIL",
                "PASS" if ok2 else "FAIL",
                r2["errors"][0][:90] if r2["errors"] else "no error",
            )
        )

        # Case 3: .af header frames altered by +2 -> MUST FAIL
        af_mut = bytearray(orig_stage.read(first_clip["target_af"]))
        old_frames = struct.unpack_from("<H", af_mut, aa.HDR_FRAMES)[0]
        struct.pack_into("<H", af_mut, aa.HDR_FRAMES, old_frames + 2)
        v3 = _make_variant("altered_frames_plus2", mut={first_clip["target_af"]: bytes(af_mut)})
        r3 = _run_one(**v3, work_dir=tmp)
        ok3 = (not r3["ok"]) and any("frames" in e.lower() for e in r3["errors"])
        ok_all &= ok3
        rows.append(
            (
                "planted_frames_plus2_fail",
                "FAIL",
                "PASS" if r3["ok"] else "FAIL",
                "PASS" if ok3 else "FAIL",
                r3["errors"][0][:90] if r3["errors"] else "no error",
            )
        )

        # Case 4: Strip Animation Driven flag from moving 3P clip -> MUST FAIL
        orig_afx = aa.parse_afx(orig_stage.read(moving_clip["target_afx"]))
        stripped_afx = aa.afx(
            orig_afx["tag"],
            orig_afx["filename"],
            is_state=orig_afx["is_state"],
            events=orig_afx["events"],
            audio=orig_afx["audio"],
            flags=(),
        )
        v4 = _make_variant("missing_anim_driven", mut={moving_clip["target_afx"]: stripped_afx})
        r4 = _run_one(**v4, work_dir=tmp)
        ok4 = (not r4["ok"]) and any("animation driven" in e.lower() for e in r4["errors"])
        ok_all &= ok4
        rows.append(
            (
                "planted_missing_anim_driven_fail",
                "FAIL",
                "PASS" if r4["ok"] else "FAIL",
                "PASS" if ok4 else "FAIL",
                r4["errors"][0][:90] if r4["errors"] else "no error",
            )
        )

        # Case 5: Drift root travel by 0.9568 (~4.7 cm gap > 0.1 cm) -> MUST FAIL
        orig_mv_af = orig_stage.read(moving_clip["target_af"])
        hdr_mv = aa.read_af_header(orig_mv_af)
        drifted_rt = tuple(v * 0.9568 for v in hdr_mv["root_translation"])
        drifted_af = aa.patch_root_motion(orig_mv_af, drifted_rt, hdr_mv["root_rotation"])
        v5 = _make_variant("root_travel_drift", mut={moving_clip["target_af"]: drifted_af})
        r5 = _run_one(**v5, work_dir=tmp)
        ok5 = (not r5["ok"]) and any("root travel" in e.lower() for e in r5["errors"])
        ok_all &= ok5
        rows.append(
            (
                "planted_root_travel_drift_fail",
                "FAIL",
                "PASS" if r5["ok"] else "FAIL",
                "PASS" if ok5 else "FAIL",
                r5["errors"][0][:90] if r5["errors"] else "no error",
            )
        )

        # Case 6 (loose mode): Planted standalone .ba2 inside loose stage -> MUST FAIL
        if loose_dir is not None:
            v6 = _make_variant("standalone_ba2_in_loose", extra={"orphan_standalone.ba2": b"BTDX_DUMMY"})
            r6 = _run_one(**v6, work_dir=tmp)
            ok6 = (not r6["ok"]) and any("standalone .ba2" in e.lower() for e in r6["errors"])
            ok_all &= ok6
            rows.append(
                (
                    "planted_standalone_ba2_fail",
                    "FAIL",
                    "PASS" if r6["ok"] else "FAIL",
                    "PASS" if ok6 else "FAIL",
                    r6["errors"][0][:90] if r6["errors"] else "no error",
                )
            )

        # Case 7: Planted BA2 path collision -> MUST FAIL
        coll_ba2 = tmp / "colliding_other.ba2"
        conv.pack_gnrl_ba2_v2([(first_clip["target_af"], b"COLLISION_DUMMY")], coll_ba2)
        r7 = _run_one(
            ba2_path=ba2_path,
            loose_dir=loose_dir,
            extra_collision_ba2s=[coll_ba2],
            work_dir=tmp,
        )
        ok7 = (not r7["ok"]) and any("collision" in e.lower() for e in r7["errors"])
        ok_all &= ok7
        rows.append(
            (
                "planted_ba2_collision_fail",
                "FAIL",
                "PASS" if r7["ok"] else "FAIL",
                "PASS" if ok7 else "FAIL",
                r7["errors"][0][:90] if r7["errors"] else "no error",
            )
        )

        # Case 8 (optional fact sheet): Planted disallowed speculative tag -> MUST FAIL
        if fact_sheet_path is not None and fact_sheet_path.is_file():
            bad_fs = tmp / "fact_sheet_bad.md"
            planted_word = "ASSU" + "MED"
            bad_fs.write_text(
                fact_sheet_path.read_text(encoding="utf-8-sig") + f"\n- Planted check row: {planted_word} behavior.\n",
                encoding="utf-8",
                newline="\n",
            )
            r8 = _run_one(ba2_path=ba2_path, loose_dir=loose_dir, fact_sheet_path=bad_fs, work_dir=tmp)
            ok8 = (not r8["ok"]) and any("speculative tag" in e.lower() for e in r8["errors"])
            ok_all &= ok8
            rows.append(
                (
                    "planted_assumed_line_fail",
                    "FAIL",
                    "PASS" if r8["ok"] else "FAIL",
                    "PASS" if ok8 else "FAIL",
                    r8["errors"][0][:90] if r8["errors"] else "no error",
                )
            )

    w = max(len(r[0]) for r in rows)
    print(f"{'case'.ljust(w)} | expected | gate | selftest | detail")
    for name, exp, got, res, detail in rows:
        print(f"{name.ljust(w)} | {exp.ljust(8)} | {got.ljust(4)} | {res.ljust(8)} | {detail}")
    print("SELFTEST: " + ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--spec", type=Path, required=True, help="JSON conversion spec")
    src_grp = ap.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--loose-dir", type=Path, help="Loose clips directory (must contain 0 .ba2 files)")
    src_grp.add_argument("--ba2", type=Path, help="Legacy staged GNRL BA2 archive")
    ap.add_argument("--no-ba2-root", type=Path, help="Optional item root directory that must contain 0 .ba2 files")
    ap.add_argument("--fo4-animations", type=Path, required=True, help="Source animations BA2")
    ap.add_argument("--sf-animations", type=Path, required=True, help="Target game animations BA2")
    ap.add_argument("--sf-data-dir", type=Path, help="Starfield Data folder for full *.ba2 collision scan")
    ap.add_argument("--pack-tsv", type=Path, help="Optional pack-paths TSV (archive_path, bytes, sha256) to verify")
    ap.add_argument("--fact-sheet", type=Path, help="Optional fact sheet markdown file to verify")
    ap.add_argument("--table", type=Path, help="Optional TSV table to cross-check")
    ap.add_argument("--install-fit-config", type=Path, help="install_fit_config.json for BA2 collision scan")
    ap.add_argument(
        "--root-travel-tol-cm",
        type=float,
        default=DEFAULT_ROOT_TRAVEL_TOL_CM,
        help="Maximum allowed 3D root-travel gap vs source reference_frame in 1/70 m (default: 0.1 cm)",
    )
    ap.add_argument("--dll", help="Optional explicit path to CALUMI.Animation.dll")
    ap.add_argument("--work-dir", type=Path, help="Optional parent dir for temporary readback files")
    ap.add_argument("--selftest", action="store_true", help="Run pass + planted-failure self-tests")
    args = ap.parse_args(argv)

    if args.selftest:
        return run_selftest(
            spec_path=args.spec,
            fo4_animations_ba2=args.fo4_animations,
            sf_animations_ba2=args.sf_animations,
            ba2_path=args.ba2,
            loose_dir=args.loose_dir,
            no_ba2_root=args.no_ba2_root,
            fact_sheet_path=args.fact_sheet,
            table_path=args.table,
            pack_tsv_path=args.pack_tsv,
            install_fit_config=args.install_fit_config,
            sf_data_dir=args.sf_data_dir,
            dll=args.dll,
            work_dir=args.work_dir,
        )

    res = verify_stage(
        spec_path=args.spec,
        fo4_animations_ba2=args.fo4_animations,
        sf_animations_ba2=args.sf_animations,
        ba2_path=args.ba2,
        loose_dir=args.loose_dir,
        no_ba2_root=args.no_ba2_root,
        fact_sheet_path=args.fact_sheet,
        table_path=args.table,
        pack_tsv_path=args.pack_tsv,
        install_fit_config=args.install_fit_config,
        sf_data_dir=args.sf_data_dir,
        root_travel_tol_cm=args.root_travel_tol_cm,
        dll=args.dll,
        work_dir=args.work_dir,
    )
    print(json.dumps(res, indent=2))
    print("RESULT: " + ("PASS" if res["ok"] else "FAIL"))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
