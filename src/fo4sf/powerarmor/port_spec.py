"""Port-first (D-RULE-11) Power Armor Phase 3 verification & behavioral models.

Stdlib-only (no numpy) so it runs under isolated Python (-I -B) for both repo
unit tests and offline staging verification (check.md A1..A12, FL-02, FL-11, FL-13).
"""
from __future__ import annotations

import dataclasses
import json
import pathlib
import re
import struct
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from fo4sf import ba2 as ba2mod
from fo4sf.planet.esm import ESM, Plugin, Record, zstring

PORT_PLUGIN = "FO4SFPowerArmorPort.esm"
DFOB_PLUGIN = "FO4SFPowerArmorDFOBPatch.esm"
PORT_MAIN_BA2 = "FO4SFPowerArmorPort - Main.ba2"
PORT_TEX_BA2 = "FO4SFPowerArmorPort - Textures.ba2"

# Exact Starfield.esm engine-created PA condition AV IDs (raw Starfield.esm keys, NEVER own plugin!)
# Mapping of BGSBodyPart limb enum (BPD2 byte offset 5) -> expected raw Starfield.esm u32 FormID (offset 7..10)
BPTD_RAW_PA_LIMBS: Dict[int, Tuple[str, int]] = {
    1: ("Head1", 0x000002EF),
    0: ("Torso", 0x000002F0),
    6: ("LeftArm1", 0x000002F1),
    8: ("RightArm1", 0x0000035D),
    10: ("LeftLeg1", 0x0000035E),
    23: ("LeftFoot", 0x0000035E),
    13: ("RightLeg1", 0x00000388),
    24: ("RightFoot", 0x00000388),
}

# Exact 4 DFOB overrides isolated into FO4SFPowerArmorDFOBPatch.esm (check.md A1, D-RULE-12 change 3)
EXPECTED_DFOB_OVERRIDES: Dict[int, Tuple[str, int]] = {
    0x0005C254: ("PowerArmorRace_DO", 0x01000802),
    0x0022BC97: ("PowerArmorDefaultFrameFurniture_DO", 0x01000801),
    0x00140C44: ("PowerArmorArmorKeyword_DO", 0x01000807),
    0x0015503E: ("PowerArmorDefaultFrameArmor_DO", 0x01000808),
}

# Expected records in add-only FO4SFPowerArmorPort.esm (master index 0x01)
REQUIRED_PORT_RECORDS: Dict[int, Tuple[str, str]] = {
    0x01000800: ("CELL", "FO4SF_PAPortCell"),
    0x01000801: ("FURN", "FO4SF_PAFrameFurnitureNoCore"),
    0x01000802: ("RACE", "FO4SF_PARace"),
    0x01000803: ("QUST", "FO4SF_PAPortQuest"),
    0x01000804: ("ARMO", "FO4SF_PASkin"),
    0x01000807: ("KYWD", "FO4SF_PAArmorKeyword"),
    0x01000808: ("ARMO", "FO4SF_PAFrameArmor"),
    0x01000809: ("BPTD", "FO4SF_PABodyPartData"),
    0x0100080A: ("KYWD", "FO4SF_AnimFurnBatteryInsert"),
    0x0100080B: ("KYWD", "FO4SF_PAWorkbenchKeyword"),
    0x0100080C: ("KYWD", "FO4SF_AnimFurnWorkbenchPA"),
    0x0100080D: ("KYWD", "FO4SF_Kw_PAFrameFurn"),
    0x0100080E: ("MISC", "FO4SF_FusionCore"),
    0x0100080F: ("AVIF", "FO4SF_PAInPowerArmor"),
    0x01000810: ("AVIF", "FO4SF_PAHudActive"),
    0x01000811: ("FURN", "FO4SF_PAFrameFurnitureWithCore"),
    0x01000812: ("AVIF", "FO4SF_PAFusionCharge"),
    0x01000813: ("AVIF", "FO4SF_PACoreCount"),
    0x01000814: ("FURN", "FO4SF_WorkbenchPowerArmor"),
    0x01000815: ("GLOB", "FO4SF_PAPortHudSuppressSF"),
    0x01000816: ("ARMO", "FO4SF_PAT45Torso"),
    0x01000817: ("ARMO", "FO4SF_PAT45Helmet"),
    0x01000818: ("ARMO", "FO4SF_PAPack"),
    0x01000819: ("ARMO", "FO4SF_PAT45LeftArm"),
    0x0100081A: ("ARMO", "FO4SF_PAT45RightArm"),
    0x0100081B: ("ARMO", "FO4SF_PAT45LeftLeg"),
    0x0100081C: ("ARMO", "FO4SF_PAT45RightLeg"),
    0x0100081E: ("PERK", "FO4SF_PANoFallDamagePerk"),
}

REQUIRED_PEX_FILES = (
    "scripts/fo4sf_pabatteryinsertscript.pex",
    "scripts/fo4sf_powerarmorworkbench.pex",
    "scripts/fo4sf_paportquest.pex",
)

REQUIRED_HUD_SWF = "interface/powerarmorhudmenu.swf"

EXPECTED_PA_NIFS = (
    "meshes/fo4sf/powerarmor/powerarmorfurniture.nif",
    "meshes/fo4sf/powerarmor/parig02.nif",
    "meshes/fo4sf/powerarmor/fusioncore.nif",
    "meshes/fo4sf/powerarmor/frame.nif",
    "meshes/fo4sf/powerarmor/frame_exo.nif",
    "meshes/fo4sf/powerarmor/t45_body.nif",
    "meshes/fo4sf/powerarmor/t45_helmet.nif",
    "meshes/fo4sf/powerarmor/t45_larm.nif",
    "meshes/fo4sf/powerarmor/t45_rarm.nif",
    "meshes/fo4sf/powerarmor/t45_lleg.nif",
    "meshes/fo4sf/powerarmor/t45_rleg.nif",
)

# Forbidden bench console letters (check.md A4: bench refuses M, N, V; never type save X)
BANNED_CONSOLE_LETTERS = frozenset("mnv")

# Canonical console test sequence for FO4SFPowerArmorPort.esm (ZERO M/N/V!)
CANONICAL_CONSOLE_COMMANDS = (
    "coc FO4SF_PAPortCell",
    "setstage 12000803 10",
    "setstage 12000803 20",
    "setstage 12000803 30",
    "setstage 12000803 40",
    "setstage 12000803 50",
    "tfc",
    "qqq",
)

# Delete-call detectors for move-only uninstall scripts (check.md A3)
FORBIDDEN_DELETE_PATTERNS = (
    re.compile(r"\bRemove-Item\b", re.I),
    re.compile(r"\bos\.remove\b", re.I),
    re.compile(r"\bos\.unlink\b", re.I),
    re.compile(r"\bshutil\.rmtree\b", re.I),
    re.compile(r"\.Delete\s*\(", re.I),
    re.compile(r"(?m)^\s*(?:del|erase|ri|rm|rmdir)\s+", re.I),
)


# ---------------------------------------------------------------------------
# Pure-Python ESM inspection helpers
# ---------------------------------------------------------------------------

def iter_all_records(plugin: Plugin) -> List[Record]:
    out: List[Record] = []
    for spans in plugin.groups.values():
        for start, end in spans:
            for item in plugin.walk(start, end):
                if item[0] == "REC":
                    out.append(Record.parse(plugin.buf, item[1]))
    return out


def parse_vmad_script_names(data: Optional[bytes]) -> List[str]:
    if not data or len(data) < 6:
        return []
    ver, objfmt, count = struct.unpack_from("<HHH", data, 0)
    if ver not in (5, 6) or objfmt not in (1, 2):
        return []
    pos = 6
    names: List[str] = []
    fixed = {1: 8, 3: 4, 4: 4, 5: 1}
    arr = {11: 8, 13: 4, 14: 4, 15: 1}
    for _ in range(count):
        if pos + 2 > len(data):
            break
        n, = struct.unpack_from("<H", data, pos)
        pos += 2
        sname = data[pos:pos + n].decode("cp1252", "replace")
        pos += n
        if pos + 3 > len(data):
            break
        _st, nprops = struct.unpack_from("<BH", data, pos)
        pos += 3
        for _ in range(nprops):
            pn, = struct.unpack_from("<H", data, pos)
            pos += 2 + pn
            ptype, _ = struct.unpack_from("<BB", data, pos)
            pos += 2
            if ptype in fixed:
                pos += fixed[ptype]
            elif ptype == 2:
                sn, = struct.unpack_from("<H", data, pos)
                pos += 2 + sn
            elif ptype in arr:
                cnt, = struct.unpack_from("<I", data, pos)
                pos += 4 + cnt * arr[ptype]
            else:
                # Unexpected complex property type; stop skipping remaining props for this script
                names.append(sname)
                return names
        names.append(sname)
    return names


def extract_bptd_parts(rec: Record) -> List[Tuple[str, int, int]]:
    """Return [(part_node, limb_type_u8, actor_value_formid_u32)] from Starfield BPTD subrecords."""
    parts: List[Tuple[str, int, int]] = []
    cur_node = ""
    for sig, data in rec.subs:
        if sig == b"BPNN":
            cur_node = zstring(data)
        elif sig == b"BPD2" and len(data) >= 11:
            _mult, _flags, part_type, _hp_pct, av_fid = struct.unpack_from("<fBBBI", data, 0)
            parts.append((cur_node, part_type, av_fid))
    return parts


def extract_nif_refs_from_esm(records: Sequence[Record]) -> Set[str]:
    """Return normalized lowercase 'meshes/...' paths referenced in MODL/MOD2/MOD3/MOD4 subrecords."""
    out: Set[str] = set()
    for r in records:
        for sig, data in r.subs:
            if sig in (b"MODL", b"MOD2", b"MOD3", b"MOD4") and data.endswith(b"\x00"):
                s = zstring(data).strip().replace("\\", "/")
                if s.lower().endswith(".nif"):
                    low = s.lower()
                    if not low.startswith("meshes/"):
                        low = "meshes/" + low
                    out.add(low)
    return out


def verify_add_only_esm(port_esm_path: pathlib.Path) -> Tuple[List[str], Dict[str, object]]:
    """Independently verify FO4SFPowerArmorPort.esm via raw binary ESM parser."""
    problems: List[str] = []
    info: Dict[str, object] = {}
    if not port_esm_path.is_file():
        return [f"missing main plugin: {port_esm_path}"], info

    with Plugin(str(port_esm_path)) as p:
        if not (p.flags & ESM):
            problems.append(f"main plugin lacks ESM master flag (flags=0x{p.flags:08X})")
        if p.masters != ["Starfield.esm"]:
            problems.append(f"main plugin masters {p.masters} != ['Starfield.esm']")

        recs = iter_all_records(p)
        by_fid = {r.formid: r for r in recs}
        info["record_count"] = len(recs)
        info["masters"] = list(p.masters)

        # 1. Strict add-only invariant (check.md A1 / D-RULE-12 change 3): ZERO overrides
        overrides = [r for r in recs if (r.formid >> 24) < p.self_index]
        info["override_count"] = len(overrides)
        if overrides:
            sample = ", ".join(f"{r.sig.decode()}:{r.formid:08X}" for r in overrides[:8])
            problems.append(f"add-only violation: {len(overrides)} override(s) in {port_esm_path.name}: {sample}")

        if "DFOB" in p.groups:
            problems.append(f"main plugin must not contain any DFOB group (found {len(list(p.records('DFOB')))} DFOBs)")
        if "WRLD" in p.groups:
            problems.append("main plugin must not contain any WRLD group")

        # 2. Required records & zero "FO4SF " display prefix
        for fid, (want_sig, want_edid) in REQUIRED_PORT_RECORDS.items():
            rec = by_fid.get(fid)
            if rec is None:
                problems.append(f"missing required record {want_sig} 0x{fid:08X} ({want_edid})")
            else:
                if rec.sig.decode("ascii") != want_sig:
                    problems.append(f"0x{fid:08X} sig {rec.sig!r} != {want_sig}")
                if rec.edid != want_edid:
                    problems.append(f"0x{fid:08X} EDID {rec.edid!r} != {want_edid!r}")

        for r in recs:
            full = r.get(b"FULL")
            if full and full.endswith(b"\x00") and len(full) > 4:
                txt = zstring(full)
                if txt.lower().startswith("fo4sf "):
                    problems.append(f"forbidden 'FO4SF ' prefix in FULL of {r.edid}: {txt!r}")

        # 3. CELL interior-only check (T1 safety)
        for r in recs:
            if r.sig == b"CELL":
                data_sub = r.get(b"DATA")
                cflags = struct.unpack_from("<H", data_sub, 0)[0] if data_sub and len(data_sub) >= 2 else 0
                if not (cflags & 0x0001):
                    problems.append(f"CELL 0x{r.formid:08X} {r.edid} is not an interior cell")

        # 4. System 1: Frame furnitures (0x0801 & 0x0811) -> PowerArmorFurniture.nif + keywords + FO4SF_PABatteryInsertScript
        for furn_fid in (0x01000801, 0x01000811):
            fr = by_fid.get(furn_fid)
            if fr is None:
                continue
            modl = fr.get(b"MODL")
            if not modl or zstring(modl).lower().replace("/", "\\") != r"fo4sf\powerarmor\powerarmorfurniture.nif":
                problems.append(f"FURN 0x{furn_fid:08X} MODL mismatch: {zstring(modl) if modl else None!r}")
            kwda = fr.get(b"KWDA")
            kws = set(struct.unpack_from(f"<{len(kwda) // 4}I", kwda)) if kwda else set()
            for req_kw in (0x0003430B, 0x0015503F):
                if req_kw not in kws:
                    problems.append(f"FURN 0x{furn_fid:08X} missing keyword 0x{req_kw:08X}")
            sc = parse_vmad_script_names(fr.get(b"VMAD"))
            if "FO4SF_PABatteryInsertScript" not in sc:
                problems.append(f"FURN 0x{furn_fid:08X} VMAD missing FO4SF_PABatteryInsertScript (got {sc})")

        # 5. System 2: BPTD raw Starfield.esm 0x2EF..0x388 incl. feet (check.md A9!)
        bptd = by_fid.get(0x01000809)
        if bptd is not None:
            parts = extract_bptd_parts(bptd)
            info["bptd_part_count"] = len(parts)
            by_type = {pt: (node, av) for node, pt, av in parts}
            for pt, (label, want_av) in BPTD_RAW_PA_LIMBS.items():
                if pt not in by_type:
                    problems.append(f"BPTD missing part type {pt} ({label})")
                    continue
                node, got_av = by_type[pt]
                if got_av != want_av:
                    problems.append(
                        f"BPTD part {node} ({label}, type={pt}) AV 0x{got_av:08X} != raw Starfield.esm 0x{want_av:08X}"
                    )
                if (got_av >> 24) != 0x00:
                    problems.append(f"BPTD part {node} ({label}) uses non-Starfield master index 0x{got_av >> 24:02X}")

        # RACE -> BPTD, Skin, NAM4
        race = by_fid.get(0x01000802)
        if race is not None:
            gnam = race.get(b"GNAM")
            if not gnam or struct.unpack_from("<I", gnam, 0)[0] != 0x01000809:
                problems.append("RACE FO4SF_PARace GNAM (BodyPartData) != 0x01000809")
            wnam = race.get(b"WNAM")
            if not wnam or struct.unpack_from("<I", wnam, 0)[0] != 0x01000804:
                problems.append("RACE FO4SF_PARace WNAM (Skin) != 0x01000804")

        # Frame armor non-playable flag
        fa = by_fid.get(0x01000808)
        if fa is not None and not (fa.flags & 0x4):
            problems.append("ARMO FO4SF_PAFrameArmor missing non-playable flag 0x4")

        # 6. System 3: HUD Global starts strictly at 0.0 (FL-11 zero leak)
        g_sup = by_fid.get(0x01000815)
        if g_sup is not None:
            fltv = g_sup.get(b"FLTV")
            val = struct.unpack_from("<f", fltv, 0)[0] if fltv and len(fltv) >= 4 else -1.0
            if abs(val) > 1e-6:
                problems.append(f"GLOB FO4SF_PAPortHudSuppressSF initial value {val} != 0.0")

        # 7. System 4: Fusion Core (0x080E) model + isPowerArmorBattery
        fc = by_fid.get(0x0100080E)
        if fc is not None:
            modl = fc.get(b"MODL")
            if not modl or zstring(modl).lower().replace("/", "\\") != r"fo4sf\powerarmor\fusioncore.nif":
                problems.append(f"MISC FO4SF_FusionCore MODL mismatch: {zstring(modl) if modl else None!r}")
            kwda = fc.get(b"KWDA")
            kws = set(struct.unpack_from(f"<{len(kwda) // 4}I", kwda)) if kwda else set()
            if 0x0005BDAA not in kws:
                problems.append("MISC FO4SF_FusionCore missing isPowerArmorBattery (0x0005BDAA)")

        # 8. System 5: PA Station (0x0814) PArig02.nif + WBDT 7 + FO4SF_PowerArmorWorkbench
        st = by_fid.get(0x01000814)
        if st is not None:
            modl = st.get(b"MODL")
            if not modl or zstring(modl).lower().replace("/", "\\") != r"fo4sf\powerarmor\parig02.nif":
                problems.append(f"FURN FO4SF_WorkbenchPowerArmor MODL mismatch: {zstring(modl) if modl else None!r}")
            wbdt = st.get(b"WBDT")
            if not wbdt or wbdt[0] != 7:
                problems.append(f"FURN FO4SF_WorkbenchPowerArmor WBDT={wbdt[0] if wbdt else None} != 7 (WorkbenchArmor callback)")
            sc = parse_vmad_script_names(st.get(b"VMAD"))
            if "FO4SF_PowerArmorWorkbench" not in sc:
                problems.append(f"FURN FO4SF_WorkbenchPowerArmor VMAD missing FO4SF_PowerArmorWorkbench (got {sc})")

        # 9. Internal FormID resolution (every 0x01XXXXXX ref inside REFR.NAME, ARMO.MODL(ARMA), RACE.GNAM/WNAM exists)
        unresolved: List[str] = []
        for r in recs:
            for sig, data in r.subs:
                if sig in (b"NAME", b"GNAM", b"WNAM") and len(data) == 4:
                    target, = struct.unpack_from("<I", data, 0)
                    if (target >> 24) == p.self_index and target not in by_fid:
                        unresolved.append(f"{r.sig.decode()}:0x{r.formid:08X}.{sig.decode()}->0x{target:08X}")
        if unresolved:
            problems.append(f"unresolved internal FormIDs: {', '.join(unresolved[:8])}")

        # 10. Collect referenced custom NIF paths
        nif_refs = sorted(n for n in extract_nif_refs_from_esm(recs) if n.startswith("meshes/fo4sf/"))
        info["nif_refs"] = nif_refs
        for exp_nif in EXPECTED_PA_NIFS:
            if exp_nif not in nif_refs:
                problems.append(f"expected PA NIF not referenced by ESM: {exp_nif}")

    return problems, info


def verify_dfob_companion_esm(dfob_esm_path: pathlib.Path) -> Tuple[List[str], Dict[str, object]]:
    """Independently verify FO4SFPowerArmorDFOBPatch.esm contains EXACTLY the 4 DFOB overrides."""
    problems: List[str] = []
    info: Dict[str, object] = {}
    if not dfob_esm_path.is_file():
        return [f"missing companion DFOB plugin: {dfob_esm_path}"], info

    with Plugin(str(dfob_esm_path)) as p:
        if not (p.flags & ESM):
            problems.append(f"companion plugin lacks ESM master flag (flags=0x{p.flags:08X})")
        if p.masters != ["Starfield.esm", PORT_PLUGIN]:
            problems.append(f"companion masters {p.masters} != ['Starfield.esm', '{PORT_PLUGIN}']")

        recs = iter_all_records(p)
        info["record_count"] = len(recs)
        info["dfob_ids"] = sorted(f"0x{r.formid:08X}" for r in recs if r.sig == b"DFOB")

        if len(recs) != 4:
            problems.append(f"companion plugin must have EXACTLY 4 records (found {len(recs)})")

        non_dfob = [r for r in recs if r.sig != b"DFOB"]
        if non_dfob:
            problems.append(f"companion plugin contains non-DFOB record(s): {[r.sig.decode() for r in non_dfob]}")

        seen: Dict[int, Record] = {r.formid: r for r in recs if r.sig == b"DFOB"}
        if set(seen.keys()) != set(EXPECTED_DFOB_OVERRIDES.keys()):
            problems.append(
                f"companion DFOB set {[hex(x) for x in sorted(seen)]} != "
                f"{[hex(x) for x in sorted(EXPECTED_DFOB_OVERRIDES)]}"
            )
        for fid, (want_edid, want_target) in EXPECTED_DFOB_OVERRIDES.items():
            rec = seen.get(fid)
            if rec is None:
                continue
            if rec.edid != want_edid:
                problems.append(f"DFOB 0x{fid:08X} EDID {rec.edid!r} != {want_edid!r}")
            d = rec.get(b"DATA")
            got_target = struct.unpack_from("<I", d, 0)[0] if d and len(d) >= 4 else 0
            if got_target != want_target:
                problems.append(f"DFOB {want_edid} target 0x{got_target:08X} != 0x{want_target:08X}")

    return problems, info


# ---------------------------------------------------------------------------
# BA2 transitive asset & script closure verification
# ---------------------------------------------------------------------------

_NIF_STR_RE = re.compile(rb"(?:geometries|materials|meshes)[\\/][A-Za-z0-9_./\\-]+\.(?:mesh|mat|nif)", re.I)
_GEO_HASH_RE = re.compile(rb"[0-9a-f]{20}[\\/][0-9a-f]{20}", re.I)


def verify_stage_ba2_closure(
    main_ba2_path: pathlib.Path,
    tex_ba2_path: pathlib.Path,
    expected_nifs: Sequence[str] = EXPECTED_PA_NIFS,
) -> Tuple[List[str], Dict[str, object]]:
    """Verify every required PEX, PowerArmorHUDMenu.swf, NIF, .mesh, .mat, and .dds exists and is valid."""
    problems: List[str] = []
    info: Dict[str, object] = {}

    if not main_ba2_path.is_file():
        return [f"missing Main BA2: {main_ba2_path}"], info
    if not tex_ba2_path.is_file():
        return [f"missing Textures BA2: {tex_ba2_path}"], info

    try:
        main_arc = ba2mod.Ba2(str(main_ba2_path))
    except Exception as exc:
        return [f"invalid Main BA2 {main_ba2_path.name}: {exc}"], info
    try:
        tex_arc = ba2mod.Ba2(str(tex_ba2_path))
    except Exception as exc:
        return [f"invalid Textures BA2 {tex_ba2_path.name}: {exc}"], info
    main_map = {n.replace("\\", "/").lower(): i for i, n in enumerate(main_arc.names)}
    tex_map = {n.replace("\\", "/").lower(): i for i, n in enumerate(tex_arc.names)}
    info["main_ba2_entries"] = len(main_map)
    info["tex_ba2_entries"] = len(tex_map)

    # 1. Compiled Papyrus scripts (PEX magic 0xFA57C0DE little-endian or big-endian check)
    for rel in REQUIRED_PEX_FILES:
        idx = main_map.get(rel)
        if idx is None:
            problems.append(f"missing compiled PEX in Main BA2: {rel}")
            continue
        raw = main_arc.read(idx)
        if len(raw) < 16 or raw[:4] not in (b"\xde\xc0\x57\xfa", b"\xfa\x57\xc0\xde"):
            problems.append(f"invalid PEX header in {rel}: {raw[:4].hex()}")

    # 2. PowerArmorHUDMenu.swf (CWS/FWS valid Scaleform SWF)
    swf_idx = main_map.get(REQUIRED_HUD_SWF)
    if swf_idx is None:
        problems.append(f"missing {REQUIRED_HUD_SWF} in Main BA2")
    else:
        swf = main_arc.read(swf_idx)
        if len(swf) < 1024 or swf[:3] not in (b"CWS", b"FWS"):
            problems.append(f"invalid SWF header in {REQUIRED_HUD_SWF}: {swf[:4]!r}")
        info["hud_swf_bytes"] = len(swf)

    # 3. Transitive closure: NIF -> .mesh + .mat -> .dds
    checked_mats: Set[str] = set()
    checked_meshes: Set[str] = set()
    checked_dds: Set[str] = set()

    for nif_rel in expected_nifs:
        key = nif_rel.replace("\\", "/").lower()
        idx = main_map.get(key)
        if idx is None:
            problems.append(f"missing PA NIF in Main BA2: {key}")
            continue
        raw = main_arc.read(idx)
        if not raw.startswith(b"Gamebryo File Format"):
            problems.append(f"invalid NIF magic in {key}")
            continue

        # Collect custom material and mesh references embedded in NIF string table
        for m in _NIF_STR_RE.finditer(raw):
            dep = m.group(0).decode("latin1").replace("\\", "/").lower()
            if dep.endswith(".mat"):
                if "fo4sf/" not in dep:
                    continue  # Starfield vanilla base material lives in Starfield - Materials.ba2
                checked_mats.add(dep)
                if dep not in main_map:
                    problems.append(f"{key} references missing material {dep}")
            elif dep.endswith(".mesh"):
                checked_meshes.add(dep)
                if dep not in main_map:
                    problems.append(f"{key} references missing mesh {dep}")
        for m in _GEO_HASH_RE.finditer(raw):
            gh = "geometries/" + m.group(0).decode("latin1").replace("\\", "/").lower() + ".mesh"
            checked_meshes.add(gh)
            if gh not in main_map:
                problems.append(f"{key} references missing geometry {gh}")

    for mat_rel in sorted(checked_mats):
        idx = main_map.get(mat_rel)
        if idx is None:
            continue
        try:
            mat_obj = json.loads(main_arc.read(idx).decode("utf-8-sig"))
        except Exception as exc:
            problems.append(f"invalid JSON in {mat_rel}: {exc}")
            continue
        raw_txt = json.dumps(mat_obj)
        for dds_match in re.findall(r"(?:Data\\\\)?Textures\\\\[^\"']+\.dds", raw_txt, re.I):
            norm = dds_match.replace("\\\\", "/").lower()
            if norm.startswith("data/"):
                norm = norm[5:]
            # Ignore Starfield vanilla base textures outside fo4sf/
            if "fo4sf/" not in norm:
                continue
            checked_dds.add(norm)
            t_idx = tex_map.get(norm)
            if t_idx is None:
                problems.append(f"{mat_rel} references missing texture in Textures BA2: {norm}")
            else:
                dds = tex_arc.read(t_idx)
                if len(dds) < 148 or dds[:4] != b"DDS " or dds[84:88] != b"DX10":
                    problems.append(f"texture {norm} is not valid DX10 DDS")

    info["verified_nifs"] = len(expected_nifs)
    info["verified_meshes"] = len(checked_meshes)
    info["verified_mats"] = len(checked_mats)
    info["verified_dds"] = len(checked_dds)
    return problems, info


# ---------------------------------------------------------------------------
# Console bench ban (check.md A4) & move-only uninstall checks (check.md A2/A3)
# ---------------------------------------------------------------------------

def check_console_commands(commands: Iterable[str]) -> List[str]:
    """Return problems if any typed console line contains banned M/N/V or 'save '."""
    problems: List[str] = []
    for raw in commands:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        low = line.lower()
        hits = sorted(ch for ch in BANNED_CONSOLE_LETTERS if ch in low)
        if hits:
            problems.append(f"console command {line!r} contains banned bench letter(s) {hits}")
        if re.match(r"^save\b", low):
            problems.append(f"console command {line!r} uses forbidden 'save' command")
    return problems


def _ps1_code_only(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def check_install_restore_scripts(install_ps1: pathlib.Path, restore_ps1: pathlib.Path) -> List[str]:
    """Verify A1/A2/A3 invariants on install-pa.ps1 and restore-pa.ps1."""
    problems: List[str] = []
    if not install_ps1.is_file():
        problems.append(f"missing {install_ps1}")
    else:
        txt = install_ps1.read_text(encoding="utf-8", errors="replace")
        code = _ps1_code_only(txt)
        if "IncludeDfobOverride" not in code:
            problems.append("install-pa.ps1 missing explicit -IncludeDfobOverride opt-in gate")
        if "BLOCKED ON OWNER YES" not in code:
            problems.append("install-pa.ps1 missing BLOCKED ON OWNER YES (D-RULE-12 change 3) gate notice")
        if "26" not in code or "Free" not in code:
            problems.append("install-pa.ps1 missing 26 GiB free-space floor check")
        # Must NOT invoke plugin_toggle.py on or exp_install.py (check.md A2)
        if re.search(r"plugin_toggle\.py\s+on", code, re.I):
            problems.append("install-pa.ps1 must never run 'plugin_toggle.py on' (Bridge hold violation)")
        if re.search(r"exp_install\.py\s+install", code, re.I):
            problems.append("install-pa.ps1 must not call refused exp_install.py while Bridge is held")
        for pat in FORBIDDEN_DELETE_PATTERNS:
            if pat.search(code):
                problems.append(f"install-pa.ps1 contains forbidden delete call matching {pat.pattern!r}")

    if not restore_ps1.is_file():
        problems.append(f"missing {restore_ps1}")
    else:
        rtxt = restore_ps1.read_text(encoding="utf-8", errors="replace")
        rcode = _ps1_code_only(rtxt)
        for pat in FORBIDDEN_DELETE_PATTERNS:
            if pat.search(rcode):
                problems.append(f"restore-pa.ps1 contains forbidden delete call matching {pat.pattern!r}")
        if "Move-Item" not in rcode:
            problems.append("restore-pa.ps1 must use Move-Item (move-only rollback)")
        if "RESULT: PASS" not in rcode:
            problems.append("restore-pa.ps1 must verify baseline check prints RESULT: PASS")
    return problems


# ---------------------------------------------------------------------------
# Behavioral state machines (unit-tested mirrors of Papyrus logic)
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class CoreDrainState:
    in_suit: bool = False
    charge: float = 0.0
    spare_cores: int = 0
    slow_walk: bool = False
    swaps: int = 0

    IDLE_RATE: float = 0.0
    MOVE_RATE: float = 0.05
    SPRINT_RATE: float = 0.30
    AP_RATE: float = 0.05

    def enter(self) -> bool:
        if self.charge <= 0.0:
            if self.spare_cores <= 0:
                return False
            self.spare_cores -= 1
            self.charge = 100.0
            self.swaps += 1
        self.in_suit = True
        self.slow_walk = False
        return True

    def tick(self, dt: float = 1.0, *, moving: bool = False, sprinting: bool = False, ap_spent: float = 0.0) -> str:
        if not self.in_suit:
            return "outside"
        if self.charge <= 0.0:
            if self.spare_cores > 0:
                self.spare_cores -= 1
                self.charge = 100.0
                self.slow_walk = False
                self.swaps += 1
                return "pickup_swap"
            self.slow_walk = True
            return "depleted"

        rate = self.SPRINT_RATE if (moving and sprinting) else (self.MOVE_RATE if moving else self.IDLE_RATE)
        delta = rate * dt + max(0.0, ap_spent) * self.AP_RATE
        if delta <= 0.0:
            return "idle"
        nxt = self.charge - delta
        if nxt <= 0.0:
            if self.spare_cores > 0:
                self.spare_cores -= 1
                self.charge = 100.0
                self.slow_walk = False
                self.swaps += 1
                return "auto_swap"
            self.charge = 0.0
            self.slow_walk = True
            return "depleted"
        self.charge = nxt
        return "sprint" if (moving and sprinting) else ("move" if moving else "ap_spend")

    def exit(self) -> None:
        self.in_suit = False
        self.slow_walk = False


@dataclasses.dataclass
class HudHandoffState:
    in_suit: bool = False
    hud_active: bool = False
    sf_hud_suppressed: bool = False
    swf_path: str = "Interface/PowerArmorHUDMenu.swf"

    def on_enter(self) -> None:
        self.in_suit = True
        self.hud_active = True
        self.sf_hud_suppressed = True

    def on_exit(self) -> None:
        self.in_suit = False
        self.hud_active = False
        self.sf_hud_suppressed = False

    def on_save_reload(self, loaded_in_suit: bool) -> None:
        if loaded_in_suit:
            self.on_enter()
        else:
            self.on_exit()

    def has_starfield_hud_leak(self) -> bool:
        return (not self.in_suit) and (self.hud_active or self.sf_hud_suppressed)
