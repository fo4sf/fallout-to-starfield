"""Verification gate and self-test for converted furniture & actor animation clips (.rig / .af / .afx in GNRL BA2).

Checks:
  1. BA2 structural integrity and Bethesda CRC-32 entry hash verification.
  2. 1-to-1 source-to-converted clip mapping against the JSON spec (zero missing, zero unmapped clips).
  3. Custom skeleton .rig read-back (bone count, bone names, parent indices) against source skeleton .hkx.
  4. Per-clip .af header AND CALUMI read-back frame count == source .hkx num_frames, and 30 fps duration within 1 frame.
  5. Non-empty .afx sidecar matching filename, tag, is_state, and preserving source .hkx annotation events.
  6. Zero BA2 entry-path collisions against installed receipt BA2s, game base BA2s, and staged in-flight BA2s.
  7. Fact-sheet tag discipline: zero occurrences of the forbidden speculative tag word in the fact sheet.
  8. Optional TSV table cross-check against real source/converted metrics and SHA-256 digests.

All paths are supplied via CLI arguments; no game-specific values, FormIDs, or local owner paths live in this module.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import struct
import sys
import tempfile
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
DURATION_TOL_S = (1.0 / FPS) + 1e-4
FORBIDDEN_TAG_RE = re.compile(r"\bASSUMED\b", re.IGNORECASE)
TWIST_KEY_MIN, TWIST_KEY_MAX = 142, 156


def norm_rel(path: str) -> str:
    return path.replace("/", "\\").lstrip("\\").lower()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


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


def collect_collision_ba2_paths(install_fit_config: Optional[Path]) -> List[Path]:
    """Gather live installed, vanilla animations/meshes, and in-flight BA2 paths from install_fit_config.json."""
    if install_fit_config is None:
        return []
    cfg = json.loads(install_fit_config.read_text(encoding="utf-8-sig"))
    seen: set[str] = set()
    ba2s: List[Path] = []

    def add(p: Path) -> None:
        if p.is_file() and p.suffix.lower() == ".ba2":
            k = os.path.normcase(str(p.resolve()))
            if k not in seen:
                seen.add(k)
                ba2s.append(p)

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
            for pat in ("Starfield - Animations.ba2", "Starfield - Meshes*.ba2"):
                for match in sorted(sf_data.glob(pat)):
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
    label: str = "clip",
) -> List[str]:
    """Pure verification of one converted (.af, .afx) pair against its source animation properties."""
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


def check_tsv_table(
    tsv_path: Path,
    spec_clips: Sequence[Dict[str, Any]],
    ba2_arc: Ba2,
    src_meta: Dict[int, Tuple[int, float]],
) -> List[str]:
    """Cross-check pa-clips-table.tsv rows against spec, source HKX counts, and staged BA2 SHA-256 digests."""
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
        if ba2_arc.find(entry["target_af"]) is not None:
            got_sha = sha256_bytes(ba2_arc.read(entry["target_af"]))
            if row["af_sha256"].upper() != got_sha:
                errors.append(f"{tsv_path.name} id={cid}: af_sha256 mismatch")
        if ba2_arc.find(entry["target_afx"]) is not None:
            got_sha = sha256_bytes(ba2_arc.read(entry["target_afx"]))
            if row["afx_sha256"].upper() != got_sha:
                errors.append(f"{tsv_path.name} id={cid}: afx_sha256 mismatch")
    return errors


def verify_stage(
    spec_path: Path,
    ba2_path: Path,
    fo4_animations_ba2: Path,
    sf_animations_ba2: Path,
    fact_sheet_path: Optional[Path] = None,
    table_path: Optional[Path] = None,
    install_fit_config: Optional[Path] = None,
    extra_collision_ba2s: Sequence[Path] = (),
    dll: Optional[str] = None,
    work_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run all offline verification checks on the staged BA2 and optional fact sheet / table."""
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    errors: List[str] = []

    if not ba2_path.is_file():
        return {"ok": False, "errors": [f"staged BA2 missing: {ba2_path}"], "clips_checked": 0}

    try:
        conv.verify_ba2_entry_hashes(ba2_path)
    except Exception as exc:
        errors.append(f"BA2 hash verification failed: {exc}")

    try:
        arc = Ba2(str(ba2_path))
    except Exception as exc:
        return {"ok": False, "errors": errors + [f"BA2 open failed: {exc}"], "clips_checked": 0}

    fo4a = Ba2(str(fo4_animations_ba2))
    sfa = Ba2(str(sf_animations_ba2))
    cal = aa.Calumi(dll)

    # 1. Exact 1-to-1 entry set check (1 rig + N .af + N .afx)
    expected_entries: set[str] = {norm_rel(spec["frame_rig"]["target_rig"])}
    for c in spec["clips"]:
        expected_entries.add(norm_rel(c["target_af"]))
        expected_entries.add(norm_rel(c["target_afx"]))
    actual_entries = {norm_rel(n) for n in arc.names}
    missing = sorted(expected_entries - actual_entries)
    extra = sorted(actual_entries - expected_entries)
    if missing:
        errors.append(f"missing expected BA2 entries ({len(missing)}): {missing}")
    if extra:
        errors.append(f"unexpected extra BA2 entries ({len(extra)}): {extra}")

    # 2. Collision check against live / base / in-flight BA2s
    other_ba2s = list(collect_collision_ba2_paths(install_fit_config)) + list(extra_collision_ba2s)
    errors.extend(check_ba2_collisions(arc.names, other_ba2s, self_ba2_path=ba2_path))

    # 3. Rig & clip readback via CALUMI + source HKX comparison
    tmp_parent = str(work_dir) if work_dir else None
    if tmp_parent:
        Path(tmp_parent).mkdir(parents=True, exist_ok=True)
    src_meta: Dict[int, Tuple[int, float]] = {}
    clips_checked = 0

    with tempfile.TemporaryDirectory(prefix="chk_pa_clips_", dir=tmp_parent) as td:
        tmp = Path(td)
        rig_paths: Dict[str, Path] = {}
        rig_clip_bones: Dict[str, int] = {}

        # Frame custom rig from staged BA2 vs source HKX skeleton
        fspec = spec["frame_rig"]
        if arc.find(fspec["target_rig"]) is not None:
            fr_path = tmp / "frame_skeleton.rig"
            fr_path.write_bytes(arc.read(fspec["target_rig"]))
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

            if arc.find(entry["target_af"]) is None:
                errors.append(f"{label}: missing .af in BA2 ({entry['target_af']})")
                continue
            if arc.find(entry["target_afx"]) is None:
                errors.append(f"{label}: missing .afx in BA2 ({entry['target_afx']})")
                continue

            af_bytes = arc.read(entry["target_af"])
            afx_bytes = arc.read(entry["target_afx"])
            calumi_frames: Optional[int] = None
            if kind in rig_paths:
                tmp_af = tmp / f"clip_{cid}.af"
                tmp_af.write_bytes(af_bytes)
                try:
                    rc = cal.read_clip(str(rig_paths[kind]), str(tmp_af))
                    calumi_frames = int(rc["frame_count"])
                except Exception as exc:
                    errors.append(f"{label}: CALUMI read_clip failed: {exc}")

            errors.extend(
                check_af_against_source(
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
                    label=label,
                )
            )
            clips_checked += 1

    # 4. Fact sheet check (zero disallowed speculative tags)
    if fact_sheet_path is not None:
        if not fact_sheet_path.is_file():
            errors.append(f"fact sheet missing: {fact_sheet_path}")
        else:
            errors.extend(
                check_fact_sheet_text(fact_sheet_path.read_text(encoding="utf-8-sig"), fact_sheet_path.name)
            )

    # 5. TSV table check
    if table_path is not None:
        if not table_path.is_file():
            errors.append(f"table missing: {table_path}")
        else:
            errors.extend(check_tsv_table(table_path, spec["clips"], arc, src_meta))

    return {
        "ok": len(errors) == 0,
        "clips_checked": clips_checked,
        "ba2_entries": len(arc.entries),
        "collision_ba2s_checked": len(other_ba2s),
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


def run_selftest(
    spec_path: Path,
    ba2_path: Path,
    fo4_animations_ba2: Path,
    sf_animations_ba2: Path,
    fact_sheet_path: Path,
    table_path: Optional[Path] = None,
    install_fit_config: Optional[Path] = None,
    dll: Optional[str] = None,
    work_dir: Optional[Path] = None,
) -> int:
    """FL-13 fail/pass self-test on the real stage + 4 planted failure clones."""
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    first_clip = spec["clips"][0]
    tmp_parent = str(work_dir) if work_dir else None
    if tmp_parent:
        Path(tmp_parent).mkdir(parents=True, exist_ok=True)

    rows: List[Tuple[str, str, str, str, str]] = []
    ok_all = True

    # Case 1: Real stage -> PASS
    r_real = verify_stage(
        spec_path, ba2_path, fo4_animations_ba2, sf_animations_ba2,
        fact_sheet_path=fact_sheet_path, table_path=table_path,
        install_fit_config=install_fit_config, dll=dll, work_dir=work_dir,
    )
    ok1 = bool(r_real["ok"])
    ok_all &= ok1
    rows.append((
        "real_stage_pass", "PASS", "PASS" if r_real["ok"] else "FAIL",
        "PASS" if ok1 else "FAIL",
        f"clips={r_real['clips_checked']} entries={r_real['ba2_entries']} ba2s={r_real['collision_ba2s_checked']} errs={len(r_real['errors'])}",
    ))

    with tempfile.TemporaryDirectory(prefix="pa_clips_selftest_", dir=tmp_parent) as td:
        tmp = Path(td)

        # Case 2: Clone BA2 with 1 clip removed -> MUST FAIL
        ba2_missing = tmp / "missing_one_clip.ba2"
        _repack_ba2_modified(ba2_path, ba2_missing, drop_paths=[first_clip["target_af"], first_clip["target_afx"]])
        r_miss = verify_stage(
            spec_path, ba2_missing, fo4_animations_ba2, sf_animations_ba2,
            fact_sheet_path=fact_sheet_path, install_fit_config=install_fit_config, dll=dll, work_dir=tmp,
        )
        ok2 = (not r_miss["ok"]) and any("missing" in e.lower() for e in r_miss["errors"])
        ok_all &= ok2
        rows.append((
            "planted_clip_removed_fail", "FAIL", "PASS" if r_miss["ok"] else "FAIL",
            "PASS" if ok2 else "FAIL",
            r_miss["errors"][0][:90] if r_miss["errors"] else "no error",
        ))

        # Case 3: Clone BA2 with 1 clip's .af header frame count altered by +2 -> MUST FAIL
        orig_arc = Ba2(str(ba2_path))
        af_mut = bytearray(orig_arc.read(first_clip["target_af"]))
        old_frames = struct.unpack_from("<H", af_mut, aa.HDR_FRAMES)[0]
        struct.pack_into("<H", af_mut, aa.HDR_FRAMES, old_frames + 2)
        ba2_hdr = tmp / "altered_frames_plus2.ba2"
        _repack_ba2_modified(ba2_path, ba2_hdr, mutate_bytes={first_clip["target_af"]: bytes(af_mut)})
        r_hdr = verify_stage(
            spec_path, ba2_hdr, fo4_animations_ba2, sf_animations_ba2,
            fact_sheet_path=fact_sheet_path, install_fit_config=install_fit_config, dll=dll, work_dir=tmp,
        )
        ok3 = (not r_hdr["ok"]) and any("frames" in e.lower() for e in r_hdr["errors"])
        ok_all &= ok3
        rows.append((
            "planted_frames_plus2_fail", "FAIL", "PASS" if r_hdr["ok"] else "FAIL",
            "PASS" if ok3 else "FAIL",
            r_hdr["errors"][0][:90] if r_hdr["errors"] else "no error",
        ))

        # Case 4: Clone fact sheet with a planted disallowed tag line -> MUST FAIL
        bad_fs = tmp / "fact_sheet_bad.md"
        planted_word = "ASSU" + "MED"
        bad_fs.write_text(
            fact_sheet_path.read_text(encoding="utf-8-sig") + f"\n- Planted check row: {planted_word} behavior.\n",
            encoding="utf-8",
        )
        r_fs = verify_stage(
            spec_path, ba2_path, fo4_animations_ba2, sf_animations_ba2,
            fact_sheet_path=bad_fs, install_fit_config=install_fit_config, dll=dll, work_dir=tmp,
        )
        ok4 = (not r_fs["ok"]) and any("speculative tag" in e.lower() for e in r_fs["errors"])
        ok_all &= ok4
        rows.append((
            "planted_assumed_line_fail", "FAIL", "PASS" if r_fs["ok"] else "FAIL",
            "PASS" if ok4 else "FAIL",
            r_fs["errors"][0][:90] if r_fs["errors"] else "no error",
        ))

        # Case 5: Planted BA2 entry-path collision -> MUST FAIL
        coll_ba2 = tmp / "colliding_other.ba2"
        conv.pack_gnrl_ba2_v2([(first_clip["target_af"], b"COLLISION_DUMMY")], coll_ba2)
        r_col = verify_stage(
            spec_path, ba2_path, fo4_animations_ba2, sf_animations_ba2,
            fact_sheet_path=fact_sheet_path, extra_collision_ba2s=[coll_ba2], dll=dll, work_dir=tmp,
        )
        ok5 = (not r_col["ok"]) and any("collision" in e.lower() for e in r_col["errors"])
        ok_all &= ok5
        rows.append((
            "planted_ba2_collision_fail", "FAIL", "PASS" if r_col["ok"] else "FAIL",
            "PASS" if ok5 else "FAIL",
            r_col["errors"][0][:90] if r_col["errors"] else "no error",
        ))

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
    ap.add_argument("--ba2", type=Path, required=True, help="Staged GNRL BA2 archive")
    ap.add_argument("--fo4-animations", type=Path, required=True, help="Source animations BA2")
    ap.add_argument("--sf-animations", type=Path, required=True, help="Target game animations BA2")
    ap.add_argument("--fact-sheet", type=Path, help="Fact sheet markdown file to verify")
    ap.add_argument("--table", type=Path, help="Optional TSV table to cross-check")
    ap.add_argument("--install-fit-config", type=Path, help="install_fit_config.json for BA2 collision scan")
    ap.add_argument("--dll", help="Optional explicit path to CALUMI.Animation.dll")
    ap.add_argument("--work-dir", type=Path, help="Optional parent dir for temporary readback files")
    ap.add_argument("--selftest", action="store_true", help="Run pass + planted-failure self-tests")
    args = ap.parse_args(argv)

    if args.selftest:
        if not args.fact_sheet:
            ap.error("--fact-sheet is required for --selftest")
        return run_selftest(
            spec_path=args.spec,
            ba2_path=args.ba2,
            fo4_animations_ba2=args.fo4_animations,
            sf_animations_ba2=args.sf_animations,
            fact_sheet_path=args.fact_sheet,
            table_path=args.table,
            install_fit_config=args.install_fit_config,
            dll=args.dll,
            work_dir=args.work_dir,
        )

    res = verify_stage(
        spec_path=args.spec,
        ba2_path=args.ba2,
        fo4_animations_ba2=args.fo4_animations,
        sf_animations_ba2=args.sf_animations,
        fact_sheet_path=args.fact_sheet,
        table_path=args.table,
        install_fit_config=args.install_fit_config,
        dll=args.dll,
        work_dir=args.work_dir,
    )
    print(json.dumps(res, indent=2))
    print("RESULT: " + ("PASS" if res["ok"] else "FAIL"))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
