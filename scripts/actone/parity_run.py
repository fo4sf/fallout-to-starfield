"""Unified offline parity runner and 4-defect selftest for Act I plugin verification.

Executes all quest-sheet, interior, world-guard, archive, and ported-quest checks
in a single command by re-opening binary ESM plugins, JSON specs, TSV maps,
compiled PEX binaries, and BA2 archives directly through the project checkers.

All row and overall verdicts are computed dynamically via `format_verdict(ok)`.
Any skipped or missing check row sets the overall exit code to non-zero.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import re
import shutil
import struct
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
REPO_SRC = REPO_ROOT / "src"
if str(REPO_SRC) not in sys.path:
    sys.path.insert(0, str(REPO_SRC))

from fo4sf.planet import esm  # noqa: E402


def _load_sibling_module(mod_name: str, path: Path):
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load checker module: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


check_parity = _load_sibling_module("check_parity", REPO_ROOT / "scripts" / "quests" / "check_parity.py")
check_actone = _load_sibling_module("check_actone", HERE / "check_actone.py")
check_minrecruit = _load_sibling_module("check_minrecruit", HERE / "check_minrecruit.py")

SELFTEST_REF_SHIFT_M = 0.05
SELFTEST_CREATURE_RACE_FID = 0x00099999


def format_verdict(ok: bool) -> str:
    """Single verdict formatter for every row and summary line."""
    if not isinstance(ok, bool):
        raise TypeError("ok must be a bool")
    return "PASS" if ok else "FAIL"


@dataclass
class CheckRow:
    row_id: str
    item: str
    ok: bool
    skipped: bool = False
    metrics: Dict[str, Any] = field(default_factory=dict)
    detail: str = ""

    @property
    def effective_ok(self) -> bool:
        return bool(self.ok) and not bool(self.skipped)


@dataclass
class RunConfig:
    source_esm: Optional[Path] = None
    parity_dir: Optional[Path] = None
    quest_jsons: List[Path] = field(default_factory=list)
    dlc_esm: Optional[Path] = None
    dlc_parity_dir: Optional[Path] = None
    actone_esm: Optional[Path] = None
    interiors_spec: Optional[Path] = None
    core_esm: Optional[Path] = None
    sf_data_dir: Optional[Path] = None
    fix2_receipt: Optional[Path] = None
    main_ba2: Optional[Path] = None
    tex_ba2: Optional[Path] = None
    id_maps: List[Path] = field(default_factory=list)
    port_quest_json: Optional[Path] = None
    pex_path: Optional[Path] = None
    quest_edid: str = ""
    gate_glob_edid: str = ""
    script_name: str = ""
    expected_sf_master: str = "Starfield.esm"
    expected_core_master: Optional[str] = None


def _fmt_metric_value(val: Any) -> str:
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, float):
        return f"{val:.6f}"
    return str(val)


def format_row(row: CheckRow) -> str:
    verdict = format_verdict(row.effective_ok)
    kv = " ".join(f"{k}={_fmt_metric_value(v)}" for k, v in row.metrics.items())
    if row.skipped:
        kv = f"skipped=1 {kv}".strip()
    return f"ROW | {verdict:4s} | {row.item:8s} | {row.row_id:30s} | {kv} | {row.detail}"


def evaluate_rows(rows: Sequence[CheckRow]) -> Tuple[bool, int, int, int, int]:
    total = len(rows)
    skipped = sum(1 for r in rows if r.skipped)
    bad = sum(1 for r in rows if not r.effective_ok)
    good = total - bad
    overall_ok = (total > 0) and (bad == 0) and (skipped == 0)
    return overall_ok, total, good, bad, skipped


def format_report(rows: Sequence[CheckRow]) -> Tuple[bool, List[str]]:
    overall_ok, total, good, bad, skipped = evaluate_rows(rows)
    lines = [format_row(r) for r in rows]
    lines.append(
        f"OVERALL | {format_verdict(overall_ok)} | "
        f"total={total} passed={good} failed={bad} skipped={skipped}"
    )
    return overall_ok, lines


def _run_quest_parity_group(
    item_tag: str,
    prefix: str,
    esm_path: Optional[Path],
    parity_dir: Optional[Path],
    extra_jsons: Sequence[Path],
) -> List[CheckRow]:
    rows: List[CheckRow] = []
    if esm_path is None or not esm_path.is_file():
        rows.append(
            CheckRow(
                row_id=f"{prefix}.source_esm",
                item=item_tag,
                ok=False,
                skipped=True,
                metrics={"stages": 0, "objectives": 0, "aliases": 0, "scenes": 0},
                detail=f"missing source plugin: {esm_path}",
            )
        )
        return rows

    if parity_dir is not None and not parity_dir.is_dir():
        rows.append(
            CheckRow(
                row_id=f"{prefix}.parity_dir",
                item=item_tag,
                ok=False,
                skipped=True,
                metrics={"stages": 0, "objectives": 0, "aliases": 0, "scenes": 0},
                detail=f"missing parity directory: {parity_dir}",
            )
        )
        return rows

    json_paths = check_parity.discover_quest_jsons(parity_dir, list(extra_jsons))
    if not json_paths:
        rows.append(
            CheckRow(
                row_id=f"{prefix}.discovery",
                item=item_tag,
                ok=False,
                skipped=True,
                metrics={"stages": 0, "objectives": 0, "aliases": 0, "scenes": 0},
                detail="no quest.json sheets discovered",
            )
        )
        return rows

    loaded: List[Tuple[Path, Dict[str, Any], int]] = []
    target_fids: Set[int] = set()
    for jp in json_paths:
        try:
            data = json.loads(jp.read_text(encoding="utf-8"))
        except Exception as exc:
            rows.append(
                CheckRow(
                    row_id=f"{prefix}.{jp.parent.name}",
                    item=item_tag,
                    ok=False,
                    skipped=False,
                    metrics={"stages": 0, "objectives": 0, "aliases": 0, "scenes": 0},
                    detail=f"invalid JSON ({exc})",
                )
            )
            continue
        hdr = data.get("header") if isinstance(data.get("header"), dict) else data
        fid_hex = str(hdr.get("form_id") or data.get("form_id") or "").strip()
        try:
            fid_int = int(fid_hex, 16)
        except ValueError:
            rows.append(
                CheckRow(
                    row_id=f"{prefix}.{jp.parent.name}",
                    item=item_tag,
                    ok=False,
                    skipped=False,
                    metrics={"stages": 0, "objectives": 0, "aliases": 0, "scenes": 0},
                    detail=f"invalid form_id {fid_hex!r}",
                )
            )
            continue
        loaded.append((jp, data, fid_int))
        target_fids.add(fid_int)

    esm_quests = check_parity.scan_esm_quests(esm_path, target_fids)
    for jp, data, fid_int in loaded:
        eq = esm_quests.get(fid_int)
        if eq is None:
            rows.append(
                CheckRow(
                    row_id=f"{prefix}.{jp.parent.name}",
                    item=item_tag,
                    ok=False,
                    skipped=False,
                    metrics={"stages": 0, "objectives": 0, "aliases": 0, "scenes": 0},
                    detail=f"QUST 0x{fid_int:08X} absent in {esm_path.name}",
                )
            )
            continue
        errs = check_parity.verify_quest_json(data, eq)
        ok = len(errs) == 0
        edid = eq["edid"] or jp.parent.name
        detail = (
            f"0x{eq['form_id']} vs {esm_path.name} (0 mismatches)"
            if ok
            else f"0x{eq['form_id']} mismatches={len(errs)}: " + "; ".join(errs[:3])
        )
        rows.append(
            CheckRow(
                row_id=f"{prefix}.{edid}",
                item=item_tag,
                ok=ok,
                skipped=False,
                metrics={
                    "stages": len(eq["stages"]),
                    "objectives": len(eq["objectives"]),
                    "aliases": len(eq["aliases"]),
                    "scenes": len(eq["scenes"]),
                    "dials": eq["topic_count"],
                    "infos": eq["info_count"],
                },
                detail=detail,
            )
        )
    return rows


def _classify_actone_failure(msg: str) -> str:
    if msg.startswith("T1:") or msg.startswith("T1 VIOLATION:") or msg.startswith("UNEXPECTED TopCell Persistent"):
        return "t1_world_topcell"
    if "CREATURE BASE VIOLATION" in msg or "is not an authored human NPC_" in msg:
        return "fl11_creatures"
    if (
        msg.startswith("TES4 header")
        or msg.startswith("Master list mismatch")
        or msg.startswith("FORBIDDEN OVERRIDE:")
        or msg.startswith("Missing interior CELL")
        or ("CELL 0x" in msg and ("EDID" in msg or "IsInteriorCell" in msg))
    ):
        return "masters_and_overrides"
    if (
        msg.startswith("POSITION PARITY")
        or msg.startswith("SPEC POSITION")
        or msg.startswith("EXT DOOR POS")
        or msg.startswith("INTERIOR ACTOR ")
        or " ref count " in msg
        or "missing placed REFR" in msg
        or "missing DATA pos" in msg
        or " NAME 0x" in msg
        or "not defined in plugin" in msg
        or msg.startswith("Source master missing REFR")
    ):
        return "positions"
    if (
        " LTMP " in msg
        or " XCIM " in msg
        or " XCLL " in msg
        or msg.startswith("Missing LGTM")
        or msg.startswith("LGTM 0x")
        or msg.startswith("Missing IMGS")
        or msg.startswith("IMGS 0x")
        or msg.startswith("Missing LIGH")
        or msg.startswith("LIGH 0x")
    ):
        return "lighting"
    if msg.startswith("NAVM ") or msg.startswith("NAVM MISMATCH"):
        return "navmesh"
    if (
        msg.startswith("BROKEN XTEL")
        or msg.startswith("PERSISTENCE")
        or msg.startswith("XTEL ARRIVAL")
        or msg.startswith("EXTERIOR DOOR")
        or msg.startswith("EXT XTEL ARRIVAL")
    ):
        return "doors"
    if msg.startswith("ID-MAP"):
        return "id_maps"
    if (
        msg.startswith("Missing NIF models")
        or msg.startswith("Missing .mesh geometries")
        or msg.startswith("Missing .mat materials")
        or msg.startswith("Missing .dds textures")
    ):
        return "archives"
    return "unclassified"


def _measure_actone_direct(
    actone_esm: Path,
    core_esm: Path,
    interiors_spec: Path,
    quest_edid: str,
    gate_glob_edid: str,
    expected_sf_master: str,
) -> Dict[str, Any]:
    """Re-open binary ESMs directly to collect exact measured counts for every formatted row."""
    spec = json.loads(interiors_spec.read_text(encoding="utf-8"))
    wrld_lid = check_actone.parse_local_id(spec["core_worldspace_local_id"])
    top_lid = check_actone.parse_local_id(spec["core_persistent_cell_local_id"])

    info: Dict[str, Any] = {
        "masters": 0,
        "total_records": 0,
        "t1_bytes": 0,
        "wrld_bytes": 0,
        "topcell_bytes": 0,
        "subcell_blocks": 0,
        "cells": len(spec.get("cells", [])),
        "refs": 0,
        "interior_actors": 0,
        "lights": 0,
        "light_bases": 0,
        "lgtm_count": 0,
        "imgs_count": 0,
        "navms": 0,
        "navi_nvpp": 0,
        "doors": 0,
        "race_records": 0,
        "human_npcs": 0,
        "non_human_npcs": 0,
        "qust_stages": 0,
        "qust_objectives": 0,
        "qust_aliases": 0,
        "qust_ctdas": 0,
        "gate_value": math.nan,
    }

    for cspec in spec.get("cells", []):
        info["lights"] += len(cspec.get("light_refs", []))
        info["light_bases"] += len(cspec.get("light_bases", []))
        info["doors"] += len(cspec.get("exterior_doors", []))

    with esm.Plugin(str(actone_esm)) as act, esm.Plugin(str(core_esm)) as core:
        masters = [esm.zstring(d) for s, d in act.header.subs if s == b"MAST"]
        info["masters"] = len(masters)
        masters_lower = [m.lower() for m in masters]
        sf_idx = masters_lower.index(expected_sf_master.lower()) if expected_sf_master.lower() in masters_lower else -1

        a_wrld, a_top, a_subcells, _, _ = check_actone.find_world_and_topcell(act, wrld_lid, top_lid)
        info["subcell_blocks"] = a_subcells
        if a_wrld is not None:
            info["wrld_bytes"] = len(check_actone.raw_record_body(act, a_wrld[1]))
        if a_top is not None:
            info["topcell_bytes"] = len(check_actone.raw_record_body(act, a_top[1]))
        info["t1_bytes"] = info["wrld_bytes"] + info["topcell_bytes"]

        cell_fids = {0x02000000 | check_actone.parse_local_id(c["new_cell_local_id"]) for c in spec.get("cells", [])}
        for rec, _off, path in check_actone.walk_plugin_records(act):
            info["total_records"] += 1
            if rec.sig == b"LGTM":
                info["lgtm_count"] += 1
            elif rec.sig == b"IMGS":
                info["imgs_count"] += 1
            elif rec.sig == b"NAVM":
                info["navms"] += 1
            elif rec.sig == b"NAVI" and rec.formid == check_actone.NAVI_FID:
                info["navi_nvpp"] += sum(1 for sub_sig, _ in rec.subs if sub_sig == b"NVPP")
            elif rec.sig == b"RACE":
                info["race_records"] += 1
            elif rec.sig == b"NPC_":
                rnam = rec.get(b"RNAM")
                rfid = struct.unpack_from("<I", rnam, 0)[0] if rnam and len(rnam) >= 4 else 0
                rmod = (rfid >> 24) & 0xFF
                rloc = rfid & 0xFFFFFF
                if sf_idx >= 0 and rmod == sf_idx and rloc == check_actone.HUMAN_RACE_FID:
                    info["human_npcs"] += 1
                else:
                    info["non_human_npcs"] += 1
            elif rec.sig == b"QUST" and quest_edid and rec.edid == quest_edid:
                try:
                    pq = check_minrecruit.parse_ported_qust(rec)
                    info["qust_stages"] = len(pq["stages"])
                    info["qust_objectives"] = len(pq["objectives"])
                    info["qust_aliases"] = len(pq["aliases"])
                    in_stage_sec = False
                    for sub_sig, _sub_data in rec.subs:
                        if sub_sig == b"INDX":
                            in_stage_sec = True
                        elif sub_sig in (b"QOBJ", b"ALST", b"ALLS", b"ALCS"):
                            in_stage_sec = False
                        elif sub_sig == b"CTDA" and in_stage_sec:
                            info["qust_ctdas"] += 1
                except ValueError:
                    pass
            elif rec.sig == b"GLOB" and gate_glob_edid and rec.edid == gate_glob_edid:
                fltv = rec.get(b"FLTV")
                if fltv and len(fltv) >= 4:
                    info["gate_value"] = struct.unpack_from("<f", fltv, 0)[0]
            elif rec.sig == b"REFR":
                for gt, lbl in path:
                    if gt == 6 and struct.unpack("<I", lbl)[0] in cell_fids:
                        info["refs"] += 1
                        break
            elif rec.sig == b"ACHR":
                for gt, lbl in path:
                    if gt == 6 and struct.unpack("<I", lbl)[0] in cell_fids:
                        info["interior_actors"] += 1
                        break

    return info


def _parse_actone_report_stats(report_lines: Sequence[str]) -> Dict[str, Any]:
    parsed: Dict[str, Any] = {
        "pos_checked": 0,
        "max_pos_err_m": 0.0,
        "id_map_rows": 0,
        "archive_stats": None,
    }
    for ln in report_lines:
        m_pos = re.match(r"^POSITION_PARITY:\s*checked=(\d+),\s*max_err=([0-9.]+)m", ln)
        if m_pos:
            parsed["pos_checked"] = int(m_pos.group(1))
            parsed["max_pos_err_m"] = float(m_pos.group(2))
            continue
        m_id = re.match(r"^ID_MAP:\s*verified\s+(\d+)\s+rows", ln)
        if m_id:
            parsed["id_map_rows"] = int(m_id.group(1))
            continue
        if ln.startswith("ARCHIVES: "):
            try:
                parsed["archive_stats"] = json.loads(ln[len("ARCHIVES: ") :])
            except json.JSONDecodeError:
                parsed["archive_stats"] = None
    return parsed


def _reconcile_core_base_refs(
    actone_esm: Path,
    core_esm: Path,
    interiors_spec: Path,
    failures: Sequence[str],
) -> List[str]:
    """Validate base_kind=='core' refs against core_esm (0x01xxxxxx) and suppress
    only exact check_actone false-positives expecting 0x00xxxxxx for verified core refs."""
    spec = json.loads(interiors_spec.read_text(encoding="utf-8"))
    core_refs: Dict[int, Tuple[int, int]] = {}
    for cspec in spec.get("cells", []):
        for rlist in (cspec.get("copied_refs", []), cspec.get("extra_interior_refs", [])):
            for item in rlist:
                if item.get("base_kind") == "core":
                    rfid = 0x02000000 | check_actone.parse_local_id(item["new_local_id"])
                    blocal = check_actone.parse_local_id(item["base_local_id"])
                    core_refs[rfid] = (0x01000000 | blocal, blocal)
    if not core_refs:
        return list(failures)

    core_local_ids: Set[int] = set()
    with esm.Plugin(str(core_esm)) as core:
        for rec, _off, _path in check_actone.walk_plugin_records(core):
            if ((rec.formid >> 24) & 0xFF) == 1:
                core_local_ids.add(rec.formid & 0xFFFFFF)

    actual_names: Dict[int, int] = {}
    with esm.Plugin(str(actone_esm)) as act:
        for rec, _off, _path in check_actone.walk_plugin_records(act):
            if rec.sig == b"REFR" and rec.formid in core_refs:
                nd = rec.get(b"NAME")
                actual_names[rec.formid] = struct.unpack_from("<I", nd, 0)[0] if nd and len(nd) >= 4 else 0

    suppress: Set[str] = set()
    extra_errors: List[str] = []
    for rfid, (want_core_fid, blocal) in sorted(core_refs.items()):
        got = actual_names.get(rfid)
        if got is None:
            continue  # missing placed REFR already reported by check_actone
        if got == want_core_fid and blocal in core_local_ids:
            suppress.add(f"REFR 0x{rfid:08X} NAME 0x{want_core_fid:08X} != expected 0x{blocal:08X}")
        elif got == want_core_fid and blocal not in core_local_ids:
            suppress.add(f"REFR 0x{rfid:08X} NAME 0x{want_core_fid:08X} != expected 0x{blocal:08X}")
            extra_errors.append(
                f"REFR 0x{rfid:08X} NAME 0x{want_core_fid:08X} core base 0x{blocal:06X} absent in {core_esm.name}"
            )
        else:
            suppress.add(f"REFR 0x{rfid:08X} NAME 0x{got:08X} != expected 0x{blocal:08X}")
            extra_errors.append(
                f"REFR 0x{rfid:08X} NAME 0x{got:08X} != expected core base 0x{want_core_fid:08X}"
            )

    filtered = [fl for fl in failures if fl not in suppress]
    filtered.extend(extra_errors)
    return filtered


def _read_source_achr_positions(source_esm: Path, wanted_fids: Set[int]) -> Dict[int, Tuple[float, float, float]]:
    """Read source master ACHR DATA positions converted to metres (units / 70.0)."""
    out: Dict[int, Tuple[float, float, float]] = {}
    if not wanted_fids:
        return out
    with esm.Plugin(str(source_esm)) as src:
        for gname in ("CELL", "WRLD"):
            for s, e in src.groups.get(gname, []):
                def walk(a: int, b: int) -> None:
                    off = a
                    while off < b and len(out) < len(wanted_fids):
                        sig = bytes(src.buf[off : off + 4])
                        if sig == b"GRUP":
                            gsz = struct.unpack_from("<I", src.buf, off + 4)[0]
                            walk(off + 24, off + gsz)
                            off += gsz
                        else:
                            sz = struct.unpack_from("<I", src.buf, off + 4)[0]
                            fid = struct.unpack_from("<I", src.buf, off + 12)[0]
                            if fid in wanted_fids and sig == b"ACHR":
                                r = esm.Record.parse(src.buf, off)
                                p = check_actone.parse_pos(r)
                                if p is not None:
                                    out[fid] = (
                                        p[0] / check_actone.UNITS_PER_M,
                                        p[1] / check_actone.UNITS_PER_M,
                                        p[2] / check_actone.UNITS_PER_M,
                                    )
                            off += 24 + sz
                walk(s, e)
    return out


def _reconcile_interior_actors(
    actone_esm: Path,
    source_esm: Path,
    interiors_spec: Path,
    failures: Sequence[str],
) -> Tuple[List[str], int, float]:
    """Validate optional cells[].interior_actors ACHRs against actone_esm and source_esm.

    Suppresses only the exact check_actone child-count mismatch when cell REFR count matches
    copied_refs + extra_interior_refs + light_refs and cell ACHR count matches interior_actors.
    """
    spec = json.loads(interiors_spec.read_text(encoding="utf-8"))
    cells_with_actors = [c for c in spec.get("cells", []) if c.get("interior_actors")]
    if not cells_with_actors:
        return list(failures), 0, 0.0

    wanted_fo4: Set[int] = set()
    for cspec in cells_with_actors:
        for a in cspec.get("interior_actors", []):
            if a.get("fo4_formid"):
                wanted_fo4.add(check_actone.parse_hex(a["fo4_formid"]))
    src_positions = _read_source_achr_positions(source_esm, wanted_fo4)

    cell_refrs: Dict[int, Dict[int, esm.Record]] = {}
    cell_achrs: Dict[int, Dict[int, Tuple[esm.Record, bool]]] = {}
    own_npcs: Set[int] = set()
    with esm.Plugin(str(actone_esm)) as act:
        for rec, _off, path in check_actone.walk_plugin_records(act):
            if rec.sig == b"NPC_" and ((rec.formid >> 24) & 0xFF) == 2:
                own_npcs.add(rec.formid)
            elif rec.sig in (b"REFR", b"ACHR"):
                for gt, lbl in path:
                    if gt == 6:
                        cfid = struct.unpack("<I", lbl)[0]
                        if rec.sig == b"REFR":
                            cell_refrs.setdefault(cfid, {})[rec.formid] = rec
                        else:
                            is_pers = any(pgt == 8 for pgt, _ in path)
                            cell_achrs.setdefault(cfid, {})[rec.formid] = (rec, is_pers)
                        break

    suppress: Set[str] = set()
    extra_errors: List[str] = []
    pos_checked = 0
    max_err = 0.0

    for cspec in cells_with_actors:
        cid = 0x02000000 | check_actone.parse_local_id(cspec["new_cell_local_id"])
        cedid = cspec["new_cell_edid"]
        exp_actors = cspec.get("interior_actors", [])
        exp_refr_cnt = (
            len(cspec.get("copied_refs", []))
            + len(cspec.get("extra_interior_refs", []))
            + len(cspec.get("light_refs", []))
        )
        got_refr_cnt = len(cell_refrs.get(cid, {}))
        got_achrs = cell_achrs.get(cid, {})
        got_achr_cnt = len(got_achrs)
        exp_achr_cnt = len(exp_actors)

        if got_refr_cnt == exp_refr_cnt and got_achr_cnt == exp_achr_cnt:
            suppress.add(f"CELL {cedid} ref count {exp_refr_cnt + exp_achr_cnt} != expected {exp_refr_cnt}")
        else:
            extra_errors.append(
                f"INTERIOR ACTOR COUNT MISMATCH in {cedid}: refrs={got_refr_cnt}/{exp_refr_cnt}, achrs={got_achr_cnt}/{exp_achr_cnt}"
            )

        expected_aids: Set[int] = set()
        for a in exp_actors:
            afid = 0x02000000 | check_actone.parse_local_id(a["new_local_id"])
            expected_aids.add(afid)
            if afid not in got_achrs:
                extra_errors.append(f"INTERIOR ACTOR MISSING in {cedid}: ACHR 0x{afid:08X}")
                continue
            rec, is_pers = got_achrs[afid]
            want_pers = bool(a.get("persistent", False))
            if is_pers != want_pers or bool(rec.flags & 0x400) != want_pers:
                extra_errors.append(
                    f"INTERIOR ACTOR PERSISTENCE MISMATCH: ACHR 0x{afid:08X} persistent={is_pers} flags=0x{rec.flags:X} != {want_pers}"
                )
            want_dead = bool(a.get("starts_dead", False))
            if bool(rec.flags & 0x200) != want_dead:
                extra_errors.append(
                    f"INTERIOR ACTOR STARTS_DEAD MISMATCH: ACHR 0x{afid:08X} flags=0x{rec.flags:X} starts_dead!={want_dead}"
                )
            want_dis = bool(a.get("disabled", False))
            if bool(rec.flags & 0x800) != want_dis:
                extra_errors.append(
                    f"INTERIOR ACTOR DISABLED MISMATCH: ACHR 0x{afid:08X} flags=0x{rec.flags:X} disabled!={want_dis}"
                )
            want_base = 0x02000000 | check_actone.parse_local_id(a["npc_local_id"])
            nd = rec.get(b"NAME")
            got_base = struct.unpack_from("<I", nd, 0)[0] if nd and len(nd) >= 4 else 0
            if got_base != want_base or got_base not in own_npcs:
                extra_errors.append(
                    f"INTERIOR ACTOR BASE MISMATCH: ACHR 0x{afid:08X} NAME=0x{got_base:08X} != authored NPC_ 0x{want_base:08X}"
                )
            got_p = check_actone.parse_pos(rec)
            if got_p is None:
                extra_errors.append(f"INTERIOR ACTOR MISSING POS: ACHR 0x{afid:08X}")
                continue
            fo4_s = a.get("fo4_formid")
            if fo4_s:
                ffid = check_actone.parse_hex(fo4_s)
                if ffid not in src_positions:
                    extra_errors.append(f"INTERIOR ACTOR SOURCE MISSING: source ACHR 0x{ffid:08X} for 0x{afid:08X}")
                else:
                    err = math.dist(got_p, src_positions[ffid])
                    pos_checked += 1
                    max_err = max(max_err, err)
                    if err > check_actone.POS_TOL_M:
                        extra_errors.append(
                            f"INTERIOR ACTOR POS ERROR: ACHR 0x{afid:08X} (src 0x{ffid:08X}) err={err:.4f}m > {check_actone.POS_TOL_M}m"
                        )
            spec_err = math.dist(got_p, tuple(float(v) for v in a["pos"]))
            if spec_err > check_actone.POS_TOL_M:
                extra_errors.append(
                    f"INTERIOR ACTOR SPEC POS ERROR: ACHR 0x{afid:08X} err={spec_err:.4f}m > {check_actone.POS_TOL_M}m"
                )
            ep = a.get("enable_parent")
            xesp = rec.get(b"XESP")
            if ep:
                if not xesp or len(xesp) < 8:
                    extra_errors.append(f"INTERIOR ACTOR MISSING XESP: ACHR 0x{afid:08X}")
                else:
                    got_ep_ref, got_ep_fl = struct.unpack_from("<II", xesp, 0)
                    pkind = str(ep.get("parent_kind", "own")).lower()
                    phi = 0x02000000 if pkind == "own" else (0x01000000 if pkind == "core" else 0x00000000)
                    want_ep_ref = phi | check_actone.parse_local_id(ep["parent_local_id"])
                    want_ep_fl = int(ep.get("flags", 0))
                    if got_ep_ref != want_ep_ref or (got_ep_fl & 0xFF) != (want_ep_fl & 0xFF):
                        extra_errors.append(
                            f"INTERIOR ACTOR XESP MISMATCH: ACHR 0x{afid:08X} got (0x{got_ep_ref:08X}, 0x{got_ep_fl:X}) != (0x{want_ep_ref:08X}, 0x{want_ep_fl:X})"
                        )
            elif xesp:
                extra_errors.append(f"INTERIOR ACTOR UNEXPECTED XESP: ACHR 0x{afid:08X}")

        unexpected = sorted(set(got_achrs.keys()) - expected_aids)
        if unexpected:
            extra_errors.append(
                f"INTERIOR ACTOR UNEXPECTED in {cedid}: {[hex(x) for x in unexpected[:5]]}"
            )

    filtered = [fl for fl in failures if fl not in suppress]
    filtered.extend(extra_errors)
    return filtered, pos_checked, max_err


def _check_minrecruit_safe(cfg: RunConfig) -> Tuple[bool, List[Tuple[str, bool, str]]]:
    assert cfg.actone_esm is not None and cfg.port_quest_json is not None and cfg.pex_path is not None
    # Note: guard around Ba2.find returning None when a script is missing from Main.ba2
    main_ba2_arg = cfg.main_ba2
    ba2_missing_script = False
    if main_ba2_arg is not None and main_ba2_arg.is_file():
        want_rel = f"scripts/{cfg.script_name.lower()}.pex"
        arc = check_minrecruit.Ba2(str(main_ba2_arg))
        if arc.find(want_rel) is None:
            ba2_missing_script = True
            main_ba2_arg = None

    ok, rows = check_minrecruit.check_minrecruit_bundle(
        cfg.actone_esm,
        cfg.port_quest_json,
        cfg.pex_path,
        main_ba2=main_ba2_arg,
        quest_edid=cfg.quest_edid,
        gate_glob_edid=cfg.gate_glob_edid,
        script_name=cfg.script_name,
    )
    if ba2_missing_script:
        new_rows: List[Tuple[str, bool, str]] = []
        for rname, rok, detail in rows:
            if rname == "vmad_and_pex":
                new_rows.append((rname, False, f"Main BA2 missing entry 'scripts/{cfg.script_name.lower()}.pex'"))
            else:
                new_rows.append((rname, rok, detail))
        rows = new_rows
        ok = False
    return ok, rows


def run_all_checks(cfg: RunConfig) -> List[CheckRow]:
    """Execute all Item 2-5 (and optional Item 8) offline parity checks live."""
    rows: List[CheckRow] = []

    # 1. Item 2: Quest parity fact sheets vs source master
    rows.extend(
        _run_quest_parity_group(
            item_tag="item2",
            prefix="item2.quest",
            esm_path=cfg.source_esm,
            parity_dir=cfg.parity_dir,
            extra_jsons=cfg.quest_jsons,
        )
    )

    # 2. Optional Item 8: DLC quest parity fact sheets (if either arg provided)
    if cfg.dlc_parity_dir is not None or cfg.dlc_esm is not None:
        rows.extend(
            _run_quest_parity_group(
                item_tag="item8",
                prefix="item8.quest",
                esm_path=cfg.dlc_esm,
                parity_dir=cfg.dlc_parity_dir,
                extra_jsons=(),
            )
        )

    # 3. Items 3-5: ActOne plugin & interiors verification
    required_actone_missing = [
        name
        for name, p in (
            ("actone_esm", cfg.actone_esm),
            ("interiors_spec", cfg.interiors_spec),
            ("source_esm", cfg.source_esm),
            ("core_esm", cfg.core_esm),
        )
        if p is None or not p.is_file()
    ]
    if required_actone_missing:
        rows.append(
            CheckRow(
                row_id="actone.inputs",
                item="item3-5",
                ok=False,
                skipped=True,
                metrics={"refs": 0, "t1_bytes": 0},
                detail=f"missing required plugin/spec input(s): {', '.join(required_actone_missing)}",
            )
        )
        actone_buckets: Dict[str, List[str]] = {}
        direct: Dict[str, Any] = {}
        rep_stats: Dict[str, Any] = {}
        archives_checked = False
        id_maps_checked = False
    else:
        assert cfg.actone_esm and cfg.interiors_spec and cfg.source_esm and cfg.core_esm
        archives_ready = all(
            p is not None and p.exists()
            for p in (cfg.sf_data_dir, cfg.fix2_receipt, cfg.main_ba2, cfg.tex_ba2)
        )
        id_maps_ready = bool(cfg.id_maps) and all(p.is_file() for p in cfg.id_maps)

        _passed, failures, report_lines, _diffs = check_actone.verify_actone(
            str(cfg.actone_esm),
            str(cfg.interiors_spec),
            str(cfg.source_esm),
            str(cfg.core_esm),
            sf_data_dir=str(cfg.sf_data_dir) if archives_ready and cfg.sf_data_dir else None,
            fix2_receipt_path=str(cfg.fix2_receipt) if archives_ready and cfg.fix2_receipt else None,
            main_ba2_path=str(cfg.main_ba2) if archives_ready and cfg.main_ba2 else None,
            tex_ba2_path=str(cfg.tex_ba2) if archives_ready and cfg.tex_ba2 else None,
            id_map_paths=[str(p) for p in cfg.id_maps] if id_maps_ready else (),
            expected_sf_master=cfg.expected_sf_master,
            expected_core_master=cfg.expected_core_master,
        )
        failures = _reconcile_core_base_refs(cfg.actone_esm, cfg.core_esm, cfg.interiors_spec, failures)
        failures, actor_pos_checked, actor_max_pos_err = _reconcile_interior_actors(
            cfg.actone_esm, cfg.source_esm, cfg.interiors_spec, failures
        )
        direct = _measure_actone_direct(
            cfg.actone_esm,
            cfg.core_esm,
            cfg.interiors_spec,
            cfg.quest_edid,
            cfg.gate_glob_edid,
            cfg.expected_sf_master,
        )
        rep_stats = _parse_actone_report_stats(report_lines)
        rep_stats["pos_checked"] += actor_pos_checked
        rep_stats["max_pos_err_m"] = max(rep_stats["max_pos_err_m"], actor_max_pos_err)
        actone_buckets = {
            "masters_and_overrides": [],
            "t1_world_topcell": [],
            "positions": [],
            "lighting": [],
            "navmesh": [],
            "doors": [],
            "id_maps": [],
            "archives": [],
            "fl11_creatures": [],
            "unclassified": [],
        }
        for fl in failures:
            bkt = _classify_actone_failure(fl)
            actone_buckets[bkt].append(fl)
        archives_checked = archives_ready
        id_maps_checked = id_maps_ready

        # 3a. Masters & forbidden overrides
        m_errs = actone_buckets["masters_and_overrides"]
        rows.append(
            CheckRow(
                row_id="actone.masters_and_overrides",
                item="item3-5",
                ok=len(m_errs) == 0,
                metrics={
                    "masters": direct["masters"],
                    "records": direct["total_records"],
                    "errors": len(m_errs),
                },
                detail="2-master header & 0 forbidden overrides" if not m_errs else "; ".join(m_errs[:3]),
            )
        )

        # 3b. T1 World & Persistent TopCell byte parity
        t1_errs = actone_buckets["t1_world_topcell"]
        rows.append(
            CheckRow(
                row_id="actone.t1_world_topcell",
                item="item3-5",
                ok=len(t1_errs) == 0,
                metrics={
                    "t1_bytes": direct["t1_bytes"],
                    "wrld_bytes": direct["wrld_bytes"],
                    "topcell_bytes": direct["topcell_bytes"],
                    "subcells": direct["subcell_blocks"],
                    "errors": len(t1_errs),
                },
                detail="WRLD & TopCell byte-identical to core" if not t1_errs else "; ".join(t1_errs[:3]),
            )
        )

        # 3c. Interior refs & 1 cm position parity
        p_errs = actone_buckets["positions"]
        pos_metrics: Dict[str, Any] = {
            "cells": direct["cells"],
            "refs": direct["refs"],
            "pos_checked": rep_stats["pos_checked"],
            "max_pos_err_m": rep_stats["max_pos_err_m"],
            "errors": len(p_errs),
        }
        if direct.get("interior_actors", 0) > 0:
            pos_metrics["interior_actors"] = direct["interior_actors"]
        rows.append(
            CheckRow(
                row_id="actone.positions",
                item="item3-4",
                ok=len(p_errs) == 0,
                metrics=pos_metrics,
                detail=f"tol={check_actone.POS_TOL_M:.2f}m" if not p_errs else "; ".join(p_errs[:3]),
            )
        )

        # 3d. Lighting (LGTM, IMGS, XCLL, LIGH)
        l_errs = actone_buckets["lighting"]
        rows.append(
            CheckRow(
                row_id="actone.lighting",
                item="item3-4",
                ok=len(l_errs) == 0,
                metrics={
                    "lights": direct["lights"],
                    "light_bases": direct["light_bases"],
                    "lgtm": direct["lgtm_count"],
                    "imgs": direct["imgs_count"],
                    "errors": len(l_errs),
                },
                detail="LGTM/IMGS/XCLL/LIGH verified" if not l_errs else "; ".join(l_errs[:3]),
            )
        )

        # 3e. Navmesh (Starfield v17 NAVM + zero-NVPP NAVI)
        n_errs = list(actone_buckets["navmesh"])
        if direct["navi_nvpp"] != 0:
            n_errs.append(f"NAVI 0x00000FF1 carries {direct['navi_nvpp']} destructive NVPP subrecord(s) (expected 0)")
        rows.append(
            CheckRow(
                row_id="actone.navmesh",
                item="item3-4",
                ok=len(n_errs) == 0,
                metrics={
                    "navms": direct["navms"],
                    "nvpp": direct["navi_nvpp"],
                    "errors": len(n_errs),
                },
                detail="v17 NVNM + zero-NVPP NAVI verified" if not n_errs else "; ".join(n_errs[:3]),
            )
        )

        # 3f. Bidirectional persistent XTEL doors
        d_errs = actone_buckets["doors"]
        rows.append(
            CheckRow(
                row_id="actone.doors",
                item="item3-4",
                ok=len(d_errs) == 0,
                metrics={
                    "doors": direct["doors"],
                    "errors": len(d_errs),
                },
                detail="bidirectional persistent XTEL pairs verified" if not d_errs else "; ".join(d_errs[:3]),
            )
        )

        # 3g. ID map TSV integrity
        if not id_maps_checked:
            rows.append(
                CheckRow(
                    row_id="actone.id_maps",
                    item="item3-4",
                    ok=False,
                    skipped=True,
                    metrics={"id_map_files": len(cfg.id_maps), "id_map_rows": 0},
                    detail="id-map TSV path(s) missing or omitted",
                )
            )
        else:
            im_errs = actone_buckets["id_maps"]
            rows.append(
                CheckRow(
                    row_id="actone.id_maps",
                    item="item3-4",
                    ok=len(im_errs) == 0,
                    metrics={
                        "id_map_files": len(cfg.id_maps),
                        "id_map_rows": rep_stats["id_map_rows"],
                        "errors": len(im_errs),
                    },
                    detail="id-map TSV rows match plugin FormIDs & signatures" if not im_errs else "; ".join(im_errs[:3]),
                )
            )

        # 3h. Transitive BA2 archive coverage
        if not archives_checked:
            rows.append(
                CheckRow(
                    row_id="actone.archives",
                    item="item3-5",
                    ok=False,
                    skipped=True,
                    metrics={"archive_missing": -1},
                    detail="archive inputs (--sf-data/--fix2-receipt/--main-ba2/--tex-ba2) missing or omitted",
                )
            )
        else:
            a_errs = actone_buckets["archives"]
            astats = rep_stats.get("archive_stats") or {}
            arc_missing = (
                int(astats.get("missing_nifs", 0))
                + int(astats.get("missing_meshes", 0))
                + int(astats.get("missing_mats", 0))
                + int(astats.get("missing_dds", 0))
            )
            rows.append(
                CheckRow(
                    row_id="actone.archives",
                    item="item3-5",
                    ok=(len(a_errs) == 0 and arc_missing == 0),
                    metrics={
                        "archive_missing": arc_missing,
                        "nifs": int(astats.get("nifs_checked", 0)),
                        "meshes": int(astats.get("meshes_checked", 0)),
                        "mats": int(astats.get("mats_checked", 0)),
                        "dds": int(astats.get("dds_checked", 0)),
                    },
                    detail="100% transitive BA2 asset coverage" if (not a_errs and arc_missing == 0) else "; ".join(a_errs[:3]),
                )
            )

        if actone_buckets["unclassified"]:
            u_errs = actone_buckets["unclassified"]
            rows.append(
                CheckRow(
                    row_id="actone.unclassified_errors",
                    item="item3-5",
                    ok=False,
                    metrics={"errors": len(u_errs)},
                    detail="; ".join(u_errs[:3]),
                )
            )

    # 4. Item 5: Ported quest + start gate + VMAD/PEX + unified FL-11 creature check
    min_missing = [
        name
        for name, val in (
            ("actone_esm", cfg.actone_esm),
            ("port_quest_json", cfg.port_quest_json),
            ("pex_path", cfg.pex_path),
        )
        if val is None or not val.is_file()
    ]
    if not cfg.quest_edid:
        min_missing.append("quest_edid")
    if not cfg.gate_glob_edid:
        min_missing.append("gate_glob_edid")
    if not cfg.script_name:
        min_missing.append("script_name")

    min_fl11_ok = True
    min_fl11_detail = ""
    if min_missing:
        rows.append(
            CheckRow(
                row_id="item5.inputs",
                item="item5",
                ok=False,
                skipped=True,
                metrics={"stages": 0, "objectives": 0, "aliases": 0, "gate_value": math.nan},
                detail=f"missing required quest-check input(s): {', '.join(min_missing)}",
            )
        )
    else:
        assert cfg.actone_esm and cfg.port_quest_json and cfg.pex_path
        qdoc = json.loads(cfg.port_quest_json.read_text(encoding="utf-8"))
        exp_stages = len(qdoc.get("stages", []))
        exp_objs = len(qdoc.get("objectives", []))
        exp_aliases = len(qdoc.get("aliases", []))
        pex_size = cfg.pex_path.stat().st_size if cfg.pex_path.is_file() else 0

        _mok, mrows = _check_minrecruit_safe(cfg)
        for rname, rok, rdetail in mrows:
            if rname == "no_starfield_creatures_fl11":
                min_fl11_ok = rok
                min_fl11_detail = rdetail
                continue
            metrics: Dict[str, Any] = {}
            if rname == "stages_parity":
                metrics = {"stages": direct.get("qust_stages", 0), "expected_stages": exp_stages}
                if direct.get("qust_ctdas", 0) > 0:
                    metrics["ctdas"] = direct["qust_ctdas"]
            elif rname == "objectives_parity":
                metrics = {"objectives": direct.get("qust_objectives", 0), "expected_objectives": exp_objs}
            elif rname == "aliases_parity":
                metrics = {"aliases": direct.get("qust_aliases", 0), "expected_aliases": exp_aliases}
            elif rname == "start_gate_glob":
                metrics = {"gate_value": direct.get("gate_value", math.nan)}
            elif rname == "vmad_and_pex":
                metrics = {"pex_bytes": pex_size}
            elif rname == "qust_present_and_dormant":
                metrics = {"dormant": rok}
            rows.append(
                CheckRow(
                    row_id=f"item5.{rname}",
                    item="item5",
                    ok=bool(rok),
                    metrics=metrics,
                    detail=rdetail,
                )
            )

    # 3i / 4g. Unified FL-11 creature base row (combines check_actone + check_minrecruit)
    if not required_actone_missing:
        c_errs = list(actone_buckets.get("fl11_creatures", []))
        if not min_fl11_ok and min_fl11_detail:
            c_errs.append(min_fl11_detail)
        creature_bases = direct.get("non_human_npcs", 0) + direct.get("race_records", 0)
        fl11_ok = (len(c_errs) == 0) and (creature_bases == 0) and min_fl11_ok
        rows.append(
            CheckRow(
                row_id="actone.fl11_creatures",
                item="item3-5",
                ok=fl11_ok,
                metrics={
                    "creature_bases": creature_bases,
                    "race_records": direct.get("race_records", 0),
                    "human_npcs": direct.get("human_npcs", 0),
                },
                detail="0 creature bases; all NPC_ use HumanRace" if fl11_ok else "; ".join(c_errs[:3]),
            )
        )

    return rows


# -----------------------------------------------------------------------------
# Pure-stdlib ESM mutation helpers & synthetic fixture builder for --selftest
# -----------------------------------------------------------------------------
def mutate_esm_records(
    src_path: Path,
    dst_path: Path,
    mutators: Sequence[Tuple[bytes, Callable[[esm.Record], bool], Callable[[int, List[Tuple[bytes, bytes]]], Tuple[int, List[Tuple[bytes, bytes]]]]]],
) -> List[int]:
    """Rewrite matching records in a binary ESM while recalculating every parent GRUP size."""
    buf = src_path.read_bytes()
    tes4_sz = struct.unpack_from("<I", buf, 4)[0]
    header = buf[: 24 + tes4_sz]
    hit_counts = [0] * len(mutators)

    def transform(s: int, e: int) -> bytes:
        out = bytearray()
        off = s
        while off < e:
            sig = buf[off : off + 4]
            if sig == b"GRUP":
                _, gsize, lbl, gt, ts, unk = esm._GRP.unpack_from(buf, off)
                child = transform(off + 24, off + gsize)
                out.extend(
                    b"GRUP" + struct.pack("<I", 24 + len(child)) + lbl + struct.pack("<iII", gt, ts, unk) + child
                )
                off += gsize
            else:
                sz = struct.unpack_from("<I", buf, off + 4)[0]
                ver = struct.unpack_from("<H", buf, off + 20)[0]
                raw_rec = buf[off : off + 24 + sz]
                matched = False
                for idx, (want_sig, pred, fn) in enumerate(mutators):
                    if sig == want_sig:
                        rec = esm.Record.parse(memoryview(buf), off)
                        if pred(rec):
                            new_flags, new_subs = fn(rec.flags, list(rec.subs))
                            out.extend(
                                check_actone._pack_rec(
                                    sig,
                                    rec.formid,
                                    new_flags & ~check_actone.COMPRESSED_FLAG,
                                    new_subs,
                                    ver,
                                )
                            )
                            hit_counts[idx] += 1
                            matched = True
                            break
                if not matched:
                    out.extend(raw_rec)
                off += 24 + sz
        return bytes(out)

    body = transform(24 + tes4_sz, len(buf))
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_bytes(header + body)
    return hit_counts


def _mut_shift_ref_x(flags: int, subs: List[Tuple[bytes, bytes]]) -> Tuple[int, List[Tuple[bytes, bytes]]]:
    out: List[Tuple[bytes, bytes]] = []
    shifted = False
    for s, d in subs:
        if s == b"DATA" and len(d) >= 24 and not shifted:
            vals = list(struct.unpack_from("<6f", d, 0))
            vals[0] += SELFTEST_REF_SHIFT_M
            out.append((s, struct.pack("<6f", *vals) + d[24:]))
            shifted = True
        else:
            out.append((s, d))
    if not shifted:
        raise ValueError("target REFR lacked 24-byte DATA subrecord")
    return flags, out


def _mut_drop_last_qust_stage(flags: int, subs: List[Tuple[bytes, bytes]]) -> Tuple[int, List[Tuple[bytes, bytes]]]:
    indx_positions = [i for i, (s, _d) in enumerate(subs) if s == b"INDX"]
    if not indx_positions:
        raise ValueError("target QUST has no INDX stage subrecords")
    last_start = indx_positions[-1]
    cut_end = last_start + 1
    while cut_end < len(subs) and subs[cut_end][0] not in (b"INDX", b"QOBJ", b"ALCS", b"ALST", b"ALLS"):
        cut_end += 1
    return flags, subs[:last_start] + subs[cut_end:]


def _mut_flip_wrld_byte(flags: int, subs: List[Tuple[bytes, bytes]]) -> Tuple[int, List[Tuple[bytes, bytes]]]:
    out = list(subs)
    chosen = -1
    for pref in (b"HNAM", b"DATA", b"NAM3", b"SNAM", b"PNAM", b"BNAM"):
        for idx, (s, d) in enumerate(out):
            if s == pref and len(d) > 0:
                chosen = idx
                break
        if chosen >= 0:
            break
    if chosen < 0:
        for idx, (s, d) in enumerate(out):
            if s != b"EDID" and len(d) > 0:
                chosen = idx
                break
    if chosen < 0:
        raise ValueError("target WRLD has no mutable non-empty subrecord")
    s, d = out[chosen]
    ba = bytearray(d)
    ba[0] ^= 0x01
    out[chosen] = (s, bytes(ba))
    return flags, out


def _mut_set_creature_race(flags: int, subs: List[Tuple[bytes, bytes]]) -> Tuple[int, List[Tuple[bytes, bytes]]]:
    out: List[Tuple[bytes, bytes]] = []
    changed = False
    for s, d in subs:
        if s == b"RNAM" and len(d) >= 4 and not changed:
            out.append((s, struct.pack("<I", SELFTEST_CREATURE_RACE_FID) + d[4:]))
            changed = True
        else:
            out.append((s, d))
    if not changed:
        out.append((b"RNAM", struct.pack("<I", SELFTEST_CREATURE_RACE_FID)))
    return flags, out


def _write_minimal_gnrl_ba2(path: Path, files: Sequence[Tuple[str, bytes]]) -> None:
    count = len(files)
    entries_off = 24
    data_off = entries_off + count * 36
    payloads = bytearray()
    entry_table = bytearray()
    for name, raw in files:
        off = data_off + len(payloads)
        payloads.extend(raw)
        entry_table.extend(struct.pack("<I4sIIQIII", 0, b"\x00\x00\x00\x00", 0, 0x00100100, off, 0, len(raw), 0xBAADF00D))
    name_off = data_off + len(payloads)
    name_table = bytearray()
    for name, _ in files:
        nb = name.encode("utf-8")
        name_table.extend(struct.pack("<H", len(nb)) + nb)
    hdr = struct.pack("<4sI4sIQ", b"BTDX", 1, b"GNRL", count, name_off)
    path.write_bytes(hdr + bytes(entry_table) + bytes(payloads) + bytes(name_table))


def _write_minimal_dx10_ba2(path: Path, name: str) -> None:
    chunk_data = b"\x00" * 8
    entries_off = 24
    data_off = entries_off + 24 + 24
    name_off = data_off + len(chunk_data)
    entry = struct.pack("<I4sIBBHHHBBBB", 0, b"dds\x00", 0, 0, 1, 24, 4, 4, 1, 71, 0, 8)
    chunk = struct.pack("<QIIHHI", data_off, 0, len(chunk_data), 0, 0, 0xBAADF00D)
    nb = name.encode("utf-8")
    name_table = struct.pack("<H", len(nb)) + nb
    hdr = struct.pack("<4sI4sIQ", b"BTDX", 1, b"DX10", 1, name_off)
    path.write_bytes(hdr + entry + chunk + chunk_data + name_table)


def build_synthetic_suite(work_dir: Path) -> RunConfig:
    """Build a complete self-contained synthetic plugin + parity + archive fixture for offline tests."""
    work_dir.mkdir(parents=True, exist_ok=True)

    # 1. Synthetic source master (contains QUST + SCEN + DIAL/INFO + CELL/WRLD refs at 70x units)
    qust_src_fid = 0x00000900
    scen_src_fid = 0x00000910
    dial_src_fid = 0x00000920
    info_src_fid = 0x00000921

    src_ref_pos_u = (70.0, 140.0, 0.0)
    ext_door_pos_u = (700.0, 1400.0, 350.0)
    int_door_pos_u = (0.0, 70.0, 0.0)
    int_arr_u = (770.0, 1400.0, 350.0)
    ext_arr_u = (0.0, 35.0, 0.0)

    q_subs = [
        (b"EDID", esm.zbytes("SynthQuestAlpha")),
        (b"FULL", esm.zbytes("Synthetic Quest Alpha")),
        (b"DNAM", struct.pack("<HBBII", 0x0108, 65, 0, 1, 0)),
        (b"INDX", struct.pack("<HBB", 10, 0x02, 0)),
        (b"QSDT", b"\x00"),
        (b"INDX", struct.pack("<HBB", 20, 0x00, 0)),
        (b"QSDT", b"\x00"),
        (b"INDX", struct.pack("<HBB", 100, 0x04, 0)),
        (b"QSDT", b"\x01"),
        (b"QOBJ", struct.pack("<H", 10)),
        (b"FNAM", struct.pack("<I", 0)),
        (b"NNAM", esm.zbytes("Reach synthetic marker")),
        (b"QSTA", struct.pack("<iI", 0, 0)),
        (b"QOBJ", struct.pack("<H", 20)),
        (b"FNAM", struct.pack("<I", 0)),
        (b"NNAM", esm.zbytes("Speak to synthetic guide")),
        (b"QSTA", struct.pack("<iI", 1, 0)),
        (b"ALST", struct.pack("<I", 0)),
        (b"ALID", esm.zbytes("SynthMarker")),
        (b"FNAM", struct.pack("<I", 0x00000002)),
        (b"ALFR", struct.pack("<I", 0x00000930)),
        (b"ALED", b""),
        (b"ALST", struct.pack("<I", 1)),
        (b"ALID", esm.zbytes("SynthGuide")),
        (b"FNAM", struct.pack("<I", 0x00000002)),
        (b"ALUA", struct.pack("<I", 0x00000931)),
        (b"ALED", b""),
        (b"ALLS", struct.pack("<I", 2)),
        (b"ALID", esm.zbytes("SynthSite")),
        (b"FNAM", struct.pack("<I", 0x00000000)),
        (b"ALFL", struct.pack("<I", 0x00000932)),
        (b"ALED", b""),
    ]
    q_rec = esm.Record(b"QUST", qust_src_fid, q_subs, flags=0, version=131)
    s_rec = esm.Record(
        b"SCEN",
        scen_src_fid,
        [
            (b"EDID", esm.zbytes("SynthScene01")),
            (b"FNAM", struct.pack("<I", 2)),
            (b"HNAM", b""),
            (b"NAM0", esm.zbytes("Phase 0")),
            (b"HNAM", b""),
            (b"ALID", struct.pack("<i", 1)),
            (b"LNAM", struct.pack("<I", 0)),
            (b"DNAM", struct.pack("<I", 0)),
            (b"PNAM", struct.pack("<I", qust_src_fid)),
        ],
        flags=0,
        version=131,
    )
    d_rec = esm.Record(
        b"DIAL",
        dial_src_fid,
        [(b"EDID", esm.zbytes("SynthTopic01")), (b"QNAM", struct.pack("<I", qust_src_fid))],
        flags=0,
        version=131,
    )
    i_rec = esm.Record(b"INFO", info_src_fid, [(b"EDID", esm.zbytes("SynthInfo01"))], flags=0, version=131)
    dial_grp = esm.group_bytes(struct.pack("<I", dial_src_fid), i_rec.to_bytes(compress=False), gtype=7)
    qust_grp = esm.group_bytes(
        b"QUST",
        q_rec.to_bytes(compress=False)
        + esm.group_bytes(
            struct.pack("<I", qust_src_fid),
            d_rec.to_bytes(compress=False) + dial_grp + s_rec.to_bytes(compress=False),
            gtype=10,
        ),
        gtype=0,
    )

    src_tes4 = check_actone._pack_rec(b"TES4", 0, 1, [(b"HEDR", struct.pack("<fII", 0.95, 16, 0x1000))], ver=131)
    src_cell = check_actone._pack_rec(
        b"CELL", 0x00010001, 0, [(b"EDID", b"SynthCell\x00"), (b"DATA", struct.pack("<H", 1))], ver=131
    )
    src_r1 = check_actone._pack_rec(
        b"REFR",
        0x00010010,
        0,
        [(b"NAME", struct.pack("<I", 0x00010002)), (b"DATA", struct.pack("<6f", *src_ref_pos_u, 0, 0, 0))],
        ver=131,
    )
    src_idoor = check_actone._pack_rec(
        b"REFR",
        0x00010011,
        0x400,
        [
            (b"NAME", struct.pack("<I", 0x00010003)),
            (b"DATA", struct.pack("<6f", *int_door_pos_u, 0, 0, 0)),
            (b"XTEL", struct.pack("<I6fI", 0x00010012, *int_arr_u, 0, 0, 0, 0)),
        ],
        ver=131,
    )
    src_cell_g = check_actone._pack_grup(
        b"CELL",
        0,
        check_actone._pack_grup(
            struct.pack("<i", 1),
            2,
            check_actone._pack_grup(
                struct.pack("<i", 0),
                3,
                src_cell
                + check_actone._pack_grup(
                    struct.pack("<I", 0x00010001),
                    6,
                    check_actone._pack_grup(struct.pack("<I", 0x00010001), 8, src_idoor)
                    + check_actone._pack_grup(struct.pack("<I", 0x00010001), 9, src_r1),
                ),
            ),
        ),
    )
    src_wrld = check_actone._pack_rec(b"WRLD", 0x0000003C, 0, [(b"EDID", b"SynthWorld\x00")], ver=131)
    src_wcell = check_actone._pack_rec(b"CELL", 0x00010005, 0, [(b"DATA", struct.pack("<H", 0))], ver=131)
    src_edoor = check_actone._pack_rec(
        b"REFR",
        0x00010012,
        0x400,
        [
            (b"NAME", struct.pack("<I", 0x00010003)),
            (b"DATA", struct.pack("<6f", *ext_door_pos_u, 0, 0, 0)),
            (b"XTEL", struct.pack("<I6fI", 0x00010011, *ext_arr_u, 0, 0, 0, 0)),
        ],
        ver=131,
    )
    src_wrld_g = check_actone._pack_grup(
        b"WRLD",
        0,
        src_wrld
        + check_actone._pack_grup(
            struct.pack("<I", 0x0000003C),
            1,
            src_wcell
            + check_actone._pack_grup(
                struct.pack("<I", 0x00010005),
                6,
                check_actone._pack_grup(struct.pack("<I", 0x00010005), 8, src_edoor),
            ),
        ),
    )
    source_esm = work_dir / "SynthSource.esm"
    source_esm.write_bytes(src_tes4 + qust_grp + src_cell_g + src_wrld_g)

    # 2. Matching quest.json inside parity_dir
    parity_dir = work_dir / "parity"
    q_dir = parity_dir / "SynthQuestAlpha_00000900"
    q_dir.mkdir(parents=True, exist_ok=True)
    quest_json = q_dir / "quest.json"
    q_doc = {
        "header": {
            "form_id": f"{qust_src_fid:08X}",
            "edid": "SynthQuestAlpha",
            "full_name": "Synthetic Quest Alpha",
            "flags": 0x0108,
            "priority": 65,
            "quest_type": 1,
        },
        "stages": [
            {"index": 10, "stage_flags": 0x02, "log_entries": [{"log_index": 0, "flags": 0}]},
            {"index": 20, "stage_flags": 0x00, "log_entries": [{"log_index": 0, "flags": 0}]},
            {"index": 100, "stage_flags": 0x04, "log_entries": [{"log_index": 0, "flags": 1}]},
        ],
        "objectives": [
            {
                "index": 10,
                "flags": 0,
                "display_text": "Reach synthetic marker",
                "target_aliases": [{"alias_id": 0, "alias_name": "SynthMarker", "flags": 0}],
            },
            {
                "index": 20,
                "flags": 0,
                "display_text": "Speak to synthetic guide",
                "target_aliases": [{"alias_id": 1, "alias_name": "SynthGuide", "flags": 0}],
            },
        ],
        "aliases": [
            {
                "id": 0,
                "name": "SynthMarker",
                "kind": "reference",
                "is_collection": False,
                "flags": 2,
                "fill_type": "ForcedReference",
                "force_into_alias": None,
                "forced_ref": {"form_id": "00000930", "edid": "SynthRef"},
                "unique_actor": None,
                "specific_loc": None,
            },
            {
                "id": 1,
                "name": "SynthGuide",
                "kind": "reference",
                "is_collection": False,
                "flags": 2,
                "fill_type": "UniqueActor",
                "force_into_alias": None,
                "forced_ref": None,
                "unique_actor": {"form_id": "00000931", "edid": "SynthNpc"},
                "specific_loc": None,
            },
            {
                "id": 2,
                "name": "SynthSite",
                "kind": "location",
                "is_collection": False,
                "flags": 0,
                "fill_type": "SpecificLocation",
                "force_into_alias": None,
                "forced_ref": None,
                "unique_actor": None,
                "specific_loc": {"form_id": "00000932", "edid": "SynthLoc"},
            },
        ],
        "scenes": [
            {
                "form_id": f"{scen_src_fid:08X}",
                "edid": "SynthScene01",
                "phases": [{"index": 0, "name": "Phase 0"}],
                "actors": [{"alias_id": 1, "alias_name": "SynthGuide"}],
            }
        ],
        "dialogue_and_voice": {"topic_count": 1, "info_count": 1, "voice_file_count": 0},
    }
    quest_json.write_text(json.dumps(q_doc, indent=2) + "\n", encoding="utf-8")

    # 3. Synthetic Core master
    core_tes4 = check_actone._pack_rec(
        b"TES4",
        0,
        1,
        [
            (b"HEDR", struct.pack("<fII", 0.96, 5, 0x2000)),
            (b"MAST", b"Starfield.esm\x00"),
            (b"DATA", struct.pack("<Q", 0)),
        ],
    )
    core_wrld = check_actone._pack_rec(
        b"WRLD",
        0x01000803,
        0x4,
        [(b"EDID", b"SynthCoreWorld\x00"), (b"DATA", b"\x01"), (b"HNAM", b"\x00")],
    )
    core_top = check_actone._pack_rec(b"CELL", 0x01001805, 0, [(b"DATA", struct.pack("<I", 0))])
    core_esm = work_dir / "SynthCore.esm"
    core_esm.write_bytes(
        core_tes4
        + check_actone._pack_grup(
            b"WRLD", 0, core_wrld + check_actone._pack_grup(struct.pack("<I", 0x01000803), 1, core_top)
        )
    )

    # 4. Synthetic ActOne plugin (interior + doors + lighting + navmesh + WRLD/TopCell + GLOB + NPC_ + QUST)
    quest_edid = "SynthActOne_Quest01"
    gate_edid = "SynthActOne_GateGlob"
    script_name = "Synth_ActOneDriver"

    act_tes4 = check_actone._pack_rec(
        b"TES4",
        0,
        1,
        [
            (b"HEDR", struct.pack("<fII", 0.96, 25, 0x024000)),
            (b"MAST", b"Starfield.esm\x00"),
            (b"DATA", struct.pack("<Q", 0)),
            (b"MAST", b"SynthCore.esm\x00"),
            (b"DATA", struct.pack("<Q", 0)),
        ],
    )
    act_glob = check_actone._pack_rec(
        b"GLOB", 0x02010001, 0, [(b"EDID", esm.zbytes(gate_edid)), (b"FLTV", struct.pack("<f", 0.0))]
    )
    act_npc = check_actone._pack_rec(
        b"NPC_",
        0x02010020,
        0,
        [(b"EDID", b"SynthHumanActor\x00"), (b"RNAM", struct.pack("<I", check_actone.HUMAN_RACE_FID))],
    )
    act_qsubs: List[Tuple[bytes, bytes]] = [
        (b"EDID", esm.zbytes(quest_edid)),
        (b"VMAD", check_minrecruit._pack_vmad_single_script(script_name, 0x02010001)),
        (b"DNAM", struct.pack("<IB3xI", 0x00000108, 65, 0)),
        (b"INDX", struct.pack("<HBB", 10, 0x02, 0)),
        (b"QSDT", b"\x00"),
        (b"INDX", struct.pack("<HBB", 20, 0x00, 0)),
        (b"QSDT", b"\x00"),
        (b"INDX", struct.pack("<HBB", 100, 0x04, 0)),
        (b"QSDT", b"\x01"),
        (b"QOBJ", struct.pack("<H", 10)),
        (b"FNAM", struct.pack("<I", 0)),
        (b"QSTA", struct.pack("<iII", 0, 0, 0)),
        (b"QOBJ", struct.pack("<H", 20)),
        (b"FNAM", struct.pack("<I", 0)),
        (b"QSTA", struct.pack("<iII", 1, 0, 0)),
        (b"ALST", struct.pack("<I", 0)),
        (b"ALID", esm.zbytes("SynthMarker")),
        (b"FNAM", struct.pack("<I", 2)),
        (b"ALED", b""),
        (b"ALST", struct.pack("<I", 1)),
        (b"ALID", esm.zbytes("SynthGuide")),
        (b"FNAM", struct.pack("<I", 2)),
        (b"ALED", b""),
        (b"ALLS", struct.pack("<I", 2)),
        (b"ALID", esm.zbytes("SynthSite")),
        (b"FNAM", struct.pack("<I", 0)),
        (b"ALED", b""),
    ]
    act_qust = check_actone._pack_rec(b"QUST", 0x02010002, 0, act_qsubs)

    lgtm_data = bytearray(108)
    lgtm_data[0:4] = bytes([10, 20, 30, 0])
    struct.pack_into("<f", lgtm_data, 12, 1.0)
    struct.pack_into("<f", lgtm_data, 48, 10.0)
    act_lgtm = check_actone._pack_rec(
        b"LGTM", 0x02020002, 0, [(b"EDID", b"SynthLGTM\x00"), (b"DATA", bytes(lgtm_data)), (b"DALC", bytes(24))]
    )
    act_imgs = check_actone._pack_rec(
        b"IMGS",
        0x02020003,
        0,
        [(b"EDID", b"SynthIMGS\x00"), (b"REFL", check_actone._make_synth_refl_bytes(1.05))],
    )
    act_stat = check_actone._pack_rec(b"STAT", 0x02020100, 0, [(b"EDID", b"SynthProp\x00")])
    act_door = check_actone._pack_rec(b"DOOR", 0x02020004, 0, [(b"EDID", b"SynthDoor\x00"), (b"FNAM", b"\x00")])
    act_cell = check_actone._pack_rec(
        b"CELL",
        0x02020001,
        0,
        [
            (b"EDID", b"SynthAct_Cell\x00"),
            (b"DATA", struct.pack("<I", 1)),
            (b"LTMP", struct.pack("<I", 0x02020002)),
            (b"XCIM", struct.pack("<I", 0x02020003)),
            (b"XCLL", bytes(108)),
        ],
    )
    act_r1 = check_actone._pack_rec(
        b"REFR",
        0x02021000,
        0,
        [(b"NAME", struct.pack("<I", 0x02020100)), (b"DATA", struct.pack("<6f", 1.0, 2.0, 0.0, 0, 0, 0))],
    )
    act_idoor = check_actone._pack_rec(
        b"REFR",
        0x02021001,
        0x400,
        [
            (b"NAME", struct.pack("<I", 0x02020004)),
            (b"DATA", struct.pack("<6f", 0.0, 1.0, 0.0, 0, 0, 0)),
            (b"XTEL", struct.pack("<I6fI", 0x02020005, 11.0, 20.0, 5.0, 0, 0, 0, 0)),
        ],
    )
    act_navm = check_actone._pack_rec(
        b"NAVM", 0x02023000, 0, [(b"NVNM", check_actone._make_synth_nvnm(0x02020001)), (b"MNAM", b"")]
    )
    act_edoor = check_actone._pack_rec(
        b"REFR",
        0x02020005,
        0x400,
        [
            (b"EDID", b"SynthExtDoorREF\x00"),
            (b"NAME", struct.pack("<I", 0x02020004)),
            (b"DATA", struct.pack("<6f", 10.0, 20.0, 5.0, 0, 0, 0)),
            (b"XTEL", struct.pack("<I6fI", 0x02021001, 0.0, 0.5, 0.0, 0, 0, 0, 0)),
        ],
    )
    act_navi = check_actone._pack_rec(
        b"NAVI",
        check_actone.NAVI_FID,
        0,
        [
            (b"NVER", struct.pack("<I", check_actone.NAVM_SF_VER)),
            (b"NVMI", struct.pack("<I", 0x02023000) + bytes(48)),
        ],
    )

    actone_esm = work_dir / "SynthActOne.esm"
    actone_esm.write_bytes(
        act_tes4
        + check_actone._pack_grup(b"GLOB", 0, act_glob)
        + check_actone._pack_grup(b"LGTM", 0, act_lgtm)
        + check_actone._pack_grup(b"IMGS", 0, act_imgs)
        + check_actone._pack_grup(b"STAT", 0, act_stat)
        + check_actone._pack_grup(b"DOOR", 0, act_door)
        + check_actone._pack_grup(b"NPC_", 0, act_npc)
        + check_actone._pack_grup(b"QUST", 0, act_qust)
        + check_actone._pack_grup(
            b"CELL",
            0,
            check_actone._pack_grup(
                struct.pack("<i", 1),
                2,
                check_actone._pack_grup(
                    struct.pack("<i", 0),
                    3,
                    act_cell
                    + check_actone._pack_grup(
                        struct.pack("<I", 0x02020001),
                        6,
                        check_actone._pack_grup(struct.pack("<I", 0x02020001), 8, act_idoor)
                        + check_actone._pack_grup(struct.pack("<I", 0x02020001), 9, act_r1 + act_navm),
                    ),
                ),
            ),
        )
        + check_actone._pack_grup(
            b"WRLD",
            0,
            core_wrld
            + check_actone._pack_grup(
                struct.pack("<I", 0x01000803),
                1,
                core_top
                + check_actone._pack_grup(
                    struct.pack("<I", 0x01001805),
                    6,
                    check_actone._pack_grup(struct.pack("<I", 0x01001805), 8, act_edoor),
                ),
            ),
        )
        + check_actone._pack_grup(b"NAVI", 0, act_navi)
    )

    # 5. Interiors spec, id-map, PEX, BA2 archives, receipt
    spec_obj = {
        "core_worldspace_local_id": "0x000803",
        "core_persistent_cell_local_id": "0x001805",
        "cells": [
            {
                "new_cell_local_id": "0x020001",
                "new_cell_edid": "SynthAct_Cell",
                "lighting_template": {
                    "local_id": "0x020002",
                    "ambient": [10, 20, 30],
                    "fog_near": 1.0,
                    "light_fade_begin": 10.0,
                },
                "image_space": {
                    "local_id": "0x020003",
                    "refl_float_patches": {"TESImageSpace.Settings.Cinematic.Brightness.Value": 1.05},
                },
                "light_bases": [],
                "light_refs": [],
                "copied_refs": [
                    {
                        "new_local_id": "0x021000",
                        "fo4_formid": "0x00010010",
                        "base_kind": "own",
                        "base_local_id": "0x020100",
                        "pos": [1.0, 2.0, 0.0],
                    },
                    {
                        "new_local_id": "0x021001",
                        "fo4_formid": "0x00010011",
                        "base_kind": "own",
                        "base_local_id": "0x020004",
                        "pos": [0.0, 1.0, 0.0],
                        "xtel": {
                            "target_local_id": "0x020005",
                            "pos": [11.0, 20.0, 5.0],
                            "rot": [0.0, 0.0, 0.0],
                            "flags": 0,
                        },
                    },
                ],
                "extra_interior_refs": [],
                "exterior_doors": [
                    {
                        "ext_ref": {
                            "local_id": "0x020005",
                            "fo4_formid": "0x00010012",
                            "base_kind": "own",
                            "base_local_id": "0x020004",
                            "pos": [10.0, 20.0, 5.0],
                            "xtel": {
                                "target_local_id": "0x021001",
                                "pos": [0.0, 0.5, 0.0],
                                "rot": [0.0, 0.0, 0.0],
                                "flags": 0,
                            },
                        }
                    }
                ],
                "navm_seeds": {"NAVM:SynthAct_Cell:000001": 0x023000},
            }
        ],
    }
    interiors_spec = work_dir / "interiors_spec.json"
    interiors_spec.write_text(json.dumps(spec_obj, indent=2) + "\n", encoding="utf-8")

    id_map = work_dir / "id-map.tsv"
    id_map.write_text(
        "fo4_formid\tb10_formid\tactone_formid\tsig\tnote\n"
        "0x00010001\t0x01010001\t0x02020001\tCELL\tSynthAct_Cell\n"
        "0x00010010\t0x01010010\t0x02021000\tREFR\tSynthPropRef\n"
        "0x00010011\t0x01010011\t0x02021001\tREFR\tSynthIntDoor\n",
        encoding="utf-8",
    )

    pex_path = work_dir / f"{script_name}.pex"
    pex_bytes = struct.pack("<IHHQ", check_minrecruit.PEX_MAGIC, 3, 2, 0) + b"\x00" * 16 + script_name.encode("utf-8") + b"\x00"
    pex_path.write_bytes(pex_bytes)

    main_ba2 = work_dir / "SynthActOne - Main.ba2"
    tex_ba2 = work_dir / "SynthActOne - Textures.ba2"
    _write_minimal_gnrl_ba2(main_ba2, [(f"scripts\\{script_name.lower()}.pex", pex_bytes)])
    _write_minimal_dx10_ba2(tex_ba2, "textures\\synth\\dummy.dds")

    sf_data = work_dir / "sf_data"
    sf_data.mkdir(exist_ok=True)
    receipt = work_dir / "receipt.json"
    receipt.write_text(json.dumps({"active": []}) + "\n", encoding="utf-8")

    return RunConfig(
        source_esm=source_esm,
        parity_dir=parity_dir,
        actone_esm=actone_esm,
        interiors_spec=interiors_spec,
        core_esm=core_esm,
        sf_data_dir=sf_data,
        fix2_receipt=receipt,
        main_ba2=main_ba2,
        tex_ba2=tex_ba2,
        id_maps=[id_map],
        port_quest_json=quest_json,
        pex_path=pex_path,
        quest_edid=quest_edid,
        gate_glob_edid=gate_edid,
        script_name=script_name,
        expected_sf_master="Starfield.esm",
        expected_core_master="SynthCore.esm",
    )


def _select_selftest_targets(cfg: RunConfig) -> Dict[str, Any]:
    assert cfg.actone_esm and cfg.interiors_spec
    spec = json.loads(cfg.interiors_spec.read_text(encoding="utf-8"))
    wrld_lid = check_actone.parse_local_id(spec["core_worldspace_local_id"])

    ref_fid: Optional[int] = None
    for cspec in spec.get("cells", []):
        for cr in cspec.get("copied_refs", []):
            if cr.get("fo4_formid") and not cr.get("xtel"):
                ref_fid = 0x02000000 | check_actone.parse_local_id(cr["new_local_id"])
                break
        if ref_fid is not None:
            break
    if ref_fid is None:
        raise RuntimeError("no non-door copied REFR with source FormID found in interiors_spec")

    wrld_fid: Optional[int] = None
    qust_fid: Optional[int] = None
    npc_fid: Optional[int] = None
    with esm.Plugin(str(cfg.actone_esm)) as plug:
        for rec, _off, _path in check_actone.walk_plugin_records(plug):
            if rec.sig == b"WRLD" and (rec.formid & 0xFFFFFF) == wrld_lid and wrld_fid is None:
                wrld_fid = rec.formid
            elif rec.sig == b"QUST" and rec.edid == cfg.quest_edid and qust_fid is None:
                qust_fid = rec.formid
            elif rec.sig == b"NPC_" and npc_fid is None:
                npc_fid = rec.formid

    if wrld_fid is None or qust_fid is None or npc_fid is None:
        raise RuntimeError(
            f"selftest target discovery incomplete: wrld={wrld_fid} qust={qust_fid} npc={npc_fid}"
        )
    return {
        "ref_fid": ref_fid,
        "wrld_fid": wrld_fid,
        "qust_fid": qust_fid,
        "npc_fid": npc_fid,
    }


def _clone_cfg(cfg: RunConfig, **overrides: Any) -> RunConfig:
    d = dict(cfg.__dict__)
    d["quest_jsons"] = list(cfg.quest_jsons)
    d["id_maps"] = list(cfg.id_maps)
    d.update(overrides)
    return RunConfig(**d)


def run_selftest(tmp_dir: Path, live_cfg: Optional[RunConfig] = None) -> Tuple[bool, List[str]]:
    """Run clean baseline + 4 isolated defects + 1 combined 4-defect bad copy + zero-skip guard."""
    tmp_dir.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    checks_ok = True

    if live_cfg is not None and live_cfg.actone_esm is not None:
        base_cfg = live_cfg
        mode_label = f"live-copy ({live_cfg.actone_esm.name})"
    else:
        synth_dir = tmp_dir / "synthetic_fixture"
        if synth_dir.exists():
            shutil.rmtree(synth_dir)
        base_cfg = build_synthetic_suite(synth_dir)
        mode_label = "synthetic"

    assert base_cfg.actone_esm is not None
    targets = _select_selftest_targets(base_cfg)
    lines.append(
        f"SELFTEST_MODE | {mode_label} | "
        f"ref=0x{targets['ref_fid']:08X} qust=0x{targets['qust_fid']:08X} "
        f"wrld=0x{targets['wrld_fid']:08X} npc=0x{targets['npc_fid']:08X}"
    )

    clean_copy = tmp_dir / "clean_copy.esm"
    shutil.copy2(base_cfg.actone_esm, clean_copy)

    # 0. Clean unmutated copy
    rows0 = run_all_checks(_clone_cfg(base_cfg, actone_esm=clean_copy))
    ok0, tot0, _good0, bad0, skip0 = evaluate_rows(rows0)
    c0_ok = ok0 and bad0 == 0 and skip0 == 0
    checks_ok = checks_ok and c0_ok
    lines.append(
        f"SELFTEST [0] clean_unmutated_copy | {format_verdict(c0_ok)} | "
        f"runner_rc={0 if ok0 else 1} total={tot0} bad={bad0} skipped={skip0}"
    )

    defect_specs = [
        (
            1,
            "defect1_moved_ref",
            "actone.positions",
            (b"REFR", lambda r, fid=targets["ref_fid"]: r.formid == fid, _mut_shift_ref_x),
        ),
        (
            2,
            "defect2_dropped_stage",
            "item5.stages_parity",
            (b"QUST", lambda r, fid=targets["qust_fid"]: r.formid == fid, _mut_drop_last_qust_stage),
        ),
        (
            3,
            "defect3_changed_wrld",
            "actone.t1_world_topcell",
            (b"WRLD", lambda r, fid=targets["wrld_fid"]: r.formid == fid, _mut_flip_wrld_byte),
        ),
        (
            4,
            "defect4_creature_npc",
            "actone.fl11_creatures",
            (b"NPC_", lambda r, fid=targets["npc_fid"]: r.formid == fid, _mut_set_creature_race),
        ),
    ]

    # 1..4. Isolated single-defect controls
    for idx, label, want_row_id, mut in defect_specs:
        bad_path = tmp_dir / f"{label}.esm"
        hits = mutate_esm_records(clean_copy, bad_path, [mut])
        rows_i = run_all_checks(_clone_cfg(base_cfg, actone_esm=bad_path))
        ok_i, _tot_i, _good_i, bad_i, skip_i = evaluate_rows(rows_i)
        bad_ids = [r.row_id for r in rows_i if not r.effective_ok]
        ci_ok = (hits == [1]) and (not ok_i) and (skip_i == 0) and (bad_i == 1) and (bad_ids == [want_row_id])
        checks_ok = checks_ok and ci_ok
        target_row = next((r for r in rows_i if r.row_id == want_row_id), None)
        row_v = format_verdict(target_row.effective_ok) if target_row is not None else format_verdict(False)
        lines.append(
            f"SELFTEST [{idx}] {label} | {format_verdict(ci_ok)} | "
            f"runner_rc={0 if ok_i else 1} row={want_row_id}:{row_v} bad_rows={bad_ids}"
        )
        if bad_path.exists():
            bad_path.unlink()

    # 5. Combined 4-defect known-bad copy (retained in tmp_dir for inspection)
    combined_path = tmp_dir / "combined_4defects.esm"
    all_muts = [m for _i, _lbl, _w, m in defect_specs]
    comb_hits = mutate_esm_records(clean_copy, combined_path, all_muts)
    rows_c = run_all_checks(_clone_cfg(base_cfg, actone_esm=combined_path))
    ok_c, rep_c = format_report(rows_c)
    _ok_c2, _tot_c, _good_c, bad_c, skip_c = evaluate_rows(rows_c)
    expected_bad_set = {w for _i, _lbl, w, _m in defect_specs}
    actual_bad_set = {r.row_id for r in rows_c if not r.effective_ok}
    c5_ok = (comb_hits == [1, 1, 1, 1]) and (not ok_c) and (skip_c == 0) and (bad_c == 4) and (actual_bad_set == expected_bad_set)
    checks_ok = checks_ok and c5_ok
    lines.append(
        f"SELFTEST [5] combined_4defects | {format_verdict(c5_ok)} | "
        f"runner_rc={0 if ok_c else 1} bad={bad_c} skipped={skip_c} "
        f"bad_rows={sorted(actual_bad_set)} artifact={combined_path.name} ({combined_path.stat().st_size} B)"
    )
    lines.append("--- COMBINED 4-DEFECT RUN OUTPUT ---")
    lines.extend(rep_c)
    lines.append("--- END COMBINED 4-DEFECT RUN OUTPUT ---")

    # 6. Zero-skip enforcement control
    rows_s = run_all_checks(_clone_cfg(base_cfg, actone_esm=clean_copy, id_maps=[]))
    ok_s, _tot_s, _good_s, bad_s, skip_s = evaluate_rows(rows_s)
    c6_ok = (not ok_s) and (skip_s >= 1) and (bad_s >= 1)
    checks_ok = checks_ok and c6_ok
    lines.append(
        f"SELFTEST [6] zero_skip_enforced | {format_verdict(c6_ok)} | "
        f"runner_rc={0 if ok_s else 1} skipped={skip_s} bad={bad_s}"
    )

    if clean_copy.exists():
        clean_copy.unlink()

    lines.append(f"SELFTEST OVERALL | {format_verdict(checks_ok)}")
    return checks_ok, lines


_CONFIG_SCALAR_ALIASES: Dict[str, str] = {
    "source_esm": "source_esm",
    "fo4_esm": "source_esm",
    "parity_dir": "parity_dir",
    "dlc_esm": "dlc_esm",
    "dlc_parity_dir": "dlc_parity_dir",
    "actone_esm": "actone_esm",
    "interiors_spec": "interiors_spec",
    "core_esm": "core_esm",
    "sf_data": "sf_data",
    "sf_data_dir": "sf_data",
    "fix2_receipt": "fix2_receipt",
    "receipt": "fix2_receipt",
    "main_ba2": "main_ba2",
    "tex_ba2": "tex_ba2",
    "quest_spec": "quest_spec",
    "quest_json": "quest_json",
    "port_quest_json": "quest_json",
    "pex": "pex",
    "pex_path": "pex",
    "quest_edid": "quest_edid",
    "gate_glob_edid": "gate_glob_edid",
    "script_name": "script_name",
    "sf_master": "sf_master",
    "expected_sf_master": "sf_master",
    "core_master": "core_master",
    "expected_core_master": "core_master",
    "out": "out",
    "tmp_dir": "tmp_dir",
}

_CONFIG_LIST_ALIASES: Dict[str, str] = {
    "extra_quest_json": "extra_quest_json",
    "quest_jsons": "extra_quest_json",
    "id_map": "id_map",
    "id_maps": "id_map",
}

_CONFIG_PATH_DESTS: Set[str] = {
    "source_esm",
    "parity_dir",
    "dlc_esm",
    "dlc_parity_dir",
    "actone_esm",
    "interiors_spec",
    "core_esm",
    "sf_data",
    "fix2_receipt",
    "main_ba2",
    "tex_ba2",
    "quest_spec",
    "quest_json",
    "pex",
    "out",
    "tmp_dir",
    "extra_quest_json",
    "id_map",
}


def _resolve_cfg_path(raw: str, base_dir: Path) -> str:
    if not raw:
        return ""
    p = Path(raw)
    if p.is_absolute():
        return str(p)
    return str((base_dir / p).resolve())


def load_json_config_into_args(config_path: Path, args: argparse.Namespace) -> argparse.Namespace:
    """Load a JSON args config and merge with CLI args (explicit CLI args take precedence)."""
    if not config_path.is_file():
        raise FileNotFoundError(f"config file not found: {config_path}")
    raw_obj = json.loads(config_path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw_obj, dict):
        raise ValueError(f"config JSON must be an object: {config_path}")

    base_dir = config_path.resolve().parent
    merged = argparse.Namespace(**vars(args))

    for key, val in raw_obj.items():
        if str(key).startswith("_"):
            continue
        norm_key = str(key).strip().lower().replace("-", "_")
        if norm_key == "selftest":
            if not getattr(merged, "selftest", False):
                setattr(merged, "selftest", bool(val))
            continue
        if norm_key in _CONFIG_SCALAR_ALIASES:
            dest = _CONFIG_SCALAR_ALIASES[norm_key]
            cur = getattr(merged, dest, None)
            if (cur == "" or cur is None) and val is not None:
                sval = str(val)
                if dest in _CONFIG_PATH_DESTS:
                    sval = _resolve_cfg_path(sval, base_dir)
                setattr(merged, dest, sval)
        elif norm_key in _CONFIG_LIST_ALIASES:
            dest = _CONFIG_LIST_ALIASES[norm_key]
            cur_list = list(getattr(merged, dest, []) or [])
            if not cur_list and val is not None:
                items = [val] if isinstance(val, str) else list(val)
                resolved = [
                    _resolve_cfg_path(str(x), base_dir) if dest in _CONFIG_PATH_DESTS else str(x)
                    for x in items
                    if str(x).strip()
                ]
                setattr(merged, dest, resolved)
        else:
            raise ValueError(f"unknown parity_run config key {key!r} in {config_path}")

    return merged


def _build_config_from_args(args: argparse.Namespace) -> RunConfig:
    quest_edid = args.quest_edid or ""
    gate_glob_edid = args.gate_glob_edid or ""
    script_name = args.script_name or ""
    port_quest_json = Path(args.quest_json) if args.quest_json else None

    if args.quest_spec:
        qspec = json.loads(Path(args.quest_spec).read_text(encoding="utf-8"))
        if not quest_edid:
            quest_edid = str(qspec.get("quest", {}).get("edid", ""))
        if not gate_glob_edid:
            gate_glob_edid = str(qspec.get("start_gate_glob", {}).get("edid", ""))
        if not script_name:
            script_name = str(qspec.get("quest", {}).get("script_name", ""))
        if port_quest_json is None:
            qjp = qspec.get("sources", {}).get("quest_json_path")
            if qjp:
                port_quest_json = Path(qjp)

    return RunConfig(
        source_esm=Path(args.source_esm) if args.source_esm else None,
        parity_dir=Path(args.parity_dir) if args.parity_dir else None,
        quest_jsons=[Path(p) for p in (args.extra_quest_json or [])],
        dlc_esm=Path(args.dlc_esm) if args.dlc_esm else None,
        dlc_parity_dir=Path(args.dlc_parity_dir) if args.dlc_parity_dir else None,
        actone_esm=Path(args.actone_esm) if args.actone_esm else None,
        interiors_spec=Path(args.interiors_spec) if args.interiors_spec else None,
        core_esm=Path(args.core_esm) if args.core_esm else None,
        sf_data_dir=Path(args.sf_data) if args.sf_data else None,
        fix2_receipt=Path(args.fix2_receipt) if args.fix2_receipt else None,
        main_ba2=Path(args.main_ba2) if args.main_ba2 else None,
        tex_ba2=Path(args.tex_ba2) if args.tex_ba2 else None,
        id_maps=[Path(p) for p in (args.id_map or [])],
        port_quest_json=port_quest_json,
        pex_path=Path(args.pex) if args.pex else None,
        quest_edid=quest_edid,
        gate_glob_edid=gate_glob_edid,
        script_name=script_name,
        expected_sf_master=args.sf_master or "Starfield.esm",
        expected_core_master=args.core_master or None,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Unified offline parity runner for Act I port checks.")
    ap.add_argument("--config", default="", help="Optional JSON args config file (CLI flags override config values)")
    ap.add_argument("--selftest", action="store_true", help="Run 4-defect selftest suite")
    ap.add_argument("--tmp-dir", default="", help="Temporary folder for --selftest mutated copies")
    ap.add_argument("--source-esm", "--fo4-esm", dest="source_esm", default="", help="Source master ESM")
    ap.add_argument("--parity-dir", default="", help="Directory of quest parity subfolders")
    ap.add_argument("--extra-quest-json", action="append", default=[], help="Explicit quest.json path(s)")
    ap.add_argument("--dlc-esm", default="", help="Optional DLC master ESM")
    ap.add_argument("--dlc-parity-dir", default="", help="Optional DLC quest parity directory")
    ap.add_argument("--actone-esm", default="", help="Staged ActOne ESM")
    ap.add_argument("--interiors-spec", default="", help="Interiors JSON spec")
    ap.add_argument("--core-esm", default="", help="Installed terrain core ESM")
    ap.add_argument("--sf-data", default="", help="Target game Data directory")
    ap.add_argument("--fix2-receipt", default="", help="Installed baseline receipt JSON")
    ap.add_argument("--main-ba2", default="", help="Staged Main BA2 archive")
    ap.add_argument("--tex-ba2", default="", help="Staged Textures BA2 archive")
    ap.add_argument("--id-map", action="append", default=[], help="ID map TSV path (repeatable)")
    ap.add_argument("--quest-spec", default="", help="Optional quest port JSON spec providing EDIDs/script")
    ap.add_argument("--quest-json", default="", help="Authoritative quest.json for ported quest check")
    ap.add_argument("--pex", default="", help="Compiled Starfield PEX path")
    ap.add_argument("--quest-edid", default="", help="Ported QUST EDID")
    ap.add_argument("--gate-glob-edid", default="", help="Start-gate GLOB EDID")
    ap.add_argument("--script-name", default="", help="Bound quest Papyrus script name")
    ap.add_argument("--sf-master", default="", help="Expected base master filename (default: Starfield.esm)")
    ap.add_argument("--core-master", default="", help="Optional expected core master filename")
    ap.add_argument("--out", default="", help="Optional output text file path")
    args = ap.parse_args(argv)

    if args.config:
        try:
            args = load_json_config_into_args(Path(args.config), args)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"CONFIG ERROR: {exc}", file=sys.stderr)
            return 2

    cfg = _build_config_from_args(args)

    if args.selftest:
        base_tmp = Path(args.tmp_dir) if args.tmp_dir else Path(
            os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()
        ) / "parity_run_selftest"
        live_cfg = cfg if cfg.actone_esm is not None else None
        ok, lines = run_selftest(base_tmp, live_cfg=live_cfg)
        text = "\n".join(lines) + "\n"
        print(text, end="")
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(text, encoding="utf-8", newline="\n")
        return 0 if ok else 1

    rows = run_all_checks(cfg)
    overall_ok, lines = format_report(rows)
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text, encoding="utf-8", newline="\n")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
