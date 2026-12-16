"""Record-by-record and subrecord-by-subrecord gate for Workbench Single-Variable Arms.

Verifies Arm K (KYWD TNAM=2 only on configured attach-point keywords), Arm O
(single Default OBTE/OBTF/FULL/OBTS before STOP on one configured WEAP), and
Arm M (KYWD TNAM=5 only on configured mod-association keywords) strictly against
the installed baseline ESM, rejecting any second variable, stray subrecord,
extra record, or FormID shift. Also supports verifying `ma_*` keyword `TNAM`
values across reference master ESMs.

Usage:
  python.exe -I -B check_workbench_arms.py --config <cfg.json> --check-all
  python.exe -I -B check_workbench_arms.py --config <cfg.json> --arm k|o|m --candidate <path>
  python.exe -I -B check_workbench_arms.py --check-ma-census <master.esm> [--expected-tnam 5]
  python.exe -I -B check_workbench_arms.py --selftest [--config <cfg.json>] [--choice4-esm <path>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Sibling import for synthetic fixture helpers when run directly or via unittest
_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import build_workbench_arms as bwa

RECORD_HEADER_SIZE = 24
COMPRESSED_FLAG = 0x00040000


@dataclass(frozen=True)
class ParsedRecord:
    sig: str
    form_id: int
    flags: int
    header_tail: bytes  # bytes [8:24] of 24-byte header (flags, form_id, vc1, formver_vc2)
    raw_bytes: bytes
    body: bytes
    subs: tuple[tuple[str, bytes], ...]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def parse_hex_id(value: str | int) -> int:
    return bwa.parse_hex_id(value)


def parse_all_records(data: bytes) -> list[ParsedRecord]:
    """Parse every record in an ESM in file order, validating all GRUP and subrecord bounds."""
    out: list[ParsedRecord] = []
    pos = 0
    n = len(data)
    while pos + RECORD_HEADER_SIZE <= n:
        sig_b = data[pos : pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        if sig_b == b"GRUP":
            if size < RECORD_HEADER_SIZE or pos + size > n:
                raise ValueError(f"Malformed GRUP at offset {pos}: size={size}")
            pos += RECORD_HEADER_SIZE
            continue
        end = pos + RECORD_HEADER_SIZE + size
        if end > n:
            raise ValueError(f"Truncated record {sig_b!r} at offset {pos}: size={size}")
        flags, fid = struct.unpack_from("<II", data, pos + 8)
        body = data[pos + RECORD_HEADER_SIZE : end]
        if flags & COMPRESSED_FLAG:
            subs: tuple[tuple[str, bytes], ...] = ()
        else:
            subs = tuple((t, d) for t, _, _, d in bwa.parse_subrecord_spans(body))
        out.append(
            ParsedRecord(
                sig=sig_b.decode("latin1"),
                form_id=fid,
                flags=flags,
                header_tail=data[pos + 8 : pos + RECORD_HEADER_SIZE],
                raw_bytes=data[pos:end],
                body=body,
                subs=subs,
            )
        )
        pos = end
    if pos != n:
        raise ValueError(f"Trailing {n - pos} bytes at EOF")
    return out


def _check_record_identity(
    base_recs: list[ParsedRecord],
    cand_recs: list[ParsedRecord],
) -> list[str]:
    errors: list[str] = []
    base_keys = [(r.sig, r.form_id) for r in base_recs]
    cand_keys = [(r.sig, r.form_id) for r in cand_recs]
    if len(base_recs) != len(cand_recs):
        added = [k for k in cand_keys if k not in set(base_keys)]
        removed = [k for k in base_keys if k not in set(cand_keys)]
        errors.append(
            f"record count changed: base={len(base_recs)} cand={len(cand_recs)} "
            f"(added={len(added)} e.g. {added[:5]}, removed={len(removed)} e.g. {removed[:5]})"
        )
    if base_keys != cand_keys:
        errors.append("FormID or record sequence shifted vs baseline")
    return errors


def _check_kywd_tnam_arm(
    base_data: bytes,
    cand_data: bytes,
    arm_cfg: dict[str, Any],
    arm_label: str,
    default_tnam: int,
) -> tuple[list[str], dict[str, Any]]:
    """Verify candidate changes ONLY KYWD TNAM=<tnam_value> on the configured KYWDs."""
    errors: list[str] = []
    tnam_value = int(arm_cfg.get("tnam_value", default_tnam))
    expected_tnam = struct.pack("<I", tnam_value)
    target_map: dict[int, str | None] = {
        parse_hex_id(item["form_id"]): item.get("edid")
        for item in arm_cfg["target_kywds"]
    }

    try:
        base_recs = parse_all_records(base_data)
        cand_recs = parse_all_records(cand_data)
    except ValueError as exc:
        return [f"parse error: {exc}"], {}

    errors.extend(_check_record_identity(base_recs, cand_recs))
    base_by_key = {(r.sig, r.form_id): r for r in base_recs}
    cand_by_key = {(r.sig, r.form_id): r for r in cand_recs}

    changed_records: list[str] = []
    non_target_changed = 0
    verified_targets = 0
    for key, b_rec in base_by_key.items():
        c_rec = cand_by_key.get(key)
        if c_rec is None:
            continue
        sig, fid = key
        is_target = sig == "KYWD" and fid in target_map
        if not is_target:
            if b_rec.raw_bytes != c_rec.raw_bytes:
                non_target_changed += 1
                changed_records.append(f"{sig} 0x{fid:08X}")
                errors.append(
                    f"non-target record modified: {sig} 0x{fid:08X} "
                    f"(subrecords base={[t for t, _ in b_rec.subs]} cand={[t for t, _ in c_rec.subs]})"
                )
            continue

        if b_rec.header_tail != c_rec.header_tail:
            errors.append(f"KYWD 0x{fid:08X} header metadata changed")
        expected_subs = list(b_rec.subs) + [("TNAM", expected_tnam)]
        got_subs = list(c_rec.subs)
        if got_subs != expected_subs:
            errors.append(
                f"KYWD 0x{fid:08X} ({target_map[fid] or ''}) subrecords mismatch: "
                f"expected {[t for t, _ in expected_subs]} (TNAM={tnam_value}), got {[t for t, _ in got_subs]}"
            )
            if any(t == "FULL" for t, _ in got_subs) and not any(t == "FULL" for t, _ in b_rec.subs):
                errors.append(f"KYWD 0x{fid:08X} illegally added FULL subrecord (second variable)")
        else:
            verified_targets += 1
            changed_records.append(f"KYWD 0x{fid:08X}")

    if verified_targets != len(target_map) and not errors:
        errors.append(f"verified {verified_targets}/{len(target_map)} target KYWDs")

    summary = {
        "arm": arm_label,
        "tnam_value": tnam_value,
        "base_size": len(base_data),
        "cand_size": len(cand_data),
        "base_records": len(base_recs),
        "cand_records": len(cand_recs),
        "verified_target_kywds": verified_targets,
        "expected_target_kywds": len(target_map),
        "other_records_changed": non_target_changed,
    }
    return errors, summary


def check_arm_k(
    base_data: bytes,
    cand_data: bytes,
    arm_k_cfg: dict[str, Any],
) -> tuple[list[str], dict[str, Any]]:
    """Verify candidate changes ONLY KYWD TNAM=2 (AttachPoint) on the configured KYWDs."""
    return _check_kywd_tnam_arm(base_data, cand_data, arm_k_cfg, arm_label="K", default_tnam=2)


def check_arm_m(
    base_data: bytes,
    cand_data: bytes,
    arm_m_cfg: dict[str, Any],
) -> tuple[list[str], dict[str, Any]]:
    """Verify candidate changes ONLY KYWD TNAM=5 (ModAssociation) on the configured ma_* KYWDs."""
    return _check_kywd_tnam_arm(base_data, cand_data, arm_m_cfg, arm_label="M", default_tnam=5)


def check_ma_keyword_type_census(
    esm_path: str | Path,
    expected_tnam: int = 5,
    prefix: str = "ma_",
) -> dict[str, Any]:
    """Stream top-level GRUP KYWD in a master ESM and count prefix-matched keywords by TNAM value."""
    path = Path(esm_path)
    total_kywd = 0
    matched = 0
    expected_count = 0
    mismatches: list[dict[str, Any]] = []
    prefix_low = prefix.lower()
    with path.open("rb") as fh:
        hdr = fh.read(RECORD_HEADER_SIZE)
        if len(hdr) < RECORD_HEADER_SIZE or hdr[:4] != b"TES4":
            raise ValueError(f"{path}: not a TES4 plugin")
        tes4_sz = struct.unpack_from("<I", hdr, 4)[0]
        fh.seek(RECORD_HEADER_SIZE + tes4_sz)
        while True:
            gh = fh.read(RECORD_HEADER_SIZE)
            if len(gh) < RECORD_HEADER_SIZE:
                break
            sig = gh[:4]
            gsz = struct.unpack_from("<I", gh, 4)[0]
            if sig != b"GRUP":
                fh.seek(gsz, 1)
                continue
            label = gh[8:12]
            gtype = struct.unpack_from("<I", gh, 12)[0]
            payload_sz = gsz - RECORD_HEADER_SIZE
            if gtype == 0 and label == b"KYWD":
                buf = fh.read(payload_sz)
                pos = 0
                while pos + RECORD_HEADER_SIZE <= len(buf):
                    rsig = buf[pos : pos + 4]
                    rsz, rflags, rfid = struct.unpack_from("<III", buf, pos + 4)
                    if rsig == b"GRUP":
                        pos += rsz
                        continue
                    body = buf[pos + RECORD_HEADER_SIZE : pos + RECORD_HEADER_SIZE + rsz]
                    pos += RECORD_HEADER_SIZE + rsz
                    if rsig != b"KYWD":
                        continue
                    total_kywd += 1
                    if rflags & COMPRESSED_FLAG:
                        body = zlib.decompress(body[4:])
                    edid = ""
                    tnam: int | None = None
                    for tag, _s, _e, sub_data in bwa.parse_subrecord_spans(body):
                        if tag == "EDID":
                            edid = sub_data.rstrip(b"\x00").decode("latin1", "replace")
                        elif tag == "TNAM" and len(sub_data) == 4:
                            tnam = struct.unpack("<I", sub_data)[0]
                    if edid.lower().startswith(prefix_low):
                        matched += 1
                        if tnam == expected_tnam:
                            expected_count += 1
                        else:
                            mismatches.append({"form_id": f"0x{rfid:08X}", "edid": edid, "tnam": tnam})
                break
            fh.seek(payload_sz, 1)
    return {
        "esm": str(path),
        "prefix": prefix,
        "expected_tnam": expected_tnam,
        "total_kywd": total_kywd,
        "matched_prefix": matched,
        "expected_tnam_count": expected_count,
        "mismatches": mismatches,
    }


def check_arm_o(
    base_data: bytes,
    cand_data: bytes,
    arm_o_cfg: dict[str, Any],
) -> tuple[list[str], dict[str, Any]]:
    """Verify candidate changes ONLY target WEAP by inserting Default OBTE/OBTF/FULL/OBTS before STOP."""
    errors: list[str] = []
    target_fid = parse_hex_id(arm_o_cfg["target_weap_id"])
    want_edid = arm_o_cfg.get("target_weap_edid")
    template_name = str(arm_o_cfg.get("template_name", "Default"))
    expected_obts = bytes.fromhex(str(arm_o_cfg["obts_hex"]).replace(" ", ""))
    expected_inserted = [
        ("OBTE", struct.pack("<I", 1)),
        ("OBTF", b""),
        ("FULL", template_name.encode("latin1") + b"\x00"),
        ("OBTS", expected_obts),
    ]

    try:
        base_recs = parse_all_records(base_data)
        cand_recs = parse_all_records(cand_data)
    except ValueError as exc:
        return [f"parse error: {exc}"], {}

    errors.extend(_check_record_identity(base_recs, cand_recs))
    base_by_key = {(r.sig, r.form_id): r for r in base_recs}
    cand_by_key = {(r.sig, r.form_id): r for r in cand_recs}

    verified_target = False
    other_changed = 0
    for key, b_rec in base_by_key.items():
        c_rec = cand_by_key.get(key)
        if c_rec is None:
            continue
        sig, fid = key
        is_target = sig == "WEAP" and fid == target_fid
        if not is_target:
            if b_rec.raw_bytes != c_rec.raw_bytes:
                other_changed += 1
                errors.append(
                    f"non-target record modified: {sig} 0x{fid:08X} "
                    f"(subrecords base_len={len(b_rec.subs)} cand_len={len(c_rec.subs)})"
                )
            continue

        if b_rec.header_tail != c_rec.header_tail:
            errors.append(f"WEAP 0x{fid:08X} header metadata changed")
        b_subs = list(b_rec.subs)
        c_subs = list(c_rec.subs)
        stop_indices = [i for i, (t, _) in enumerate(b_subs) if t == "STOP"]
        if len(stop_indices) != 1:
            errors.append(f"WEAP 0x{fid:08X} baseline STOP count={len(stop_indices)} != 1")
            continue
        sidx = stop_indices[0]
        expected_subs = b_subs[:sidx] + expected_inserted + b_subs[sidx:]
        if c_subs != expected_subs:
            errors.append(
                f"WEAP 0x{fid:08X} ({want_edid or ''}) subrecords do not match exact OBTE/OBTF/FULL/OBTS insertion"
            )
            # Report specific differing subrecord tags outside the inserted block
            b_map = {t: d for t, d in b_subs}
            c_map = {t: d for t, d in c_subs if t not in ("OBTE", "OBTF", "OBTS")}
            for tag, b_val in b_map.items():
                if tag == "FULL":
                    continue
                if c_map.get(tag) != b_val:
                    errors.append(f"WEAP 0x{fid:08X} subrecord {tag} was modified")
        else:
            verified_target = True

    if not verified_target and not errors:
        errors.append(f"target WEAP 0x{target_fid:08X} not found in baseline/candidate")

    summary = {
        "arm": "O",
        "base_size": len(base_data),
        "cand_size": len(cand_data),
        "base_records": len(base_recs),
        "cand_records": len(cand_recs),
        "verified_target_weap": verified_target,
        "target_weap_id": f"0x{target_fid:08X}",
        "other_records_changed": other_changed,
    }
    return errors, summary


def _mutate_add_subrecord(esm_bytes: bytes, target_sig: bytes, target_fid: int, tag: str, payload: bytes) -> bytes:
    """Test helper: append a subrecord to one record and update sizes cleanly."""
    added = bwa.pack_subrecord(tag, payload)
    out_chunks: list[bytes] = []
    for sig, start, end in bwa._iter_top_blocks(esm_bytes):
        if sig == b"GRUP" and esm_bytes[start + 8 : start + 12] == target_sig:
            grup_hdr = esm_bytes[start : start + RECORD_HEADER_SIZE]
            rec_chunks: list[bytes] = []
            rpos = start + RECORD_HEADER_SIZE
            while rpos < end:
                rsig = esm_bytes[rpos : rpos + 4]
                rsize = struct.unpack_from("<I", esm_bytes, rpos + 4)[0]
                rec_end = rpos + RECORD_HEADER_SIZE + rsize
                _flags, fid = struct.unpack_from("<II", esm_bytes, rpos + 8)
                if rsig == target_sig and fid == target_fid:
                    rhdr = esm_bytes[rpos : rpos + RECORD_HEADER_SIZE]
                    body = esm_bytes[rpos + RECORD_HEADER_SIZE : rec_end] + added
                    rec_chunks.append(bwa._rewrite_record_size(rhdr, len(body)) + body)
                else:
                    rec_chunks.append(esm_bytes[rpos:rec_end])
                rpos = rec_end
            new_payload = b"".join(rec_chunks)
            out_chunks.append(bwa._rewrite_grup_size(grup_hdr, len(new_payload)) + new_payload)
        else:
            out_chunks.append(esm_bytes[start:end])
    return b"".join(out_chunks)


def _mutate_flip_subrecord_byte(esm_bytes: bytes, target_sig: bytes, target_fid: int, sub_tag: str) -> bytes:
    """Test helper: flip 1 byte inside an existing subrecord of one record."""
    out = bytearray(esm_bytes)
    pos = 0
    n = len(out)
    while pos + RECORD_HEADER_SIZE <= n:
        sig = bytes(out[pos : pos + 4])
        size = struct.unpack_from("<I", out, pos + 4)[0]
        if sig == b"GRUP":
            pos += RECORD_HEADER_SIZE
            continue
        _flags, fid = struct.unpack_from("<II", out, pos + 8)
        if sig == target_sig and fid == target_fid:
            body_off = pos + RECORD_HEADER_SIZE
            body = bytes(out[body_off : body_off + size])
            for t, s_start, _s_end, d in bwa.parse_subrecord_spans(body):
                if t == sub_tag and len(d) > 0:
                    out[body_off + s_start + 6] ^= 0x01
                    return bytes(out)
        pos += RECORD_HEADER_SIZE + size
    raise ValueError(f"Could not find {target_sig!r} 0x{target_fid:08X} subrecord {sub_tag}")


def _run_arm_selftest_suite(
    label: str,
    base_bytes: bytes,
    arm_k_bytes: bytes | None,
    arm_o_bytes: bytes | None,
    arm_m_bytes: bytes | None,
    arm_k_cfg: dict[str, Any] | None,
    arm_o_cfg: dict[str, Any] | None,
    arm_m_cfg: dict[str, Any] | None,
    combined_bad_bytes: bytes,
) -> tuple[bool, list[str]]:
    logs: list[str] = []
    ok_all = True
    cases: list[tuple[str, str, bytes, bool]] = []

    if arm_k_bytes is not None and arm_k_cfg is not None:
        first_ap_id = parse_hex_id(arm_k_cfg["target_kywds"][0]["form_id"])
        k_plus_full = _mutate_add_subrecord(arm_k_bytes, b"KYWD", first_ap_id, "FULL", b"Receiver\x00")
        cases.extend([
            (f"{label}: baseline as Arm K", "K", base_bytes, False),
            (f"{label}: combined multi-change as Arm K", "K", combined_bad_bytes, False),
            (f"{label}: Arm K + planted KYWD FULL", "K", k_plus_full, False),
            (f"{label}: clean Arm K", "K", arm_k_bytes, True),
        ])
        if arm_o_cfg is not None:
            target_weap_id = parse_hex_id(arm_o_cfg["target_weap_id"])
            k_plus_weap = _mutate_flip_subrecord_byte(arm_k_bytes, b"WEAP", target_weap_id, "WAIM")
            cases.append((f"{label}: Arm K + planted WEAP WAIM edit", "K", k_plus_weap, False))
        if arm_o_bytes is not None:
            cases.append((f"{label}: Arm O checked as Arm K (cross-arm)", "K", arm_o_bytes, False))
        if arm_m_bytes is not None:
            cases.append((f"{label}: Arm M checked as Arm K (cross-arm)", "K", arm_m_bytes, False))

    if arm_o_bytes is not None and arm_o_cfg is not None:
        target_weap_id = parse_hex_id(arm_o_cfg["target_weap_id"])
        o_plus_waim = _mutate_flip_subrecord_byte(arm_o_bytes, b"WEAP", target_weap_id, "WAIM")
        cases.extend([
            (f"{label}: baseline as Arm O", "O", base_bytes, False),
            (f"{label}: combined multi-change as Arm O", "O", combined_bad_bytes, False),
            (f"{label}: Arm O + planted WEAP WAIM edit", "O", o_plus_waim, False),
            (f"{label}: clean Arm O", "O", arm_o_bytes, True),
        ])
        if arm_k_cfg is not None:
            first_ap_id = parse_hex_id(arm_k_cfg["target_kywds"][0]["form_id"])
            o_plus_kywd = _mutate_add_subrecord(arm_o_bytes, b"KYWD", first_ap_id, "TNAM", struct.pack("<I", 2))
            cases.append((f"{label}: Arm O + planted KYWD TNAM edit", "O", o_plus_kywd, False))
        if arm_k_bytes is not None:
            cases.append((f"{label}: Arm K checked as Arm O (cross-arm)", "O", arm_k_bytes, False))
        if arm_m_bytes is not None:
            cases.append((f"{label}: Arm M checked as Arm O (cross-arm)", "O", arm_m_bytes, False))

    if arm_m_bytes is not None and arm_m_cfg is not None:
        first_ma_id = parse_hex_id(arm_m_cfg["target_kywds"][0]["form_id"])
        m_plus_full = _mutate_add_subrecord(arm_m_bytes, b"KYWD", first_ma_id, "FULL", b"ModAssoc\x00")
        m_wrong_tnam = _mutate_flip_subrecord_byte(arm_m_bytes, b"KYWD", first_ma_id, "TNAM")
        cases.extend([
            (f"{label}: baseline as Arm M", "M", base_bytes, False),
            (f"{label}: combined multi-change as Arm M", "M", combined_bad_bytes, False),
            (f"{label}: Arm M + planted KYWD FULL", "M", m_plus_full, False),
            (f"{label}: Arm M + wrong TNAM value", "M", m_wrong_tnam, False),
            (f"{label}: clean Arm M", "M", arm_m_bytes, True),
        ])
        if arm_k_cfg is not None:
            first_ap_id = parse_hex_id(arm_k_cfg["target_kywds"][0]["form_id"])
            m_plus_ap = _mutate_add_subrecord(arm_m_bytes, b"KYWD", first_ap_id, "TNAM", struct.pack("<I", 2))
            cases.append((f"{label}: Arm M + planted ap_* KYWD TNAM edit", "M", m_plus_ap, False))
        if arm_o_cfg is not None:
            target_weap_id = parse_hex_id(arm_o_cfg["target_weap_id"])
            m_plus_weap = _mutate_flip_subrecord_byte(arm_m_bytes, b"WEAP", target_weap_id, "WAIM")
            cases.append((f"{label}: Arm M + planted WEAP WAIM edit", "M", m_plus_weap, False))
        if arm_k_bytes is not None:
            cases.append((f"{label}: Arm K checked as Arm M (cross-arm)", "M", arm_k_bytes, False))
        if arm_o_bytes is not None:
            cases.append((f"{label}: Arm O checked as Arm M (cross-arm)", "M", arm_o_bytes, False))

    for name, arm, cand, expect_pass in cases:
        if arm == "K":
            assert arm_k_cfg is not None
            errs, _ = check_arm_k(base_bytes, cand, arm_k_cfg)
        elif arm == "O":
            assert arm_o_cfg is not None
            errs, _ = check_arm_o(base_bytes, cand, arm_o_cfg)
        else:
            assert arm_m_cfg is not None
            errs, _ = check_arm_m(base_bytes, cand, arm_m_cfg)
        got_pass = len(errs) == 0
        matched = got_pass == expect_pass
        ok_all = ok_all and matched
        exp_str = "PASS(rc=0)" if expect_pass else "FAIL(rc=1)"
        got_str = "PASS(rc=0)" if got_pass else "FAIL(rc=1)"
        preview = errs[0] if errs else "0 errors"
        logs.append(f"  [{'OK' if matched else 'MISMATCH'}] {name} | expected={exp_str} got={got_str} | {preview}")
    return ok_all, logs


def run_selftest(cfg: dict[str, Any] | None = None, choice4_esm: str | None = None) -> int:
    ok_all = True
    syn_base, syn_cfg = bwa.make_synthetic_workbench_esm()
    syn_k, _ = bwa.build_arm_k(syn_base, syn_cfg["arm_k"])
    syn_o, _ = bwa.build_arm_o(syn_base, syn_cfg["arm_o"])
    syn_m, _ = bwa.build_arm_m(syn_base, syn_cfg["arm_m"])
    # Synthetic combined bad (Arm K + Arm O + Arm M + extra ZOOM group)
    syn_ko, _ = bwa.build_arm_o(syn_k, syn_cfg["arm_o"])
    syn_kom, _ = bwa.build_arm_m(syn_ko, syn_cfg["arm_m"])
    syn_zoom = bwa._pack_grup("ZOOM", bwa._pack_rec("ZOOM", 0x01000999, bwa.pack_subrecord("EDID", b"SYN_ZM\x00")))
    syn_combined = syn_kom + syn_zoom

    syn_ok, syn_logs = _run_arm_selftest_suite(
        "synthetic",
        syn_base,
        syn_k,
        syn_o,
        syn_m,
        syn_cfg["arm_k"],
        syn_cfg["arm_o"],
        syn_cfg["arm_m"],
        syn_combined,
    )
    ok_all = ok_all and syn_ok
    print("=== CHECK_WORKBENCH_ARMS SELFTEST: SYNTHETIC ===")
    for line in syn_logs:
        print(line)

    if cfg is not None:
        base_bytes = Path(cfg["source_esm"]).read_bytes()
        k_cfg = cfg.get("arm_k")
        o_cfg = cfg.get("arm_o")
        m_cfg = cfg.get("arm_m")
        k_bytes = Path(k_cfg["output_esm"]).read_bytes() if k_cfg and Path(k_cfg["output_esm"]).is_file() else None
        o_bytes = Path(o_cfg["output_esm"]).read_bytes() if o_cfg and Path(o_cfg["output_esm"]).is_file() else None
        m_bytes = Path(m_cfg["output_esm"]).read_bytes() if m_cfg and Path(m_cfg["output_esm"]).is_file() else None
        if choice4_esm:
            comb_bytes = Path(choice4_esm).read_bytes()
        elif k_bytes is not None and o_cfg is not None:
            comb_bytes, _ = bwa.build_arm_o(k_bytes, o_cfg)
        elif m_bytes is not None and k_cfg is not None:
            comb_bytes, _ = bwa.build_arm_k(m_bytes, k_cfg)
        else:
            comb_bytes = base_bytes
        real_ok, real_logs = _run_arm_selftest_suite(
            "real", base_bytes, k_bytes, o_bytes, m_bytes, k_cfg, o_cfg, m_cfg, comb_bytes
        )
        ok_all = ok_all and real_ok
        print("=== CHECK_WORKBENCH_ARMS SELFTEST: REAL ===")
        for line in real_logs:
            print(line)

    print("CHECK_WORKBENCH_ARMS SELFTEST: " + ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Single-variable gate for Workbench Arm K, Arm O, and Arm M.")
    ap.add_argument("--config", help="Path to private workbench-arms-config.json")
    ap.add_argument("--check-all", action="store_true", help="Verify all configured arms (K, O, M)")
    ap.add_argument(
        "--check-arm",
        "--arm",
        dest="check_arm",
        choices=["k", "o", "m", "K", "O", "M"],
        help="Verify a single candidate ESM against arm K, O, or M",
    )
    ap.add_argument("--candidate", help="Candidate ESM path for --check-arm/--arm")
    ap.add_argument("--check-ma-census", help="Verify all prefix-matched KYWD records in a master ESM have expected TNAM")
    ap.add_argument("--expected-tnam", type=int, default=5, help="Expected TNAM u32 value for --check-ma-census (default 5)")
    ap.add_argument("--prefix", default="ma_", help="EDID prefix for --check-ma-census (default ma_)")
    ap.add_argument("--selftest", action="store_true", help="Run fail/pass self-tests")
    ap.add_argument("--choice4-esm", help="Optional multi-change ESM to verify FAIL in --selftest")
    args = ap.parse_args(argv)

    if args.check_ma_census:
        res = check_ma_keyword_type_census(args.check_ma_census, expected_tnam=args.expected_tnam, prefix=args.prefix)
        print(
            f"MA CENSUS: esm={res['esm']} prefix={res['prefix']} "
            f"matched={res['matched_prefix']} tnam_{res['expected_tnam']}={res['expected_tnam_count']} "
            f"mismatches={len(res['mismatches'])} total_kywd={res['total_kywd']}"
        )
        if res["mismatches"]:
            for m in res["mismatches"][:20]:
                print(f"  MISMATCH: {m}")
            return 1
        return 0 if res["matched_prefix"] > 0 else 1

    cfg = None
    if args.config:
        with open(args.config, "r", encoding="utf-8-sig") as fh:
            cfg = json.load(fh)

    if args.selftest:
        return run_selftest(cfg=cfg, choice4_esm=args.choice4_esm)

    if not cfg:
        ap.error("--config is required unless --selftest or --check-ma-census is used")

    base_path = Path(cfg["source_esm"])
    base_bytes = base_path.read_bytes()
    exp_sha = cfg.get("expected_source_sha256")
    if exp_sha and sha256_bytes(base_bytes) != exp_sha.upper():
        print(f"FAIL: baseline sha256 {sha256_bytes(base_bytes)} != {exp_sha.upper()}")
        return 1

    if args.check_arm:
        if not args.candidate:
            ap.error("--candidate is required with --check-arm/--arm")
        cand_path = Path(args.candidate)
        cand_bytes = cand_path.read_bytes()
        arm = args.check_arm.upper()
        if arm == "K":
            errs, summary = check_arm_k(base_bytes, cand_bytes, cfg["arm_k"])
        elif arm == "O":
            errs, summary = check_arm_o(base_bytes, cand_bytes, cfg["arm_o"])
        else:
            errs, summary = check_arm_m(base_bytes, cand_bytes, cfg["arm_m"])
        print(f"=== CHECK ARM {arm}: {cand_path} (sha256={sha256_bytes(cand_bytes)}, size={len(cand_bytes)}) ===")
        print(f"  summary: {json.dumps(summary)}")
        if errs:
            for e in errs[:25]:
                print(f"  FAIL: {e}")
            if len(errs) > 25:
                print(f"  ... ({len(errs) - 25} more errors)")
            print(f"ARM {arm} GATE: FAIL (errors={len(errs)})")
            return 1
        print(f"ARM {arm} GATE: PASS")
        return 0

    if args.check_all:
        any_fail = False
        arm_entries = [
            (arm, cfg[key])
            for arm, key in (("K", "arm_k"), ("O", "arm_o"), ("M", "arm_m"))
            if key in cfg
        ]
        if not arm_entries:
            print("FAIL: no arms configured in JSON")
            return 1
        for arm, sub_cfg in arm_entries:
            cand_path = Path(sub_cfg["output_esm"])
            cand_bytes = cand_path.read_bytes()
            if arm == "K":
                errs, summary = check_arm_k(base_bytes, cand_bytes, sub_cfg)
            elif arm == "O":
                errs, summary = check_arm_o(base_bytes, cand_bytes, sub_cfg)
            else:
                errs, summary = check_arm_m(base_bytes, cand_bytes, sub_cfg)
            print(f"=== CHECK ARM {arm}: {cand_path} (sha256={sha256_bytes(cand_bytes)}, size={len(cand_bytes)}) ===")
            print(f"  summary: {json.dumps(summary)}")
            if errs:
                any_fail = True
                for e in errs[:25]:
                    print(f"  FAIL: {e}")
            else:
                print(f"  ARM {arm} GATE: PASS")
        print("OVERALL WORKBENCH ARMS GATE: " + ("FAIL" if any_fail else "PASS"))
        return 1 if any_fail else 0

    ap.error("specify --check-all, --check-arm/--arm, --check-ma-census, or --selftest")
    return 2


if __name__ == "__main__":
    sys.exit(main())
