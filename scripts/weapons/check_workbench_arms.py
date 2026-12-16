"""Record-by-record and subrecord-by-subrecord gate for Workbench Single-Variable Arms.

Verifies Arm K (KYWD TNAM=2 only on configured attach-point keywords) and
Arm O (single Default OBTE/OBTF/FULL/OBTS before STOP on one configured WEAP)
strictly against the installed baseline ESM, rejecting any second variable,
stray subrecord, extra record, or FormID shift.

Usage:
  python.exe -I -B check_workbench_arms.py --config <cfg.json> --check-all
  python.exe -I -B check_workbench_arms.py --config <cfg.json> --check-arm k|o --candidate <path>
  python.exe -I -B check_workbench_arms.py --selftest [--config <cfg.json>] [--choice4-esm <path>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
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


def check_arm_k(
    base_data: bytes,
    cand_data: bytes,
    arm_k_cfg: dict[str, Any],
) -> tuple[list[str], dict[str, Any]]:
    """Verify candidate changes ONLY KYWD TNAM=<tnam_value> on the configured KYWDs."""
    errors: list[str] = []
    tnam_value = int(arm_k_cfg.get("tnam_value", 2))
    expected_tnam = struct.pack("<I", tnam_value)
    target_map: dict[int, str | None] = {
        parse_hex_id(item["form_id"]): item.get("edid")
        for item in arm_k_cfg["target_kywds"]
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
    verified_targets = 0
    for key, b_rec in base_by_key.items():
        c_rec = cand_by_key.get(key)
        if c_rec is None:
            continue
        sig, fid = key
        is_target = sig == "KYWD" and fid in target_map
        if not is_target:
            if b_rec.raw_bytes != c_rec.raw_bytes:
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
                f"expected {[t for t, _ in expected_subs]}, got {[t for t, _ in got_subs]}"
            )
            # Flag explicit FULL addition if present
            if any(t == "FULL" for t, _ in got_subs) and not any(t == "FULL" for t, _ in b_rec.subs):
                errors.append(f"KYWD 0x{fid:08X} illegally added FULL subrecord (second variable)")
        else:
            verified_targets += 1
            changed_records.append(f"KYWD 0x{fid:08X}")

    if verified_targets != len(target_map) and not errors:
        errors.append(f"verified {verified_targets}/{len(target_map)} target KYWDs")

    summary = {
        "arm": "K",
        "base_size": len(base_data),
        "cand_size": len(cand_data),
        "base_records": len(base_recs),
        "cand_records": len(cand_recs),
        "verified_target_kywds": verified_targets,
        "expected_target_kywds": len(target_map),
        "other_records_changed": len([x for x in changed_records if not x.startswith("KYWD ")]),
    }
    return errors, summary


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
    arm_k_bytes: bytes,
    arm_o_bytes: bytes,
    arm_k_cfg: dict[str, Any],
    arm_o_cfg: dict[str, Any],
    combined_bad_bytes: bytes,
) -> tuple[bool, list[str]]:
    logs: list[str] = []
    ok_all = True
    first_kw_id = parse_hex_id(arm_k_cfg["target_kywds"][0]["form_id"])
    target_weap_id = parse_hex_id(arm_o_cfg["target_weap_id"])

    # Planted faults on Arm K:
    k_plus_full = _mutate_add_subrecord(arm_k_bytes, b"KYWD", first_kw_id, "FULL", b"Receiver\x00")
    k_plus_weap = _mutate_flip_subrecord_byte(arm_k_bytes, b"WEAP", target_weap_id, "WAIM")

    # Planted faults on Arm O:
    o_plus_kywd = _mutate_add_subrecord(arm_o_bytes, b"KYWD", first_kw_id, "TNAM", struct.pack("<I", 2))
    o_plus_waim = _mutate_flip_subrecord_byte(arm_o_bytes, b"WEAP", target_weap_id, "WAIM")

    cases: list[tuple[str, str, bytes, bool]] = [
        (f"{label}: baseline as Arm K", "K", base_bytes, False),
        (f"{label}: baseline as Arm O", "O", base_bytes, False),
        (f"{label}: combined multi-change as Arm K", "K", combined_bad_bytes, False),
        (f"{label}: combined multi-change as Arm O", "O", combined_bad_bytes, False),
        (f"{label}: Arm K + planted KYWD FULL", "K", k_plus_full, False),
        (f"{label}: Arm K + planted WEAP WAIM edit", "K", k_plus_weap, False),
        (f"{label}: Arm O + planted KYWD TNAM edit", "O", o_plus_kywd, False),
        (f"{label}: Arm O + planted WEAP WAIM edit", "O", o_plus_waim, False),
        (f"{label}: Arm O checked as Arm K (cross-arm)", "K", arm_o_bytes, False),
        (f"{label}: Arm K checked as Arm O (cross-arm)", "O", arm_k_bytes, False),
        (f"{label}: clean Arm K", "K", arm_k_bytes, True),
        (f"{label}: clean Arm O", "O", arm_o_bytes, True),
    ]

    for name, arm, cand, expect_pass in cases:
        if arm == "K":
            errs, _ = check_arm_k(base_bytes, cand, arm_k_cfg)
        else:
            errs, _ = check_arm_o(base_bytes, cand, arm_o_cfg)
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
    # Synthetic combined bad (both Arm K + Arm O + extra ZOOM group)
    syn_both, _ = bwa.build_arm_o(syn_k, syn_cfg["arm_o"])
    syn_zoom = bwa._pack_grup("ZOOM", bwa._pack_rec("ZOOM", 0x01000999, bwa.pack_subrecord("EDID", b"SYN_ZM\x00")))
    syn_combined = syn_both + syn_zoom

    syn_ok, syn_logs = _run_arm_selftest_suite(
        "synthetic", syn_base, syn_k, syn_o, syn_cfg["arm_k"], syn_cfg["arm_o"], syn_combined
    )
    ok_all = ok_all and syn_ok
    print("=== CHECK_WORKBENCH_ARMS SELFTEST: SYNTHETIC ===")
    for line in syn_logs:
        print(line)

    if cfg is not None:
        base_bytes = Path(cfg["source_esm"]).read_bytes()
        k_bytes = Path(cfg["arm_k"]["output_esm"]).read_bytes()
        o_bytes = Path(cfg["arm_o"]["output_esm"]).read_bytes()
        if choice4_esm:
            comb_bytes = Path(choice4_esm).read_bytes()
        else:
            comb_bytes, _ = bwa.build_arm_o(k_bytes, cfg["arm_o"])
        real_ok, real_logs = _run_arm_selftest_suite(
            "real", base_bytes, k_bytes, o_bytes, cfg["arm_k"], cfg["arm_o"], comb_bytes
        )
        ok_all = ok_all and real_ok
        print("=== CHECK_WORKBENCH_ARMS SELFTEST: REAL ===")
        for line in real_logs:
            print(line)

    print("CHECK_WORKBENCH_ARMS SELFTEST: " + ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Single-variable gate for Workbench Arm K and Arm O.")
    ap.add_argument("--config", help="Path to private workbench-arms-config.json")
    ap.add_argument("--check-all", action="store_true", help="Verify both configured Arm K and Arm O")
    ap.add_argument("--check-arm", choices=["k", "o", "K", "O"], help="Verify a single candidate ESM against arm K or O")
    ap.add_argument("--candidate", help="Candidate ESM path for --check-arm")
    ap.add_argument("--selftest", action="store_true", help="Run fail/pass self-tests")
    ap.add_argument("--choice4-esm", help="Optional Choice-4 multi-change ESM to verify FAIL in --selftest")
    args = ap.parse_args(argv)

    cfg = None
    if args.config:
        with open(args.config, "r", encoding="utf-8-sig") as fh:
            cfg = json.load(fh)

    if args.selftest:
        return run_selftest(cfg=cfg, choice4_esm=args.choice4_esm)

    if not cfg:
        ap.error("--config is required unless --selftest is used")

    base_path = Path(cfg["source_esm"])
    base_bytes = base_path.read_bytes()
    exp_sha = cfg.get("expected_source_sha256")
    if exp_sha and sha256_bytes(base_bytes) != exp_sha.upper():
        print(f"FAIL: baseline sha256 {sha256_bytes(base_bytes)} != {exp_sha.upper()}")
        return 1

    if args.check_arm:
        if not args.candidate:
            ap.error("--candidate is required with --check-arm")
        cand_path = Path(args.candidate)
        cand_bytes = cand_path.read_bytes()
        arm = args.check_arm.upper()
        if arm == "K":
            errs, summary = check_arm_k(base_bytes, cand_bytes, cfg["arm_k"])
        else:
            errs, summary = check_arm_o(base_bytes, cand_bytes, cfg["arm_o"])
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
        for arm, sub_cfg in (("K", cfg["arm_k"]), ("O", cfg["arm_o"])):
            cand_path = Path(sub_cfg["output_esm"])
            cand_bytes = cand_path.read_bytes()
            if arm == "K":
                errs, summary = check_arm_k(base_bytes, cand_bytes, sub_cfg)
            else:
                errs, summary = check_arm_o(base_bytes, cand_bytes, sub_cfg)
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

    ap.error("specify --check-all, --check-arm, or --selftest")
    return 2


if __name__ == "__main__":
    sys.exit(main())
