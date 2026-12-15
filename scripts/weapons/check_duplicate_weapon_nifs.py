"""Duplicate weapon NIF detector across ordered BA2 archives.

Scans an ordered sequence of BA2 archives (from earliest-mounted to latest-mounted
in active load order) for duplicate `.nif` asset paths, optionally filtered by a
normalized path prefix. Reports every duplicate path, classifies each duplicate as
`byte-identical` or `byte-distinct` via SHA-256 digests, and identifies the
winning (latest-mounted) archive vs shadowed earlier archives.

Exit codes:
  0 - Zero duplicate `.nif` paths detected (or `--selftest` succeeded).
  1 - One or more duplicate `.nif` paths detected (or `--selftest` failed).
  2 - Configuration or archive read error.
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
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fo4sf.ba2 import Ba2, Ba2Error  # noqa: E402


def norm_asset_path(raw: str) -> str:
    """Normalize an archive entry path to lowercase backslash-separated relative form."""
    s = raw.strip().replace("/", "\\").lower()
    while "\\\\" in s:
        s = s.replace("\\\\", "\\")
    s = s.lstrip("\\")
    if s.startswith("data\\"):
        s = s[5:]
    return s


def norm_prefix(raw: str | None) -> str:
    """Normalize an optional directory or path prefix for matching."""
    if not raw:
        return ""
    return norm_asset_path(raw)


@dataclass(frozen=True)
class ArchiveSpec:
    label: str
    path: str
    plugin: str = ""
    source: str = ""


@dataclass(frozen=True)
class NifOccurrence:
    archive_label: str
    archive_path: str
    plugin: str
    source: str
    load_index: int
    entry_name: str
    size: int
    sha256: str

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "archive": self.archive_label,
            "path": self.archive_path,
            "load_index": self.load_index,
            "entry_name": self.entry_name,
            "size": self.size,
            "sha256": self.sha256,
        }
        if self.plugin:
            out["plugin"] = self.plugin
        if self.source:
            out["source"] = self.source
        return out


def parse_archive_specs(raw_list: Sequence[Any]) -> list[ArchiveSpec]:
    specs: list[ArchiveSpec] = []
    for idx, item in enumerate(raw_list):
        if isinstance(item, str):
            p = item.strip()
            if not p:
                raise ValueError(f"Empty archive path at index {idx}")
            specs.append(ArchiveSpec(label=os.path.basename(p), path=p))
        elif isinstance(item, dict):
            p = str(item.get("path", "")).strip()
            if not p:
                raise ValueError(f"Missing 'path' in archive entry at index {idx}")
            lbl = str(item.get("label") or os.path.basename(p)).strip()
            plug = str(item.get("plugin") or "").strip()
            src = str(item.get("source") or "").strip()
            specs.append(ArchiveSpec(label=lbl, path=p, plugin=plug, source=src))
        else:
            raise ValueError(f"Unsupported archive specification at index {idx}: {type(item).__name__}")
    return specs


def scan_archive_set(
    archives: Sequence[ArchiveSpec],
    prefix: str = "",
    set_name: str = "default",
) -> dict[str, Any]:
    """Scan ordered BA2 archives for duplicate `.nif` paths.

    Archives must be supplied in mount order (index 0 = earliest mounted,
    index N-1 = latest mounted). Under archive index replacement semantics,
    the highest `load_index` occurrence wins at runtime.
    """
    npref = norm_prefix(prefix)
    by_path: dict[str, list[NifOccurrence]] = {}
    archive_summaries: list[dict[str, Any]] = []
    total_scanned = 0

    for load_idx, spec in enumerate(archives):
        if not os.path.isfile(spec.path):
            raise FileNotFoundError(f"Archive not found: {spec.path}")
        ba2 = Ba2(spec.path)
        matched_in_archive = 0
        for entry in ba2.entries:
            npath = norm_asset_path(entry.name)
            if not npath.endswith(".nif"):
                continue
            if npref and not npath.startswith(npref):
                continue
            payload = ba2.read(entry.name)
            digest = hashlib.sha256(payload).hexdigest().upper()
            occ = NifOccurrence(
                archive_label=spec.label,
                archive_path=spec.path,
                plugin=spec.plugin,
                source=spec.source,
                load_index=load_idx,
                entry_name=entry.name,
                size=len(payload),
                sha256=digest,
            )
            by_path.setdefault(npath, []).append(occ)
            matched_in_archive += 1
            total_scanned += 1
        arch_info: dict[str, Any] = {
            "load_index": load_idx,
            "label": spec.label,
            "path": spec.path,
            "kind": ba2.kind,
            "version": ba2.version,
            "total_entries": len(ba2.entries),
            "matching_nifs": matched_in_archive,
        }
        if spec.plugin:
            arch_info["plugin"] = spec.plugin
        if spec.source:
            arch_info["source"] = spec.source
        archive_summaries.append(arch_info)

    duplicates: list[dict[str, Any]] = []
    byte_identical_count = 0
    byte_distinct_count = 0

    for npath in sorted(by_path):
        occs = by_path[npath]
        if len(occs) < 2:
            continue
        unique_shas = sorted({o.sha256 for o in occs})
        is_identical = len(unique_shas) == 1
        if is_identical:
            byte_identical_count += 1
            classification = "byte-identical"
        else:
            byte_distinct_count += 1
            classification = "byte-distinct"
        winner = occs[-1]
        shadowed = [o.archive_label for o in occs[:-1]]
        duplicates.append(
            {
                "nif_path": npath,
                "occurrence_count": len(occs),
                "classification": classification,
                "unique_sha256_count": len(unique_shas),
                "winning_archive": winner.archive_label,
                "winning_load_index": winner.load_index,
                "winning_sha256": winner.sha256,
                "winning_size": winner.size,
                "shadowed_archives": shadowed,
                "occurrences": [o.to_dict() for o in occs],
            }
        )

    dup_count = len(duplicates)
    return {
        "set_name": set_name,
        "prefix": npref,
        "status": "PASS" if dup_count == 0 else "FAIL",
        "archive_count": len(archives),
        "total_matching_nif_entries": total_scanned,
        "unique_matching_nif_paths": len(by_path),
        "duplicate_nif_count": dup_count,
        "byte_identical_count": byte_identical_count,
        "byte_distinct_count": byte_distinct_count,
        "archives": archive_summaries,
        "duplicates": duplicates,
    }


def make_synthetic_gnrl_ba2(path: str | Path, entries: Sequence[tuple[str, bytes]], version: int = 2) -> None:
    """Write a minimal valid BTDX v1 or v2 GNRL BA2 archive for self-tests and unit tests."""
    if version not in (1, 2):
        raise ValueError(f"Unsupported synthetic BA2 version: {version}")
    if not entries:
        raise ValueError("Synthetic BA2 requires at least one entry")

    extra_hdr = b"\x00" * 8 if version == 2 else b""
    header_size = 24 + len(extra_hdr)
    table_size = 36 * len(entries)

    packed_blobs: list[bytes] = []
    records: list[bytes] = []
    name_parts: list[bytes] = []

    cur_offset = header_size + table_size
    for name, raw in entries:
        comp = zlib.compress(raw)
        packed_blobs.append(comp)
        ext = os.path.splitext(name)[1].lstrip(".").lower().encode("ascii", "replace")[:4]
        ext_padded = ext.ljust(4, b"\x00")
        rec = struct.pack(
            "<I4sIIQIII",
            0,
            ext_padded,
            0,
            0x00100100,
            cur_offset,
            len(comp),
            len(raw),
            0xBAADF00D,
        )
        records.append(rec)
        cur_offset += len(comp)
        nb = name.encode("utf-8")
        name_parts.append(struct.pack("<H", len(nb)) + nb)

    name_off = cur_offset
    hdr = struct.pack("<4sI4sIQ", b"BTDX", version, b"GNRL", len(entries), name_off)
    with open(path, "wb") as f:
        f.write(hdr)
        if extra_hdr:
            f.write(extra_hdr)
        for r in records:
            f.write(r)
        for b in packed_blobs:
            f.write(b)
        for np in name_parts:
            f.write(np)


def format_scan_report(result: dict[str, Any]) -> str:
    lines = [
        f"SET={result['set_name']} PREFIX={result['prefix'] or '<all>'} STATUS={result['status']}",
        (
            f"  archives={result['archive_count']} "
            f"scanned_nifs={result['total_matching_nif_entries']} "
            f"unique_nifs={result['unique_matching_nif_paths']} "
            f"duplicates={result['duplicate_nif_count']} "
            f"(byte_identical={result['byte_identical_count']}, byte_distinct={result['byte_distinct_count']})"
        ),
    ]
    for dup in result["duplicates"]:
        occ_desc = " -> ".join(
            f"[{o['load_index']}]{o['archive']}({o['size']}B,{o['sha256'][:12]})"
            for o in dup["occurrences"]
        )
        lines.append(
            f"  DUP [{dup['classification']}] {dup['nif_path']} | winner={dup['winning_archive']} | {occ_desc}"
        )
    return "\n".join(lines)


def run_config(
    config_path: str | Path,
    prefix_override: str | None = None,
    report_out_override: str | None = None,
) -> tuple[int, dict[str, Any]]:
    with open(config_path, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)
    if not isinstance(cfg, dict):
        raise ValueError("Configuration root must be a JSON object")

    default_prefix = cfg.get("prefix", "")
    active_prefix = default_prefix if prefix_override is None else prefix_override

    results: list[dict[str, Any]] = []
    if "archive_sets" in cfg:
        raw_sets = cfg["archive_sets"]
        if not isinstance(raw_sets, list) or not raw_sets:
            raise ValueError("'archive_sets' must be a non-empty list")
        for idx, s in enumerate(raw_sets):
            if not isinstance(s, dict):
                raise ValueError(f"archive_sets[{idx}] must be an object")
            sname = str(s.get("name") or f"set_{idx}")
            sprefix = s.get("prefix", default_prefix) if prefix_override is None else prefix_override
            specs = parse_archive_specs(s.get("archives", []))
            results.append(scan_archive_set(specs, prefix=sprefix, set_name=sname))
    elif "archives" in cfg:
        specs = parse_archive_specs(cfg["archives"])
        sname = str(cfg.get("name") or "configured")
        results.append(scan_archive_set(specs, prefix=active_prefix, set_name=sname))
    else:
        raise ValueError("Configuration must define 'archives' or 'archive_sets'")

    overall_ok = all(r["status"] == "PASS" for r in results)
    report: dict[str, Any] = {}
    if isinstance(cfg.get("_private"), str) and cfg["_private"].strip():
        report["_private"] = cfg["_private"]
    report["overall_status"] = "PASS" if overall_ok else "FAIL"
    report["set_count"] = len(results)
    report["results"] = results

    out_path = report_out_override or cfg.get("report_out")
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(report, f, indent=2)
            f.write("\n")

    for r in results:
        print(format_scan_report(r))
    print(f"OVERALL_STATUS={report['overall_status']}")
    return (0 if overall_ok else 1), report


def run_selftest(work_dir: str | None = None) -> int:
    parent = work_dir or tempfile.gettempdir()
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix="dup_nif_selftest_") as td:
        dedup_a = os.path.join(td, "AlphaBase - Main.ba2")
        dedup_b = os.path.join(td, "BetaLate - Main.ba2")

        make_synthetic_gnrl_ba2(
            dedup_a,
            [
                ("meshes\\synth\\weapons\\rifle_one.nif", b"SYNTH_NIF_RIFLE_ONE_V1"),
                ("meshes\\synth\\props\\crate_static.nif", b"SYNTH_NIF_CRATE_V1"),
            ],
        )
        make_synthetic_gnrl_ba2(
            dedup_b,
            [
                ("meshes\\synth\\weapons\\pistol_two.nif", b"SYNTH_NIF_PISTOL_TWO_V1"),
                ("textures\\synth\\weapons\\pistol_two_color.dds", b"SYNTH_DDS_PLACEHOLDER"),
            ],
        )

        clean_cfg = os.path.join(td, "clean_config.json")
        with open(clean_cfg, "w", encoding="utf-8", newline="\n") as f:
            json.dump(
                {
                    "name": "selftest_deduplicated",
                    "prefix": "meshes/synth/weapons/",
                    "archives": [
                        {"label": "AlphaBase - Main.ba2", "path": dedup_a, "plugin": "AlphaBase.esm"},
                        {"label": "BetaLate - Main.ba2", "path": dedup_b, "plugin": "BetaLate.esm"},
                    ],
                },
                f,
            )

        rc_clean, rep_clean = run_config(clean_cfg)
        if rc_clean != 0 or rep_clean["results"][0]["duplicate_nif_count"] != 0:
            print("SELFTEST FAIL: deduplicated archive set did not PASS with rc=0")
            return 1

        # Planted duplicate archive set: 1 byte-distinct weapon NIF + 1 byte-identical weapon NIF
        # plus 1 outside-prefix duplicate NIF to verify --prefix filtering.
        dup_a = os.path.join(td, "EarlyPack - Main.ba2")
        dup_b = os.path.join(td, "LateWinner - Main.ba2")
        make_synthetic_gnrl_ba2(
            dup_a,
            [
                ("meshes\\synth\\weapons\\carbine_shared.nif", b"SYNTH_NIF_CARBINE_LEGACY_BONES"),
                ("meshes\\synth\\weapons\\baton_shared.nif", b"SYNTH_NIF_BATON_SAME_BYTES"),
                ("meshes\\synth\\clutter\\mug.nif", b"SYNTH_MUG_A"),
            ],
        )
        make_synthetic_gnrl_ba2(
            dup_b,
            [
                ("meshes/synth/weapons/carbine_shared.nif", b"SYNTH_NIF_CARBINE_UPDATED_BONES_LONGER"),
                ("meshes/synth/weapons/baton_shared.nif", b"SYNTH_NIF_BATON_SAME_BYTES"),
                ("meshes\\synth\\clutter\\mug.nif", b"SYNTH_MUG_B"),
            ],
        )

        dup_cfg = os.path.join(td, "planted_dup_config.json")
        with open(dup_cfg, "w", encoding="utf-8", newline="\n") as f:
            json.dump(
                {
                    "name": "selftest_planted_duplicates",
                    "prefix": "meshes/synth/weapons/",
                    "archives": [
                        {"label": "EarlyPack - Main.ba2", "path": dup_a, "plugin": "EarlyPack.esm"},
                        {"label": "LateWinner - Main.ba2", "path": dup_b, "plugin": "LateWinner.esm"},
                    ],
                },
                f,
            )

        rc_dup, rep_dup = run_config(dup_cfg)
        r0 = rep_dup["results"][0]
        if rc_dup != 1:
            print(f"SELFTEST FAIL: planted duplicate set expected rc=1, got rc={rc_dup}")
            return 1
        if (
            r0["duplicate_nif_count"] != 2
            or r0["byte_identical_count"] != 1
            or r0["byte_distinct_count"] != 1
        ):
            print("SELFTEST FAIL: unexpected duplicate counts:", r0)
            return 1
        for d in r0["duplicates"]:
            if d["winning_archive"] != "LateWinner - Main.ba2" or d["shadowed_archives"] != ["EarlyPack - Main.ba2"]:
                print("SELFTEST FAIL: wrong winning/shadowed archive precedence:", d)
                return 1

        # Full scan with empty prefix must catch all 3 duplicates (including clutter/mug.nif)
        rc_all, rep_all = run_config(dup_cfg, prefix_override="")
        if rc_all != 1 or rep_all["results"][0]["duplicate_nif_count"] != 3:
            print("SELFTEST FAIL: all-NIF prefix override expected 3 duplicates")
            return 1

    print("SELFTEST PASS: deduplicated set PASS (rc=0); planted duplicate set FAIL (rc=1, identical=1, distinct=1, winner verified)")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Check ordered BA2 archives for duplicate weapon NIF paths.")
    ap.add_argument("--config", help="Path to JSON configuration file")
    ap.add_argument("--prefix", default=None, help="Optional normalized asset path prefix filter (use '' for all NIFs)")
    ap.add_argument("--report-out", default=None, help="Optional JSON report output path override")
    ap.add_argument("--selftest", action="store_true", help="Run synthetic deduplicated PASS + planted duplicate FAIL self-tests")
    ap.add_argument("--work-dir", default=None, help="Optional temporary directory parent for --selftest")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    if args.selftest:
        return run_selftest(args.work_dir)
    if not args.config:
        ap.error("--config is required unless --selftest is used")
    try:
        rc, _ = run_config(args.config, prefix_override=args.prefix, report_out_override=args.report_out)
        return rc
    except (OSError, ValueError, Ba2Error) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
