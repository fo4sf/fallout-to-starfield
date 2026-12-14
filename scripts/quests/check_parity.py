"""Offline parity verifier: checks quest.json fact sheets live against a binary ESM plugin.

Re-opens the target plugin (using fo4sf.planet.esm and Python stdlib only) and verifies:
  - Quest header (form_id, edid, flags, priority, quest_type)
  - Every stage index, stage flags (INDX), and log entry count/flags (QSDT)
  - Every objective index, flags (FNAM), and target alias IDs/names (QSTA)
  - Every alias ID, kind (ALST/ALLS/ALCS), name (ALID), flags (FNAM), fill_type,
    force-into-alias target (ALFI), and key fill FormIDs (ALFR/ALUA/ALFL)
  - Child SCEN count (and FormIDs, phase counts, actor counts) and DIAL/INFO counts

Also provides --selftest --tmp-dir <dir> using purely synthetic binary plugins.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any

_REPO_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from fo4sf.planet import esm  # noqa: E402

_GRP_HDR = esm._GRP

FILL_SUBRECORDS = frozenset({
    b"ALFR", b"ALFA", b"ALFE", b"ALFL", b"ALFI", b"ALFD",
    b"ALCO", b"ALCA", b"ALCL", b"ALDN", b"ALUA", b"ALRT",
    b"ALEQ", b"ALEA", b"ALLA", b"ALFV", b"ALCC", b"ECOR",
})


def classify_alias_fill_type(kind: str, fill_keys: set[str], has_conditions: bool) -> str:
    """Canonical deterministic classification of an alias fill source from raw subrecords."""
    if "ALFR" in fill_keys:
        return "ForcedReference"
    if "ALUA" in fill_keys:
        return "UniqueActor"
    if "ALFL" in fill_keys:
        return "SpecificLocation"
    if "ALCO" in fill_keys:
        return "CreateReferenceToObject"
    if "ALEQ" in fill_keys:
        return "ExternalAlias"
    if "ALFA" in fill_keys and "ALRT" in fill_keys:
        return "LocationAliasRefType"
    if "ALFA" in fill_keys and kind == "location":
        return "LocationFromAlias"
    if "ALFA" in fill_keys:
        return "ReferenceFromAlias"
    if "ALLA" in fill_keys:
        return "LinkedRefFromAlias"
    if "ALFE" in fill_keys or "ALFD" in fill_keys:
        return "EventData"
    if has_conditions:
        return "FindMatchingLocation" if kind == "location" else "FindMatchingReference"
    return "Unfilled/ScriptFilled"


def _fmt_fid(fid: int | None) -> str | None:
    if not fid:
        return None
    return f"{fid:08X}"


def _decode_zstr(raw: bytes | None) -> str:
    if not raw:
        return ""
    head = bytes(raw).split(b"\x00", 1)[0]
    try:
        return head.decode("utf-8")
    except UnicodeDecodeError:
        return head.decode("cp1252", "replace")


def parse_qust_record(rec: esm.Record) -> dict[str, Any]:
    """Parse structural fields of a binary QUST record directly from its subrecords."""
    dnam_raw = rec.get(b"DNAM")
    qflags, priority, qtype = 0, 0, 0
    if dnam_raw and len(dnam_raw) >= 12:
        qflags, priority, _pad, qtype, _unk = struct.unpack_from("<HBBII", dnam_raw, 0)
    elif dnam_raw and len(dnam_raw) >= 4:
        qflags, priority = struct.unpack_from("<HB", dnam_raw, 0)

    stages: list[dict[str, Any]] = []
    objectives: list[dict[str, Any]] = []
    aliases: list[dict[str, Any]] = []

    section = "header"
    cur_stage: dict[str, Any] | None = None
    cur_obj: dict[str, Any] | None = None
    cur_alias: dict[str, Any] | None = None
    pending_alcs_id: int | None = None

    for sig, data in rec.subs:
        if sig == b"INDX":
            section = "stage"
            st_idx = struct.unpack_from("<H", data, 0)[0] if len(data) >= 2 else 0
            st_flags = data[2] if len(data) >= 3 else 0
            cur_stage = {"index": st_idx, "stage_flags": st_flags, "log_entries": []}
            stages.append(cur_stage)
        elif sig == b"QSDT" and section == "stage" and cur_stage is not None:
            eflags = data[0] if data else 0
            cur_stage["log_entries"].append({"log_index": len(cur_stage["log_entries"]), "flags": eflags})
        elif sig == b"QOBJ":
            section = "objective"
            obj_idx = struct.unpack_from("<H", data, 0)[0] if len(data) >= 2 else 0
            cur_obj = {"index": obj_idx, "flags": 0, "target_aliases": []}
            objectives.append(cur_obj)
        elif sig == b"FNAM" and section == "objective" and cur_obj is not None:
            cur_obj["flags"] = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
        elif sig == b"QSTA" and section == "objective" and cur_obj is not None:
            alias_id = struct.unpack_from("<i", data, 0)[0] if len(data) >= 4 else -1
            tflags = struct.unpack_from("<I", data, 4)[0] if len(data) >= 8 else 0
            cur_obj["target_aliases"].append({"alias_id": alias_id, "flags": tflags})
        elif sig == b"ALCS":
            pending_alcs_id = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
        elif sig in (b"ALST", b"ALLS"):
            section = "alias"
            aid = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
            is_coll = sig == b"ALST" and pending_alcs_id == aid
            kind = "location" if sig == b"ALLS" else ("ref_collection" if is_coll else "reference")
            cur_alias = {
                "id": aid,
                "kind": kind,
                "is_collection": is_coll,
                "name": "",
                "flags": 0,
                "fill_keys": set(),
                "has_conditions": False,
                "force_into_alias": None,
                "forced_ref": None,
                "unique_actor": None,
                "specific_loc": None,
            }
            pending_alcs_id = None
            aliases.append(cur_alias)
        elif sig == b"ALED" and section == "alias":
            cur_alias = None
        elif section == "alias" and cur_alias is not None:
            if sig == b"ALID":
                cur_alias["name"] = _decode_zstr(data)
            elif sig == b"FNAM" and len(data) >= 4:
                cur_alias["flags"] = struct.unpack_from("<I", data, 0)[0]
            elif sig == b"CTDA":
                cur_alias["has_conditions"] = True
            elif sig in FILL_SUBRECORDS:
                sname = sig.decode("ascii")
                cur_alias["fill_keys"].add(sname)
                if len(data) >= 4:
                    val_u32 = struct.unpack_from("<I", data, 0)[0]
                    if sname == "ALFI":
                        cur_alias["force_into_alias"] = val_u32
                    elif sname == "ALFR":
                        cur_alias["forced_ref"] = _fmt_fid(val_u32)
                    elif sname == "ALUA":
                        cur_alias["unique_actor"] = _fmt_fid(val_u32)
                    elif sname == "ALFL":
                        cur_alias["specific_loc"] = _fmt_fid(val_u32)

    alias_names = {a["id"]: a["name"] for a in aliases}
    final_aliases: list[dict[str, Any]] = []
    for a in aliases:
        ft = classify_alias_fill_type(a["kind"], a["fill_keys"], a["has_conditions"])
        final_aliases.append({
            "id": a["id"],
            "kind": a["kind"],
            "is_collection": a["is_collection"],
            "name": a["name"],
            "flags": a["flags"],
            "fill_type": ft,
            "force_into_alias": a["force_into_alias"],
            "forced_ref": a["forced_ref"],
            "unique_actor": a["unique_actor"],
            "specific_loc": a["specific_loc"],
        })

    for obj in objectives:
        for tgt in obj["target_aliases"]:
            tgt["alias_name"] = alias_names.get(tgt["alias_id"], "")

    return {
        "form_id": f"{rec.formid:08X}",
        "edid": rec.edid,
        "flags": qflags,
        "priority": priority,
        "quest_type": qtype,
        "stages": stages,
        "objectives": objectives,
        "aliases": final_aliases,
    }


def parse_scen_summary(rec: esm.Record) -> dict[str, Any]:
    """Parse structural summary of a SCEN record: form_id, edid, phase count, actor count."""
    phases = 0
    actors = 0
    in_phase = False
    in_action = False
    for sig, data in rec.subs:
        if sig == b"HNAM" and len(data) == 0:
            if not in_phase:
                in_phase = True
                phases += 1
            else:
                in_phase = False
        elif sig == b"ANAM":
            in_action = len(data) > 0
        elif not in_phase and not in_action and sig == b"ALID" and len(data) >= 4:
            actors += 1
    return {
        "form_id": f"{rec.formid:08X}",
        "edid": rec.edid,
        "phase_count": phases,
        "actor_count": actors,
    }


def scan_esm_quests(plugin_path: Path, target_fids: set[int]) -> dict[int, dict[str, Any]]:
    """Scan a binary ESM/ESP plugin for target QUST records and their SCEN/DIAL/INFO children."""
    out: dict[int, dict[str, Any]] = {}
    scen_map: dict[int, list[dict[str, Any]]] = {f: [] for f in target_fids}
    dial_map: dict[int, list[int]] = {f: [] for f in target_fids}
    info_count_by_dial: dict[int, int] = {}

    with esm.Plugin(str(plugin_path)) as plug:
        buf = plug.buf
        for gstart, gend in plug.groups.get("QUST", []):
            stack: list[tuple[int, int, int | None]] = []
            off = gstart
            while off < gend:
                while stack and off >= stack[-1][0]:
                    stack.pop()
                if off + 24 > gend:
                    raise esm.EsmError(f"{plugin_path}: truncated item at {off}")
                sig = bytes(buf[off : off + 4])
                if sig == b"GRUP":
                    _, gsz, lbl, gtype, _, _ = _GRP_HDR.unpack_from(buf, off)
                    if gsz < 24 or off + gsz > gend:
                        raise esm.EsmError(f"{plugin_path}: bad GRUP at {off}")
                    plbl = struct.unpack("<I", lbl)[0] if gtype in (1, 6, 7, 8, 9, 10) else None
                    stack.append((off + gsz, gtype, plbl))
                    off += 24
                    continue
                sz, _fl, fid = struct.unpack_from("<III", buf, off + 4)
                if off + 24 + sz > gend:
                    raise esm.EsmError(f"{plugin_path}: record {sig!r} {fid:08X} runs past group")
                if sig == b"QUST" and fid in target_fids:
                    rec = esm.Record.parse(buf, off)
                    out[fid] = parse_qust_record(rec)
                elif sig in (b"SCEN", b"DIAL", b"INFO"):
                    parent_q = None
                    parent_d = None
                    for _, gt, pl in stack:
                        if gt == 10:
                            parent_q = pl
                        elif gt == 7:
                            parent_d = pl
                    if parent_q in target_fids:
                        if sig == b"SCEN":
                            scen_map[parent_q].append(parse_scen_summary(esm.Record.parse(buf, off)))
                        elif sig == b"DIAL":
                            dial_map[parent_q].append(fid)
                        elif sig == b"INFO" and parent_d is not None:
                            info_count_by_dial[parent_d] = info_count_by_dial.get(parent_d, 0) + 1
                off += 24 + sz

        # Fallback if a synthetic or custom plugin stores SCEN/DIAL in top-level groups via PNAM/QNAM.
        if "SCEN" in plug.groups:
            for rec in plug.records("SCEN", [b"SCEN"]):
                pnam = rec.get(b"PNAM")
                if pnam and len(pnam) >= 4:
                    qfid = struct.unpack_from("<I", pnam, 0)[0]
                    if qfid in target_fids:
                        existing = {s["form_id"] for s in scen_map[qfid]}
                        if f"{rec.formid:08X}" not in existing:
                            scen_map[qfid].append(parse_scen_summary(rec))
        if "DIAL" in plug.groups:
            for gstart, gend in plug.groups.get("DIAL", []):
                stack = []
                off = gstart
                while off < gend:
                    while stack and off >= stack[-1][0]:
                        stack.pop()
                    sig = bytes(buf[off : off + 4])
                    if sig == b"GRUP":
                        _, gsz, lbl, gtype, _, _ = _GRP_HDR.unpack_from(buf, off)
                        plbl = struct.unpack("<I", lbl)[0] if gtype == 7 else None
                        stack.append((off + gsz, gtype, plbl))
                        off += 24
                        continue
                    sz, _fl, fid = struct.unpack_from("<III", buf, off + 4)
                    if sig == b"DIAL":
                        rec = esm.Record.parse(buf, off)
                        qnam = rec.get(b"QNAM")
                        if qnam and len(qnam) >= 4:
                            qfid = struct.unpack_from("<I", qnam, 0)[0]
                            if qfid in target_fids and fid not in dial_map[qfid]:
                                dial_map[qfid].append(fid)
                    elif sig == b"INFO":
                        parent_d = next((pl for _, gt, pl in reversed(stack) if gt == 7), None)
                        if parent_d is not None:
                            info_count_by_dial[parent_d] = info_count_by_dial.get(parent_d, 0) + 1
                    off += 24 + sz

    for fid, qdata in out.items():
        qdata["scenes"] = scen_map[fid]
        qdata["topic_count"] = len(dial_map[fid])
        qdata["info_count"] = sum(info_count_by_dial.get(d, 0) for d in dial_map[fid])
    return out


def _extract_fid_str(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, dict):
        s = val.get("form_id") or val.get("formid")
        return str(s).upper() if s else None
    s = str(val).strip().upper()
    if not s or s == "00000000":
        return None
    return s


def verify_quest_json(json_data: dict[str, Any], esm_quest: dict[str, Any]) -> list[str]:
    """Compare one parsed quest.json dict against live ESM truth. Returns list of mismatch strings."""
    errors: list[str] = []

    hdr = json_data.get("header") if isinstance(json_data.get("header"), dict) else json_data
    j_fid = str(hdr.get("form_id") or json_data.get("form_id") or "").upper()
    j_edid = str(hdr.get("edid") or json_data.get("edid") or "")
    if j_fid != esm_quest["form_id"]:
        errors.append(f"header.form_id mismatch: json={j_fid!r} esm={esm_quest['form_id']!r}")
    if j_edid != esm_quest["edid"]:
        errors.append(f"header.edid mismatch: json={j_edid!r} esm={esm_quest['edid']!r}")
    if "flags" in hdr and int(hdr["flags"]) != esm_quest["flags"]:
        errors.append(f"header.flags mismatch: json={hdr['flags']} esm={esm_quest['flags']}")
    if "priority" in hdr and int(hdr["priority"]) != esm_quest["priority"]:
        errors.append(f"header.priority mismatch: json={hdr['priority']} esm={esm_quest['priority']}")
    if "quest_type" in hdr and int(hdr["quest_type"]) != esm_quest["quest_type"]:
        errors.append(f"header.quest_type mismatch: json={hdr['quest_type']} esm={esm_quest['quest_type']}")

    # 1. Stages: exact count, exact ordered (index, stage_flags), exact log entry flags
    j_stages = json_data.get("stages")
    if not isinstance(j_stages, list):
        errors.append("stages missing or not a list")
    else:
        e_stages = esm_quest["stages"]
        if len(j_stages) != len(e_stages):
            errors.append(f"stage count mismatch: json={len(j_stages)} esm={len(e_stages)}")
        for i, (js, es) in enumerate(zip(j_stages, e_stages)):
            j_idx = js.get("index")
            j_fl = js.get("stage_flags")
            if j_idx != es["index"]:
                errors.append(f"stage[{i}].index mismatch: json={j_idx} esm={es['index']}")
            if j_fl != es["stage_flags"]:
                errors.append(f"stage[{i}] (idx={es['index']}) stage_flags mismatch: json={j_fl} esm={es['stage_flags']}")
            j_logs = js.get("log_entries", [])
            e_logs = es["log_entries"]
            if len(j_logs) != len(e_logs):
                errors.append(
                    f"stage[{i}] (idx={es['index']}) log_entries count mismatch: json={len(j_logs)} esm={len(e_logs)}"
                )
            for li, (jl, el) in enumerate(zip(j_logs, e_logs)):
                if jl.get("flags") != el["flags"]:
                    errors.append(
                        f"stage[{i}].log_entries[{li}].flags mismatch: json={jl.get('flags')} esm={el['flags']}"
                    )

    # 2. Objectives: exact count, index, flags, target alias IDs & names
    j_objs = json_data.get("objectives")
    if not isinstance(j_objs, list):
        errors.append("objectives missing or not a list")
    else:
        e_objs = esm_quest["objectives"]
        if len(j_objs) != len(e_objs):
            errors.append(f"objective count mismatch: json={len(j_objs)} esm={len(e_objs)}")
        for i, (jo, eo) in enumerate(zip(j_objs, e_objs)):
            if jo.get("index") != eo["index"]:
                errors.append(f"objective[{i}].index mismatch: json={jo.get('index')} esm={eo['index']}")
            if jo.get("flags") != eo["flags"]:
                errors.append(
                    f"objective[{i}] (idx={eo['index']}) flags mismatch: json={jo.get('flags')} esm={eo['flags']}"
                )
            j_tgts = jo.get("target_aliases", [])
            e_tgts = eo["target_aliases"]
            if len(j_tgts) != len(e_tgts):
                errors.append(
                    f"objective[{i}] (idx={eo['index']}) target_aliases count mismatch: "
                    f"json={len(j_tgts)} esm={len(e_tgts)}"
                )
            for ti, (jt, et) in enumerate(zip(j_tgts, e_tgts)):
                if jt.get("alias_id") != et["alias_id"]:
                    errors.append(
                        f"objective[{i}] (idx={eo['index']}) target[{ti}].alias_id mismatch: "
                        f"json={jt.get('alias_id')} esm={et['alias_id']}"
                    )
                if jt.get("alias_name") != et["alias_name"]:
                    errors.append(
                        f"objective[{i}] (idx={eo['index']}) target[{ti}].alias_name mismatch: "
                        f"json={jt.get('alias_name')!r} esm={et['alias_name']!r}"
                    )

    # 3. Aliases: exact count, id, kind, is_collection, name, flags, fill_type, force_into_alias, key FormIDs
    j_aliases = json_data.get("aliases")
    if not isinstance(j_aliases, list):
        errors.append("aliases missing or not a list")
    else:
        e_aliases = esm_quest["aliases"]
        if len(j_aliases) != len(e_aliases):
            errors.append(f"alias count mismatch: json={len(j_aliases)} esm={len(e_aliases)}")
        for i, (ja, ea) in enumerate(zip(j_aliases, e_aliases)):
            for field in ("id", "kind", "is_collection", "name", "flags", "fill_type", "force_into_alias"):
                if ja.get(field) != ea[field]:
                    errors.append(
                        f"alias[{i}] (esm_id={ea['id']} {ea['name']!r}) {field} mismatch: "
                        f"json={ja.get(field)!r} esm={ea[field]!r}"
                    )
            for ref_field in ("forced_ref", "unique_actor", "specific_loc"):
                jv = _extract_fid_str(ja.get(ref_field))
                ev = ea[ref_field]
                if jv != ev:
                    errors.append(
                        f"alias[{i}] (esm_id={ea['id']} {ea['name']!r}) {ref_field} mismatch: "
                        f"json={jv!r} esm={ev!r}"
                    )

    # 4. Scenes: exact count, FormIDs, phase counts, actor counts
    j_scenes = json_data.get("scenes")
    if not isinstance(j_scenes, list):
        errors.append("scenes missing or not a list")
    else:
        e_scenes = esm_quest["scenes"]
        if len(j_scenes) != len(e_scenes):
            errors.append(f"scene count mismatch: json={len(j_scenes)} esm={len(e_scenes)}")
        else:
            e_by_fid = {s["form_id"]: s for s in e_scenes}
            j_by_fid = {str(s.get("form_id", "")).upper(): s for s in j_scenes}
            if set(j_by_fid.keys()) != set(e_by_fid.keys()):
                errors.append(
                    f"scene FormID set mismatch: missing={sorted(set(e_by_fid) - set(j_by_fid))} "
                    f"extra={sorted(set(j_by_fid) - set(e_by_fid))}"
                )
            for sfid, es in e_by_fid.items():
                js = j_by_fid.get(sfid)
                if js is None:
                    continue
                if js.get("edid") != es["edid"]:
                    errors.append(f"scene {sfid} edid mismatch: json={js.get('edid')!r} esm={es['edid']!r}")
                jp_cnt = len(js.get("phases", []))
                if jp_cnt != es["phase_count"]:
                    errors.append(f"scene {sfid} phase count mismatch: json={jp_cnt} esm={es['phase_count']}")
                ja_cnt = len(js.get("actors", []))
                if ja_cnt != es["actor_count"]:
                    errors.append(f"scene {sfid} actor count mismatch: json={ja_cnt} esm={es['actor_count']}")

    # 5. Dialogue counts if present
    dlg = json_data.get("dialogue_and_voice")
    if isinstance(dlg, dict):
        if dlg.get("topic_count") != esm_quest["topic_count"]:
            errors.append(
                f"dialogue topic_count mismatch: json={dlg.get('topic_count')} esm={esm_quest['topic_count']}"
            )
        if dlg.get("info_count") != esm_quest["info_count"]:
            errors.append(
                f"dialogue info_count mismatch: json={dlg.get('info_count')} esm={esm_quest['info_count']}"
            )

    return errors


def discover_quest_jsons(parity_dir: Path | None, quest_jsons: list[Path]) -> list[Path]:
    found: list[Path] = []
    if parity_dir is not None:
        direct = parity_dir / "quest.json"
        if direct.is_file():
            found.append(direct)
        for child in sorted(parity_dir.iterdir()):
            if child.is_dir():
                q = child / "quest.json"
                if q.is_file():
                    found.append(q)
    for q in quest_jsons:
        if q not in found:
            found.append(q)
    return found


def check_files(esm_path: Path, json_paths: list[Path]) -> tuple[bool, list[str]]:
    """Verify all listed quest.json files against esm_path. Returns (all_ok, report_lines)."""
    if not json_paths:
        return False, ["FAIL: no quest.json files found to verify"]
    if not esm_path.is_file():
        return False, [f"FAIL: plugin file not found: {esm_path}"]

    loaded: list[tuple[Path, dict[str, Any], int]] = []
    target_fids: set[int] = set()
    lines: list[str] = []
    all_ok = True

    for jp in json_paths:
        try:
            data = json.loads(jp.read_text(encoding="utf-8"))
        except Exception as exc:
            lines.append(f"FAIL {jp}: invalid JSON ({exc})")
            all_ok = False
            continue
        hdr = data.get("header") if isinstance(data.get("header"), dict) else data
        fid_hex = str(hdr.get("form_id") or data.get("form_id") or "").strip()
        try:
            fid_int = int(fid_hex, 16)
        except ValueError:
            lines.append(f"FAIL {jp}: invalid form_id {fid_hex!r}")
            all_ok = False
            continue
        loaded.append((jp, data, fid_int))
        target_fids.add(fid_int)

    esm_quests = scan_esm_quests(esm_path, target_fids)

    for jp, data, fid_int in loaded:
        eq = esm_quests.get(fid_int)
        if eq is None:
            lines.append(f"FAIL {fid_int:08X} ({jp.name}): QUST record not found in {esm_path.name}")
            all_ok = False
            continue
        errs = verify_quest_json(data, eq)
        if errs:
            all_ok = False
            lines.append(
                f"FAIL {eq['form_id']} {eq['edid']} ({len(errs)} mismatches): "
                + "; ".join(errs[:10])
                + (f" (+{len(errs) - 10} more)" if len(errs) > 10 else "")
            )
        else:
            lines.append(
                f"PASS {eq['form_id']} {eq['edid']}: "
                f"stages={len(eq['stages'])} objectives={len(eq['objectives'])} "
                f"aliases={len(eq['aliases'])} scenes={len(eq['scenes'])} "
                f"dials={eq['topic_count']} infos={eq['info_count']}"
            )

    summary = f"OVERALL: {'PASS' if all_ok else 'FAIL'} ({len(loaded)} quests checked against {esm_path.name})"
    lines.append(summary)
    return all_ok, lines


def build_synthetic_esm_and_json(out_dir: Path) -> tuple[Path, Path]:
    """Build a purely synthetic binary ESM plugin and matching quest.json for self-testing."""
    out_dir.mkdir(parents=True, exist_ok=True)
    esm_path = out_dir / "SynthParityTest.esm"
    json_path = out_dir / "quest.json"

    qust_fid = 0x00000900
    scen_fid = 0x00000910
    dial_fid = 0x00000920
    info_fid = 0x00000921
    forced_ref_fid = 0x00000930
    unique_npc_fid = 0x00000931
    loc_fid = 0x00000932

    q_subs = [
        (b"EDID", esm.zbytes("SynthQuestAlpha")),
        (b"FULL", esm.zbytes("Synthetic Quest Alpha")),
        (b"DNAM", struct.pack("<HBBII", 0x0108, 65, 0, 1, 0)),
        # Stage 10 (StartUp)
        (b"INDX", struct.pack("<HBB", 10, 0x02, 0)),
        (b"QSDT", b"\x00"),
        # Stage 20
        (b"INDX", struct.pack("<HBB", 20, 0x00, 0)),
        (b"QSDT", b"\x00"),
        # Stage 100 (ShutDown + CompleteQuest)
        (b"INDX", struct.pack("<HBB", 100, 0x04, 0)),
        (b"QSDT", b"\x01"),
        # Objective 10 -> alias 0
        (b"QOBJ", struct.pack("<H", 10)),
        (b"FNAM", struct.pack("<I", 0)),
        (b"NNAM", esm.zbytes("Reach synthetic marker")),
        (b"QSTA", struct.pack("<iI", 0, 0)),
        # Objective 20 -> alias 1
        (b"QOBJ", struct.pack("<H", 20)),
        (b"FNAM", struct.pack("<I", 0)),
        (b"NNAM", esm.zbytes("Speak to synthetic guide")),
        (b"QSTA", struct.pack("<iI", 1, 0)),
        # Alias 0: ForcedReference
        (b"ALST", struct.pack("<I", 0)),
        (b"ALID", esm.zbytes("SynthMarker")),
        (b"FNAM", struct.pack("<I", 0x00000002)),
        (b"ALFR", struct.pack("<I", forced_ref_fid)),
        (b"ALED", b""),
        # Alias 1: UniqueActor
        (b"ALST", struct.pack("<I", 1)),
        (b"ALID", esm.zbytes("SynthGuide")),
        (b"FNAM", struct.pack("<I", 0x00000002)),
        (b"ALUA", struct.pack("<I", unique_npc_fid)),
        (b"ALED", b""),
        # Alias 2: SpecificLocation (ALLS)
        (b"ALLS", struct.pack("<I", 2)),
        (b"ALID", esm.zbytes("SynthSite")),
        (b"FNAM", struct.pack("<I", 0x00000000)),
        (b"ALFL", struct.pack("<I", loc_fid)),
        (b"ALED", b""),
    ]
    q_rec = esm.Record(b"QUST", qust_fid, q_subs, flags=0, version=131)

    scen_subs = [
        (b"EDID", esm.zbytes("SynthScene01")),
        (b"FNAM", struct.pack("<I", 0x00000002)),
        (b"HNAM", b""),
        (b"NAM0", esm.zbytes("Phase 0")),
        (b"HNAM", b""),
        (b"ALID", struct.pack("<i", 1)),
        (b"LNAM", struct.pack("<I", 0)),
        (b"DNAM", struct.pack("<I", 0)),
        (b"PNAM", struct.pack("<I", qust_fid)),
    ]
    s_rec = esm.Record(b"SCEN", scen_fid, scen_subs, flags=0, version=131)

    dial_rec = esm.Record(
        b"DIAL",
        dial_fid,
        [(b"EDID", esm.zbytes("SynthTopic01")), (b"QNAM", struct.pack("<I", qust_fid))],
        flags=0,
        version=131,
    )
    info_rec = esm.Record(
        b"INFO",
        info_fid,
        [(b"EDID", esm.zbytes("SynthInfo01"))],
        flags=0,
        version=131,
    )

    dial_children = esm.group_bytes(struct.pack("<I", dial_fid), info_rec.to_bytes(compress=False), gtype=7)
    qust_children = esm.group_bytes(
        struct.pack("<I", qust_fid),
        dial_rec.to_bytes(compress=False) + dial_children + s_rec.to_bytes(compress=False),
        gtype=10,
    )
    qust_top = esm.group_bytes(b"QUST", q_rec.to_bytes(compress=False) + qust_children, gtype=0)

    hedr = esm.Record(
        b"TES4",
        0,
        [(b"HEDR", struct.pack("<fII", 0.95, 7, 0x1000))],
        flags=esm.ESM,
        version=131,
    )
    esm_path.write_bytes(hedr.to_bytes(compress=False) + qust_top)

    matching_json = {
        "header": {
            "form_id": f"{qust_fid:08X}",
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
                "forced_ref": {"form_id": f"{forced_ref_fid:08X}", "edid": "SynthRef"},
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
                "unique_actor": {"form_id": f"{unique_npc_fid:08X}", "edid": "SynthNpc"},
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
                "specific_loc": {"form_id": f"{loc_fid:08X}", "edid": "SynthLoc"},
            },
        ],
        "scenes": [
            {
                "form_id": f"{scen_fid:08X}",
                "edid": "SynthScene01",
                "phases": [{"index": 0, "name": "Phase 0"}],
                "actors": [{"alias_id": 1, "alias_name": "SynthGuide"}],
            }
        ],
        "dialogue_and_voice": {
            "topic_count": 1,
            "info_count": 1,
            "voice_file_count": 0,
        },
    }
    json_path.write_text(json.dumps(matching_json, indent=2) + "\n", encoding="utf-8")
    return esm_path, json_path


def run_selftest(tmp_dir: Path | None) -> tuple[bool, list[str]]:
    """Run synthetic positive + 3 mandatory negative controls (mutated stage, dropped alias, mutated objective target)."""
    base_tmp = str(tmp_dir) if tmp_dir is not None else (
        os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()
    )
    Path(base_tmp).mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    all_ok = True

    with tempfile.TemporaryDirectory(prefix="check_parity_selftest_", dir=base_tmp) as td:
        root = Path(td)
        esm_path, good_json = build_synthetic_esm_and_json(root / "baseline")
        base_data = json.loads(good_json.read_text(encoding="utf-8"))

        # 0. Clean baseline MUST PASS
        ok0, rep0 = check_files(esm_path, [good_json])
        if ok0:
            lines.append(f"SELFTEST [0] clean_baseline: PASS ({rep0[0]})")
        else:
            all_ok = False
            lines.append(f"SELFTEST [0] clean_baseline: UNEXPECTED FAIL ({'; '.join(rep0)})")

        # 1. One mutated stage index MUST FAIL
        bad1 = copy.deepcopy(base_data)
        bad1["stages"][1]["index"] = 25
        p1 = root / "bad_stage.json"
        p1.write_text(json.dumps(bad1), encoding="utf-8")
        ok1, rep1 = check_files(esm_path, [p1])
        if not ok1 and any("stage[1].index mismatch" in r for r in rep1):
            lines.append(f"SELFTEST [1] mutated_stage_index_rejected: PASS (detected FAIL: {rep1[0]})")
        else:
            all_ok = False
            lines.append(f"SELFTEST [1] mutated_stage_index_rejected: FAIL (ok={ok1}, rep={rep1})")

        # 2. One dropped alias MUST FAIL
        bad2 = copy.deepcopy(base_data)
        bad2["aliases"].pop()
        p2 = root / "bad_alias.json"
        p2.write_text(json.dumps(bad2), encoding="utf-8")
        ok2, rep2 = check_files(esm_path, [p2])
        if not ok2 and any("alias count mismatch" in r for r in rep2):
            lines.append(f"SELFTEST [2] dropped_alias_rejected: PASS (detected FAIL: {rep2[0]})")
        else:
            all_ok = False
            lines.append(f"SELFTEST [2] dropped_alias_rejected: FAIL (ok={ok2}, rep={rep2})")

        # 3. One mutated objective target alias MUST FAIL
        bad3 = copy.deepcopy(base_data)
        bad3["objectives"][0]["target_aliases"][0]["alias_id"] = 1
        p3 = root / "bad_obj_target.json"
        p3.write_text(json.dumps(bad3), encoding="utf-8")
        ok3, rep3 = check_files(esm_path, [p3])
        if not ok3 and any("target[0].alias_id mismatch" in r for r in rep3):
            lines.append(f"SELFTEST [3] mutated_objective_target_rejected: PASS (detected FAIL: {rep3[0]})")
        else:
            all_ok = False
            lines.append(f"SELFTEST [3] mutated_objective_target_rejected: FAIL (ok={ok3}, rep={rep3})")

    lines.append(f"SELFTEST OVERALL: {'PASS' if all_ok else 'FAIL'}")
    return all_ok, lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify quest.json fact sheets live against a binary ESM plugin.")
    ap.add_argument("--fo4-esm", type=Path, help="Path to binary ESM plugin to verify against.")
    ap.add_argument("--parity-dir", type=Path, help="Directory containing quest subfolders with quest.json files.")
    ap.add_argument("--quest-json", type=Path, action="append", default=[], help="Specific quest.json path(s) to verify.")
    ap.add_argument("--selftest", action="store_true", help="Run synthetic positive + 3 negative self-tests.")
    ap.add_argument("--tmp-dir", type=Path, default=None, help="Temp directory for --selftest synthetic files.")
    args = ap.parse_args(argv)

    if args.selftest:
        ok, lines = run_selftest(args.tmp_dir)
        for ln in lines:
            print(ln)
        return 0 if ok else 1

    if not args.fo4_esm:
        ap.error("--fo4-esm is required unless --selftest is specified")
    if not args.parity_dir and not args.quest_json:
        ap.error("provide --parity-dir and/or --quest-json")

    jsons = discover_quest_jsons(args.parity_dir, list(args.quest_json))
    ok, lines = check_files(args.fo4_esm, jsons)
    for ln in lines:
        print(ln)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
