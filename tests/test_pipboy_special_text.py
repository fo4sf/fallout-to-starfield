"""Synthetic unit tests for scripts/ui/extract_pipboy_special_text.py."""
from __future__ import annotations

import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_UI = os.path.join(REPO, "scripts", "ui")
SRC_DIR = os.path.join(REPO, "src")
for _p in (SRC_DIR, SCRIPTS_UI):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import extract_pipboy_special_text as ext  # noqa: E402
from fo4sf.planet.esm import COMPRESSED, ESM, LOCALIZED, PluginWriter, Record, zbytes  # noqa: E402

SYNTH_FORMIDS = [0x00001001 + i for i in range(7)]
SYNTH_LINES = [
    "Synthetic attribute one description text for unit testing.",
    "Synthetic attribute two description text for unit testing.",
    "Synthetic attribute three description text for unit testing.",
    "Synthetic attribute four description text for unit testing.",
    "Synthetic attribute five description text for unit testing.",
    "Synthetic attribute six description text for unit testing.",
    "Synthetic attribute seven description text for unit testing.",
]
SYNTH_HEADER = "SYNTHETIC HEADER: test banner only"


def _build_dlstrings(entries: dict[int, bytes]) -> bytes:
    items = sorted(entries.items())
    payload = bytearray()
    directory = bytearray()
    for sid, raw in items:
        rel = len(payload)
        with_nul = raw + b"\x00"
        directory.extend(struct.pack("<II", sid, rel))
        payload.extend(struct.pack("<I", len(with_nul)))
        payload.extend(with_nul)
    header = struct.pack("<II", len(items), len(payload))
    return bytes(header + directory + payload)


def _build_gnrl_ba2(entry_name: str, payload: bytes, *, compress: bool = True) -> bytes:
    packed = zlib.compress(payload) if compress else payload
    packed_len = len(packed) if compress else 0
    name_bytes = entry_name.encode("latin1")
    name_off = 24 + 36
    data_off = name_off + 2 + len(name_bytes)
    hdr = struct.pack("<4sI4sIQ", b"BTDX", 1, b"GNRL", 1, name_off)
    rec = struct.pack(
        "<I4sIIQIII",
        0,
        b"dls\x00",
        0,
        0x00100100,
        data_off,
        packed_len,
        len(payload),
        0xBAADF00D,
    )
    nt = struct.pack("<H", len(name_bytes)) + name_bytes
    return hdr + rec + nt + packed


def _build_synthetic_esm(
    path: Path,
    *,
    localized: bool,
    descriptions: list[tuple[int, str, int | None, bool]],
) -> None:
    flags = ESM | (LOCALIZED if localized else 0)
    writer = PluginWriter(masters=[], flags=flags)
    for fid, edid_name, desc_id, want_compress in descriptions:
        if localized:
            assert desc_id is not None
            desc_payload = struct.pack("<I", desc_id)
        else:
            desc_payload = zbytes(edid_name)
        subs = [
            (b"EDID", zbytes(f"SynthAttr_{fid:04X}")),
            (b"DESC", desc_payload),
        ]
        rec_flags = COMPRESSED if want_compress else 0
        writer.add(Record(b"AVIF", fid, subs=subs, flags=rec_flags))
    writer.write(str(path), compress=None)


class TestSpecialLineRules(unittest.TestCase):
    def test_special_line_ok_bounds(self) -> None:
        self.assertFalse(ext.special_line_ok("1234567"))
        self.assertTrue(ext.special_line_ok("12345678"))
        self.assertTrue(ext.special_line_ok("A" * 400))
        self.assertFalse(ext.special_line_ok("A" * 401))

    def test_special_line_ok_control_bytes(self) -> None:
        self.assertTrue(ext.special_line_ok("        "))
        for bad in (b"\x00", b"\x09", b"\x0a", b"\x0d", b"\x1f"):
            with self.subTest(bad=bad):
                self.assertFalse(ext.special_line_ok(b"ValidLine" + bad + b"End"))

    def test_is_pure_ascii(self) -> None:
        self.assertTrue(ext.is_pure_ascii("Printable ASCII 0123456789!"))
        self.assertFalse(ext.is_pure_ascii("Non-ASCII caf\u00e9 text"))
        self.assertFalse(ext.is_pure_ascii(ext.UTF8_BOM + b"leading bom"))
        # 0x7F DEL satisfies C++ SpecialLineOk (>= 0x20) but fails printable ASCII check (<= 0x7E)
        self.assertTrue(ext.special_line_ok(b"ValidLine\x7fEnd"))
        self.assertFalse(ext.is_pure_ascii(b"ValidLine\x7fEnd"))

    def test_normalize_special_line(self) -> None:
        self.assertEqual(
            ext.normalize_special_line("First part.\r\nSecond part.  \r"),
            "First part. Second part.",
        )
        self.assertEqual(
            ext.normalize_special_line("Line A \r\n Line B\n\nLine C"),
            "Line A Line B Line C",
        )
        # Tabs are not stripped so SpecialLineOk still catches control bytes.
        self.assertIn("\t", ext.normalize_special_line("Line\tWithTab"))

    def test_empty_file_and_header_validation(self) -> None:
        empty = ext.parse_special_text_bytes(b"")
        self.assertEqual(empty["total_lines"], 0)
        self.assertEqual(empty["payload_count"], 0)
        self.assertEqual(empty["cpp_source"], "built_in")
        self.assertTrue(ext.validate_special_text_bytes(b""))

        with self.assertRaises(ext.SpecialTextError):
            ext.format_special_text(SYNTH_LINES, header="\ufeffSYNTH HEADER")
        with self.assertRaises(ext.SpecialTextError):
            ext.format_special_text(SYNTH_LINES, header="SYNTH\tHEADER")
        with self.assertRaises(ext.SpecialTextError):
            ext.format_special_text(SYNTH_LINES, header="SYNTH caf\u00e9")


class TestFileParsingAndValidation(unittest.TestCase):
    def test_valid_eight_line_file_passes(self) -> None:
        raw = ext.format_special_text(SYNTH_LINES, header=SYNTH_HEADER)
        parsed = ext.parse_special_text_bytes(raw)
        self.assertEqual(parsed["cpp_source"], "private_file")
        self.assertFalse(parsed["has_bom"])
        self.assertTrue(parsed["has_comment_header"])
        self.assertEqual(parsed["total_lines"], 8)
        self.assertEqual(parsed["payload_count"], 7)
        self.assertEqual(parsed["payload_text"], SYNTH_LINES)
        self.assertEqual(ext.validate_special_text_bytes(raw, expected_lines=SYNTH_LINES), [])

    def test_skips_blank_and_semicolon_lines_and_strips_crlf_and_trailing_spaces(self) -> None:
        lines = [
            "; first comment",
            "",
            "; second comment",
            SYNTH_LINES[0] + "   ",
            "",
            *SYNTH_LINES[1:],
        ]
        raw = ("\r\n".join(lines) + "\r\n").encode("utf-8")
        parsed = ext.parse_special_text_bytes(raw)
        self.assertEqual(parsed["cpp_source"], "private_file")
        self.assertEqual(parsed["payload_text"], SYNTH_LINES)
        self.assertEqual(ext.validate_special_text_bytes(raw, expected_lines=SYNTH_LINES), [])

    def test_bare_header_without_semicolon_causes_eight_line_refusal(self) -> None:
        raw = ("\n".join([SYNTH_HEADER, *SYNTH_LINES]) + "\n").encode("utf-8")
        parsed = ext.parse_special_text_bytes(raw)
        self.assertEqual(parsed["cpp_source"], "built_in_file_refused")
        self.assertEqual(parsed["payload_count"], 8)
        errs = ext.validate_special_text_bytes(raw)
        self.assertTrue(any("';'" in e for e in errs))
        self.assertTrue(any("got 8" in e for e in errs))

    def test_utf8_bom_rejected_and_refused_by_cpp_loader(self) -> None:
        raw = ext.UTF8_BOM + ext.format_special_text(SYNTH_LINES, header=SYNTH_HEADER)
        parsed = ext.parse_special_text_bytes(raw)
        self.assertTrue(parsed["has_bom"])
        # Because byte 0 is 0xEF instead of ';', C++ treats line 1 as an 8th payload line.
        self.assertEqual(parsed["payload_count"], 8)
        self.assertEqual(parsed["cpp_source"], "built_in_file_refused")
        errs = ext.validate_special_text_bytes(raw)
        self.assertTrue(any("BOM" in e for e in errs))

    def test_six_lines_refused(self) -> None:
        raw = ("\n".join(["; " + SYNTH_HEADER, *SYNTH_LINES[:6]]) + "\n").encode("utf-8")
        parsed = ext.parse_special_text_bytes(raw)
        self.assertEqual(parsed["cpp_source"], "built_in_file_refused")
        self.assertEqual(parsed["payload_count"], 6)
        self.assertTrue(ext.validate_special_text_bytes(raw))

    def test_comments_only_resolves_built_in(self) -> None:
        raw = b"; comment only\n\n; another\n"
        parsed = ext.parse_special_text_bytes(raw)
        self.assertEqual(parsed["cpp_source"], "built_in")
        self.assertEqual(parsed["payload_count"], 0)
        self.assertTrue(ext.validate_special_text_bytes(raw))

    def test_control_byte_in_payload_refused(self) -> None:
        mutated = list(SYNTH_LINES)
        mutated[3] = "Synthetic\tline with tab control character."
        raw = ("\n".join(["; " + SYNTH_HEADER, *mutated]) + "\n").encode("utf-8")
        parsed = ext.parse_special_text_bytes(raw)
        self.assertEqual(parsed["cpp_source"], "built_in_file_refused")
        errs = ext.validate_special_text_bytes(raw)
        self.assertTrue(any("SpecialLineOk" in e for e in errs))

    def test_overlong_and_short_lines_refused(self) -> None:
        for bad_line in ("short", "X" * 401):
            mutated = list(SYNTH_LINES)
            mutated[2] = bad_line
            raw = ("\n".join(["; " + SYNTH_HEADER, *mutated]) + "\n").encode("utf-8")
            parsed = ext.parse_special_text_bytes(raw)
            self.assertEqual(parsed["cpp_source"], "built_in_file_refused")
            self.assertTrue(ext.validate_special_text_bytes(raw))

    def test_non_ascii_rejected(self) -> None:
        mutated = list(SYNTH_LINES)
        mutated[0] = "Synthetic line with caf\u00e9 character."
        raw = ("\n".join(["; " + SYNTH_HEADER, *mutated]) + "\n").encode("utf-8")
        errs = ext.validate_special_text_bytes(raw, require_ascii=True)
        self.assertTrue(any("non-ASCII" in e for e in errs))

    def test_expected_lines_mismatch_detected(self) -> None:
        raw = ext.format_special_text(SYNTH_LINES, header=SYNTH_HEADER)
        altered = list(SYNTH_LINES)
        altered[6] = "Different expected description for attribute seven."
        errs = ext.validate_special_text_bytes(raw, expected_lines=altered)
        self.assertTrue(any("payload line 7" in e for e in errs))


class TestDlstringsAndEndToEndCli(unittest.TestCase):
    def test_dlstrings_truncation_errors(self) -> None:
        with self.assertRaises(ext.SpecialTextError):
            ext.parse_dlstrings_bytes(b"\x01\x00\x00")
        with self.assertRaises(ext.SpecialTextError):
            ext.parse_dlstrings_bytes(struct.pack("<II", 5, 100))

    def test_formid_list_validation(self) -> None:
        self.assertEqual(
            ext.parse_formid_list([f"{fid:08X}" for fid in SYNTH_FORMIDS]),
            SYNTH_FORMIDS,
        )
        with self.assertRaises(ext.SpecialTextError):
            ext.parse_formid_list(SYNTH_FORMIDS[:6])
        with self.assertRaises(ext.SpecialTextError):
            ext.parse_formid_list([SYNTH_FORMIDS[0]] * 7)
        with self.assertRaises(ext.SpecialTextError):
            ext.parse_formid_list([True, *SYNTH_FORMIDS[1:]])
        with self.assertRaises(ext.SpecialTextError):
            ext.parse_formid_list(["NOT_HEX", *SYNTH_FORMIDS[1:]])

    def test_end_to_end_localized_esm_with_ba2_and_loose_dlstrings(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_special_text_") as td:
            root = Path(td)
            esm_path = root / "SynthMaster.esm"
            dl_path = root / "SynthMaster_en.DLSTRINGS"
            ba2_path = root / "SynthMaster - Interface.ba2"
            out_loose = root / "out_loose" / "FO4SFPipboyMenuText.txt"
            out_ba2 = root / "out_ba2" / "FO4SFPipboyMenuText.txt"
            cfg_path = root / "config.json"

            # Put a CRLF in entry 1 to verify newline collapsing works end-to-end.
            dl_entries = {
                100 + i: (
                    SYNTH_LINES[i].replace(" description", "\r\ndescription")
                    if i == 1
                    else SYNTH_LINES[i]
                ).encode("cp1252")
                for i in range(7)
            }
            dl_bytes = _build_dlstrings(dl_entries)
            dl_path.write_bytes(dl_bytes)
            ba2_path.write_bytes(
                _build_gnrl_ba2("STRINGS\\SynthMaster_en.DLSTRINGS", dl_bytes, compress=True)
            )
            _build_synthetic_esm(
                esm_path,
                localized=True,
                descriptions=[
                    (SYNTH_FORMIDS[i], "", 100 + i, i % 2 == 0)
                    for i in range(7)
                ],
            )

            # Route 1: loose --dlstrings + --formids
            buf1 = io.StringIO()
            with contextlib.redirect_stdout(buf1):
                rc = ext.main(
                    [
                        "--fo4-esm",
                        str(esm_path),
                        "--dlstrings",
                        str(dl_path),
                        "--formids",
                        ",".join(f"{fid:08X}" for fid in SYNTH_FORMIDS),
                        "--private-header",
                        SYNTH_HEADER,
                        "--out",
                        str(out_loose),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertIn("WROTE ", buf1.getvalue())
            self.assertEqual(
                ext.validate_special_text_bytes(
                    out_loose.read_bytes(), expected_lines=SYNTH_LINES
                ),
                [],
            )

            # Route 2: --interface-ba2 WITHOUT --dlstrings-entry (auto-resolved from ESM stem)
            out_ba2_auto = root / "out_ba2_auto" / "FO4SFPipboyMenuText.txt"
            buf_auto = io.StringIO()
            with contextlib.redirect_stdout(buf_auto):
                rc_auto = ext.main(
                    [
                        "--fo4-esm",
                        str(esm_path),
                        "--interface-ba2",
                        str(ba2_path),
                        "--formids",
                        ",".join(f"{fid:08X}" for fid in SYNTH_FORMIDS),
                        "--private-header",
                        SYNTH_HEADER,
                        "--out",
                        str(out_ba2_auto),
                    ]
                )
            self.assertEqual(rc_auto, 0)
            self.assertEqual(out_loose.read_bytes(), out_ba2_auto.read_bytes())

            # Route 3: --config + --interface-ba2 + --check
            cfg_path.write_text(
                json.dumps(
                    {
                        "fo4_esm": str(esm_path),
                        "interface_ba2": str(ba2_path),
                        "dlstrings_entry": "STRINGS\\SynthMaster_en.DLSTRINGS",
                        "formids": [f"{fid:08X}" for fid in SYNTH_FORMIDS],
                        "private_header": SYNTH_HEADER,
                        "out": str(out_ba2),
                    }
                ),
                encoding="utf-8",
            )
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                self.assertEqual(ext.main(["--config", str(cfg_path)]), 0)
            self.assertEqual(out_loose.read_bytes(), out_ba2.read_bytes())

            buf3 = io.StringIO()
            with contextlib.redirect_stdout(buf3):
                self.assertEqual(
                    ext.main(["--config", str(cfg_path), "--check", str(out_ba2)]),
                    0,
                )
            self.assertIn("PASS:", buf3.getvalue())

            # Plant a fault and verify --check exits non-zero
            out_ba2.write_bytes(ext.UTF8_BOM + out_ba2.read_bytes())
            buf4 = io.StringIO()
            with contextlib.redirect_stdout(buf4):
                self.assertEqual(
                    ext.main(["--config", str(cfg_path), "--check", str(out_ba2)]),
                    1,
                )
            self.assertIn("FAIL:", buf4.getvalue())

    def test_unlocalized_esm_direct_desc(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_special_unloc_") as td:
            root = Path(td)
            esm_path = root / "SynthUnloc.esm"
            _build_synthetic_esm(
                esm_path,
                localized=False,
                descriptions=[(SYNTH_FORMIDS[i], SYNTH_LINES[i], None, False) for i in range(7)],
            )
            rows = ext.read_avif_descriptions(str(esm_path), SYNTH_FORMIDS, dlstrings=None)
            self.assertEqual([r["text"] for r in rows], SYNTH_LINES)

    def test_refuse_unsafe_output_paths(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_unsafe_") as td:
            root = Path(td)
            git_dir = root / "repo"
            (git_dir / ".git").mkdir(parents=True)
            with self.assertRaises(ext.SpecialTextError):
                ext.refuse_unsafe_output_path(git_dir / "out.txt")

            game_dir = root / "game"
            (game_dir / "Data").mkdir(parents=True)
            (game_dir / "Starfield.exe").write_bytes(b"MZ")
            with self.assertRaises(ext.SpecialTextError):
                ext.refuse_unsafe_output_path(game_dir / "Data" / "out.txt")


if __name__ == "__main__":
    unittest.main()
