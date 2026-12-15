"""Install-fit, disk-target, in-flight collision, and reference-SHA anchor gate.

Verifies MANIFEST.json entries and requests-for-claude.md blocks against:
1. Target game Data\\ paths on live disk;
2. Live installed receipt JSON (including UTF-8 BOM receipts and BA2 .pex entries);
3. Staged in-flight update directories;
4. Pinned read-only reference Git worktree HEAD SHA and verbatim line-range anchors.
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


def validate_manifest(
    cfg: dict[str, Any],
    manifest_path: str,
    staged_root: str | None = None,
    allowed_in_flight: set[str] | None = None,
) -> list[str]:
    errors: list[str] = []
    allowed = {norm_rel(x) for x in (allowed_in_flight or set())}
    for x in cfg.get("allowed_in_flight_overlaps", []):
        allowed.add(norm_rel(x))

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
    in_flight_targets, _ = collect_in_flight_index(in_flight_dirs)

    m_dir = os.path.dirname(os.path.abspath(manifest_path))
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

        tkey = (game.lower(), norm_rel(target))
        if tkey in seen_targets:
            errors.append(f"{loc}: duplicate target {game}:{target} in same MANIFEST.json")
        seen_targets.add(tkey)

        # Locate staged file on disk
        candidates = []
        if staged_root:
            candidates.append(os.path.join(staged_root, target.replace("/", "\\")))
        if isinstance(row.get("staged_path"), str):
            candidates.append(row["staged_path"])
        candidates.append(os.path.join(m_dir, "stage", target.replace("/", "\\")))
        candidates.append(os.path.join(m_dir, target.replace("/", "\\")))
        staged_file = next((c for c in candidates if os.path.isfile(c)), None)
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
        overlaps = in_flight_targets.get(norm_rel(target), [])
        if overlaps and norm_rel(target) not in allowed:
            errors.append(f"{loc}: target {target} collides with in-flight staged file(s): {overlaps}")

    return errors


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

        # Live files on disk
        live_esm = os.path.join(sf_root, "Data", "ExistingMod.esm")
        with open(live_esm, "wb") as f:
            f.write(b"TES4_LIVE_BYTES_V1")
        live_ba2 = os.path.join(sf_root, "Data", "ExistingMod - Main.ba2")
        _make_minimal_gnrl_ba2(live_ba2, "scripts/already_installed.pex", b"PEX_HEADER_AlreadyInstalledSymbol_END")

        # UTF-8 BOM receipt
        rec_path = os.path.join(td, "installed-receipt.json")
        rec_obj = {
            "files": [
                {"path": live_esm, "sha256": sha256_file(live_esm), "size": os.path.getsize(live_esm)},
                {"path": live_ba2, "sha256": sha256_file(live_ba2), "size": os.path.getsize(live_ba2)},
            ]
        }
        with open(rec_path, "w", encoding="utf-8-sig") as f:
            json.dump(rec_obj, f)

        # In-flight folder
        inflight = os.path.join(td, "update-inflight-fix3")
        os.makedirs(os.path.join(inflight, "install", "Data"), exist_ok=True)
        inflight_esm = os.path.join(inflight, "install", "Data", "InFlightOnly.esm")
        with open(inflight_esm, "wb") as f:
            f.write(b"TES4_INFLIGHT_AlreadyStagedPack_0xBE6")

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

        # Staged outputs for valid manifest
        st_dir = os.path.join(td, "item_valid", "stage", "Data")
        os.makedirs(st_dir, exist_ok=True)
        new_ba2 = os.path.join(st_dir, "BrandNew - Textures.ba2")
        with open(new_ba2, "wb") as f:
            f.write(b"BTDX_NEW_TEXTURES")
        upd_esm = os.path.join(st_dir, "ExistingMod.esm")
        with open(upd_esm, "wb") as f:
            f.write(b"TES4_LIVE_BYTES_V2")

        valid_manifest = os.path.join(td, "item_valid", "MANIFEST.json")
        with open(valid_manifest, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "_private": "synthetic selftest notice",
                    "files": [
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

        errs_ok = validate_manifest(cfg, valid_manifest)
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
            f.write(b"COLLIDE")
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

        # Valid request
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

        # Fault 4: stale line number in request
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

        # Fault 5: requesting work already installed in .pex or staged in fix3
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

    print("SELFTEST PASS: valid manifest + valid request PASS; 5/5 planted faults FAIL")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="FO4SF install-fit, manifest, and request anchor gate")
    ap.add_argument("--config", help="Path to install_fit_config.json")
    ap.add_argument("--probe-target", action="append", default=[], help="Probe <Game>:<Data\\rel> before writing manifest")
    ap.add_argument("--check-manifest", action="append", default=[], help="Validate MANIFEST.json path(s)")
    ap.add_argument("--staged-root", help="Optional explicit stage root directory")
    ap.add_argument("--allow-in-flight-target", action="append", default=[], help="Allow specific in-flight A/B overlap target")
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

    allowed_set = set(args.allow_in_flight_target)
    for mp in args.check_manifest:
        errs = validate_manifest(cfg, mp, staged_root=args.staged_root, allowed_in_flight=allowed_set)
        if errs:
            all_errors.extend(errs)
        else:
            print(f"MANIFEST PASS: {mp}")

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
