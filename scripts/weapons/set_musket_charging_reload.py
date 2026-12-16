"""Set WEAP.WRLO byte 8 (ReloadCharging) to 1 on configured target weapons.

Data-driven, binary-surgical ESM patcher and whole-file byte-diff verifier.
Zero game-specific FormIDs or local paths are hardcoded in this script; all
target plugin paths and FormIDs are supplied via `--config <json>`.

Usage:
  python.exe -I -B set_musket_charging_reload.py --config <cfg.json> --build
  python.exe -I -B set_musket_charging_reload.py --config <cfg.json> --verify
  python.exe -I -B set_musket_charging_reload.py --selftest [--config <cfg.json>] [--work-dir <dir>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RECORD_HEADER_SIZE = 24
COMPRESSED_FLAG = 0x00040000
WRLO_SIZE = 10
WRLO_RELOAD_CHARGING_OFFSET = 8
WRLO_RELOAD_SINGLE_OFFSET = 9


@dataclass(frozen=True)
class SubrecordSpan:
    tag: str
    header_offset: int
    data_offset: int
    size: int
    data: bytes


@dataclass(frozen=True)
class WeaponRecordSpan:
    form_id: int
    flags: int
    record_offset: int
    data_size: int
    edid: str
    wrlo: SubrecordSpan
    wchg: SubrecordSpan | None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def parse_hex_id(value: str | int) -> int:
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text.lower().startswith("0x"):
        text = text[2:]
    return int(text, 16)


def parse_subrecords(body: bytes, body_file_offset: int) -> list[SubrecordSpan]:
    out: list[SubrecordSpan] = []
    pos = 0
    big_size: int | None = None
    n = len(body)
    while pos + 6 <= n:
        hdr_off = pos
        tag = body[pos : pos + 4].decode("latin1")
        size = struct.unpack_from("<H", body, pos + 4)[0]
        pos += 6
        if tag == "XXXX":
            if pos + size > n or size != 4:
                raise ValueError(f"Malformed XXXX subrecord at file offset {body_file_offset + hdr_off}")
            big_size = struct.unpack_from("<I", body, pos)[0]
            pos += size
            continue
        if big_size is not None:
            size = big_size
            big_size = None
        if pos + size > n:
            raise ValueError(f"Truncated subrecord {tag} at file offset {body_file_offset + hdr_off}")
        out.append(
            SubrecordSpan(
                tag=tag,
                header_offset=body_file_offset + hdr_off,
                data_offset=body_file_offset + pos,
                size=size,
                data=body[pos : pos + size],
            )
        )
        pos += size
    if pos != n:
        raise ValueError(f"Trailing {n - pos} bytes in record body at file offset {body_file_offset + pos}")
    return out


def list_all_records(data: bytes) -> list[tuple[str, int]]:
    """Return ordered (record_type, form_id) for all records in an ESM."""
    out: list[tuple[str, int]] = []
    pos = 0
    n = len(data)
    while pos + RECORD_HEADER_SIZE <= n:
        sig = data[pos : pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        if sig == b"GRUP":
            if size < RECORD_HEADER_SIZE or pos + size > n:
                raise ValueError(f"Malformed GRUP at offset {pos}: size={size}")
            pos += RECORD_HEADER_SIZE
            continue
        if pos + RECORD_HEADER_SIZE + size > n:
            raise ValueError(f"Truncated record {sig!r} at offset {pos}: size={size}")
        _flags, form_id = struct.unpack_from("<II", data, pos + 8)
        out.append((sig.decode("latin1"), form_id))
        pos += RECORD_HEADER_SIZE + size
    if pos != n:
        raise ValueError(f"Trailing {n - pos} bytes at EOF")
    return out


def locate_target_weapons(
    data: bytes,
    targets: list[dict[str, Any]],
) -> dict[int, WeaponRecordSpan]:
    """Walk top-level GRUP WEAP and locate every target uncompressed WEAP."""
    want_by_id: dict[int, str | None] = {
        parse_hex_id(t["form_id"]): t.get("edid") for t in targets
    }
    found: dict[int, WeaponRecordSpan] = {}

    pos = 0
    n = len(data)
    while pos + RECORD_HEADER_SIZE <= n:
        sig = data[pos : pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        if sig == b"GRUP":
            label = data[pos + 8 : pos + 12]
            gtype = struct.unpack_from("<I", data, pos + 12)[0]
            grup_end = pos + size
            if size < RECORD_HEADER_SIZE or grup_end > n:
                raise ValueError(f"Malformed GRUP at offset {pos}: size={size}")
            if gtype == 0 and label == b"WEAP":
                rpos = pos + RECORD_HEADER_SIZE
                while rpos + RECORD_HEADER_SIZE <= grup_end:
                    rsig = data[rpos : rpos + 4]
                    rsize = struct.unpack_from("<I", data, rpos + 4)[0]
                    if rsig == b"GRUP":
                        rpos += RECORD_HEADER_SIZE
                        continue
                    rflags, fid = struct.unpack_from("<II", data, rpos + 8)
                    if rsig == b"WEAP" and fid in want_by_id:
                        if rflags & COMPRESSED_FLAG:
                            raise ValueError(f"Target WEAP 0x{fid:08X} is compressed (unsupported)")
                        body_off = rpos + RECORD_HEADER_SIZE
                        body = data[body_off : body_off + rsize]
                        subs = parse_subrecords(body, body_off)
                        edid_sub = next((s for s in subs if s.tag == "EDID"), None)
                        edid = edid_sub.data.rstrip(b"\x00").decode("latin1") if edid_sub else ""
                        want_edid = want_by_id[fid]
                        if want_edid and edid != want_edid:
                            raise ValueError(
                                f"Target WEAP 0x{fid:08X} EDID '{edid}' != expected '{want_edid}'"
                            )
                        wrlos = [s for s in subs if s.tag == "WRLO"]
                        if len(wrlos) != 1:
                            raise ValueError(
                                f"Target WEAP 0x{fid:08X} ({edid}) expected 1 WRLO, found {len(wrlos)}"
                            )
                        wrlo = wrlos[0]
                        if wrlo.size != WRLO_SIZE:
                            raise ValueError(
                                f"Target WEAP 0x{fid:08X} ({edid}) WRLO size {wrlo.size} != {WRLO_SIZE}"
                            )
                        wchg = next((s for s in subs if s.tag == "WCHG"), None)
                        found[fid] = WeaponRecordSpan(
                            form_id=fid,
                            flags=rflags,
                            record_offset=rpos,
                            data_size=rsize,
                            edid=edid,
                            wrlo=wrlo,
                            wchg=wchg,
                        )
                    rpos += RECORD_HEADER_SIZE + rsize
            pos = grup_end
            continue
        pos += RECORD_HEADER_SIZE + size

    missing = [fid for fid in want_by_id if fid not in found]
    if missing:
        missing_str = ", ".join(f"0x{fid:08X}" for fid in missing)
        raise ValueError(f"Missing target WEAP FormID(s) in GRUP WEAP: {missing_str}")
    return found


def patch_charging_reload_bytes(
    src_data: bytes,
    targets: list[dict[str, Any]],
) -> tuple[bytes, list[dict[str, Any]]]:
    """Patch WRLO[8] 0x00 -> 0x01 on every target WEAP; keep WRLO[9] == 0x00 and WCHG untouched."""
    spans = locate_target_weapons(src_data, targets)
    out = bytearray(src_data)
    changes: list[dict[str, Any]] = []
    for t in targets:
        fid = parse_hex_id(t["form_id"])
        span = spans[fid]
        b8_off = span.wrlo.data_offset + WRLO_RELOAD_CHARGING_OFFSET
        b9_off = span.wrlo.data_offset + WRLO_RELOAD_SINGLE_OFFSET
        if out[b8_off] != 0x00:
            raise ValueError(
                f"Target WEAP 0x{fid:08X} ({span.edid}) WRLO[8] already 0x{out[b8_off]:02X} (expected 0x00)"
            )
        if out[b9_off] != 0x00:
            raise ValueError(
                f"Target WEAP 0x{fid:08X} ({span.edid}) WRLO[9] is 0x{out[b9_off]:02X} (must remain 0x00)"
            )
        out[b8_off] = 0x01
        if out[b9_off] != 0x00:
            raise AssertionError("WRLO[9] mutated unexpectedly")
        changes.append(
            {
                "form_id": f"0x{fid:08X}",
                "edid": span.edid,
                "wrlo_data_offset": span.wrlo.data_offset,
                "flag_byte_offset": b8_off,
                "before_wrlo_hex": span.wrlo.data.hex(),
                "after_wrlo_hex": bytes(out[span.wrlo.data_offset : span.wrlo.data_offset + WRLO_SIZE]).hex(),
                "wchg_hex": span.wchg.data.hex() if span.wchg else None,
            }
        )
    return bytes(out), changes


def verify_plugin_diff(
    src_data: bytes,
    out_data: bytes,
    targets: list[dict[str, Any]],
    *,
    expected_source_sha256: str | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Perform whole-file byte diff and structural checks between source and patched ESM."""
    errors: list[str] = []
    details: list[dict[str, Any]] = []

    src_sha = sha256_bytes(src_data)
    if expected_source_sha256 and src_sha != expected_source_sha256.upper():
        errors.append(f"source sha256 {src_sha} != expected {expected_source_sha256.upper()}")

    if len(src_data) != len(out_data):
        errors.append(f"file size changed: source={len(src_data)} output={len(out_data)}")
        return errors, details

    try:
        src_recs = list_all_records(src_data)
        out_recs = list_all_records(out_data)
    except ValueError as exc:
        errors.append(f"ESM record walk failed: {exc}")
        return errors, details

    if len(src_recs) != len(out_recs):
        errors.append(f"record count mismatch: source={len(src_recs)} output={len(out_recs)}")
    if src_recs != out_recs:
        errors.append("FormID or record order shifted between source and output")

    try:
        src_spans = locate_target_weapons(src_data, targets)
        out_spans = locate_target_weapons(out_data, targets)
    except ValueError as exc:
        errors.append(str(exc))
        return errors, details

    expected_diff_offsets: dict[int, tuple[int, str]] = {}
    for t in targets:
        fid = parse_hex_id(t["form_id"])
        s_span = src_spans[fid]
        o_span = out_spans[fid]
        b8_off = s_span.wrlo.data_offset + WRLO_RELOAD_CHARGING_OFFSET
        if o_span.wrlo.data_offset != s_span.wrlo.data_offset:
            errors.append(
                f"WEAP 0x{fid:08X} ({s_span.edid}) WRLO offset shifted: "
                f"{s_span.wrlo.data_offset} -> {o_span.wrlo.data_offset}"
            )
        if s_span.wrlo.data[8] != 0x00:
            errors.append(f"WEAP 0x{fid:08X} ({s_span.edid}) source WRLO[8] = 0x{s_span.wrlo.data[8]:02X} != 0x00")
        if o_span.wrlo.data[8] != 0x01:
            errors.append(f"WEAP 0x{fid:08X} ({s_span.edid}) output WRLO[8] = 0x{o_span.wrlo.data[8]:02X} != 0x01")
        if s_span.wrlo.data[9] != 0x00 or o_span.wrlo.data[9] != 0x00:
            errors.append(
                f"WEAP 0x{fid:08X} ({s_span.edid}) WRLO[9] (ReloadSingle) must stay 0x00 "
                f"(src=0x{s_span.wrlo.data[9]:02X}, out=0x{o_span.wrlo.data[9]:02X})"
            )
        if s_span.wchg is not None or o_span.wchg is not None:
            s_wchg = s_span.wchg.data if s_span.wchg else b""
            o_wchg = o_span.wchg.data if o_span.wchg else b""
            if s_wchg != o_wchg:
                errors.append(
                    f"WEAP 0x{fid:08X} ({s_span.edid}) WCHG modified: {s_wchg.hex()} -> {o_wchg.hex()}"
                )
        expected_diff_offsets[b8_off] = (fid, s_span.edid)
        details.append(
            {
                "form_id": f"0x{fid:08X}",
                "edid": s_span.edid,
                "wrlo_data_offset": s_span.wrlo.data_offset,
                "flag_byte_offset": b8_off,
                "byte_before": f"0x{src_data[b8_off]:02X}",
                "byte_after": f"0x{out_data[b8_off]:02X}",
                "wrlo_before": s_span.wrlo.data.hex(),
                "wrlo_after": o_span.wrlo.data.hex(),
                "wrlo9_after": f"0x{o_span.wrlo.data[9]:02X}",
                "wchg_identical": (s_span.wchg.data == o_span.wchg.data) if (s_span.wchg and o_span.wchg) else True,
                "wchg_hex": o_span.wchg.data.hex() if o_span.wchg else None,
            }
        )

    actual_diff_offsets = [i for i in range(len(src_data)) if src_data[i] != out_data[i]]
    expected_sorted = sorted(expected_diff_offsets)
    if actual_diff_offsets != expected_sorted:
        stray = [i for i in actual_diff_offsets if i not in expected_diff_offsets]
        missing = [i for i in expected_sorted if i not in actual_diff_offsets]
        if missing:
            errors.append(
                "missing expected WRLO[8] byte diff(s) at offset(s): "
                + ", ".join(f"{off} (0x{off:X})" for off in missing)
            )
        if stray:
            preview = ", ".join(
                f"{off} (0x{off:X}: 0x{src_data[off]:02X}->0x{out_data[off]:02X})"
                for off in stray[:12]
            )
            errors.append(f"stray differing byte(s) outside target WRLO[8] (count={len(stray)}): {preview}")
    if len(actual_diff_offsets) != len(targets):
        errors.append(
            f"total differing byte count {len(actual_diff_offsets)} != expected {len(targets)}"
        )

    return errors, details


def build_from_config(cfg: dict[str, Any]) -> int:
    for entry in cfg["plugins"]:
        src_path = Path(entry["source"])
        out_path = Path(entry["output"])
        src_data = src_path.read_bytes()
        exp_sha = entry.get("expected_source_sha256")
        if exp_sha and sha256_bytes(src_data) != exp_sha.upper():
            print(
                f"BUILD FAIL [{entry['label']}]: source sha256 {sha256_bytes(src_data)} != {exp_sha.upper()}",
                file=sys.stderr,
            )
            return 1
        out_data, changes = patch_charging_reload_bytes(src_data, entry["targets"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(out_data)
        print(
            f"BUILT {entry['label']}: {out_path} size={len(out_data)} sha256={sha256_bytes(out_data)} "
            f"patched_bytes={len(changes)}"
        )
        for ch in changes:
            print(
                f"  {ch['form_id']} {ch['edid']} offset={ch['flag_byte_offset']} (0x{ch['flag_byte_offset']:X}) "
                f"WRLO {ch['before_wrlo_hex']} -> {ch['after_wrlo_hex']}"
            )
    return 0


def verify_from_config(cfg: dict[str, Any]) -> int:
    any_fail = False
    for entry in cfg["plugins"]:
        src_path = Path(entry["source"])
        out_path = Path(entry["output"])
        src_data = src_path.read_bytes()
        out_data = out_path.read_bytes()
        errors, details = verify_plugin_diff(
            src_data,
            out_data,
            entry["targets"],
            expected_source_sha256=entry.get("expected_source_sha256"),
        )
        src_recs = list_all_records(src_data)
        out_recs = list_all_records(out_data)
        diff_count = sum(1 for a, b in zip(src_data, out_data) if a != b) + abs(len(src_data) - len(out_data))
        print(f"=== {entry['label']} ===")
        print(f"  source: {src_path} (size={len(src_data)}, sha256={sha256_bytes(src_data)}, records={len(src_recs)})")
        print(f"  output: {out_path} (size={len(out_data)}, sha256={sha256_bytes(out_data)}, records={len(out_recs)})")
        print(f"  form_id_shifts: {0 if src_recs == out_recs else 'NONZERO'}")
        print(f"  total_differing_bytes: {diff_count} (expected {len(entry['targets'])})")
        for d in details:
            print(
                f"  WEAP {d['form_id']} ({d['edid']}): "
                f"wrlo_offset={d['wrlo_data_offset']} (0x{d['wrlo_data_offset']:X}) "
                f"wrlo8_offset={d['flag_byte_offset']} (0x{d['flag_byte_offset']:X}) "
                f"WRLO[8] {d['byte_before']} -> {d['byte_after']} | "
                f"WRLO[9]={d['wrlo9_after']} | "
                f"WRLO {d['wrlo_before']} -> {d['wrlo_after']} | "
                f"WCHG_identical={d['wchg_identical']} ({d['wchg_hex']})"
            )
        if errors:
            any_fail = True
            for err in errors:
                print(f"  VERIFY FAIL: {err}")
        else:
            print(f"  VERIFY PASS: {entry['label']}")
    print("OVERALL VERIFY: " + ("FAIL" if any_fail else "PASS"))
    return 1 if any_fail else 0


# ---------------------------------------------------------------- synthetic ESM helper + selftest

def _pack_sub(tag: str, payload: bytes) -> bytes:
    return tag.encode("latin1") + struct.pack("<H", len(payload)) + payload


def _pack_rec(sig: str, form_id: int, body: bytes, flags: int = 0) -> bytes:
    return sig.encode("latin1") + struct.pack("<IIIII", len(body), flags, form_id, 0, 581) + body


def _pack_grup(label: str, payload: bytes, gtype: int = 0) -> bytes:
    return b"GRUP" + struct.pack("<I", RECORD_HEADER_SIZE + len(payload)) + label.encode("latin1") + struct.pack("<III", gtype, 0, 0) + payload


def make_synthetic_weapon_esm() -> tuple[bytes, list[dict[str, Any]]]:
    """Build an in-memory synthetic ESM with two target weapons and one untouched weapon."""
    tes4_body = _pack_sub("HEDR", struct.pack("<fII", 0.96, 4, 0x910)) + _pack_sub("CNAM", b"syn\x00")
    tes4 = _pack_rec("TES4", 0, tes4_body, flags=1)

    kw = _pack_rec("KYWD", 0x01000900, _pack_sub("EDID", b"SYN_KW_Marker\x00"))
    grup_kw = _pack_grup("KYWD", kw)

    wrlo_default = struct.pack("<ffBB", 3.0, 1.0, 0, 0)
    wchg_default = struct.pack("<fffBB", 0.0, 0.0, 1.0, 0, 0)

    def make_weap(fid: int, edid: str) -> bytes:
        body = (
            _pack_sub("EDID", edid.encode("latin1") + b"\x00")
            + _pack_sub("WCHG", wchg_default)
            + _pack_sub("WRLO", wrlo_default)
        )
        return _pack_rec("WEAP", fid, body, flags=0x40000000)

    w1 = make_weap(0x01000901, "SYN_WE_CrankA")
    w2 = make_weap(0x01000902, "SYN_WE_CrankB")
    w3 = make_weap(0x01000903, "SYN_WE_OtherC")
    grup_weap = _pack_grup("WEAP", w1 + w2 + w3)

    targets = [
        {"form_id": "0x01000901", "edid": "SYN_WE_CrankA"},
        {"form_id": "0x01000902", "edid": "SYN_WE_CrankB"},
    ]
    return tes4 + grup_kw + grup_weap, targets


def _run_fault_suite(
    label: str,
    src_data: bytes,
    patched_data: bytes,
    targets: list[dict[str, Any]],
) -> tuple[bool, list[str]]:
    logs: list[str] = []
    ok_all = True
    spans = locate_target_weapons(src_data, targets)
    first_fid = parse_hex_id(targets[0]["form_id"])
    first_span = spans[first_fid]

    cases: list[tuple[str, bytes, bool]] = []
    cases.append((f"{label}: unpatched source", src_data, False))
    cases.append((f"{label}: patched output", patched_data, True))

    # Planted WRLO[9] = 1 (single-round reload)
    m_wrlo9 = bytearray(patched_data)
    m_wrlo9[first_span.wrlo.data_offset + WRLO_RELOAD_SINGLE_OFFSET] = 0x01
    cases.append((f"{label}: planted WRLO[9]=1", bytes(m_wrlo9), False))

    # Planted WCHG byte change
    if first_span.wchg is not None:
        m_wchg = bytearray(patched_data)
        m_wchg[first_span.wchg.data_offset + 13] ^= 0x01
        cases.append((f"{label}: planted WCHG byte change", bytes(m_wchg), False))

    # Planted stray byte outside WRLO[8] (flip first byte of WRLO[0] or header padding)
    m_stray = bytearray(patched_data)
    stray_off = first_span.wrlo.data_offset  # WRLO[0], outside WRLO[8]
    m_stray[stray_off] ^= 0x01
    cases.append((f"{label}: planted stray byte outside WRLO[8]", bytes(m_stray), False))

    # Planted WRLO[8] = 2 (non-boolean value)
    m_b2 = bytearray(patched_data)
    m_b2[first_span.wrlo.data_offset + WRLO_RELOAD_CHARGING_OFFSET] = 0x02
    cases.append((f"{label}: planted WRLO[8]=2", bytes(m_b2), False))

    for case_name, candidate, expect_pass in cases:
        errs, _ = verify_plugin_diff(src_data, candidate, targets)
        got_pass = len(errs) == 0
        matched = got_pass == expect_pass
        ok_all = ok_all and matched
        exp_str = "PASS(rc=0)" if expect_pass else "FAIL(rc=1)"
        got_str = "PASS(rc=0)" if got_pass else "FAIL(rc=1)"
        detail = "; ".join(errs) if errs else "0 errors"
        logs.append(f"  [{'OK' if matched else 'MISMATCH'}] {case_name} | expected={exp_str} got={got_str} | {detail}")
    return ok_all, logs


def run_selftest(cfg: dict[str, Any] | None = None, work_dir: str | None = None) -> int:
    ok_all = True
    syn_src, syn_targets = make_synthetic_weapon_esm()
    syn_patched, _ = patch_charging_reload_bytes(syn_src, syn_targets)

    # Also prove file round-trip inside temp dir
    parent = work_dir or tempfile.gettempdir()
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="musket_crank_selftest_", dir=parent) as td:
        p_src = Path(td) / "syn_src.esm"
        p_out = Path(td) / "syn_out.esm"
        p_src.write_bytes(syn_src)
        syn_cfg = {
            "plugins": [
                {
                    "label": "SyntheticWeapons.esm",
                    "source": str(p_src),
                    "output": str(p_out),
                    "expected_source_sha256": sha256_bytes(syn_src),
                    "targets": syn_targets,
                }
            ]
        }
        rc_b = build_from_config(syn_cfg)
        rc_v = verify_from_config(syn_cfg)
        if rc_b != 0 or rc_v != 0:
            print(f"SELFTEST FAIL: synthetic CLI round-trip failed (build={rc_b}, verify={rc_v})")
            return 1
        syn_disk_out = p_out.read_bytes()

    syn_ok, syn_logs = _run_fault_suite("synthetic", syn_src, syn_disk_out, syn_targets)
    ok_all = ok_all and syn_ok
    print("=== SELFTEST: SYNTHETIC ===")
    for line in syn_logs:
        print(line)

    if cfg is not None:
        print("=== SELFTEST: CONFIGURED REAL PLUGINS ===")
        for entry in cfg["plugins"]:
            src_data = Path(entry["source"]).read_bytes()
            out_data = Path(entry["output"]).read_bytes()
            real_ok, real_logs = _run_fault_suite(entry["label"], src_data, out_data, entry["targets"])
            ok_all = ok_all and real_ok
            for line in real_logs:
                print(line)

    print("SELFTEST: " + ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Patch and verify WEAP.WRLO[8] ReloadCharging flag.")
    ap.add_argument("--config", help="Path to private JSON config")
    ap.add_argument("--build", action="store_true", help="Build patched ESMs from source ESMs")
    ap.add_argument("--verify", action="store_true", help="Verify whole-file byte diff and invariants")
    ap.add_argument("--selftest", action="store_true", help="Run fail/pass self-tests")
    ap.add_argument("--work-dir", help="Scratch directory for --selftest temporary files")
    args = ap.parse_args(argv)

    cfg = None
    if args.config:
        with open(args.config, "r", encoding="utf-8-sig") as fh:
            cfg = json.load(fh)

    if args.selftest:
        return run_selftest(cfg=cfg, work_dir=args.work_dir)

    if not cfg:
        ap.error("--config is required for --build / --verify")

    rc = 0
    if args.build:
        rc = build_from_config(cfg)
        if rc != 0:
            return rc
    if args.verify:
        rc = verify_from_config(cfg)
    if not args.build and not args.verify:
        ap.error("specify at least one of --build, --verify, or --selftest")
    return rc


if __name__ == "__main__":
    sys.exit(main())
