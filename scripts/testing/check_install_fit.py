"""Install-fit, disk-target, in-flight collision, round-collision, master-diff, orphan-BA2, and reference-SHA anchor gate.

Verifies MANIFEST.json entries and requests-for-claude.md blocks against:
1. Target game Data\\ paths on live disk;
2. Live installed receipt JSON (including UTF-8 BOM receipts, active plugin list, and BA2 .pex entries);
3. Staged in-flight update directories;
4. Intra-round duplicate target collisions across multiple MANIFEST.json files in one round;
5. New TES4 MAST master dependencies added on staged plugins (.esm/.esp/.esl);
6. Orphan .ba2 archives opened by no active or staged plugin;
7. Pinned read-only reference Git worktree HEAD SHA and verbatim line-range anchors.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().upper()


def norm_rel(p: str) -> str:
    s = p.strip().replace("/", "\\")
    while s.startswith(".\\"):
        s = s[2:]
    return s.lower()


def load_json_bom_safe(path: str | Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def read_ba2_name_table(ba2_path: str | Path) -> list[str]:
    """Read trailing name table from a BTDX (GNRL or DX10) BA2 without extracting payloads."""
    with open(ba2_path, "rb") as f:
        hdr = f.read(24)
        if len(hdr) < 24 or hdr[:4] != b"BTDX":
            return []
        _ver, _kind, count, name_off = struct.unpack_from("<I4sIQ", hdr, 4)
        if name_off == 0 or count == 0:
            return []
        f.seek(name_off)
        names: list[str] = []
        for _ in range(count):
            raw_len = f.read(2)
            if len(raw_len) < 2:
                break
            (slen,) = struct.unpack("<H", raw_len)
            names.append(f.read(slen).decode("latin1", "replace"))
        return names


def extract_ba2_gnrl_small_entries(ba2_path: str | Path, suffix: str = ".pex", max_bytes: int = 2_000_000) -> dict[str, bytes]:
    """Extract small GNRL entries matching suffix (e.g. .pex) in-memory for token scanning."""
    out: dict[str, bytes] = {}
    with open(ba2_path, "rb") as f:
        hdr = f.read(24)
        if len(hdr) < 24 or hdr[:4] != b"BTDX":
            return out
        ver, kind, count, name_off = struct.unpack_from("<I4sIQ", hdr, 4)
        if kind != b"GNRL" or name_off == 0 or count == 0:
            return out
        # v1/v2/v3 GNRL header sizes: v1=24, v2=32, v3=36? Check table start by arithmetic from file layout or standard v1=24/v2=32/v3=36.
        if ver == 2:
            f.seek(32)
        elif ver == 3:
            f.seek(36)
        else:
            f.seek(24)
        rec_bytes = f.read(count * 36)
        if len(rec_bytes) < count * 36:
            return out
        f.seek(name_off)
        names: list[str] = []
        for _ in range(count):
            raw_len = f.read(2)
            if len(raw_len) < 2:
                break
            (slen,) = struct.unpack("<H", raw_len)
            names.append(f.read(slen).decode("latin1", "replace"))
        for idx, name in enumerate(names):
            if not name.lower().endswith(suffix.lower()):
                continue
            _nh, _ext, _dh, _unk, offset, packed, unpacked, _align = struct.unpack_from("<I4sIIQIII", rec_bytes, idx * 36)
            if unpacked > max_bytes or offset == 0:
                continue
            f.seek(offset)
            if packed > 0:
                raw = f.read(packed)
                try:
                    payload = zlib.decompress(raw)
                except zlib.error:
                    continue
            else:
                payload = f.read(unpacked)
            out[norm_rel(name)] = payload
    return out


def collect_in_flight_index(in_flight_dirs: list[str]) -> tuple[dict[str, list[str]], list[tuple[str, bytes]]]:
    """Return (rel_data_target -> [source_paths], [(label, raw_bytes_for_token_scan)])."""
    staged_targets: dict[str, list[str]] = {}
    scannable_blobs: list[tuple[str, bytes]] = []
    for root in in_flight_dirs:
        if not os.path.isdir(root):
            raise FileNotFoundError(f"Configured in-flight folder missing: {root}")
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames
                if not os.path.islink(os.path.join(dirpath, d))
                and d.lower() not in ("rehearsal", "backup", "tmp", "tmp_env")
            ]
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                rel_from_root = os.path.relpath(full, root).replace("/", "\\")
                parts = rel_from_root.split("\\")
                lower_parts = [p.lower() for p in parts]
                if "data" in lower_parts:
                    d_idx = lower_parts.index("data")
                    data_rel = norm_rel("\\".join(parts[d_idx:]))
                    staged_targets.setdefault(data_rel, []).append(full)
                fl = fn.lower()
                if fl.endswith((".esm", ".esp", ".pex")) and os.path.getsize(full) <= 10_000_000:
                    with open(full, "rb") as bf:
                        scannable_blobs.append((full, bf.read()))
                elif fl.endswith(".ba2"):
                    for ename, pex_bytes in extract_ba2_gnrl_small_entries(full, ".pex").items():
                        scannable_blobs.append((f"{full}::{ename}", pex_bytes))
    return staged_targets, scannable_blobs


def collect_receipt_index(receipt_path: str, game_roots: dict[str, str]) -> tuple[dict[tuple[str, str], dict[str, Any]], list[tuple[str, bytes]]]:
    rec = load_json_bom_safe(receipt_path)
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    pex_blobs: list[tuple[str, bytes]] = []
    sf_root = os.path.normcase(os.path.abspath(game_roots.get("Starfield", "")))
    fo4_root = os.path.normcase(os.path.abspath(game_roots.get("Fallout4", "")))
    for item in rec.get("files", []):
        p = item.get("path", "")
        if not p:
            continue
        ap = os.path.normcase(os.path.abspath(p))
        game = "Starfield"
        rel = ""
        if sf_root and ap.startswith(sf_root + os.sep):
            game = "Starfield"
            rel = norm_rel(os.path.relpath(p, game_roots["Starfield"]))
        elif fo4_root and ap.startswith(fo4_root + os.sep):
            game = "Fallout4"
            rel = norm_rel(os.path.relpath(p, game_roots["Fallout4"]))
        if rel:
            by_key[(game.lower(), rel)] = item
        if p.lower().endswith(".ba2") and os.path.isfile(p):
            for ename, pex_bytes in extract_ba2_gnrl_small_entries(p, ".pex").items():
                pex_blobs.append((f"{p}::{ename}", pex_bytes))
    return by_key, pex_blobs


def check_ref_worktree(ref_wt: str, ref_sha: str) -> list[str]:
    errors: list[str] = []
    if not os.path.isdir(ref_wt):
        return [f"Reference worktree does not exist: {ref_wt}"]
    try:
        head = subprocess.check_output(["git", "-C", ref_wt, "rev-parse", "HEAD"], text=True).strip().lower()
    except subprocess.CalledProcessError as exc:
        return [f"git rev-parse failed on {ref_wt}: {exc}"]
    if not head.startswith(ref_sha.lower()):
        errors.append(f"Reference worktree {ref_wt} HEAD={head[:8]} != expected {ref_sha}")
    return errors


def probe_target(cfg: dict[str, Any], spec: str) -> dict[str, Any]:
    if ":" in spec and not spec[1:2] == ":":
        game, rel_target = spec.split(":", 1)
    else:
        game, rel_target = "Starfield", spec
    game_roots: dict[str, str] = cfg["game_roots"]
    if game not in game_roots:
        raise ValueError(f"Unknown game '{game}' (configured: {sorted(game_roots)})")
    receipt_path = cfg["installed_receipt"]
    in_flight_dirs = list(cfg.get("in_flight_dirs", []))
    rec_index, _ = collect_receipt_index(receipt_path, game_roots)
    in_flight_targets, _ = collect_in_flight_index(in_flight_dirs)

    nrel = norm_rel(rel_target)
    disk_path = os.path.join(game_roots[game], rel_target.replace("/", "\\"))
    exists_disk = os.path.isfile(disk_path)
    disk_sha = sha256_file(disk_path) if exists_disk else None
    rec_entry = rec_index.get((game.lower(), nrel))
    rec_sha = (rec_entry.get("sha256") or "").upper() if rec_entry else None
    overlaps = in_flight_targets.get(nrel, [])

    if exists_disk:
        replaces: Any = {"path": disk_path, "sha256": disk_sha}
    else:
        replaces = "new"
    return {
        "game": game,
        "target": rel_target.replace("/", "\\"),
        "exists_on_disk": exists_disk,
        "disk_sha256": disk_sha,
        "in_receipt": rec_entry is not None,
        "receipt_sha256": rec_sha,
        "receipt_matches_disk": (rec_sha == disk_sha) if (rec_sha and disk_sha) else None,
        "in_flight_overlaps": overlaps,
        "recommended_replaces": replaces,
        "checked_against": [receipt_path, *in_flight_dirs],
    }


_PLUGIN_EXTS = (".esm", ".esp", ".esl")
_IMPLICIT_MASTERS = {
    "starfield.esm",
    "blueprintships-starfield.esm",
    "constellation.esm",
    "oldmars.esm",
    "shatteredspace.esm",
}
_RE_BA2_PLUGIN_ARCHIVE = re.compile(
    r"^(?P<stem>.+?)\s+-\s+(?P<kind>Main|Textures|Voices_[A-Za-z]{2}|Localization)\.ba2$",
    re.IGNORECASE,
)


def is_implicit_master(name: str) -> bool:
    low = name.strip().lower()
    return low in _IMPLICIT_MASTERS or (low.startswith("sfbgs") and low.endswith(".esm"))


def parse_tes4_masters(path: str | Path) -> list[str]:
    """Read TES4 header MAST subrecords from a plugin (.esm/.esp/.esl)."""
    with open(path, "rb") as f:
        hdr = f.read(24)
        if len(hdr) < 24 or hdr[:4] != b"TES4":
            raise ValueError(f"{path}: not a TES4 plugin (magic={hdr[:4]!r})")
        size = struct.unpack_from("<I", hdr, 4)[0]
        body = f.read(size)
        if len(body) != size:
            raise ValueError(f"{path}: truncated TES4 header ({len(body)}/{size} B)")
    masters: list[str] = []
    pos = 0
    big_size: int | None = None
    while pos < len(body):
        if pos + 6 > len(body):
            raise ValueError(f"{path}: truncated TES4 subrecord header at {pos}")
        tag = body[pos : pos + 4]
        sz = struct.unpack_from("<H", body, pos + 4)[0]
        pos += 6
        if tag == b"XXXX":
            if sz != 4 or pos + 4 > len(body):
                raise ValueError(f"{path}: malformed XXXX at {pos - 6}")
            big_size = struct.unpack_from("<I", body, pos)[0]
            pos += 4
            continue
        if big_size is not None:
            sz = big_size
            big_size = None
        if pos + sz > len(body):
            raise ValueError(f"{path}: truncated TES4 subrecord {tag!r} at {pos}")
        if tag == b"MAST":
            raw = body[pos : pos + sz].rstrip(b"\x00")
            masters.append(raw.decode("utf-8", "replace"))
        pos += sz
    return masters


def collect_active_plugins(receipt_path: str) -> set[str]:
    """Return lowercase active plugin filenames from installed receipt (`active` and `files`)."""
    rec = load_json_bom_safe(receipt_path)
    out: set[str] = set()
    for item in rec.get("active", []):
        if isinstance(item, str) and item.strip():
            out.add(item.strip().lstrip("*").strip().lower())
    for row in rec.get("files", []):
        if isinstance(row, dict):
            p = row.get("path", "")
            if isinstance(p, str) and p.lower().endswith(_PLUGIN_EXTS):
                out.add(os.path.basename(p).lower())
    return out


def _norm_master_allowance(raw: str) -> tuple[str, str]:
    if ":" not in raw:
        raise ValueError(f"Expected '<Plugin.esm>:<Master.esm>' for --allow-new-master, got {raw!r}")
    plug, mast = raw.split(":", 1)
    return plug.strip().lower(), mast.strip().lower()


def _locate_staged_file(
    manifest_path: str,
    row: dict[str, Any],
    target: str,
    staged_root: str | None = None,
) -> tuple[str | None, list[str]]:
    m_dir = os.path.dirname(os.path.abspath(manifest_path))
    candidates = []
    if staged_root:
        candidates.append(os.path.join(staged_root, target.replace("/", "\\")))
    if isinstance(row.get("staged_path"), str):
        candidates.append(row["staged_path"])
    candidates.append(os.path.join(m_dir, "stage", target.replace("/", "\\")))
    candidates.append(os.path.join(m_dir, target.replace("/", "\\")))
    found = next((c for c in candidates if os.path.isfile(c)), None)
    return found, candidates


def validate_manifest(
    cfg: dict[str, Any],
    manifest_path: str,
    staged_root: str | None = None,
    allowed_in_flight: set[str] | None = None,
    allowed_new_masters: set[tuple[str, str]] | None = None,
    allowed_orphan_ba2: set[str] | None = None,
    round_staged_plugins: set[str] | None = None,
) -> list[str]:
    errors: list[str] = []
    allowed = {norm_rel(x) for x in (allowed_in_flight or set())}
    for x in cfg.get("allowed_in_flight_overlaps", []):
        allowed.add(norm_rel(x))

    allow_masters: set[tuple[str, str]] = set(allowed_new_masters or set())
    for x in cfg.get("allowed_new_masters", []):
        allow_masters.add(_norm_master_allowance(x))

    allow_orphans: set[str] = {norm_rel(x) for x in (allowed_orphan_ba2 or set())}
    for x in cfg.get("allowed_orphan_ba2", []):
        allow_orphans.add(norm_rel(x))

    baseline_plugins: dict[str, str] = {
        norm_rel(k): str(v) for k, v in cfg.get("baseline_plugins", {}).items()
    }

    data = load_json_bom_safe(manifest_path)
    priv_val = data.get("_private")
    if not isinstance(priv_val, str) or not priv_val.strip():
        errors.append(f"{manifest_path}: missing or empty '_private' key")

    files = data.get("files")
    if not isinstance(files, list):
        return [*errors, f"{manifest_path}: 'files' must be a list"]

    receipt_path = cfg["installed_receipt"]
    in_flight_dirs = list(cfg.get("in_flight_dirs", []))
    expected_checked = {os.path.normcase(os.path.abspath(p)) for p in [receipt_path, *in_flight_dirs]}
    game_roots: dict[str, str] = cfg["game_roots"]
    rec_index, _ = collect_receipt_index(receipt_path, game_roots)
    active_plugins = collect_active_plugins(receipt_path)
    in_flight_targets, _ = collect_in_flight_index(in_flight_dirs)

    manifest_staged_plugins: set[str] = set(round_staged_plugins or set())
    for row in files:
        if isinstance(row, dict) and isinstance(row.get("target"), str):
            t_base = os.path.basename(row["target"].replace("/", "\\")).lower()
            if t_base.endswith(_PLUGIN_EXTS):
                manifest_staged_plugins.add(t_base)

    seen_targets: set[tuple[str, str]] = set()

    for idx, row in enumerate(files):
        loc = f"{manifest_path}#files[{idx}]"
        if not isinstance(row, dict):
            errors.append(f"{loc}: entry must be an object")
            continue
        target = row.get("target")
        game = row.get("game")
        sha = row.get("sha256")
        size = row.get("size")
        replaces = row.get("replaces")
        checked = row.get("checked_against")

        if not isinstance(target, str) or not norm_rel(target).startswith("data\\"):
            errors.append(f"{loc}: 'target' must start with 'Data\\\\' (got {target!r})")
            continue
        if not isinstance(game, str) or game not in game_roots:
            errors.append(f"{loc}: unknown 'game' {game!r}")
            continue
        if not isinstance(sha, str) or len(sha) != 64:
            errors.append(f"{loc}: 'sha256' must be 64-hex string")
            continue
        if not isinstance(size, int) or size < 0:
            errors.append(f"{loc}: 'size' must be non-negative int")
            continue
        if not isinstance(checked, list):
            errors.append(f"{loc}: 'checked_against' must be a list")
        else:
            got_checked = {os.path.normcase(os.path.abspath(str(p))) for p in checked}
            missing_chk = expected_checked - got_checked
            if missing_chk:
                errors.append(f"{loc}: 'checked_against' missing {sorted(missing_chk)}")

        nrel = norm_rel(target)
        tkey = (game.lower(), nrel)
        if tkey in seen_targets:
            errors.append(f"{loc}: duplicate target {game}:{target} in same MANIFEST.json")
        seen_targets.add(tkey)

        staged_file, candidates = _locate_staged_file(manifest_path, row, target, staged_root=staged_root)
        if not staged_file:
            errors.append(f"{loc}: staged file not found at any of {candidates}")
        else:
            actual_size = os.path.getsize(staged_file)
            actual_sha = sha256_file(staged_file)
            if actual_size != size:
                errors.append(f"{loc}: staged size {actual_size} != manifest size {size}")
            if actual_sha != sha.upper():
                errors.append(f"{loc}: staged sha256 {actual_sha} != manifest sha256 {sha.upper()}")

        # Check live target on disk & receipt
        live_path = os.path.join(game_roots[game], target.replace("/", "\\"))
        exists_live = os.path.isfile(live_path)
        rec_entry = rec_index.get(tkey)
        if replaces == "new":
            if exists_live:
                errors.append(f"{loc}: marked replaces='new' but target ALREADY EXISTS on disk: {live_path}")
            if rec_entry is not None:
                errors.append(f"{loc}: marked replaces='new' but target is in installed receipt: {target}")
        elif isinstance(replaces, dict):
            rep_path = replaces.get("path")
            rep_sha = (replaces.get("sha256") or "").upper()
            if not exists_live:
                errors.append(f"{loc}: replaces dict given, but target does not exist on disk: {live_path}")
            else:
                live_sha = sha256_file(live_path)
                if live_sha != rep_sha:
                    errors.append(f"{loc}: replaces.sha256 {rep_sha} != live disk sha256 {live_sha}")
            if not isinstance(rep_path, str) or os.path.normcase(os.path.abspath(rep_path)) != os.path.normcase(os.path.abspath(live_path)):
                errors.append(f"{loc}: replaces.path {rep_path!r} != live target {live_path!r}")
            if rec_entry is not None:
                rsha = (rec_entry.get("sha256") or "").upper()
                if rsha and rsha != rep_sha:
                    errors.append(f"{loc}: replaces.sha256 {rep_sha} != receipt sha256 {rsha}")
        else:
            errors.append(f"{loc}: 'replaces' must be 'new' or {{'path': ..., 'sha256': ...}}")

        # Check in-flight collisions
        overlaps = in_flight_targets.get(nrel, [])
        if overlaps and nrel not in allowed:
            errors.append(f"{loc}: target {target} collides with in-flight staged file(s): {overlaps}")

        # Extension 2: New master dependency check on staged TES4 plugins (.esm/.esp/.esl)
        t_base = os.path.basename(target.replace("/", "\\"))
        t_low = t_base.lower()
        if staged_file and t_low.endswith(_PLUGIN_EXTS):
            try:
                staged_masters = parse_tes4_masters(staged_file)
            except ValueError as exc:
                errors.append(f"{loc}: failed to read TES4 masters from {staged_file}: {exc}")
                staged_masters = []
            # 2a. Every non-implicit master must be active in installed_receipt or staged in this round
            for m in staged_masters:
                ml = m.lower()
                if is_implicit_master(ml):
                    continue
                if ml not in active_plugins and ml not in manifest_staged_plugins:
                    if (t_low, ml) not in allow_masters:
                        errors.append(
                            f"{loc}: staged plugin {t_base} depends on inactive/unstaged master '{m}' "
                            f"(use --allow-new-master {t_base}:{m} if intentional)"
                        )
            # 2b. Compare against baseline plugin(s): live replaced plugin, matching in-flight plugins, explicit baseline_plugins
            base_paths: list[str] = []
            if isinstance(replaces, dict) and exists_live:
                base_paths.append(live_path)
            for ov in overlaps:
                if os.path.isfile(ov) and os.path.normcase(os.path.abspath(ov)) != os.path.normcase(os.path.abspath(staged_file)):
                    base_paths.append(ov)
            if nrel in baseline_plugins and os.path.isfile(baseline_plugins[nrel]):
                base_paths.append(baseline_plugins[nrel])

            seen_bp: set[str] = set()
            for bp in base_paths:
                nbp = os.path.normcase(os.path.abspath(bp))
                if nbp in seen_bp:
                    continue
                seen_bp.add(nbp)
                try:
                    base_masters = parse_tes4_masters(bp)
                except ValueError:
                    continue
                base_set = {m.lower() for m in base_masters}
                for m in staged_masters:
                    ml = m.lower()
                    if ml not in base_set and (t_low, ml) not in allow_masters:
                        errors.append(
                            f"{loc}: staged plugin {t_base} adds new master dependency '{m}' "
                            f"not in baseline {bp} (baseline={base_masters}, staged={staged_masters})"
                        )

        # Extension 3: Orphan .ba2 archive check (must be opened by an active or staged plugin)
        if t_low.endswith(".ba2") and nrel not in allow_orphans:
            bm = _RE_BA2_PLUGIN_ARCHIVE.match(t_base)
            if not bm:
                errors.append(
                    f"{loc}: orphan archive {target} does not match a plugin-opened BA2 name "
                    f"('<Plugin> - Main/Textures/Voices_xx/Localization.ba2')"
                )
            else:
                stem_low = bm.group("stem").strip().lower()
                candidates_plug = [f"{stem_low}{ext}" for ext in _PLUGIN_EXTS]
                opened_by_active = any(is_implicit_master(cp) or cp in active_plugins for cp in candidates_plug)
                opened_by_staged = any(cp in manifest_staged_plugins for cp in candidates_plug)
                if not (opened_by_active or opened_by_staged):
                    errors.append(
                        f"{loc}: orphan archive {target} has no active or staged plugin opening it "
                        f"(checked {candidates_plug} against active receipt and staged manifests)"
                    )

    return errors


def validate_round_manifests(
    cfg: dict[str, Any],
    manifest_paths: list[str],
    staged_root: str | None = None,
    allowed_in_flight: set[str] | None = None,
    allowed_intra_round: set[str] | None = None,
    allowed_new_masters: set[tuple[str, str]] | None = None,
    allowed_orphan_ba2: set[str] | None = None,
) -> tuple[list[str], dict[str, list[str]]]:
    """Validate multiple manifests together, enforcing intra-round duplicate target checks and cross-manifest plugin/archive pairing."""
    allow_intra = {norm_rel(x) for x in (allowed_intra_round or set())}
    for x in cfg.get("allowed_intra_round_targets", []):
        allow_intra.add(norm_rel(x))

    # Pre-scan all manifests to collect staged plugin basenames and detect intra-round duplicate targets
    round_staged_plugins: set[str] = set()
    target_owners: dict[tuple[str, str], list[str]] = {}
    pre_errors: list[str] = []

    for mp in manifest_paths:
        try:
            mdata = load_json_bom_safe(mp)
        except Exception as exc:
            pre_errors.append(f"{mp}: failed to load JSON: {exc}")
            continue
        mfiles = mdata.get("files")
        if not isinstance(mfiles, list):
            continue
        for row in mfiles:
            if not isinstance(row, dict):
                continue
            target = row.get("target")
            game = row.get("game")
            if isinstance(target, str) and isinstance(game, str):
                nrel = norm_rel(target)
                tkey = (game.lower(), nrel)
                target_owners.setdefault(tkey, []).append(mp)
                t_base = os.path.basename(target.replace("/", "\\")).lower()
                if t_base.endswith(_PLUGIN_EXTS):
                    round_staged_plugins.add(t_base)

    # Extension 1: Intra-round duplicate targets across manifests
    for (game_low, nrel), owners in sorted(target_owners.items()):
        uniq_owners = list(dict.fromkeys(owners))
        if len(uniq_owners) > 1 and nrel not in allow_intra:
            pre_errors.append(
                f"Intra-round duplicate target {game_low}:{nrel} declared in {len(uniq_owners)} manifests: "
                f"{uniq_owners} (use --allow-intra-round-target {nrel} if intentional)"
            )

    per_manifest: dict[str, list[str]] = {}
    all_errors: list[str] = list(pre_errors)
    for mp in manifest_paths:
        errs = validate_manifest(
            cfg,
            mp,
            staged_root=staged_root,
            allowed_in_flight=allowed_in_flight,
            allowed_new_masters=allowed_new_masters,
            allowed_orphan_ba2=allowed_orphan_ba2,
            round_staged_plugins=round_staged_plugins,
        )
        per_manifest[mp] = errs
        all_errors.extend(errs)

    return all_errors, per_manifest


_RE_REQ_HEADING = re.compile(r"^##\s+Request\b", re.MULTILINE)
_RE_CITATION = re.compile(r"`([^`\r\n]+?):(\d+)(?:-(\d+))?\s*@\s*([0-9a-fA-F]{7,40})`")
_RE_OLD_BLOCK = re.compile(
    r"(?:\*\*Anchor\s*/\s*Old text[^:\n]*:\*\*|\*\*Old text[^:\n]*:\*\*|\*\*Anchor[^:\n]*:\*\*)\s*\r?\n```[^\r\n]*\r?\n(.*?)\r?\n```",
    re.DOTALL,
)
_RE_CHECKED_LINE = re.compile(r"checked_against\s*:\s*(.+)", re.IGNORECASE)
_RE_NOT_PRESENT = re.compile(r"not_already_present\s*:\s*(.+)", re.IGNORECASE)


def validate_requests(cfg: dict[str, Any], requests_path: str, allow_empty: bool = False) -> list[str]:
    ref_wt = cfg["reference_worktree"]
    ref_sha = cfg["reference_sha"].lower()
    errors = check_ref_worktree(ref_wt, ref_sha)
    if errors:
        return errors

    with open(requests_path, "r", encoding="utf-8") as f:
        text = f.read()

    splits = list(_RE_REQ_HEADING.finditer(text))
    if not splits:
        if allow_empty:
            return []
        return [f"{requests_path}: no '## Request ...' blocks found"]

    receipt_path = cfg["installed_receipt"]
    in_flight_dirs = list(cfg.get("in_flight_dirs", []))
    required_basenames = [os.path.basename(os.path.normpath(p)).lower() for p in [receipt_path, *in_flight_dirs]]

    _, pex_blobs = collect_receipt_index(receipt_path, cfg["game_roots"])
    _, inflight_blobs = collect_in_flight_index(in_flight_dirs)
    all_blobs = pex_blobs + inflight_blobs

    for i, m in enumerate(splits):
        start_pos = m.start()
        end_pos = splits[i + 1].start() if i + 1 < len(splits) else len(text)
        block = text[start_pos:end_pos]
        title = block.splitlines()[0].strip()

        cites = list(_RE_CITATION.finditer(block))
        if not cites:
            errors.append(f"{requests_path} ({title}): missing `<path>:<line> @ {ref_sha}` citation")
            continue

        chk_m = _RE_CHECKED_LINE.search(block)
        if not chk_m:
            errors.append(f"{requests_path} ({title}): missing 'checked_against:' line")
        else:
            chk_low = chk_m.group(1).lower()
            for req_base in required_basenames:
                if req_base not in chk_low:
                    errors.append(f"{requests_path} ({title}): checked_against missing '{req_base}'")

        old_blocks = [b.group(1) for b in _RE_OLD_BLOCK.finditer(block)]
        if not old_blocks:
            errors.append(f"{requests_path} ({title}): missing '**Anchor / Old text:**' fenced block")

        for idx_c, cm in enumerate(cites):
            rel_file = cm.group(1).strip().replace("\\", "/")
            line_start = int(cm.group(2))
            line_end = int(cm.group(3)) if cm.group(3) else line_start
            cite_sha = cm.group(4).lower()
            if not cite_sha.startswith(ref_sha) and not ref_sha.startswith(cite_sha):
                errors.append(f"{requests_path} ({title}): citation sha {cite_sha} != pinned {ref_sha}")
                continue
            full_src = os.path.join(ref_wt, rel_file.replace("/", os.sep))
            if not os.path.isfile(full_src):
                errors.append(f"{requests_path} ({title}): cited file does not exist in ref worktree: {rel_file}")
                continue
            with open(full_src, "r", encoding="utf-8", errors="replace") as sf:
                src_lines = sf.read().splitlines()
            if line_start < 1 or line_end < line_start or line_end > len(src_lines):
                errors.append(
                    f"{requests_path} ({title}): line range {line_start}-{line_end} out of bounds (1..{len(src_lines)}) for {rel_file}"
                )
                continue
            if idx_c < len(old_blocks):
                expected_slice = "\n".join(src_lines[line_start - 1 : line_end])
                got_slice = "\n".join(old_blocks[idx_c].splitlines())
                if got_slice != expected_slice:
                    errors.append(
                        f"{requests_path} ({title}): verbatim anchor mismatch at {rel_file}:{line_start}-{line_end} @ {ref_sha}\n"
                        f"  expected: {expected_slice!r}\n  got:      {got_slice!r}"
                    )

        for npm in _RE_NOT_PRESENT.finditer(block):
            raw_toks = [t.strip().strip("`") for t in npm.group(1).split(",") if t.strip()]
            for tok in raw_toks:
                tb = tok.encode("utf-8")
                for label, blob in all_blobs:
                    if tb in blob:
                        errors.append(
                            f"{requests_path} ({title}): requested new symbol/record '{tok}' is ALREADY PRESENT in {label}"
                        )
                        break

    return errors


def _make_minimal_tes4(masters: list[str], extra_payload: bytes = b"") -> bytes:
    """Build a minimal valid TES4 header with HEDR + MAST subrecords."""
    subs = [b"HEDR" + struct.pack("<H", 12) + struct.pack("<fII", 0.96, 0, 0x800)]
    for m in masters:
        mb = m.encode("utf-8") + b"\x00"
        subs.append(b"MAST" + struct.pack("<H", len(mb)) + mb)
        subs.append(b"DATA" + struct.pack("<HQ", 8, 0))
    if extra_payload:
        subs.append(b"SNAM" + struct.pack("<H", len(extra_payload)) + extra_payload)
    body = b"".join(subs)
    hdr = struct.pack("<4sIIIIHH", b"TES4", len(body), 0x1, 0, 0, 576, 0)
    return hdr + body


def _make_minimal_gnrl_ba2(path: str, entry_name: str, payload: bytes) -> None:
    packed = zlib.compress(payload)
    name_bytes = entry_name.encode("latin1")
    hdr = struct.pack("<4sI4sIQ", b"BTDX", 1, b"GNRL", 1, 24 + 36)
    rec = struct.pack(
        "<I4sIIQIII",
        0,
        b"pex\x00",
        0,
        0x00100100,
        24 + 36 + 2 + len(name_bytes),
        len(packed),
        len(payload),
        0xBAADF00D,
    )
    nt = struct.pack("<H", len(name_bytes)) + name_bytes
    with open(path, "wb") as f:
        f.write(hdr + rec + nt + packed)


def run_selftest(work_dir: str | None = None) -> int:
    parent = work_dir or tempfile.gettempdir()
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix="chk_fit_") as td:
        sf_root = os.path.join(td, "Starfield")
        fo4_root = os.path.join(td, "Fallout4")
        os.makedirs(os.path.join(sf_root, "Data"), exist_ok=True)
        os.makedirs(os.path.join(fo4_root, "Data"), exist_ok=True)

        # Live files on disk (valid TES4 plugins)
        live_esm = os.path.join(sf_root, "Data", "ExistingMod.esm")
        with open(live_esm, "wb") as f:
            f.write(_make_minimal_tes4(["Starfield.esm"], b"V1"))
        live_ba2 = os.path.join(sf_root, "Data", "ExistingMod - Main.ba2")
        _make_minimal_gnrl_ba2(live_ba2, "scripts/already_installed.pex", b"PEX_HEADER_AlreadyInstalledSymbol_END")
        extra_active_esm = os.path.join(sf_root, "Data", "ExtraMaster.esm")
        with open(extra_active_esm, "wb") as f:
            f.write(_make_minimal_tes4(["Starfield.esm"], b"EXTRA"))

        # UTF-8 BOM receipt
        rec_path = os.path.join(td, "installed-receipt.json")
        rec_obj = {
            "active": ["ExistingMod.esm", "ExtraMaster.esm"],
            "files": [
                {"path": live_esm, "sha256": sha256_file(live_esm), "size": os.path.getsize(live_esm)},
                {"path": live_ba2, "sha256": sha256_file(live_ba2), "size": os.path.getsize(live_ba2)},
                {"path": extra_active_esm, "sha256": sha256_file(extra_active_esm), "size": os.path.getsize(extra_active_esm)},
            ],
        }
        with open(rec_path, "w", encoding="utf-8-sig") as f:
            json.dump(rec_obj, f)

        # In-flight folder
        inflight = os.path.join(td, "update-inflight-fix3")
        os.makedirs(os.path.join(inflight, "install", "Data"), exist_ok=True)
        inflight_esm = os.path.join(inflight, "install", "Data", "InFlightOnly.esm")
        with open(inflight_esm, "wb") as f:
            f.write(_make_minimal_tes4(["Starfield.esm"], b"AlreadyStagedPack_0xBE6"))

        # Synthetic reference git worktree
        ref_wt = os.path.join(td, "ref_wt")
        os.makedirs(os.path.join(ref_wt, "scripts", "doors"), exist_ok=True)
        sample_src = os.path.join(ref_wt, "scripts", "doors", "SampleController.txt")
        with open(sample_src, "w", encoding="utf-8") as f:
            f.write("line1_alpha\nline2_target_anchor\nline3_omega\n")
        subprocess.check_call(["git", "-C", ref_wt, "init", "-q"])
        subprocess.check_call(["git", "-C", ref_wt, "config", "user.email", "test@example.invalid"])
        subprocess.check_call(["git", "-C", ref_wt, "config", "user.name", "Test"])
        subprocess.check_call(["git", "-C", ref_wt, "add", "."])
        subprocess.check_call(["git", "-C", ref_wt, "commit", "-q", "-m", "init"])
        ref_sha = subprocess.check_output(["git", "-C", ref_wt, "rev-parse", "HEAD"], text=True).strip()[:8]

        cfg = {
            "installed_receipt": rec_path,
            "game_roots": {"Starfield": sf_root, "Fallout4": fo4_root},
            "in_flight_dirs": [inflight],
            "reference_worktree": ref_wt,
            "reference_sha": ref_sha,
        }

        # Staged outputs for valid manifest (BrandNew.esm opens BrandNew - Textures.ba2)
        st_dir = os.path.join(td, "item_valid", "stage", "Data")
        os.makedirs(st_dir, exist_ok=True)
        new_esm = os.path.join(st_dir, "BrandNew.esm")
        with open(new_esm, "wb") as f:
            f.write(_make_minimal_tes4(["Starfield.esm"], b"NEW"))
        new_ba2 = os.path.join(st_dir, "BrandNew - Textures.ba2")
        with open(new_ba2, "wb") as f:
            f.write(b"BTDX_NEW_TEXTURES")
        upd_esm = os.path.join(st_dir, "ExistingMod.esm")
        with open(upd_esm, "wb") as f:
            f.write(_make_minimal_tes4(["Starfield.esm"], b"V2"))

        valid_manifest = os.path.join(td, "item_valid", "MANIFEST.json")
        with open(valid_manifest, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "_private": "synthetic selftest notice",
                    "files": [
                        {
                            "target": "Data\\BrandNew.esm",
                            "game": "Starfield",
                            "sha256": sha256_file(new_esm),
                            "size": os.path.getsize(new_esm),
                            "replaces": "new",
                            "checked_against": [rec_path, inflight],
                        },
                        {
                            "target": "Data\\BrandNew - Textures.ba2",
                            "game": "Starfield",
                            "sha256": sha256_file(new_ba2),
                            "size": os.path.getsize(new_ba2),
                            "replaces": "new",
                            "checked_against": [rec_path, inflight],
                        },
                        {
                            "target": "Data\\ExistingMod.esm",
                            "game": "Starfield",
                            "sha256": sha256_file(upd_esm),
                            "size": os.path.getsize(upd_esm),
                            "replaces": {"path": live_esm, "sha256": sha256_file(live_esm)},
                            "checked_against": [rec_path, inflight],
                        },
                    ],
                },
                f,
            )

        errs_ok, _ = validate_round_manifests(cfg, [valid_manifest])
        if errs_ok:
            print("SELFTEST FAIL: valid manifest rejected:", errs_ok)
            return 1

        # Fault 1: replaces='new' on existing disk file
        bad_m1 = os.path.join(td, "item_valid", "BAD_M1.json")
        with open(bad_m1, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "_private": "synthetic",
                    "files": [
                        {
                            "target": "Data\\ExistingMod.esm",
                            "game": "Starfield",
                            "sha256": sha256_file(upd_esm),
                            "size": os.path.getsize(upd_esm),
                            "replaces": "new",
                            "checked_against": [rec_path, inflight],
                        }
                    ],
                },
                f,
            )
        if not validate_manifest(cfg, bad_m1):
            print("SELFTEST FAIL: Fault 1 (replaces=new on existing file) did not FAIL")
            return 1

        # Fault 2: wrong replaces.sha256
        bad_m2 = os.path.join(td, "item_valid", "BAD_M2.json")
        with open(bad_m2, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "_private": "synthetic",
                    "files": [
                        {
                            "target": "Data\\ExistingMod.esm",
                            "game": "Starfield",
                            "sha256": sha256_file(upd_esm),
                            "size": os.path.getsize(upd_esm),
                            "replaces": {"path": live_esm, "sha256": "0" * 64},
                            "checked_against": [rec_path, inflight],
                        }
                    ],
                },
                f,
            )
        if not validate_manifest(cfg, bad_m2):
            print("SELFTEST FAIL: Fault 2 (wrong replaces.sha256) did not FAIL")
            return 1

        # Fault 3: undeclared in-flight collision
        collide_file = os.path.join(st_dir, "InFlightOnly.esm")
        with open(collide_file, "wb") as f:
            f.write(_make_minimal_tes4(["Starfield.esm"], b"COLLIDE"))
        bad_m3 = os.path.join(td, "item_valid", "BAD_M3.json")
        with open(bad_m3, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "_private": "synthetic",
                    "files": [
                        {
                            "target": "Data\\InFlightOnly.esm",
                            "game": "Starfield",
                            "sha256": sha256_file(collide_file),
                            "size": os.path.getsize(collide_file),
                            "replaces": "new",
                            "checked_against": [rec_path, inflight],
                        }
                    ],
                },
                f,
            )
        if not validate_manifest(cfg, bad_m3):
            print("SELFTEST FAIL: Fault 3 (in-flight collision) did not FAIL")
            return 1

        # Fault 4 & 5: requests
        req_ok = os.path.join(td, "requests-ok.md")
        with open(req_ok, "w", encoding="utf-8") as f:
            f.write(
                f"## Request 1 — Sample\n"
                f"- Citation: `scripts/doors/SampleController.txt:2-3 @ {ref_sha}`\n"
                f"- checked_against: `{rec_path}`, `{inflight}`\n"
                f"- not_already_present: `BrandNewHelperHook`\n"
                f"**Anchor / Old text:**\n"
                f"```text\nline2_target_anchor\nline3_omega\n```\n"
            )
        errs_req_ok = validate_requests(cfg, req_ok)
        if errs_req_ok:
            print("SELFTEST FAIL: valid request rejected:", errs_req_ok)
            return 1

        req_bad_line = os.path.join(td, "requests-bad-line.md")
        with open(req_bad_line, "w", encoding="utf-8") as f:
            f.write(
                f"## Request 1 — Stale Line\n"
                f"- Citation: `scripts/doors/SampleController.txt:1-2 @ {ref_sha}`\n"
                f"- checked_against: `{rec_path}`, `{inflight}`\n"
                f"**Anchor / Old text:**\n"
                f"```text\nline2_target_anchor\nline3_omega\n```\n"
            )
        if not validate_requests(cfg, req_bad_line):
            print("SELFTEST FAIL: Fault 4 (stale line anchor) did not FAIL")
            return 1

        req_dup = os.path.join(td, "requests-dup.md")
        with open(req_dup, "w", encoding="utf-8") as f:
            f.write(
                f"## Request 1 — Already Installed\n"
                f"- Citation: `scripts/doors/SampleController.txt:2 @ {ref_sha}`\n"
                f"- checked_against: `{rec_path}`, `{inflight}`\n"
                f"- not_already_present: `AlreadyStagedPack_0xBE6`\n"
                f"**Anchor / Old text:**\n"
                f"```text\nline2_target_anchor\n```\n"
            )
        if not validate_requests(cfg, req_dup):
            print("SELFTEST FAIL: Fault 5 (already staged symbol) did not FAIL")
            return 1

        # Fault 6 (Round 4 extension 1): two stages in one round with the same target
        st_dir2 = os.path.join(td, "item_dup", "stage", "Data")
        os.makedirs(st_dir2, exist_ok=True)
        upd_esm_b = os.path.join(st_dir2, "ExistingMod.esm")
        with open(upd_esm_b, "wb") as f:
            f.write(_make_minimal_tes4(["Starfield.esm"], b"V2_ALT"))
        dup_manifest = os.path.join(td, "item_dup", "MANIFEST.json")
        with open(dup_manifest, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "_private": "synthetic",
                    "files": [
                        {
                            "target": "Data\\ExistingMod.esm",
                            "game": "Starfield",
                            "sha256": sha256_file(upd_esm_b),
                            "size": os.path.getsize(upd_esm_b),
                            "replaces": {"path": live_esm, "sha256": sha256_file(live_esm)},
                            "checked_against": [rec_path, inflight],
                        }
                    ],
                },
                f,
            )
        errs_f6, _ = validate_round_manifests(cfg, [valid_manifest, dup_manifest])
        if not any("Intra-round duplicate target" in e for e in errs_f6):
            print("SELFTEST FAIL: Fault 6 (intra-round duplicate target) did not FAIL:", errs_f6)
            return 1
        errs_f6_allow, _ = validate_round_manifests(
            cfg, [valid_manifest, dup_manifest], allowed_intra_round={"Data\\ExistingMod.esm"}
        )
        if errs_f6_allow:
            print("SELFTEST FAIL: Fault 6 allowance did not PASS:", errs_f6_allow)
            return 1

        # Fault 7 (Round 4 extension 2): staged ESM adds a new master dependency vs baseline
        st_dir3 = os.path.join(td, "item_newmast", "stage", "Data")
        os.makedirs(st_dir3, exist_ok=True)
        newmast_esm = os.path.join(st_dir3, "ExistingMod.esm")
        with open(newmast_esm, "wb") as f:
            f.write(_make_minimal_tes4(["Starfield.esm", "ExtraMaster.esm"], b"V3"))
        m_f7 = os.path.join(td, "item_newmast", "MANIFEST.json")
        with open(m_f7, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "_private": "synthetic",
                    "files": [
                        {
                            "target": "Data\\ExistingMod.esm",
                            "game": "Starfield",
                            "sha256": sha256_file(newmast_esm),
                            "size": os.path.getsize(newmast_esm),
                            "replaces": {"path": live_esm, "sha256": sha256_file(live_esm)},
                            "checked_against": [rec_path, inflight],
                        }
                    ],
                },
                f,
            )
        errs_f7 = validate_manifest(cfg, m_f7)
        if not any("adds new master dependency" in e for e in errs_f7):
            print("SELFTEST FAIL: Fault 7 (new master dependency) did not FAIL:", errs_f7)
            return 1
        errs_f7_allow = validate_manifest(
            cfg, m_f7, allowed_new_masters={("existingmod.esm", "extramaster.esm")}
        )
        if errs_f7_allow:
            print("SELFTEST FAIL: Fault 7 allowance did not PASS:", errs_f7_allow)
            return 1

        # Fault 8 (Round 4 extension 3): orphan .ba2 archive opened by no active or staged plugin
        st_dir4 = os.path.join(td, "item_orphan", "stage", "Data")
        os.makedirs(st_dir4, exist_ok=True)
        orphan_ba2 = os.path.join(st_dir4, "OrphanClips - Main.ba2")
        with open(orphan_ba2, "wb") as f:
            f.write(b"BTDX_ORPHAN_CLIPS")
        m_f8 = os.path.join(td, "item_orphan", "MANIFEST.json")
        with open(m_f8, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "_private": "synthetic",
                    "files": [
                        {
                            "target": "Data\\OrphanClips - Main.ba2",
                            "game": "Starfield",
                            "sha256": sha256_file(orphan_ba2),
                            "size": os.path.getsize(orphan_ba2),
                            "replaces": "new",
                            "checked_against": [rec_path, inflight],
                        }
                    ],
                },
                f,
            )
        errs_f8 = validate_manifest(cfg, m_f8)
        if not any("orphan archive" in e for e in errs_f8):
            print("SELFTEST FAIL: Fault 8 (orphan BA2) did not FAIL:", errs_f8)
            return 1

    print("SELFTEST PASS: valid manifest + valid request PASS; 8/8 planted faults FAIL (incl. intra-round dup, new master, orphan BA2)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="FO4SF install-fit, manifest, and request anchor gate")
    ap.add_argument("--config", help="Path to install_fit_config.json")
    ap.add_argument("--probe-target", action="append", default=[], help="Probe <Game>:<Data\\rel> before writing manifest")
    ap.add_argument("--check-manifest", action="append", default=[], help="Validate MANIFEST.json path(s)")
    ap.add_argument("--round-dir", help="Optional round folder to auto-discover item*/MANIFEST.json files")
    ap.add_argument("--staged-root", help="Optional explicit stage root directory")
    ap.add_argument("--allow-in-flight-target", action="append", default=[], help="Allow specific in-flight A/B overlap target")
    ap.add_argument("--allow-intra-round-target", action="append", default=[], help="Allow specific target staged by >1 manifest in one round")
    ap.add_argument("--allow-new-master", action="append", default=[], help="Allow <Plugin.esm>:<Master.esm> new master dependency")
    ap.add_argument("--allow-orphan-ba2", action="append", default=[], help="Allow specific orphan .ba2 archive target")
    ap.add_argument("--check-requests", help="Validate requests-for-claude.md anchors and citations")
    ap.add_argument("--allow-empty-requests", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--work-dir", help="Temp parent folder on D: for --selftest")
    args = ap.parse_args(argv)

    if args.selftest:
        return run_selftest(args.work_dir)

    if not args.config:
        ap.error("--config is required unless --selftest is used")

    cfg = load_json_bom_safe(args.config)
    all_errors: list[str] = []
    all_errors.extend(check_ref_worktree(cfg["reference_worktree"], cfg["reference_sha"]))

    for spec in args.probe_target:
        info = probe_target(cfg, spec)
        print("PROBE:", json.dumps(info, indent=2))

    manifests = list(args.check_manifest)
    if args.round_dir:
        rdir = Path(args.round_dir)
        for sub in sorted(rdir.iterdir()):
            if sub.is_dir() and sub.name.lower().startswith("item"):
                cand = sub / "MANIFEST.json"
                if cand.is_file():
                    s = str(cand)
                    if s not in manifests:
                        manifests.append(s)

    allowed_in_flight = set(args.allow_in_flight_target)
    allowed_intra = set(args.allow_intra_round_target)
    allowed_masters = {_norm_master_allowance(x) for x in args.allow_new_master}
    allowed_orphans = set(args.allow_orphan_ba2)

    if manifests:
        m_errs, per_m = validate_round_manifests(
            cfg,
            manifests,
            staged_root=args.staged_root,
            allowed_in_flight=allowed_in_flight,
            allowed_intra_round=allowed_intra,
            allowed_new_masters=allowed_masters,
            allowed_orphan_ba2=allowed_orphans,
        )
        for mp in manifests:
            if not per_m.get(mp):
                print(f"MANIFEST PASS: {mp}")
        all_errors.extend(m_errs)

    if args.check_requests:
        errs = validate_requests(cfg, args.check_requests, allow_empty=args.allow_empty_requests)
        if errs:
            all_errors.extend(errs)
        else:
            print(f"REQUESTS PASS: {args.check_requests}")

    if all_errors:
        for e in all_errors:
            print("FAIL:", e)
        return 1

    print("INSTALL_FIT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
