"""Byte-level single-variable lumen-scaling gate for interior light override ESMs.

Compares every byte of a candidate .esm against a baseline --installed .esm:
  1. Maps all LIGH DAT2[52:56] uint32 lumen byte ranges and enclosing record spans in --installed.
  2. Fails closed (STOP / rc=1) if:
     - candidate file size differs from --installed;
     - ANY single byte outside targeted LIGH.DAT2[52:56] differs from --installed;
     - 0 lumen bytes changed across the entire file; or
     - any targeted LIGH lumen uint32 does not equal round_away_from_zero(installed_lumens * scale)
       (with positive base lumens floored at 1, matching MuseumLightBuilder.ScaleLumens).

Usage:
  check_museum_c.py --installed <base.esm> --candidate <cand.esm> [--lumen-scale 0.25] [--only-ligh-ids <hex_csv>]
  check_museum_c.py --selftest [--work-dir <dir>]
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import math
import os
from pathlib import Path
import struct
import sys
import tempfile
from typing import Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
from fo4sf.planet import esm  # noqa: E402

COMPRESSED_FLAG = 0x00040000
LIGH_DAT2_LUMEN_OFFSET = 52
LIGH_DAT2_MIN_LEN = 56


@dataclass(frozen=True)
class RecordSpan:
    sig: str
    formid: int
    start: int
    end: int
    flags: int


@dataclass(frozen=True)
class LighSlot:
    formid: int
    edid: str
    rec_start: int
    rec_end: int
    lumen_offset: int
    installed_lumens: int


@dataclass(frozen=True)
class GateReport:
    ok: bool
    installed_size: int
    candidate_size: int
    installed_sha256: str
    candidate_sha256: str
    lumen_scale: float
    total_ligh: int
    targeted_ligh: int
    changed_ligh_fields: int
    changed_lumen_bytes: int
    untargeted_lumen_diff_bytes: int
    non_lumen_diff_bytes: int
    errors: list[str]
    details: list[str]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def parse_hex_u32(raw: str) -> int:
    s = raw.strip()
    if not s:
        raise ValueError("Empty hex FormID")
    if s.lower().startswith("0x"):
        s = s[2:]
    if not s:
        raise ValueError(f"Invalid hex FormID: {raw!r}")
    val = int(s, 16)
    if val < 0 or val > 0xFFFFFFFF:
        raise ValueError(f"Hex FormID out of uint32 range: {raw!r}")
    return val


def parse_only_ligh_ids(raw_csv: str | None) -> list[int] | None:
    if raw_csv is None:
        return None
    if not raw_csv.strip():
        raise ValueError("--only-ligh-ids cannot be empty")
    seen: set[int] = set()
    out: list[int] = []
    for part in raw_csv.split(","):
        tok = part.strip()
        if not tok:
            raise ValueError(f"Empty token in --only-ligh-ids {raw_csv!r}")
        fid = parse_hex_u32(tok)
        if fid in seen:
            raise ValueError(f"Duplicate FormID in --only-ligh-ids: 0x{fid:06X}")
        seen.add(fid)
        out.append(fid)
    return out


def matches_filter_id(record_formid: int, filter_id: int) -> bool:
    if filter_id > 0x00FFFFFF:
        return record_formid == filter_id
    return (record_formid & 0x00FFFFFF) == filter_id


def round_lumens_away_from_zero(base_lumens: int, scale: float) -> int:
    """Match C# MuseumLightBuilder.ScaleLumens(uint, float) using IEEE-754 float32 -> float64."""
    if not math.isfinite(scale) or scale <= 0.0:
        raise ValueError(f"Invalid lumen scale {scale!r}: must be finite and > 0")
    scale_f32 = struct.unpack("<f", struct.pack("<f", float(scale)))[0]
    if not math.isfinite(scale_f32) or scale_f32 <= 0.0:
        raise ValueError(f"Invalid float32 lumen scale {scale!r}")
    if base_lumens == 0 or scale_f32 == 1.0:
        return base_lumens
    scaled = float(base_lumens) * float(scale_f32)
    if not math.isfinite(scaled) or scaled > 0xFFFFFFFF:
        raise ValueError(f"Scaled lumens overflow for base={base_lumens}, scale={scale}")
    rounded = int(Decimal.from_float(scaled).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if rounded < 1:
        return 1
    if rounded > 0xFFFFFFFF:
        raise ValueError(f"Scaled lumens overflow for base={base_lumens}, scale={scale}")
    return rounded


def map_esm_layout(buf: bytes) -> tuple[list[RecordSpan], list[LighSlot]]:
    """Parse ESM structure, returning all record spans and uncompressed LIGH DAT2[52:56] slots."""
    if len(buf) < 24 or buf[:4] != b"TES4":
        raise ValueError("Input buffer does not start with a 24-byte TES4 header")
    tes4_sz, tes4_flags, tes4_fid = struct.unpack_from("<III", buf, 4)
    if tes4_flags & COMPRESSED_FLAG:
        raise ValueError("Compressed TES4 header is unsupported")
    tes4_end = 24 + tes4_sz
    if tes4_end > len(buf):
        raise ValueError(f"TES4 payload end {tes4_end} exceeds file size {len(buf)}")

    spans: list[RecordSpan] = [RecordSpan("TES4", tes4_fid, 0, tes4_end, tes4_flags)]
    slots: list[LighSlot] = []

    def walk_range(start: int, end: int) -> None:
        off = start
        while off < end:
            if off + 24 > end:
                raise ValueError(f"Truncated record/group header at offset {off}")
            raw_sig = buf[off : off + 4]
            if raw_sig == b"GRUP":
                _, gsize, _lab, _gtype, _, _ = esm._GRP.unpack_from(buf, off)
                if gsize < 24 or off + gsize > end:
                    raise ValueError(f"Invalid GRUP size {gsize} at offset {off}")
                walk_range(off + 24, off + gsize)
                off += gsize
                continue

            sig_str = raw_sig.decode("latin1")
            rsize, rflags, rfid = struct.unpack_from("<III", buf, off + 4)
            rec_end = off + 24 + rsize
            if rec_end > end:
                raise ValueError(f"Record {sig_str} 0x{rfid:08X} at {off} exceeds enclosing group")
            spans.append(RecordSpan(sig_str, rfid, off, rec_end, rflags))

            if raw_sig == b"LIGH":
                if rflags & COMPRESSED_FLAG:
                    raise ValueError(f"Compressed LIGH record 0x{rfid:08X} cannot be byte-mapped")
                p = off + 24
                ext_size: int | None = None
                edid = ""
                dat2_count = 0
                lumen_off = -1
                inst_lm = 0
                while p < rec_end:
                    if p + 6 > rec_end:
                        raise ValueError(f"Truncated subrecord header in LIGH 0x{rfid:08X} at {p}")
                    sub_sig = buf[p : p + 4]
                    sub_len = struct.unpack_from("<H", buf, p + 4)[0]
                    if sub_sig == b"XXXX":
                        if sub_len != 4 or p + 10 > rec_end:
                            raise ValueError(f"Malformed XXXX subrecord in LIGH 0x{rfid:08X} at {p}")
                        ext_size = struct.unpack_from("<I", buf, p + 6)[0]
                        p += 10
                        continue
                    if ext_size is not None:
                        sub_len = ext_size
                        ext_size = None
                    data_off = p + 6
                    sub_end = data_off + sub_len
                    if sub_end > rec_end:
                        raise ValueError(f"Subrecord {sub_sig!r} in LIGH 0x{rfid:08X} runs past record")
                    if sub_sig == b"EDID":
                        edid = esm.zstring(buf[data_off:sub_end])
                    elif sub_sig == b"DAT2":
                        if sub_len < LIGH_DAT2_MIN_LEN:
                            raise ValueError(
                                f"LIGH 0x{rfid:08X} DAT2 length {sub_len} < {LIGH_DAT2_MIN_LEN}"
                            )
                        dat2_count += 1
                        lumen_off = data_off + LIGH_DAT2_LUMEN_OFFSET
                        inst_lm = struct.unpack_from("<I", buf, lumen_off)[0]
                    p = sub_end
                if ext_size is not None:
                    raise ValueError(f"Dangling XXXX at end of LIGH 0x{rfid:08X}")
                if dat2_count != 1:
                    raise ValueError(f"LIGH 0x{rfid:08X} has {dat2_count} DAT2 subrecords (expected 1)")
                slots.append(LighSlot(rfid, edid, off, rec_end, lumen_off, inst_lm))

            off = rec_end

    walk_range(tes4_end, len(buf))
    return spans, slots


def describe_byte_offset(offset: int, spans: Sequence[RecordSpan]) -> str:
    for sp in spans:
        if sp.start <= offset < sp.end:
            return f"{sp.sig}:0x{sp.formid:08X}+0x{offset - sp.start:X}"
    return f"GRUP_HEADER@0x{offset:X}"


def check_candidate_bytes(
    installed_bytes: bytes,
    candidate_bytes: bytes,
    lumen_scale: float = 0.25,
    only_ligh_ids: Sequence[int] | None = None,
) -> GateReport:
    inst_sha = sha256_bytes(installed_bytes)
    cand_sha = sha256_bytes(candidate_bytes)
    errors: list[str] = []
    details: list[str] = []

    try:
        spans, slots = map_esm_layout(installed_bytes)
    except ValueError as exc:
        return GateReport(
            ok=False,
            installed_size=len(installed_bytes),
            candidate_size=len(candidate_bytes),
            installed_sha256=inst_sha,
            candidate_sha256=cand_sha,
            lumen_scale=lumen_scale,
            total_ligh=0,
            targeted_ligh=0,
            changed_ligh_fields=0,
            changed_lumen_bytes=0,
            untargeted_lumen_diff_bytes=0,
            non_lumen_diff_bytes=0,
            errors=[f"STOP: invalid --installed ESM layout: {exc}"],
            details=[],
        )

    if not slots:
        errors.append("STOP: --installed ESM contains 0 LIGH records")

    if len(candidate_bytes) != len(installed_bytes):
        errors.append(
            f"STOP: file size mismatch: candidate={len(candidate_bytes)} B != installed={len(installed_bytes)} B"
        )
        return GateReport(
            ok=False,
            installed_size=len(installed_bytes),
            candidate_size=len(candidate_bytes),
            installed_sha256=inst_sha,
            candidate_sha256=cand_sha,
            lumen_scale=lumen_scale,
            total_ligh=len(slots),
            targeted_ligh=0,
            changed_ligh_fields=0,
            changed_lumen_bytes=0,
            untargeted_lumen_diff_bytes=0,
            non_lumen_diff_bytes=abs(len(candidate_bytes) - len(installed_bytes)),
            errors=errors,
            details=details,
        )

    if only_ligh_ids is not None:
        for req_id in only_ligh_ids:
            if not any(matches_filter_id(sl.formid, req_id) for sl in slots):
                errors.append(
                    f"FAIL: requested --only-ligh-ids 0x{req_id:06X} not found in --installed LIGH records"
                )

    targeted_lumen_offsets: set[int] = set()
    untargeted_lumen_offsets: set[int] = set()
    targeted_count = 0
    changed_fields = 0

    for sl in slots:
        is_targeted = only_ligh_ids is None or any(
            matches_filter_id(sl.formid, req_id) for req_id in only_ligh_ids
        )
        byte_range = range(sl.lumen_offset, sl.lumen_offset + 4)
        cand_lm = struct.unpack_from("<I", candidate_bytes, sl.lumen_offset)[0]
        if is_targeted:
            targeted_count += 1
            targeted_lumen_offsets.update(byte_range)
            try:
                expected_lm = round_lumens_away_from_zero(sl.installed_lumens, lumen_scale)
            except ValueError as exc:
                errors.append(f"FAIL: LIGH 0x{sl.formid:08X} ({sl.edid}): {exc}")
                continue
            if cand_lm != sl.installed_lumens:
                changed_fields += 1
            if cand_lm != expected_lm:
                errors.append(
                    f"FAIL: LIGH 0x{sl.formid:08X} ({sl.edid}) @ {sl.lumen_offset}: "
                    f"candidate lumens {cand_lm} != expected {expected_lm} "
                    f"(installed {sl.installed_lumens} * {lumen_scale})"
                )
            else:
                details.append(
                    f"LIGH 0x{sl.formid:08X} ({sl.edid}) @ {sl.lumen_offset}: "
                    f"{sl.installed_lumens} -> {cand_lm} lm (OK)"
                )
        else:
            untargeted_lumen_offsets.update(byte_range)
            if cand_lm != sl.installed_lumens:
                errors.append(
                    f"STOP: untargeted LIGH 0x{sl.formid:08X} ({sl.edid}) @ {sl.lumen_offset} "
                    f"changed {sl.installed_lumens} -> {cand_lm} lm"
                )

    all_diffs = [i for i in range(len(installed_bytes)) if installed_bytes[i] != candidate_bytes[i]]
    changed_lumen_bytes = sum(1 for i in all_diffs if i in targeted_lumen_offsets)
    untargeted_diffs = [i for i in all_diffs if i in untargeted_lumen_offsets]
    non_lumen_diffs = [
        i for i in all_diffs if i not in targeted_lumen_offsets and i not in untargeted_lumen_offsets
    ]

    if non_lumen_diffs:
        sample_locs = [
            f"{off} ({describe_byte_offset(off, spans)}: "
            f"0x{installed_bytes[off]:02X}->0x{candidate_bytes[off]:02X})"
            for off in non_lumen_diffs[:12]
        ]
        errors.append(
            f"STOP: {len(non_lumen_diffs)} non-lumen byte diff(s) outside LIGH.DAT2[52:56]: "
            + ", ".join(sample_locs)
        )

    if untargeted_diffs:
        errors.append(
            f"STOP: {len(untargeted_diffs)} byte diff(s) inside untargeted LIGH.DAT2[52:56] slots"
        )

    if changed_lumen_bytes == 0:
        errors.append("FAIL: 0 targeted LIGH.DAT2[52:56] lumen bytes changed compared to --installed")

    return GateReport(
        ok=(len(errors) == 0),
        installed_size=len(installed_bytes),
        candidate_size=len(candidate_bytes),
        installed_sha256=inst_sha,
        candidate_sha256=cand_sha,
        lumen_scale=lumen_scale,
        total_ligh=len(slots),
        targeted_ligh=targeted_count,
        changed_ligh_fields=changed_fields,
        changed_lumen_bytes=changed_lumen_bytes,
        untargeted_lumen_diff_bytes=len(untargeted_diffs),
        non_lumen_diff_bytes=len(non_lumen_diffs),
        errors=errors,
        details=details,
    )


def _make_synthetic_ligh_dat2(lumens: int) -> bytes:
    buf = bytearray(64)
    struct.pack_into("<i", buf, 0, -1)
    struct.pack_into("<f", buf, 4, 4.0)
    buf[8:12] = bytes((255, 240, 220, 0))
    struct.pack_into("<I", buf, 12, 1)
    struct.pack_into("<f", buf, 16, 1.0)
    struct.pack_into("<f", buf, 20, 90.0)
    struct.pack_into("<f", buf, 24, 0.1)
    struct.pack_into("<I", buf, LIGH_DAT2_LUMEN_OFFSET, lumens)
    return bytes(buf)


def _build_synthetic_installed_esm() -> bytes:
    w = esm.PluginWriter(["SynthMasterA.esm", "SynthMasterB.esm"], flags=esm.ESM, author="SynthTest")
    w.add(
        esm.Record(
            b"LGTM",
            w.own(0x000800),
            [(b"EDID", esm.zbytes("Synth_Lgtm")), (b"DATA", bytes(108))],
        )
    )
    w.add(
        esm.Record(
            b"IMGS",
            w.own(0x000801),
            [(b"EDID", esm.zbytes("Synth_Imgs")), (b"REFL", b"BETH" + bytes(60))],
        )
    )
    # Include away-from-zero half-way values (10 * 0.25 = 2.5 -> 3; 18 * 0.25 = 4.5 -> 5) and a high-output spot
    w.add(
        esm.Record(
            b"LIGH",
            w.own(0x000802),
            [(b"EDID", esm.zbytes("Synth_OmniA")), (b"DAT2", _make_synthetic_ligh_dat2(10))],
        )
    )
    w.add(
        esm.Record(
            b"LIGH",
            w.own(0x000803),
            [(b"EDID", esm.zbytes("Synth_OmniB")), (b"DAT2", _make_synthetic_ligh_dat2(18))],
        )
    )
    w.add(
        esm.Record(
            b"LIGH",
            w.own(0x000804),
            [(b"EDID", esm.zbytes("Synth_SpotHi")), (b"DAT2", _make_synthetic_ligh_dat2(80000))],
        )
    )
    return w.to_bytes(compress=False)


def run_selftest(work_dir: str | None = None) -> int:
    base_parent = Path(work_dir) if work_dir else Path(tempfile.gettempdir())
    base_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(base_parent), prefix="check_museum_c_st_") as td:
        tdir = Path(td)
        base_bytes = _build_synthetic_installed_esm()
        base_path = tdir / "SynthInstalled.esm"
        base_path.write_bytes(base_bytes)

        _, slots = map_esm_layout(base_bytes)
        if len(slots) != 3:
            print(f"SELFTEST FAIL: expected 3 synthetic LIGH slots, got {len(slots)}")
            return 1

        # 1. Valid full Variant C (all 3 LIGH scaled x0.25 with away-from-zero rounding: 10->3, 18->5, 80000->20000)
        cand_all = bytearray(base_bytes)
        for sl in slots:
            struct.pack_into(
                "<I", cand_all, sl.lumen_offset, round_lumens_away_from_zero(sl.installed_lumens, 0.25)
            )
        rep_all = check_candidate_bytes(base_bytes, bytes(cand_all), lumen_scale=0.25)
        if not rep_all.ok or rep_all.changed_ligh_fields != 3 or rep_all.non_lumen_diff_bytes != 0:
            print(f"SELFTEST FAIL: valid full candidate rejected: {rep_all}")
            return 1

        # 2. Valid spotlight-only Variant D (--only-ligh-ids 0x000804)
        cand_spot = bytearray(base_bytes)
        spot_slot = next(s for s in slots if (s.formid & 0xFFFFFF) == 0x000804)
        struct.pack_into("<I", cand_spot, spot_slot.lumen_offset, 20000)
        rep_spot = check_candidate_bytes(
            base_bytes, bytes(cand_spot), lumen_scale=0.25, only_ligh_ids=[0x000804]
        )
        if not rep_spot.ok or rep_spot.changed_ligh_fields != 1 or rep_spot.non_lumen_diff_bytes != 0:
            print(f"SELFTEST FAIL: valid spotlight subset rejected: {rep_spot}")
            return 1

        # 3. Planted fault A: unmodified installed bytes (0 lumen bytes changed) -> MUST FAIL
        rep_unmod = check_candidate_bytes(base_bytes, base_bytes, lumen_scale=0.25)
        if rep_unmod.ok or rep_unmod.changed_lumen_bytes != 0:
            print(f"SELFTEST FAIL: unmodified baseline unexpectedly passed: {rep_unmod}")
            return 1

        # 4. Planted fault B: 1 non-lumen IMGS REFL byte mutated alongside valid scaled lumens -> MUST FAIL (STOP)
        cand_refl_tamper = bytearray(cand_all)
        refl_idx = bytes(cand_refl_tamper).index(b"BETH") + 12
        cand_refl_tamper[refl_idx] ^= 0xFF
        rep_refl = check_candidate_bytes(base_bytes, bytes(cand_refl_tamper), lumen_scale=0.25)
        if rep_refl.ok or rep_refl.non_lumen_diff_bytes != 1 or not any("IMGS:" in e for e in rep_refl.errors):
            print(f"SELFTEST FAIL: IMGS REFL non-lumen byte mutation not caught: {rep_refl}")
            return 1

        # 5. Planted fault C: banker's rounding (10 * 0.25 -> 2 instead of away-from-zero 3) -> MUST FAIL
        cand_banker = bytearray(cand_all)
        struct.pack_into("<I", cand_banker, slots[0].lumen_offset, 2)
        rep_banker = check_candidate_bytes(base_bytes, bytes(cand_banker), lumen_scale=0.25)
        if rep_banker.ok:
            print(f"SELFTEST FAIL: wrong rounding value not caught: {rep_banker}")
            return 1

        # 6. Planted fault D: untargeted LIGH mutated under --only-ligh-ids -> MUST FAIL
        rep_leak = check_candidate_bytes(
            base_bytes, bytes(cand_all), lumen_scale=0.25, only_ligh_ids=[0x000804]
        )
        if rep_leak.ok or rep_leak.untargeted_lumen_diff_bytes == 0:
            print(f"SELFTEST FAIL: untargeted LIGH mutation not caught: {rep_leak}")
            return 1

        # 7. Planted fault E: file size mismatch -> MUST FAIL
        rep_sz = check_candidate_bytes(base_bytes, bytes(cand_all) + b"\x00", lumen_scale=0.25)
        if rep_sz.ok:
            print(f"SELFTEST FAIL: file size mismatch not caught: {rep_sz}")
            return 1

    print(
        "SELFTEST PASS: full_0p25=PASS, subset_spot_0p25=PASS, "
        "unmodified_zero_change=FAIL_DETECTED, non_lumen_imgs_refl_diff=STOP_DETECTED, "
        "bankers_rounding_mismatch=FAIL_DETECTED, untargeted_ligh_diff=STOP_DETECTED, "
        "size_mismatch=STOP_DETECTED"
    )
    return 0


def format_report(rep: GateReport, candidate_label: str) -> str:
    verdict = "PASS" if rep.ok else "FAIL"
    lines = [
        f"CHECK_MUSEUM_C: {verdict} ({candidate_label})",
        f"  installed_size={rep.installed_size} B sha256={rep.installed_sha256}",
        f"  candidate_size={rep.candidate_size} B sha256={rep.candidate_sha256}",
        f"  lumen_scale={rep.lumen_scale} targeted_ligh={rep.targeted_ligh}/{rep.total_ligh} "
        f"changed_ligh_fields={rep.changed_ligh_fields} changed_lumen_bytes={rep.changed_lumen_bytes} "
        f"untargeted_lumen_diff_bytes={rep.untargeted_lumen_diff_bytes} "
        f"non_lumen_diff_bytes={rep.non_lumen_diff_bytes}",
    ]
    for err in rep.errors:
        lines.append(f"  {err}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Byte-level single-variable lumen gate for MuseumLight ESMs.")
    ap.add_argument("--selftest", action="store_true", help="Run synthetic pass/fail self-tests and exit.")
    ap.add_argument("--work-dir", default=None, help="Scratch directory for --selftest.")
    ap.add_argument("--installed", default=None, help="Path to baseline installed .esm.")
    ap.add_argument("--candidate", default=None, help="Path to candidate .esm to verify.")
    ap.add_argument("--lumen-scale", type=float, default=0.25, help="Expected lumen scale factor (default: 0.25).")
    ap.add_argument(
        "--only-ligh-ids",
        default=None,
        help="Optional comma-separated hex FormIDs (24-bit local or 32-bit full) expected to scale.",
    )
    args = ap.parse_args(argv)

    if args.selftest:
        return run_selftest(args.work_dir)

    if not args.installed or not args.candidate:
        ap.error("--installed and --candidate are required unless --selftest is specified")

    inst_path = Path(args.installed)
    cand_path = Path(args.candidate)
    if not inst_path.is_file():
        print(f"CHECK_MUSEUM_C: FAIL (missing --installed file: {inst_path})")
        return 1
    if not cand_path.is_file():
        print(f"CHECK_MUSEUM_C: FAIL (missing --candidate file: {cand_path})")
        return 1

    try:
        only_ids = parse_only_ligh_ids(args.only_ligh_ids)
        if not math.isfinite(args.lumen_scale) or args.lumen_scale <= 0.0:
            raise ValueError(f"--lumen-scale must be finite and > 0 (got {args.lumen_scale!r})")
    except ValueError as exc:
        print(f"CHECK_MUSEUM_C: FAIL ({exc})")
        return 1

    rep = check_candidate_bytes(
        inst_path.read_bytes(),
        cand_path.read_bytes(),
        lumen_scale=args.lumen_scale,
        only_ligh_ids=only_ids,
    )
    print(format_report(rep, os.path.basename(str(cand_path))))
    return 0 if rep.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
