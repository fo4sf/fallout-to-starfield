"""Offline quest port verifier for the Act I gated quest inside FO4SFActOne.esm.

Re-opens the staged binary ESM plugin, authoritative quest.json fact sheet, and
compiled Starfield PEX (plus optional Main.ba2 archive) using Python stdlib and
fo4sf.planet.esm / fo4sf.ba2 only. Verifies:
  1. Target QUST exists and is NOT start-game-enabled (0x00000001 / 0x00010000 clear).
  2. Stage count, stage indices, stage flags, and QSDT log entry counts/flags match quest.json.
  3. Objective count, objective indices, flags, and QSTA target alias IDs match quest.json.
  4. Alias count, alias IDs, alias names, and kinds (reference/location/collection) match quest.json.
  5. Start-gate GLOB exists with finite default FLTV value == 0.0.
  6. QUST VMAD binds the expected Papyrus script entry and compiled PEX has valid 0xFA57C0DE header.
  7. Zero RACE definitions and zero non-HumanRace NPC_ records (FL-11 creature guard).

Supports --selftest --tmp-dir <dir> with synthetic binary fixtures proving PASS on
clean input and FAIL on dropped stage, missing alias, StartGameEnabled set,
StartGateGlob != 0.0, and non-human NPC_ race.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any

_REPO_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from fo4sf.ba2 import Ba2  # noqa: E402
from fo4sf.planet import esm  # noqa: E402

QUEST_FLAG_START_GAME_ENABLED = 0x00000001
QUEST_FLAG_STARTS_ENABLED_HI = 0x00010000
QUEST_START_FORBIDDEN_MASK = QUEST_FLAG_START_GAME_ENABLED | QUEST_FLAG_STARTS_ENABLED_HI

SF_MASTER_NAME = "starfield.esm"
SF_HUMAN_RACE_LOCAL_ID = 0x00347D
PEX_MAGIC = 0xFA57C0DE

DEFAULT_QUEST_EDID = "FO4ActOne_MinRecruit00"
DEFAULT_GATE_GLOB_EDID = "FO4SF_ActOne_MinRecruit00Gate"
DEFAULT_SCRIPT_NAME = "FO4SF_ActOneQuest"


def _decode_zstr(raw: bytes | None) -> str:
    if not raw:
        return ""
    head = bytes(raw).split(b"\x00", 1)[0]
    try:
        return head.decode("utf-8")
    except UnicodeDecodeError:
        return head.decode("cp1252", "replace")


def _norm_alias_kind(raw_kind: str, is_collection: bool = False) -> str:
    if is_collection or raw_kind in ("collection", "ref_collection"):
        return "collection"
    if raw_kind == "location":
        return "location"
    return "reference"


def _skip_vmad_value(buf: bytes, off: int, ptype: int, obj_fmt: int) -> int:
    obj_size = 8
    if ptype == 1:
        return off + obj_size
    if ptype == 2:
        if off + 2 > len(buf):
            raise ValueError("truncated VMAD string property")
        slen = struct.unpack_from("<H", buf, off)[0]
        return off + 2 + slen
    if ptype in (3, 4):
        return off + 4
    if ptype == 5:
        return off + 1
    if ptype == 11:
        if off + 4 > len(buf):
            raise ValueError("truncated VMAD object[] count")
        cnt = struct.unpack_from("<I", buf, off)[0]
        return off + 4 + cnt * obj_size
    if ptype == 12:
        if off + 4 > len(buf):
            raise ValueError("truncated VMAD string[] count")
        cnt = struct.unpack_from("<I", buf, off)[0]
        p = off + 4
        for _ in range(cnt):
            if p + 2 > len(buf):
                raise ValueError("truncated VMAD string[] element")
            slen = struct.unpack_from("<H", buf, p)[0]
            p += 2 + slen
        return p
    if ptype in (13, 14):
        if off + 4 > len(buf):
            raise ValueError("truncated VMAD scalar32[] count")
        cnt = struct.unpack_from("<I", buf, off)[0]
        return off + 4 + cnt * 4
    if ptype == 15:
        if off + 4 > len(buf):
            raise ValueError("truncated VMAD bool[] count")
        cnt = struct.unpack_from("<I", buf, off)[0]
        return off + 4 + cnt
    raise ValueError(f"unsupported VMAD property type {ptype}")


def parse_vmad_scripts(vmad_raw: bytes | None) -> list[dict[str, Any]]:
    """Parse the primary script table from a QUST VMAD subrecord."""
    if not vmad_raw or len(vmad_raw) < 6:
        return []
    _ver, obj_fmt, script_count = struct.unpack_from("<HHH", vmad_raw, 0)
    off = 6
    scripts: list[dict[str, Any]] = []
    for _ in range(script_count):
        if off + 2 > len(vmad_raw):
            raise ValueError("truncated VMAD script name length")
        nlen = struct.unpack_from("<H", vmad_raw, off)[0]
        off += 2
        if off + nlen + 3 > len(vmad_raw):
            raise ValueError("truncated VMAD script header")
        sname = vmad_raw[off : off + nlen].decode("utf-8", "replace")
        off += nlen
        sstatus = vmad_raw[off]
        pcount = struct.unpack_from("<H", vmad_raw, off + 1)[0]
        off += 3
        props: list[tuple[str, int]] = []
        for _ in range(pcount):
            if off + 2 > len(vmad_raw):
                raise ValueError("truncated VMAD property name length")
            plen = struct.unpack_from("<H", vmad_raw, off)[0]
            off += 2
            if off + plen + 2 > len(vmad_raw):
                raise ValueError("truncated VMAD property header")
            pname = vmad_raw[off : off + plen].decode("utf-8", "replace")
            off += plen
            ptype = vmad_raw[off]
            _pstatus = vmad_raw[off + 1]
            off += 2
            off = _skip_vmad_value(vmad_raw, off, ptype, obj_fmt)
            if off > len(vmad_raw):
                raise ValueError("VMAD property payload overruns subrecord")
            props.append((pname, ptype))
        scripts.append({"name": sname, "status": sstatus, "properties": props})
    return scripts


def parse_ported_qust(rec: esm.Record) -> dict[str, Any]:
    """Extract flags, priority, stages, objectives, aliases, and VMAD scripts from a QUST record."""
    dnam = rec.get(b"DNAM")
    qflags = 0
    priority = 0
    if dnam and len(dnam) >= 5:
        qflags = struct.unpack_from("<I", dnam, 0)[0]
        priority = dnam[4]
    elif dnam and len(dnam) >= 3:
        qflags = struct.unpack_from("<H", dnam, 0)[0]
        priority = dnam[2]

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
            cur_stage = {"index": st_idx, "stage_flags": st_flags, "log_flags": []}
            stages.append(cur_stage)
        elif sig == b"QSDT" and section == "stage" and cur_stage is not None:
            cur_stage["log_flags"].append(data[0] if data else 0)
        elif sig == b"QOBJ":
            section = "objective"
            oidx = struct.unpack_from("<H", data, 0)[0] if len(data) >= 2 else 0
            cur_obj = {"index": oidx, "flags": 0, "target_alias_ids": []}
            objectives.append(cur_obj)
        elif sig == b"FNAM" and section == "objective" and cur_obj is not None:
            cur_obj["flags"] = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
        elif sig == b"QSTA" and section == "objective" and cur_obj is not None:
            aid = struct.unpack_from("<i", data, 0)[0] if len(data) >= 4 else -1
            cur_obj["target_alias_ids"].append(aid)
        elif sig == b"ALCS":
            pending_alcs_id = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
        elif sig in (b"ALST", b"ALLS"):
            section = "alias"
            aid = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
            is_coll = sig == b"ALST" and pending_alcs_id == aid
            kind = "location" if sig == b"ALLS" else ("collection" if is_coll else "reference")
            cur_alias = {"id": aid, "name": "", "kind": kind, "flags": 0}
            pending_alcs_id = None
            aliases.append(cur_alias)
        elif sig == b"ALED" and section == "alias":
            cur_alias = None
        elif section == "alias" and cur_alias is not None:
            if sig == b"ALID":
                cur_alias["name"] = _decode_zstr(data)
            elif sig == b"FNAM" and len(data) >= 4:
                cur_alias["flags"] = struct.unpack_from("<I", data, 0)[0]

    vmad_scripts = parse_vmad_scripts(rec.get(b"VMAD"))
    return {
        "form_id": rec.formid,
        "edid": rec.edid,
        "flags": qflags,
        "priority": priority,
        "stages": stages,
        "objectives": objectives,
        "aliases": aliases,
        "vmad_scripts": vmad_scripts,
    }


def validate_pex_bytes(pex_bytes: bytes, expected_script_name: str) -> tuple[bool, str]:
    """Validate Starfield Papyrus PEX header magic and embedded script identifier."""
    if len(pex_bytes) < 24:
        return False, f"PEX too small ({len(pex_bytes)} B < 24 B)"
    magic_le = struct.unpack_from("<I", pex_bytes, 0)[0]
    magic_be = struct.unpack_from(">I", pex_bytes, 0)[0]
    if magic_le != PEX_MAGIC and magic_be != PEX_MAGIC:
        return False, f"invalid PEX magic (le=0x{magic_le:08X}, be=0x{magic_be:08X})"
    needle = expected_script_name.lower().encode("utf-8")
    if needle not in pex_bytes.lower():
        return False, f"PEX does not contain script identifier '{expected_script_name}'"
    return True, f"valid PEX ({len(pex_bytes)} B, magic=0x{PEX_MAGIC:08X})"


def check_minrecruit_bundle(
    actone_esm: Path,
    quest_json: Path,
    pex_path: Path,
    main_ba2: Path | None = None,
    quest_edid: str = DEFAULT_QUEST_EDID,
    gate_glob_edid: str = DEFAULT_GATE_GLOB_EDID,
    script_name: str = DEFAULT_SCRIPT_NAME,
) -> tuple[bool, list[tuple[str, bool, str]]]:
    """Run all 7 offline checks against FO4SFActOne.esm, quest.json, and PEX (+ optional BA2)."""
    rows: list[tuple[str, bool, str]] = []

    if not actone_esm.is_file():
        return False, [("plugin_open", False, f"missing ESM: {actone_esm}")]
    if not quest_json.is_file():
        return False, [("quest_json_open", False, f"missing quest.json: {quest_json}")]

    qdoc = json.loads(quest_json.read_text(encoding="utf-8"))
    exp_stages = qdoc.get("stages", [])
    exp_objs = qdoc.get("objectives", [])
    exp_aliases = qdoc.get("aliases", [])

    target_qust: dict[str, Any] | None = None
    vmad_parse_err: str | None = None
    gate_glob_val: float | None = None
    race_records_found: list[str] = []
    bad_npcs: list[str] = []
    npc_total = 0

    with esm.Plugin(str(actone_esm)) as plug:
        masters_lower = [m.lower() for m in plug.masters]
        sf_master_idx = masters_lower.index(SF_MASTER_NAME) if SF_MASTER_NAME in masters_lower else -1

        for rec in plug.records("QUST", sigs={b"QUST"}):
            if rec.edid == quest_edid:
                try:
                    target_qust = parse_ported_qust(rec)
                except ValueError as exc:
                    vmad_parse_err = str(exc)
                    target_qust = {
                        "form_id": rec.formid,
                        "edid": rec.edid,
                        "flags": 0,
                        "priority": 0,
                        "stages": [],
                        "objectives": [],
                        "aliases": [],
                        "vmad_scripts": [],
                    }
                break

        for rec in plug.records("GLOB", sigs={b"GLOB"}):
            if rec.edid == gate_glob_edid:
                fltv = rec.get(b"FLTV")
                if fltv and len(fltv) >= 4:
                    gate_glob_val = struct.unpack_from("<f", fltv, 0)[0]
                break

        for rec in plug.records("RACE", sigs={b"RACE"}):
            race_records_found.append(f"0x{rec.formid:08X}:{rec.edid}")

        for rec in plug.records("NPC_", sigs={b"NPC_"}):
            npc_total += 1
            rnam = rec.get(b"RNAM")
            if not rnam or len(rnam) < 4:
                bad_npcs.append(f"0x{rec.formid:08X}({rec.edid}):missing_RNAM")
                continue
            rfid = struct.unpack_from("<I", rnam, 0)[0]
            rmod_idx = (rfid >> 24) & 0xFF
            rlocal = rfid & 0xFFFFFF
            if sf_master_idx < 0 or rmod_idx != sf_master_idx or rlocal != SF_HUMAN_RACE_LOCAL_ID:
                bad_npcs.append(f"0x{rec.formid:08X}({rec.edid}):race=0x{rfid:08X}")

    # 1. QUST exists & NOT StartGameEnabled
    if target_qust is None:
        rows.append(("qust_present_and_dormant", False, f"QUST '{quest_edid}' not found in {actone_esm.name}"))
    elif vmad_parse_err is not None:
        rows.append(("qust_present_and_dormant", False, f"QUST '{quest_edid}' malformed VMAD: {vmad_parse_err}"))
    else:
        qflags = target_qust["flags"]
        bad_bits = qflags & QUEST_START_FORBIDDEN_MASK
        if bad_bits != 0:
            rows.append((
                "qust_present_and_dormant",
                False,
                f"QUST '{quest_edid}' has start-enabled bit(s) set: flags=0x{qflags:08X} (bad=0x{bad_bits:08X})",
            ))
        else:
            rows.append((
                "qust_present_and_dormant",
                True,
                f"QUST '{quest_edid}' 0x{target_qust['form_id']:08X} flags=0x{qflags:08X} (not start-game-enabled)",
            ))

    # 2. Stages count, indices, stage flags, and QSDT log entry counts/flags match quest.json
    if target_qust is None:
        rows.append(("stages_parity", False, "skipped because QUST is missing"))
    else:
        got_stages = target_qust["stages"]
        errs: list[str] = []
        if len(got_stages) != len(exp_stages):
            errs.append(f"stage count {len(got_stages)} != expected {len(exp_stages)}")
        got_by_idx = {s["index"]: s for s in got_stages}
        exp_indices = [int(s["index"]) for s in exp_stages]
        got_indices = [int(s["index"]) for s in got_stages]
        if got_indices != exp_indices:
            errs.append(f"stage indices {got_indices} != expected {exp_indices}")
        for es in exp_stages:
            sidx = int(es["index"])
            gs = got_by_idx.get(sidx)
            if gs is None:
                continue
            if int(gs["stage_flags"]) != int(es["stage_flags"]):
                errs.append(f"stage {sidx} flags {gs['stage_flags']} != {es['stage_flags']}")
            exp_logs = [int(le["flags"]) for le in es.get("log_entries", [])]
            if gs["log_flags"] != exp_logs:
                errs.append(f"stage {sidx} QSDT flags {gs['log_flags']} != {exp_logs}")
        if errs:
            rows.append(("stages_parity", False, "; ".join(errs)))
        else:
            rows.append(("stages_parity", True, f"stages={len(got_stages)} indices={got_indices} match quest.json"))

    # 3. Objectives count, indices, flags, and target alias IDs match quest.json
    if target_qust is None:
        rows.append(("objectives_parity", False, "skipped because QUST is missing"))
    else:
        got_objs = target_qust["objectives"]
        errs = []
        if len(got_objs) != len(exp_objs):
            errs.append(f"objective count {len(got_objs)} != expected {len(exp_objs)}")
        exp_obj_indices = [int(o["index"]) for o in exp_objs]
        got_obj_indices = [int(o["index"]) for o in got_objs]
        if got_obj_indices != exp_obj_indices:
            errs.append(f"objective indices {got_obj_indices} != expected {exp_obj_indices}")
        got_obj_by_idx = {o["index"]: o for o in got_objs}
        for eo in exp_objs:
            oidx = int(eo["index"])
            go = got_obj_by_idx.get(oidx)
            if go is None:
                continue
            if int(go["flags"]) != int(eo["flags"]):
                errs.append(f"objective {oidx} flags {go['flags']} != {eo['flags']}")
            exp_tgts = [int(t["alias_id"]) for t in eo.get("target_aliases", [])]
            if go["target_alias_ids"] != exp_tgts:
                errs.append(f"objective {oidx} targets {go['target_alias_ids']} != {exp_tgts}")
        if errs:
            rows.append(("objectives_parity", False, "; ".join(errs)))
        else:
            rows.append(("objectives_parity", True, f"objectives={len(got_objs)} indices={got_obj_indices} match quest.json"))

    # 4. Aliases count, IDs, names, and kinds match quest.json
    if target_qust is None:
        rows.append(("aliases_parity", False, "skipped because QUST is missing"))
    else:
        got_aliases = target_qust["aliases"]
        errs = []
        if len(got_aliases) != len(exp_aliases):
            errs.append(f"alias count {len(got_aliases)} != expected {len(exp_aliases)}")
        exp_pairs = [(int(a["id"]), str(a["name"]), _norm_alias_kind(str(a.get("kind", "reference")), bool(a.get("is_collection")))) for a in exp_aliases]
        got_pairs = [(int(a["id"]), str(a["name"]), str(a["kind"])) for a in got_aliases]
        if got_pairs != exp_pairs:
            errs.append(f"aliases mismatch: got {len(got_pairs)} vs expected {len(exp_pairs)}; first diff in sequence")
            exp_map = {aid: (aname, akind) for aid, aname, akind in exp_pairs}
            got_map = {aid: (aname, akind) for aid, aname, akind in got_pairs}
            missing_ids = sorted(set(exp_map) - set(got_map))
            extra_ids = sorted(set(got_map) - set(exp_map))
            if missing_ids:
                errs.append(f"missing alias IDs={missing_ids}")
            if extra_ids:
                errs.append(f"unexpected alias IDs={extra_ids}")
            for aid in sorted(set(exp_map) & set(got_map)):
                if exp_map[aid] != got_map[aid]:
                    errs.append(f"alias {aid}: got {got_map[aid]} != expected {exp_map[aid]}")
        if errs:
            rows.append(("aliases_parity", False, "; ".join(errs)))
        else:
            rows.append(("aliases_parity", True, f"aliases={len(got_aliases)} IDs/names/kinds match quest.json"))

    # 5. Start-gate GLOB exists with default value 0.0
    if gate_glob_val is None:
        rows.append(("start_gate_glob", False, f"GLOB '{gate_glob_edid}' missing or lacks FLTV"))
    elif not math.isfinite(gate_glob_val) or gate_glob_val != 0.0:
        rows.append(("start_gate_glob", False, f"GLOB '{gate_glob_edid}' default value {gate_glob_val} != 0.0"))
    else:
        rows.append(("start_gate_glob", True, f"GLOB '{gate_glob_edid}' FLTV={gate_glob_val:.1f}"))

    # 6. VMAD script binding + valid compiled PEX (+ optional Main.ba2)
    vmad_errs: list[str] = []
    if target_qust is None:
        vmad_errs.append("QUST missing")
    else:
        bound_names = [s["name"] for s in target_qust["vmad_scripts"]]
        if not any(n.lower() == script_name.lower() for n in bound_names):
            vmad_errs.append(f"VMAD scripts {bound_names} do not bind '{script_name}'")

    pex_bytes = b""
    if not pex_path.is_file():
        vmad_errs.append(f"PEX file not found: {pex_path}")
    else:
        pex_bytes = pex_path.read_bytes()
        ok_pex, pex_msg = validate_pex_bytes(pex_bytes, script_name)
        if not ok_pex:
            vmad_errs.append(pex_msg)

    if main_ba2 is not None:
        if not main_ba2.is_file():
            vmad_errs.append(f"Main BA2 not found: {main_ba2}")
        else:
            want_rel = f"scripts/{script_name.lower()}.pex"
            arc = Ba2(str(main_ba2))
            idx = arc.find(want_rel)
            if idx is None or idx < 0:
                vmad_errs.append(f"Main BA2 missing entry '{want_rel}'")
            else:
                packed_pex = arc.read(idx)
                ok_ba2, ba2_msg = validate_pex_bytes(packed_pex, script_name)
                if not ok_ba2:
                    vmad_errs.append(f"BA2 PEX invalid: {ba2_msg}")
                elif pex_bytes and packed_pex != pex_bytes:
                    vmad_errs.append(f"BA2 PEX ({len(packed_pex)} B) differs from --pex ({len(pex_bytes)} B)")

    if vmad_errs:
        rows.append(("vmad_and_pex", False, "; ".join(vmad_errs)))
    else:
        ba2_note = f" + BA2 verified ({main_ba2.name})" if main_ba2 is not None else ""
        rows.append(("vmad_and_pex", True, f"VMAD binds '{script_name}' + PEX valid ({len(pex_bytes)} B){ba2_note}"))

    # 7. Zero Starfield creature NPC_ / RACE records (FL-11)
    fl11_errs: list[str] = []
    if race_records_found:
        fl11_errs.append(f"unexpected RACE record(s): {race_records_found}")
    if bad_npcs:
        fl11_errs.append(f"non-HumanRace NPC_ record(s): {bad_npcs}")
    if fl11_errs:
        rows.append(("no_starfield_creatures_fl11", False, "; ".join(fl11_errs)))
    else:
        rows.append(("no_starfield_creatures_fl11", True, f"RACE=0, NPC_={npc_total} all Starfield.esm:HumanRace (0x00347D)"))

    overall_ok = all(ok for _, ok, _ in rows)
    return overall_ok, rows


def _pack_vmad_single_script(script_name: str, glob_fid: int) -> bytes:
    """Pack a minimal valid v6/fmt2 QUST VMAD binding one script and one object property."""
    sb = script_name.encode("utf-8")
    pb = b"GateProp"
    parts = [
        struct.pack("<HHH", 6, 2, 1),
        struct.pack("<H", len(sb)),
        sb,
        struct.pack("<BH", 0, 1),
        struct.pack("<H", len(pb)),
        pb,
        struct.pack("<BB", 1, 1),
        struct.pack("<HhI", 0, -1, glob_fid),
    ]
    return b"".join(parts)


def build_synthetic_fixture(
    work_dir: Path,
    *,
    quest_edid: str = "SynthActOne_Quest01",
    gate_edid: str = "SynthActOne_GateGlob",
    script_name: str = "Synth_ActOneDriver",
    quest_flags: int = 0x00000128,
    gate_value: float = 0.0,
    drop_last_stage: bool = False,
    drop_last_alias: bool = False,
    npc_race_fid: int = SF_HUMAN_RACE_LOCAL_ID,
) -> tuple[Path, Path, Path]:
    """Build purely synthetic binary .esm, quest.json, and .pex in work_dir."""
    work_dir.mkdir(parents=True, exist_ok=True)

    base_stages = [
        {"index": 10, "stage_flags": 2, "log_entries": [{"flags": 0}]},
        {"index": 50, "stage_flags": 0, "log_entries": [{"flags": 0}]},
        {"index": 100, "stage_flags": 0, "log_entries": [{"flags": 0}]},
        {"index": 500, "stage_flags": 4, "log_entries": [{"flags": 0}, {"flags": 1}]},
    ]
    base_objectives = [
        {"index": 10, "flags": 0, "target_aliases": [{"alias_id": 1}]},
        {"index": 20, "flags": 0, "target_aliases": [{"alias_id": 3}, {"alias_id": 2}]},
    ]
    base_aliases = [
        {"id": 1, "name": "SynthSpokesman", "kind": "reference", "is_collection": False, "flags": 0x0282},
        {"id": 2, "name": "SynthZoneLoc", "kind": "location", "is_collection": False, "flags": 0x0002},
        {"id": 3, "name": "SynthTargetGroup", "kind": "ref_collection", "is_collection": True, "flags": 0x0002},
    ]

    qjson_doc = {
        "stages": copy.deepcopy(base_stages),
        "objectives": copy.deepcopy(base_objectives),
        "aliases": copy.deepcopy(base_aliases),
    }
    qjson_path = work_dir / "synthetic_quest.json"
    qjson_path.write_text(json.dumps(qjson_doc, indent=2), encoding="utf-8")

    esm_stages = base_stages[:-1] if drop_last_stage else base_stages
    esm_aliases = base_aliases[:-1] if drop_last_alias else base_aliases

    pw = esm.PluginWriter(["Starfield.esm", "SynthCore.esm"])
    glob_fid = pw.own(0x010001)
    qust_fid = pw.own(0x010002)
    npc_fid = pw.own(0x010020)

    pw.add(esm.Record(b"GLOB", glob_fid, [
        (b"EDID", esm.zbytes(gate_edid)),
        (b"FLTV", struct.pack("<f", gate_value)),
    ]))

    pw.add(esm.Record(b"NPC_", npc_fid, [
        (b"EDID", esm.zbytes("SynthHumanActor")),
        (b"RNAM", struct.pack("<I", npc_race_fid)),
    ]))

    qsubs: list[tuple[bytes, bytes]] = [
        (b"EDID", esm.zbytes(quest_edid)),
        (b"VMAD", _pack_vmad_single_script(script_name, glob_fid)),
        (b"DNAM", struct.pack("<IB3xI", quest_flags, 76, 0)),
    ]
    for st in esm_stages:
        qsubs.append((b"INDX", struct.pack("<HBB", st["index"], st["stage_flags"], 0)))
        for le in st["log_entries"]:
            qsubs.append((b"QSDT", struct.pack("<B", le["flags"])))
    for obj in base_objectives:
        qsubs.append((b"QOBJ", struct.pack("<H", obj["index"])))
        qsubs.append((b"FNAM", struct.pack("<I", obj["flags"])))
        for tgt in obj["target_aliases"]:
            qsubs.append((b"QSTA", struct.pack("<iII", tgt["alias_id"], 0, 0)))
    for al in esm_aliases:
        if al["is_collection"]:
            qsubs.append((b"ALCS", struct.pack("<I", al["id"])))
            qsubs.append((b"ALST", struct.pack("<I", al["id"])))
        elif al["kind"] == "location":
            qsubs.append((b"ALLS", struct.pack("<I", al["id"])))
        else:
            qsubs.append((b"ALST", struct.pack("<I", al["id"])))
        qsubs.append((b"ALID", esm.zbytes(al["name"])))
        qsubs.append((b"FNAM", struct.pack("<I", al["flags"])))
        qsubs.append((b"ALED", b""))

    pw.add(esm.Record(b"QUST", qust_fid, qsubs))

    esm_path = work_dir / "SynthActOne.esm"
    esm_path.write_bytes(pw.to_bytes(compress=False))

    pex_path = work_dir / f"{script_name}.pex"
    pex_payload = struct.pack("<IHHQ", PEX_MAGIC, 3, 2, 0) + b"\x00" * 16 + script_name.encode("utf-8") + b"\x00"
    pex_path.write_bytes(pex_payload)

    return esm_path, qjson_path, pex_path


def run_selftest(tmp_root: Path | None = None) -> tuple[bool, list[str]]:
    """Verify PASS on valid synthetic fixture and FAIL on all required broken mutations."""
    lines: list[str] = []

    def _execute(base_dir: Path) -> bool:
        all_ok = True
        cases: list[tuple[str, dict[str, Any], bool, str]] = [
            ("clean_valid_fixture", {}, True, ""),
            ("dropped_stage_rejected", {"drop_last_stage": True}, False, "stages_parity"),
            ("missing_alias_rejected", {"drop_last_alias": True}, False, "aliases_parity"),
            ("start_game_enabled_0x1_rejected", {"quest_flags": 0x00000129}, False, "qust_present_and_dormant"),
            ("starts_enabled_0x10000_rejected", {"quest_flags": 0x00010128}, False, "qust_present_and_dormant"),
            ("start_gate_nonzero_rejected", {"gate_value": 1.0}, False, "start_gate_glob"),
            ("starfield_creature_npc_rejected", {"npc_race_fid": 0x00099999}, False, "no_starfield_creatures_fl11"),
        ]

        for idx, (label, kwargs, want_pass, expected_fail_row) in enumerate(cases):
            cdir = base_dir / f"case_{idx}_{label}"
            epath, qpath, ppath = build_synthetic_fixture(cdir, **kwargs)
            got_ok, rows = check_minrecruit_bundle(
                epath,
                qpath,
                ppath,
                quest_edid="SynthActOne_Quest01",
                gate_glob_edid="SynthActOne_GateGlob",
                script_name="Synth_ActOneDriver",
            )
            failed_rows = [rname for rname, rok, _ in rows if not rok]
            if want_pass:
                case_ok = got_ok and not failed_rows
            else:
                case_ok = (not got_ok) and (expected_fail_row in failed_rows)
            status = "PASS" if case_ok else "FAIL"
            lines.append(f"SELFTEST [{idx}] {label}: {status} (bundle_ok={got_ok}, failed_rows={failed_rows})")
            if not case_ok:
                all_ok = False
        lines.append(f"SELFTEST OVERALL: {'PASS' if all_ok else 'FAIL'}")
        return all_ok

    if tmp_root is not None:
        tmp_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(tmp_root), prefix="check_minrecruit_selftest_") as td:
            ok = _execute(Path(td))
    else:
        with tempfile.TemporaryDirectory(prefix="check_minrecruit_selftest_") as td:
            ok = _execute(Path(td))
    return ok, lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify ported quest record, gate GLOB, VMAD, PEX, and FL-11 human-only actors.")
    ap.add_argument("--actone-esm", type=Path, help="Path to FO4SFActOne.esm")
    ap.add_argument("--quest-json", type=Path, help="Path to Item 2 quest.json")
    ap.add_argument("--pex", type=Path, help="Path to compiled Starfield .pex")
    ap.add_argument("--main-ba2", type=Path, default=None, help="Optional path to FO4SFActOne - Main.ba2")
    ap.add_argument("--quest-edid", default=DEFAULT_QUEST_EDID)
    ap.add_argument("--gate-glob-edid", default=DEFAULT_GATE_GLOB_EDID)
    ap.add_argument("--script-name", default=DEFAULT_SCRIPT_NAME)
    ap.add_argument("--selftest", action="store_true", help="Run synthetic PASS/FAIL selftest suite")
    ap.add_argument("--tmp-dir", type=Path, default=None, help="Temp directory root for --selftest")
    args = ap.parse_args(argv)

    if args.selftest:
        ok, out_lines = run_selftest(args.tmp_dir)
        for ln in out_lines:
            print(ln)
        return 0 if ok else 1

    if not args.actone_esm or not args.quest_json or not args.pex:
        ap.error("--actone-esm, --quest-json, and --pex are required unless --selftest is set")

    ok, rows = check_minrecruit_bundle(
        args.actone_esm,
        args.quest_json,
        args.pex,
        main_ba2=args.main_ba2,
        quest_edid=args.quest_edid,
        gate_glob_edid=args.gate_glob_edid,
        script_name=args.script_name,
    )
    pass_cnt = sum(1 for _, rok, _ in rows if rok)
    fail_cnt = len(rows) - pass_cnt
    for rname, rok, detail in rows:
        print(f"{'PASS' if rok else 'FAIL'} [{rname}] {detail}")
    print(f"OVERALL: {'PASS' if ok else 'FAIL'} ({pass_cnt}/{len(rows)} rows passed, {fail_cnt} failed)")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
