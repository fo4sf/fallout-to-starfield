"""Extract the seven S.P.E.C.I.A.L. attribute descriptions into FO4SFPipboyMenuText.txt.

Reads seven AVIF records (supplied by FormID through --config or --formids; never
embedded in Git) from a TES4 plugin and its DLSTRINGS table (on disk or inside a
GNRL BA2 archive), validates every line against the Pip-Boy DLL's SpecialLineOk
rules (8..400 bytes, every byte >= 0x20, UTF-8 without BOM, exact 7 non-';' lines),
and writes a ';'-headed text file outside the repository and game directories.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SRC_DIR = os.path.join(REPO, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from fo4sf.ba2 import Ba2  # noqa: E402
from fo4sf.planet.esm import Plugin, Record, zstring  # noqa: E402

SPECIAL_COUNT = 7
SPECIAL_MIN_BYTES = 8
SPECIAL_MAX_BYTES = 400
UTF8_BOM = b"\xef\xbb\xbf"
_NEWLINE_RE = re.compile(r" *[\r\n]+ *")


class SpecialTextError(ValueError):
    """Raised when extraction inputs or output lines fail validation."""


def refuse_unsafe_output_path(path: str | os.PathLike[str]) -> str:
    """Refuse writing generated game text inside a Git worktree or game folder."""
    target = os.path.abspath(os.fspath(path))
    cur = target if os.path.isdir(target) else os.path.dirname(target)
    visited: set[str] = set()
    while cur and cur not in visited:
        visited.add(cur)
        if os.path.exists(os.path.join(cur, ".git")):
            raise SpecialTextError(f"refused output path inside Git worktree: {target}")
        if os.path.isfile(os.path.join(cur, "Starfield.exe")) or os.path.isfile(
            os.path.join(cur, "Fallout4.exe")
        ):
            raise SpecialTextError(f"refused output path inside game directory: {target}")
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return target


def special_line_ok(line: str | bytes) -> bool:
    """Match fo4sf::c4::SpecialLineOk: 8..400 bytes and every byte >= 0x20."""
    raw = line.encode("utf-8") if isinstance(line, str) else bytes(line)
    if len(raw) < SPECIAL_MIN_BYTES or len(raw) > SPECIAL_MAX_BYTES:
        return False
    return all(b >= 0x20 for b in raw)


def is_pure_ascii(line: str | bytes) -> bool:
    """Return True iff every byte lies in printable ASCII 0x20..0x7E."""
    raw = line.encode("utf-8") if isinstance(line, str) else bytes(line)
    return all(0x20 <= b <= 0x7E for b in raw)


def normalize_special_line(text: str) -> str:
    """Collapse any CR/LF runs into single spaces and trim trailing spaces/CR."""
    collapsed = _NEWLINE_RE.sub(" ", text)
    return collapsed.rstrip("\r ")


def parse_dlstrings_bytes(data: bytes) -> dict[int, bytes]:
    """Parse a Bethesda .DLSTRINGS table into {string_id: raw_bytes}."""
    if len(data) < 8:
        raise SpecialTextError(f"truncated DLSTRINGS header ({len(data)} bytes)")
    count, data_size = struct.unpack_from("<II", data, 0)
    dir_end = 8 + count * 8
    if dir_end > len(data):
        raise SpecialTextError(
            f"truncated DLSTRINGS directory: need {dir_end} bytes, have {len(data)}"
        )
    if dir_end + data_size > len(data):
        raise SpecialTextError(
            f"truncated DLSTRINGS payload: need {dir_end + data_size} bytes, have {len(data)}"
        )
    out: dict[int, bytes] = {}
    for i in range(count):
        sid, rel = struct.unpack_from("<II", data, 8 + i * 8)
        off = dir_end + rel
        if off + 4 > len(data):
            raise SpecialTextError(f"DLSTRINGS entry {sid} length field out of bounds at {off}")
        (slen,) = struct.unpack_from("<I", data, off)
        end = off + 4 + slen
        if end > len(data):
            raise SpecialTextError(
                f"DLSTRINGS entry {sid} payload out of bounds ({slen} bytes at {off + 4})"
            )
        raw = data[off + 4 : end]
        if raw.endswith(b"\x00"):
            raw = raw[:-1]
        out[sid] = raw
    return out


def load_dlstrings(
    *,
    dlstrings_path: str | None = None,
    interface_ba2: str | None = None,
    ba2_entry: str | None = None,
    esm_path: str | None = None,
) -> dict[int, bytes]:
    """Load a DLSTRINGS table from disk or from a GNRL BA2 archive."""
    if dlstrings_path:
        raw = Path(dlstrings_path).read_bytes()
        return parse_dlstrings_bytes(raw)
    if interface_ba2:
        entry = ba2_entry
        if not entry and esm_path:
            entry = f"STRINGS\\{Path(esm_path).stem}_en.DLSTRINGS"
        if not entry:
            raise SpecialTextError(
                "--dlstrings-entry (or --fo4-esm stem) is required when using --interface-ba2"
            )
        archive = Ba2(interface_ba2)
        if archive.find(entry) is None:
            raise SpecialTextError(f"entry {entry!r} not found in {interface_ba2}")
        return parse_dlstrings_bytes(archive.read(entry))
    raise SpecialTextError("either --dlstrings or --interface-ba2 must be provided")


def parse_formid_list(values: Sequence[int | str]) -> list[int]:
    """Parse exactly seven hex or integer FormIDs in S P E C I A L order."""
    out: list[int] = []
    for item in values:
        if isinstance(item, bool):
            raise SpecialTextError(f"invalid boolean FormID entry: {item!r}")
        if isinstance(item, int):
            fid = item
        elif isinstance(item, str):
            tok = item.strip()
            try:
                fid = int(tok, 16)
            except ValueError as exc:
                raise SpecialTextError(f"invalid hex FormID entry: {item!r}") from exc
        else:
            raise SpecialTextError(f"invalid FormID entry: {item!r}")
        if fid < 0 or fid > 0xFFFFFFFF:
            raise SpecialTextError(f"FormID out of 32-bit range: {fid:#x}")
        out.append(fid)
    if len(out) != SPECIAL_COUNT:
        raise SpecialTextError(f"expected exactly {SPECIAL_COUNT} FormIDs, got {len(out)}")
    if len(set(out)) != SPECIAL_COUNT:
        raise SpecialTextError("duplicate FormIDs in S.P.E.C.I.A.L. list")
    return out


def read_avif_descriptions(
    esm_path: str,
    formids: Sequence[int],
    dlstrings: Mapping[int, bytes] | None = None,
) -> list[dict[str, Any]]:
    """Read AVIF DESC text for the requested FormIDs in caller-specified order."""
    ordered = parse_formid_list(formids)
    wanted = set(ordered)
    found: dict[int, dict[str, Any]] = {}

    with Plugin(esm_path) as plugin:
        localized = plugin.localized
        if localized and dlstrings is None:
            raise SpecialTextError(f"{esm_path} is localized and requires a DLSTRINGS table")
        for start, end in plugin.groups.get("AVIF", []):
            for item in plugin.walk(start, end):
                if item[0] != "REC" or item[2] != b"AVIF":
                    continue
                off = item[1]
                (fid,) = struct.unpack_from("<I", plugin.buf, off + 12)
                if fid not in wanted:
                    continue
                rec = Record.parse(plugin.buf, off)
                desc_sub = rec.get(b"DESC")
                if desc_sub is None:
                    raise SpecialTextError(f"AVIF {fid:08X} ({rec.edid}) has no DESC subrecord")
                if localized:
                    if len(desc_sub) != 4:
                        raise SpecialTextError(
                            f"localized AVIF {fid:08X} DESC expected 4-byte ID, got {len(desc_sub)} bytes"
                        )
                    (desc_id,) = struct.unpack("<I", desc_sub)
                    if desc_id not in dlstrings:
                        raise SpecialTextError(
                            f"AVIF {fid:08X} DESC string ID {desc_id} missing from DLSTRINGS"
                        )
                    raw_desc = dlstrings[desc_id]
                    raw_text = raw_desc.decode("cp1252")
                else:
                    desc_id = None
                    raw_text = zstring(desc_sub)
                    raw_desc = raw_text.encode("utf-8")

                text = normalize_special_line(raw_text)
                found[fid] = {
                    "formid": f"{fid:08X}",
                    "edid": rec.edid,
                    "desc_id": desc_id,
                    "raw_bytes_len": len(raw_desc),
                    "text": text,
                }

    missing = [f"{fid:08X}" for fid in ordered if fid not in found]
    if missing:
        raise SpecialTextError(f"missing AVIF records in {esm_path}: {', '.join(missing)}")
    return [found[fid] for fid in ordered]


def parse_special_text_bytes(raw: bytes) -> dict[str, Any]:
    """Simulate FO4SFPipboyMenu.dll's FO4SFPipboyMenuText.txt loader byte-for-byte."""
    has_bom = raw.startswith(UTF8_BOM)
    if not raw:
        raw_lines: list[bytes] = []
    else:
        raw_lines = raw.split(b"\n")
        if raw.endswith(b"\n"):
            raw_lines = raw_lines[:-1]

    first_line = raw_lines[0].rstrip(b"\r") if raw_lines else b""
    has_comment_header = bool(first_line) and first_line[0] == ord(";")

    payload: list[bytes] = []
    for chunk in raw_lines:
        if len(payload) >= SPECIAL_COUNT + 1:
            break
        line = chunk
        while line and line[-1] in (0x0D, 0x20):
            line = line[:-1]
        if line and line[0] != ord(";"):
            payload.append(line)

    all_ok = all(special_line_ok(ln) for ln in payload)
    all_ascii = all(is_pure_ascii(ln) for ln in payload)

    if len(payload) == SPECIAL_COUNT and all_ok:
        cpp_source = "private_file"
    elif payload:
        cpp_source = "built_in_file_refused"
    else:
        cpp_source = "built_in"

    return {
        "cpp_source": cpp_source,
        "has_bom": has_bom,
        "has_comment_header": has_comment_header,
        "total_lines": len(raw_lines),
        "payload_count": len(payload),
        "payload_bytes": payload,
        "payload_text": [ln.decode("utf-8", "replace") for ln in payload],
        "all_special_ok": all_ok,
        "all_ascii": all_ascii,
    }


def validate_special_text_bytes(
    raw: bytes,
    *,
    require_comment_header: bool = True,
    require_ascii: bool = True,
    expected_lines: Sequence[str] | None = None,
) -> list[str]:
    """Validate serialized FO4SFPipboyMenuText.txt bytes and return all findings."""
    parsed = parse_special_text_bytes(raw)
    errors: list[str] = []

    if parsed["has_bom"]:
        errors.append("file starts with UTF-8 BOM (must be BOM-free UTF-8)")
    if require_comment_header and not parsed["has_comment_header"]:
        errors.append("line 1 must start with ';' comment prefix")
    if parsed["payload_count"] != SPECIAL_COUNT:
        errors.append(
            f"expected exactly {SPECIAL_COUNT} non-comment payload lines, got {parsed['payload_count']}"
        )
    for idx, line_bytes in enumerate(parsed["payload_bytes"], 1):
        if not special_line_ok(line_bytes):
            errors.append(
                f"payload line {idx} fails SpecialLineOk (len={len(line_bytes)}, "
                f"min_byte={min(line_bytes) if line_bytes else -1:#x})"
            )
        elif require_ascii and not is_pure_ascii(line_bytes):
            errors.append(f"payload line {idx} contains non-ASCII byte(s)")
    if parsed["cpp_source"] != "private_file":
        errors.append(f"C++ loader would resolve special_source={parsed['cpp_source']!r}")
    if expected_lines is not None:
        exp = list(expected_lines)
        got = parsed["payload_text"]
        if len(got) != len(exp):
            errors.append(f"expected {len(exp)} lines from source, got {len(got)}")
        else:
            for idx, (g, e) in enumerate(zip(got, exp), 1):
                if g != e:
                    errors.append(f"payload line {idx} does not match expected source text")
    return errors


def format_special_text(lines: Sequence[str], header: str | None = None) -> bytes:
    """Serialize 7 validated S.P.E.C.I.A.L. lines with an optional ';' line-1 header."""
    if len(lines) != SPECIAL_COUNT:
        raise SpecialTextError(f"expected {SPECIAL_COUNT} lines, got {len(lines)}")
    out_lines: list[str] = []
    if header is not None:
        if "\ufeff" in header:
            raise SpecialTextError("header text must not contain a UTF-8 BOM")
        clean_hdr = _NEWLINE_RE.sub(" ", header).strip()
        if not clean_hdr:
            raise SpecialTextError("header text must not be empty")
        if not is_pure_ascii(clean_hdr):
            raise SpecialTextError("header text must contain printable ASCII only")
        if not clean_hdr.startswith(";"):
            clean_hdr = "; " + clean_hdr
        out_lines.append(clean_hdr)

    cleaned_payload: list[str] = []
    for idx, raw_line in enumerate(lines, 1):
        norm = normalize_special_line(raw_line)
        if not norm or norm.startswith(";"):
            raise SpecialTextError(f"line {idx} is empty or starts with ';'")
        if not special_line_ok(norm):
            raise SpecialTextError(
                f"line {idx} fails SpecialLineOk (len={len(norm.encode('utf-8'))})"
            )
        if not is_pure_ascii(norm):
            raise SpecialTextError(f"line {idx} contains non-ASCII character(s)")
        cleaned_payload.append(norm)
        out_lines.append(norm)

    payload_bytes = ("\n".join(out_lines) + "\n").encode("utf-8")
    errs = validate_special_text_bytes(
        payload_bytes,
        require_comment_header=header is not None,
        require_ascii=True,
        expected_lines=cleaned_payload,
    )
    if errs:
        raise SpecialTextError("formatted output failed self-check: " + "; ".join(errs))
    return payload_bytes


def _load_config(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    with open(path, "r", encoding="utf-8-sig") as fh:
        doc = json.load(fh)
    if not isinstance(doc, dict):
        raise SpecialTextError(f"config must be a JSON object: {path}")
    return doc


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Extract and validate FO4SFPipboyMenuText.txt from AVIF DESC records."
    )
    ap.add_argument("--config", help="Optional JSON config carrying source paths and 7 FormIDs.")
    ap.add_argument("--fo4-esm", help="Path to source master plugin (.esm).")
    ap.add_argument("--dlstrings", help="Path to loose .DLSTRINGS file on disk.")
    ap.add_argument("--interface-ba2", help="Path to GNRL .ba2 archive holding .DLSTRINGS.")
    ap.add_argument(
        "--dlstrings-entry",
        help="Archive entry name inside --interface-ba2 (e.g. STRINGS\\<plugin>_en.DLSTRINGS).",
    )
    ap.add_argument(
        "--formids",
        help="Comma-separated list of 7 hex AVIF FormIDs in S P E C I A L order.",
    )
    ap.add_argument("--out", help="Destination path for generated FO4SFPipboyMenuText.txt.")
    ap.add_argument(
        "--private-header",
        help="Line-1 comment text (prefixed with '; ' automatically if needed).",
    )
    ap.add_argument(
        "--check",
        help="Validate an existing FO4SFPipboyMenuText.txt file instead of writing.",
    )
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    cfg = _load_config(args.config)

    fo4_esm = args.fo4_esm or cfg.get("fo4_esm")
    dlstrings_path = args.dlstrings or cfg.get("dlstrings")
    interface_ba2 = args.interface_ba2 or cfg.get("interface_ba2")
    dlstrings_entry = args.dlstrings_entry or cfg.get("dlstrings_entry")
    header = args.private_header if args.private_header is not None else cfg.get("private_header")

    raw_formids: Any
    if args.formids:
        raw_formids = [tok.strip() for tok in args.formids.split(",") if tok.strip()]
    else:
        raw_formids = cfg.get("formids")

    expected_lines: list[str] | None = None
    records: list[dict[str, Any]] | None = None
    if fo4_esm and raw_formids is not None:
        dl_table = None
        if dlstrings_path or interface_ba2:
            dl_table = load_dlstrings(
                dlstrings_path=dlstrings_path,
                interface_ba2=interface_ba2,
                ba2_entry=dlstrings_entry,
                esm_path=fo4_esm,
            )
        records = read_avif_descriptions(fo4_esm, parse_formid_list(raw_formids), dl_table)
        expected_lines = [r["text"] for r in records]

    if args.check:
        check_path = Path(args.check)
        if not check_path.is_file():
            print(f"FAIL: missing file: {check_path}")
            return 1
        errs = validate_special_text_bytes(
            check_path.read_bytes(),
            require_comment_header=True,
            require_ascii=True,
            expected_lines=expected_lines,
        )
        if errs:
            for err in errs:
                print(f"FAIL: {err}")
            return 1
        print(f"PASS: {check_path} (7/7 lines valid, special_source=private_file)")
        return 0

    out_path = args.out or cfg.get("out")
    if not out_path:
        raise SpecialTextError("--out is required unless --check is used")
    if expected_lines is None:
        raise SpecialTextError("--fo4-esm and --formids (or --config) are required to extract")

    safe_out = refuse_unsafe_output_path(out_path)
    out_bytes = format_special_text(expected_lines, header=header)
    os.makedirs(os.path.dirname(safe_out), exist_ok=True)
    with open(safe_out, "wb") as fh:
        fh.write(out_bytes)
    print(f"WROTE {safe_out} ({len(out_bytes)} bytes, {SPECIAL_COUNT} S.P.E.C.I.A.L. lines)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SpecialTextError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
