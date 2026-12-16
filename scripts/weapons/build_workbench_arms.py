"""Build single-variable workbench diagnostic ESMs (Arm K, Arm O, and Arm M).

Data-driven, binary-surgical ESM builder. Zero game-specific FormIDs or local
paths are hardcoded; all paths and target definitions come from `--config <json>`.

- Arm K: appends ONLY `TNAM` (u32 attach-point type, default 2) to configured
  `KYWD` records in `GRUP KYWD`. Zero `FULL` additions, zero `WEAP` changes,
  zero added records, zero FormID shifts.
- Arm O: inserts ONLY a single `Default` ObjectTemplate (`OBTE`, `OBTF`, `FULL`,
  `OBTS`) immediately before `STOP` on one configured `WEAP` record in
  `GRUP WEAP`. Zero `KYWD` changes, zero other `WEAP` changes, zero added
  records, zero FormID shifts.
- Arm M: appends ONLY `TNAM` (u32 mod-association type, default 5) to configured
  mod-association `KYWD` records in `GRUP KYWD`. Zero `FULL` additions, zero
  attach-point `KYWD` changes, zero `WEAP` changes, zero added records, zero
  FormID shifts.

Usage:
  python.exe -I -B build_workbench_arms.py --config <cfg.json> [--arm K|O|M|all]
  python.exe -I -B build_workbench_arms.py --selftest [--work-dir <dir>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any

RECORD_HEADER_SIZE = 24
COMPRESSED_FLAG = 0x00040000


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def parse_hex_id(value: str | int) -> int:
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text.lower().startswith("0x"):
        text = text[2:]
    return int(text, 16)


def pack_subrecord(tag: str, payload: bytes) -> bytes:
    if len(tag) != 4:
        raise ValueError(f"Subrecord tag must be 4 bytes: {tag!r}")
    if len(payload) > 0xFFFF:
        return (
            b"XXXX"
            + struct.pack("<HI", 4, len(payload))
            + tag.encode("latin1")
            + struct.pack("<H", 0)
            + payload
        )
    return tag.encode("latin1") + struct.pack("<H", len(payload)) + payload


def parse_subrecord_spans(body: bytes) -> list[tuple[str, int, int, bytes]]:
    """Return list of (tag, raw_start_offset, raw_end_offset, data_bytes)."""
    out: list[tuple[str, int, int, bytes]] = []
    pos = 0
    n = len(body)
    big_size: int | None = None
    xxxx_start: int | None = None
    while pos + 6 <= n:
        hdr_start = pos
        tag = body[pos : pos + 4].decode("latin1")
        size = struct.unpack_from("<H", body, pos + 4)[0]
        pos += 6
        if tag == "XXXX":
            if size != 4 or pos + size > n:
                raise ValueError(f"Malformed XXXX subrecord at body offset {hdr_start}")
            big_size = struct.unpack_from("<I", body, pos)[0]
            xxxx_start = hdr_start
            pos += size
            continue
        raw_start = xxxx_start if xxxx_start is not None else hdr_start
        if big_size is not None:
            size = big_size
            big_size = None
            xxxx_start = None
        if pos + size > n:
            raise ValueError(f"Truncated subrecord {tag} at body offset {hdr_start}")
        data = body[pos : pos + size]
        pos += size
        out.append((tag, raw_start, pos, data))
    if pos != n:
        raise ValueError(f"Trailing {n - pos} bytes in record body")
    return out


def _iter_top_blocks(data: bytes) -> list[tuple[bytes, int, int]]:
    """Split an ESM into top-level blocks: (sig_or_GRUP, start, end)."""
    blocks: list[tuple[bytes, int, int]] = []
    pos = 0
    n = len(data)
    while pos + RECORD_HEADER_SIZE <= n:
        sig = data[pos : pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        if sig == b"GRUP":
            if size < RECORD_HEADER_SIZE or pos + size > n:
                raise ValueError(f"Malformed top-level GRUP at offset {pos}: size={size}")
            end = pos + size
        else:
            end = pos + RECORD_HEADER_SIZE + size
            if end > n:
                raise ValueError(f"Truncated top-level record {sig!r} at offset {pos}: size={size}")
        blocks.append((sig, pos, end))
        pos = end
    if pos != n:
        raise ValueError(f"Trailing {n - pos} bytes at EOF")
    return blocks


def _rewrite_record_size(header24: bytes, new_body_size: int) -> bytes:
    return header24[:4] + struct.pack("<I", new_body_size) + header24[8:]


def _rewrite_grup_size(header24: bytes, new_payload_size: int) -> bytes:
    return header24[:4] + struct.pack("<I", RECORD_HEADER_SIZE + new_payload_size) + header24[8:]


def _build_kywd_tnam_arm(
    src_data: bytes,
    arm_cfg: dict[str, Any],
    default_tnam: int,
) -> tuple[bytes, list[dict[str, Any]]]:
    """Append ONLY TNAM=<tnam_value> to configured KYWD records inside GRUP KYWD."""
    tnam_value = int(arm_cfg.get("tnam_value", default_tnam))
    tnam_sub = pack_subrecord("TNAM", struct.pack("<I", tnam_value))
    want_by_id: dict[int, str | None] = {
        parse_hex_id(item["form_id"]): item.get("edid")
        for item in arm_cfg["target_kywds"]
    }
    patched: dict[int, dict[str, Any]] = {}
    out_chunks: list[bytes] = []

    for sig, start, end in _iter_top_blocks(src_data):
        if sig == b"GRUP":
            label = src_data[start + 8 : start + 12]
            gtype = struct.unpack_from("<I", src_data, start + 12)[0]
            if gtype == 0 and label == b"KYWD":
                grup_hdr = src_data[start : start + RECORD_HEADER_SIZE]
                rec_chunks: list[bytes] = []
                rpos = start + RECORD_HEADER_SIZE
                while rpos < end:
                    rsig = src_data[rpos : rpos + 4]
                    rsize = struct.unpack_from("<I", src_data, rpos + 4)[0]
                    if rsig == b"GRUP":
                        rec_chunks.append(src_data[rpos : rpos + rsize])
                        rpos += rsize
                        continue
                    rec_end = rpos + RECORD_HEADER_SIZE + rsize
                    rflags, fid = struct.unpack_from("<II", src_data, rpos + 8)
                    if rsig == b"KYWD" and fid in want_by_id:
                        if rflags & COMPRESSED_FLAG:
                            raise ValueError(f"KYWD 0x{fid:08X} is compressed (unsupported)")
                        rhdr = src_data[rpos : rpos + RECORD_HEADER_SIZE]
                        body = src_data[rpos + RECORD_HEADER_SIZE : rec_end]
                        subs = parse_subrecord_spans(body)
                        edid_sub = next((d for t, _, _, d in subs if t == "EDID"), None)
                        edid = edid_sub.rstrip(b"\x00").decode("latin1") if edid_sub else ""
                        want_edid = want_by_id[fid]
                        if want_edid and edid != want_edid:
                            raise ValueError(f"KYWD 0x{fid:08X} EDID '{edid}' != expected '{want_edid}'")
                        if any(t == "TNAM" for t, _, _, _ in subs):
                            raise ValueError(f"KYWD 0x{fid:08X} ({edid}) already contains TNAM")
                        if any(t == "FULL" for t, _, _, _ in subs):
                            raise ValueError(f"KYWD 0x{fid:08X} ({edid}) unexpectedly contains FULL in baseline")
                        new_body = body + tnam_sub
                        rec_chunks.append(_rewrite_record_size(rhdr, len(new_body)) + new_body)
                        patched[fid] = {
                            "form_id": f"0x{fid:08X}",
                            "edid": edid,
                            "old_body_size": len(body),
                            "new_body_size": len(new_body),
                            "tnam_value": tnam_value,
                        }
                    else:
                        rec_chunks.append(src_data[rpos:rec_end])
                    rpos = rec_end
                new_payload = b"".join(rec_chunks)
                out_chunks.append(_rewrite_grup_size(grup_hdr, len(new_payload)) + new_payload)
                continue
        out_chunks.append(src_data[start:end])

    missing = [fid for fid in want_by_id if fid not in patched]
    if missing:
        raise ValueError("Missing target KYWD(s): " + ", ".join(f"0x{fid:08X}" for fid in missing))
    ordered_report = [patched[parse_hex_id(item["form_id"])] for item in arm_cfg["target_kywds"]]
    return b"".join(out_chunks), ordered_report


def build_arm_k(src_data: bytes, arm_k_cfg: dict[str, Any]) -> tuple[bytes, list[dict[str, Any]]]:
    """Append ONLY TNAM=<tnam_value> (default 2, AttachPoint) to configured KYWD records."""
    return _build_kywd_tnam_arm(src_data, arm_k_cfg, default_tnam=2)


def build_arm_m(src_data: bytes, arm_m_cfg: dict[str, Any]) -> tuple[bytes, list[dict[str, Any]]]:
    """Append ONLY TNAM=<tnam_value> (default 5, ModAssociation) to configured KYWD records."""
    return _build_kywd_tnam_arm(src_data, arm_m_cfg, default_tnam=5)


def build_arm_o(src_data: bytes, arm_o_cfg: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    """Insert ONLY Default OBTE/OBTF/FULL/OBTS immediately before STOP on target WEAP."""
    target_fid = parse_hex_id(arm_o_cfg["target_weap_id"])
    want_edid = arm_o_cfg.get("target_weap_edid")
    template_name = str(arm_o_cfg.get("template_name", "Default"))
    obts_bytes = bytes.fromhex(str(arm_o_cfg["obts_hex"]).replace(" ", ""))

    inserted = (
        pack_subrecord("OBTE", struct.pack("<I", 1))
        + pack_subrecord("OBTF", b"")
        + pack_subrecord("FULL", template_name.encode("latin1") + b"\x00")
        + pack_subrecord("OBTS", obts_bytes)
    )

    found_report: dict[str, Any] | None = None
    out_chunks: list[bytes] = []

    for sig, start, end in _iter_top_blocks(src_data):
        if sig == b"GRUP":
            label = src_data[start + 8 : start + 12]
            gtype = struct.unpack_from("<I", src_data, start + 12)[0]
            if gtype == 0 and label == b"WEAP":
                grup_hdr = src_data[start : start + RECORD_HEADER_SIZE]
                rec_chunks: list[bytes] = []
                rpos = start + RECORD_HEADER_SIZE
                while rpos < end:
                    rsig = src_data[rpos : rpos + 4]
                    rsize = struct.unpack_from("<I", src_data, rpos + 4)[0]
                    if rsig == b"GRUP":
                        rec_chunks.append(src_data[rpos : rpos + rsize])
                        rpos += rsize
                        continue
                    rec_end = rpos + RECORD_HEADER_SIZE + rsize
                    rflags, fid = struct.unpack_from("<II", src_data, rpos + 8)
                    if rsig == b"WEAP" and fid == target_fid:
                        if rflags & COMPRESSED_FLAG:
                            raise ValueError(f"WEAP 0x{fid:08X} is compressed (unsupported)")
                        rhdr = src_data[rpos : rpos + RECORD_HEADER_SIZE]
                        body = src_data[rpos + RECORD_HEADER_SIZE : rec_end]
                        subs = parse_subrecord_spans(body)
                        edid_sub = next((d for t, _, _, d in subs if t == "EDID"), None)
                        edid = edid_sub.rstrip(b"\x00").decode("latin1") if edid_sub else ""
                        if want_edid and edid != want_edid:
                            raise ValueError(f"WEAP 0x{fid:08X} EDID '{edid}' != expected '{want_edid}'")
                        for forbidden in ("OBTE", "OBTF", "OBTS"):
                            if any(t == forbidden for t, _, _, _ in subs):
                                raise ValueError(f"WEAP 0x{fid:08X} ({edid}) already has {forbidden}")
                        stop_matches = [s for s in subs if s[0] == "STOP"]
                        if len(stop_matches) != 1:
                            raise ValueError(
                                f"WEAP 0x{fid:08X} ({edid}) expected 1 STOP subrecord, found {len(stop_matches)}"
                            )
                        stop_off = stop_matches[0][1]
                        new_body = body[:stop_off] + inserted + body[stop_off:]
                        rec_chunks.append(_rewrite_record_size(rhdr, len(new_body)) + new_body)
                        found_report = {
                            "form_id": f"0x{fid:08X}",
                            "edid": edid,
                            "old_body_size": len(body),
                            "new_body_size": len(new_body),
                            "bytes_added": len(inserted),
                            "insert_body_offset": stop_off,
                            "obts_hex": obts_bytes.hex(),
                        }
                    else:
                        rec_chunks.append(src_data[rpos:rec_end])
                    rpos = rec_end
                new_payload = b"".join(rec_chunks)
                out_chunks.append(_rewrite_grup_size(grup_hdr, len(new_payload)) + new_payload)
                continue
        out_chunks.append(src_data[start:end])

    if found_report is None:
        raise ValueError(f"Missing target WEAP 0x{target_fid:08X} in GRUP WEAP")
    return b"".join(out_chunks), found_report


def build_from_config(cfg: dict[str, Any], arm: str | None = None) -> int:
    src_path = Path(cfg["source_esm"])
    src_data = src_path.read_bytes()
    exp_sha = cfg.get("expected_source_sha256")
    if exp_sha and sha256_bytes(src_data) != exp_sha.upper():
        print(
            f"BUILD FAIL: source sha256 {sha256_bytes(src_data)} != expected {exp_sha.upper()}",
            file=sys.stderr,
        )
        return 1

    want = arm.upper() if arm else "ALL"
    if want == "ALL":
        selected = [a for a, key in (("K", "arm_k"), ("O", "arm_o"), ("M", "arm_m")) if key in cfg]
    else:
        selected = [want]
    if not selected:
        print("BUILD FAIL: no arm sections configured in JSON", file=sys.stderr)
        return 1

    for code in selected:
        if code == "K":
            if "arm_k" not in cfg:
                print("BUILD FAIL: config missing 'arm_k' section", file=sys.stderr)
                return 1
            arm_k_bytes, k_report = build_arm_k(src_data, cfg["arm_k"])
            arm_k_out = Path(cfg["arm_k"]["output_esm"])
            arm_k_out.parent.mkdir(parents=True, exist_ok=True)
            arm_k_out.write_bytes(arm_k_bytes)
            print(
                f"BUILT ARM K: {arm_k_out} size={len(arm_k_bytes)} (delta=+{len(arm_k_bytes) - len(src_data)}) "
                f"sha256={sha256_bytes(arm_k_bytes)} kywds_patched={len(k_report)}"
            )
        elif code == "O":
            if "arm_o" not in cfg:
                print("BUILD FAIL: config missing 'arm_o' section", file=sys.stderr)
                return 1
            arm_o_bytes, o_report = build_arm_o(src_data, cfg["arm_o"])
            arm_o_out = Path(cfg["arm_o"]["output_esm"])
            arm_o_out.parent.mkdir(parents=True, exist_ok=True)
            arm_o_out.write_bytes(arm_o_bytes)
            print(
                f"BUILT ARM O: {arm_o_out} size={len(arm_o_bytes)} (delta=+{len(arm_o_bytes) - len(src_data)}) "
                f"sha256={sha256_bytes(arm_o_bytes)} weap={o_report['form_id']} ({o_report['edid']})"
            )
        elif code == "M":
            if "arm_m" not in cfg:
                print("BUILD FAIL: config missing 'arm_m' section", file=sys.stderr)
                return 1
            arm_m_bytes, m_report = build_arm_m(src_data, cfg["arm_m"])
            arm_m_out = Path(cfg["arm_m"]["output_esm"])
            arm_m_out.parent.mkdir(parents=True, exist_ok=True)
            arm_m_out.write_bytes(arm_m_bytes)
            print(
                f"BUILT ARM M: {arm_m_out} size={len(arm_m_bytes)} (delta=+{len(arm_m_bytes) - len(src_data)}) "
                f"sha256={sha256_bytes(arm_m_bytes)} kywds_patched={len(m_report)}"
            )
        else:
            print(f"BUILD FAIL: unknown arm '{code}'", file=sys.stderr)
            return 1
    return 0


def _pack_rec(sig: str, form_id: int, body: bytes, flags: int = 0) -> bytes:
    return sig.encode("latin1") + struct.pack("<IIIII", len(body), flags, form_id, 0, 581) + body


def _pack_grup(label: str, payload: bytes, gtype: int = 0) -> bytes:
    return (
        b"GRUP"
        + struct.pack("<I", RECORD_HEADER_SIZE + len(payload))
        + label.encode("latin1")
        + struct.pack("<III", gtype, 0, 0)
        + payload
    )


def make_synthetic_workbench_esm() -> tuple[bytes, dict[str, Any]]:
    """Build an in-memory synthetic ESM fixture with attach-point + mod-association KYWDs and moddable WEAPs."""
    tes4_body = pack_subrecord("HEDR", struct.pack("<fII", 0.96, 7, 0x920)) + pack_subrecord("CNAM", b"syn\x00")
    tes4 = _pack_rec("TES4", 0, tes4_body, flags=1)

    kw_ma1 = _pack_rec("KYWD", 0x01000900, pack_subrecord("EDID", b"SYN_ma_Rifle\x00"))
    kw_ap1 = _pack_rec("KYWD", 0x01000901, pack_subrecord("EDID", b"SYN_ap_Receiver\x00"))
    kw_ap2 = _pack_rec("KYWD", 0x01000902, pack_subrecord("EDID", b"SYN_ap_Barrel\x00"))
    kw_ma2 = _pack_rec("KYWD", 0x01000903, pack_subrecord("EDID", b"SYN_ma_Pistol\x00"))
    grup_kw = _pack_grup("KYWD", kw_ma1 + kw_ap1 + kw_ap2 + kw_ma2)

    w1_body = (
        pack_subrecord("EDID", b"SYN_WE_TargetRifle\x00")
        + pack_subrecord("FULL", b"Synth Rifle\x00")
        + pack_subrecord("APPR", struct.pack("<I", 0x01000901))
        + pack_subrecord("STOP", b"")
        + pack_subrecord("WAIM", b"\x00" * 35)
    )
    w2_body = (
        pack_subrecord("EDID", b"SYN_WE_OtherPistol\x00")
        + pack_subrecord("FULL", b"Synth Pistol\x00")
        + pack_subrecord("APPR", struct.pack("<I", 0x01000902))
        + pack_subrecord("STOP", b"")
        + pack_subrecord("WAIM", b"\x00" * 35)
    )
    w1 = _pack_rec("WEAP", 0x01000910, w1_body, flags=0x40000000)
    w2 = _pack_rec("WEAP", 0x01000911, w2_body, flags=0x40000000)
    grup_weap = _pack_grup("WEAP", w1 + w2)

    omod = _pack_rec("OMOD", 0x01000920, pack_subrecord("EDID", b"SYN_mod_DefaultCap\x00"))
    grup_omod = _pack_grup("OMOD", omod)

    syn_bytes = tes4 + grup_kw + grup_weap + grup_omod
    obts_payload = (
        struct.pack("<IIIHB", 1, 0, 0, 0xFFFF, 1)
        + b"\x00\x00\x00"
        + struct.pack("<I", 0x01000920)
        + b"\x00\x00\x01"
    )
    syn_cfg = {
        "arm_k": {
            "tnam_value": 2,
            "target_kywds": [
                {"form_id": "0x01000901", "edid": "SYN_ap_Receiver"},
                {"form_id": "0x01000902", "edid": "SYN_ap_Barrel"},
            ],
        },
        "arm_o": {
            "target_weap_id": "0x01000910",
            "target_weap_edid": "SYN_WE_TargetRifle",
            "template_name": "Default",
            "obts_hex": obts_payload.hex(),
            "default_omod_id": "0x01000920",
        },
        "arm_m": {
            "tnam_value": 5,
            "target_kywds": [
                {"form_id": "0x01000900", "edid": "SYN_ma_Rifle"},
                {"form_id": "0x01000903", "edid": "SYN_ma_Pistol"},
            ],
        },
    }
    return syn_bytes, syn_cfg


def run_selftest(work_dir: str | None = None) -> int:
    syn_bytes, syn_cfg = make_synthetic_workbench_esm()
    parent = work_dir or tempfile.gettempdir()
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="wb_arms_build_selftest_", dir=parent) as td:
        src_p = Path(td) / "base.esm"
        k_p = Path(td) / "arm_k.esm"
        o_p = Path(td) / "arm_o.esm"
        m_p = Path(td) / "arm_m.esm"
        src_p.write_bytes(syn_bytes)
        cfg = {
            "source_esm": str(src_p),
            "expected_source_sha256": sha256_bytes(syn_bytes),
            "arm_k": {**syn_cfg["arm_k"], "output_esm": str(k_p)},
            "arm_o": {**syn_cfg["arm_o"], "output_esm": str(o_p)},
            "arm_m": {**syn_cfg["arm_m"], "output_esm": str(m_p)},
        }
        rc = build_from_config(cfg)
        if rc != 0:
            print("SELFTEST FAIL: build_from_config returned", rc)
            return 1
        if len(k_p.read_bytes()) != len(syn_bytes) + 20:
            print("SELFTEST FAIL: Arm K size delta unexpected")
            return 1
        if len(o_p.read_bytes()) != len(syn_bytes) + 61:
            print("SELFTEST FAIL: Arm O size delta unexpected")
            return 1
        if len(m_p.read_bytes()) != len(syn_bytes) + 20:
            print("SELFTEST FAIL: Arm M size delta unexpected")
            return 1
        # Determinism check
        k2, _ = build_arm_k(syn_bytes, cfg["arm_k"])
        o2, _ = build_arm_o(syn_bytes, cfg["arm_o"])
        m2, _ = build_arm_m(syn_bytes, cfg["arm_m"])
        if k2 != k_p.read_bytes() or o2 != o_p.read_bytes() or m2 != m_p.read_bytes():
            print("SELFTEST FAIL: build not deterministic")
            return 1
    print("BUILD_WORKBENCH_ARMS SELFTEST: PASS")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build single-variable workbench arms (Arm K, Arm O, Arm M).")
    ap.add_argument("--config", help="Path to private workbench-arms-config.json")
    ap.add_argument(
        "--arm",
        choices=["k", "o", "m", "K", "O", "M", "all", "ALL"],
        default="all",
        help="Build a single configured arm (K, O, or M) or all configured arms",
    )
    ap.add_argument("--selftest", action="store_true", help="Run synthetic builder self-test")
    ap.add_argument("--work-dir", help="Scratch directory for --selftest")
    args = ap.parse_args(argv)

    if args.selftest:
        return run_selftest(work_dir=args.work_dir)
    if not args.config:
        ap.error("--config is required unless --selftest is used")
    with open(args.config, "r", encoding="utf-8-sig") as fh:
        cfg = json.load(fh)
    return build_from_config(cfg, arm=args.arm)


if __name__ == "__main__":
    sys.exit(main())
