"""Synthetic unit tests for scripts/actors/decode_bptd_bpd2.py.

Uses purely synthetic in-memory/temporary binary BPTD ESM fixtures (no game assets or strings).
"""
from __future__ import annotations

import contextlib
import io
import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts" / "actors"))

import decode_bptd_bpd2 as dec  # noqa: E402


def _sub(sig: bytes, data: bytes) -> bytes:
    assert len(sig) == 4
    return sig + struct.pack("<H", len(data)) + data


def _zstr(text: str) -> bytes:
    return text.encode("utf-8") + b"\x00"


def _pack_bpd2(
    *,
    damage_mult: float = 1.0,
    flags: int = 0x00,
    part_type: int = 0x00,
    health_percent: int = 25,
    actor_value: int = 0,
    to_hit_chance: int = 100,
    cripple_art: int = 0,
    cripple_debris: int = 0,
    cripple_expl: int = 0,
    cripple_impact: int = 0,
    cripple_scale: float = 1.0,
    cripple_debris_count: int = 0,
    cripple_decal_count: int = 0,
) -> bytes:
    return dec.BPD2_STRUCT.pack(
        damage_mult,
        flags,
        part_type,
        health_percent,
        actor_value,
        to_hit_chance,
        cripple_art,
        cripple_debris,
        cripple_expl,
        cripple_impact,
        cripple_scale,
        cripple_debris_count,
        cripple_decal_count,
    )


def _make_record(sig: bytes, form_id: int, payload: bytes, *, flags: int = 0, compress: bool = False) -> bytes:
    if compress:
        flags |= dec.COMPRESSED_RECORD_FLAG
        body = struct.pack("<I", len(payload)) + zlib.compress(payload)
    else:
        body = payload
    hdr = struct.pack("<4sIIIIHH", sig, len(body), flags, form_id, 0, 581, 0)
    return hdr + body


def _make_grup(label: bytes, body: bytes, group_type: int = 0) -> bytes:
    hdr = struct.pack("<4sI4sIII", b"GRUP", 24 + len(body), label, group_type, 0, 0)
    return hdr + body


def _build_synthetic_esm(
    bptd_specs: list[dict],
    *,
    localized: bool = False,
    compress: bool = False,
) -> bytes:
    tes4_flags = 0x01 | (dec.LOCALIZED_PLUGIN_FLAG if localized else 0)
    tes4_payload = _sub(b"HEDR", struct.pack("<fII", 0.96, len(bptd_specs), 0x800))
    tes4 = _make_record(b"TES4", 0, tes4_payload, flags=tes4_flags)

    bptd_chunks: list[bytes] = []
    for spec in bptd_specs:
        subs = [
            _sub(b"EDID", _zstr(spec["edid"])),
            _sub(b"MODL", _zstr(spec.get("model", r"Synthetic\Actor\skeleton_ref.nif"))),
        ]
        for idx, pt in enumerate(spec["parts"]):
            if localized:
                bptn_bytes = struct.pack("<I", 0x1000 + idx)
            else:
                bptn_bytes = _zstr(pt.get("bptn", pt["bpnn"]))
            subs.append(_sub(b"BPTN", bptn_bytes))
            subs.append(_sub(b"BPNN", _zstr(pt["bpnn"])))
            subs.append(_sub(b"BPNT", _zstr(pt.get("bpnt", pt["bpnn"]))))
            if pt.get("bpni"):
                subs.append(_sub(b"BPNI", _zstr(pt["bpni"])))
            subs.append(_sub(b"BPD2", pt["bpd2"]))
            if pt.get("nam4"):
                subs.append(_sub(b"NAM4", _zstr(pt["nam4"])))
            if pt.get("enam"):
                subs.append(_sub(b"ENAM", _zstr(pt["enam"])))
            if pt.get("fnam"):
                subs.append(_sub(b"FNAM", _zstr(pt["fnam"])))
        bptd_chunks.append(
            _make_record(b"BPTD", spec["form_id"], b"".join(subs), compress=compress)
        )

    # Include an unrelated dummy GRUP before BPTD to verify skipping works cleanly.
    dummy_rec = _make_record(b"GLOB", 0x01000999, _sub(b"EDID", _zstr("SyntheticGlob")))
    glob_grup = _make_grup(b"GLOB", dummy_rec)
    bptd_grup = _make_grup(b"BPTD", b"".join(bptd_chunks))
    return tes4 + glob_grup + bptd_grup


class TestDecodeBptdBpd2(unittest.TestCase):
    def test_parse_bpd2_exact_fields(self) -> None:
        raw = _pack_bpd2(
            damage_mult=2.0,
            flags=0x22,  # HitReaction | OnCripple
            part_type=0x03,  # LookAt
            health_percent=15,
            actor_value=0x00001234,
            to_hit_chance=75,
            cripple_art=0x0000AA01,
            cripple_debris=0x0000AA02,
            cripple_expl=0x0000AA03,
            cripple_impact=0x0000AA04,
            cripple_scale=1.5,
            cripple_debris_count=3,
            cripple_decal_count=2,
        )
        self.assertEqual(len(raw), 34)
        decoded = dec.parse_bpd2(raw)
        self.assertEqual(decoded.subrecord, "BPD2")
        self.assertEqual(decoded.damage_mult, 2.0)
        self.assertEqual(decoded.flags, 0x22)
        self.assertEqual(decoded.flag_names, ["HitReaction", "OnCripple"])
        self.assertEqual(decoded.part_type, 0x03)
        self.assertEqual(decoded.part_type_name, "LookAt")
        self.assertEqual(decoded.health_percent, 15)
        self.assertEqual(decoded.actor_value_form_id, 0x00001234)
        self.assertEqual(decoded.to_hit_chance, 75)
        self.assertEqual(decoded.on_cripple_art_object, 0x0000AA01)
        self.assertEqual(decoded.on_cripple_debris, 0x0000AA02)
        self.assertEqual(decoded.on_cripple_explosion, 0x0000AA03)
        self.assertEqual(decoded.on_cripple_impact_data, 0x0000AA04)
        self.assertEqual(decoded.on_cripple_debris_scale, 1.5)
        self.assertEqual(decoded.on_cripple_debris_count, 3)
        self.assertEqual(decoded.on_cripple_decal_count, 2)

    def test_parse_bpd2_rejects_wrong_length(self) -> None:
        with self.assertRaises(ValueError):
            dec.parse_bpd2(b"\x00" * 33)
        with self.assertRaises(ValueError):
            dec.parse_bpd2(b"\x00" * 35)

    def test_parse_bpnd_legacy_101_bytes(self) -> None:
        buf = bytearray(101)
        struct.pack_into("<f", buf, 0, 1.25)
        struct.pack_into("<BBBIB", buf, 64, 0x28, 0x01, 15, 0x00000999, 40)
        decoded = dec.parse_bpnd(bytes(buf))
        self.assertEqual(decoded.subrecord, "BPND")
        self.assertEqual(decoded.damage_mult, 1.25)
        self.assertEqual(decoded.flags, 0x28)
        self.assertEqual(decoded.part_type, 0x01)
        self.assertEqual(decoded.part_type_name, "Head1")
        self.assertEqual(decoded.health_percent, 15)
        self.assertEqual(decoded.actor_value_form_id, 0x00000999)
        self.assertEqual(decoded.to_hit_chance, 40)

    def test_resolve_part_type_forms(self) -> None:
        self.assertEqual(dec.resolve_part_type("0x01"), 0x01)
        self.assertEqual(dec.resolve_part_type("3"), 0x03)
        self.assertEqual(dec.resolve_part_type("Head1"), 0x01)
        self.assertEqual(dec.resolve_part_type("LookAt"), 0x03)
        self.assertEqual(dec.resolve_part_type("LeftArm"), 0x06)
        self.assertEqual(dec.resolve_part_type("RightLeg"), 0x0D)
        with self.assertRaises(ValueError):
            dec.resolve_part_type("NotARealPartType")
        with self.assertRaises(ValueError):
            dec.resolve_part_type("300")

    def test_validation_fails_head1_on_chest_and_passes_on_eye_stalk(self) -> None:
        buggy_esm = _build_synthetic_esm(
            [
                {
                    "form_id": 0x01000A01,
                    "edid": "SyntheticHoverBotBptd",
                    "parts": [
                        {"bpnn": "Chest", "bpd2": _pack_bpd2(part_type=0x01, health_percent=5)},
                        {"bpnn": "Spine2", "bpd2": _pack_bpd2(part_type=0x00, health_percent=25)},
                        {"bpnn": "EyeStalk_0", "bpd2": _pack_bpd2(part_type=0x06, health_percent=25)},
                        {"bpnn": "EyeStalk_1", "bpd2": _pack_bpd2(part_type=0x06, health_percent=25)},
                        {"bpnn": "Root", "bpd2": _pack_bpd2(part_type=0x12, health_percent=25)},
                    ],
                }
            ]
        )
        fixed_esm = _build_synthetic_esm(
            [
                {
                    "form_id": 0x01000A01,
                    "edid": "SyntheticHoverBotBptd",
                    "parts": [
                        {"bpnn": "Chest", "bpd2": _pack_bpd2(part_type=0x00, health_percent=50)},
                        {"bpnn": "Spine2", "bpd2": _pack_bpd2(part_type=0x10, health_percent=25)},
                        {"bpnn": "EyeStalk_0", "bpd2": _pack_bpd2(part_type=0x01, health_percent=15)},
                        {"bpnn": "EyeStalk_1", "bpd2": _pack_bpd2(part_type=0x03, health_percent=15)},
                        {"bpnn": "Root", "bpd2": _pack_bpd2(part_type=0x12, health_percent=25)},
                    ],
                }
            ],
            compress=True,
        )

        with tempfile.TemporaryDirectory(prefix="test_bptd_") as td:
            buggy_path = Path(td) / "buggy.esm"
            fixed_path = Path(td) / "fixed.esm"
            buggy_path.write_bytes(buggy_esm)
            fixed_path.write_bytes(fixed_esm)

            # Buggy fixture MUST FAIL both --check-no-head-on-node Chest and --require-part-type LookAt
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc_buggy = dec.main(
                    [
                        str(buggy_path),
                        "--form-id",
                        "01000A01",
                        "--check-no-head-on-node",
                        "Chest",
                        "--require-part-type",
                        "LookAt",
                    ]
                )
            self.assertEqual(rc_buggy, 1)
            self.assertIn("forbidden PartType=0x01", err_buf.getvalue())
            self.assertIn("lacks required PartType=0x03", err_buf.getvalue())

            # Fixed compressed fixture MUST PASS all checks
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc_fixed = dec.main(
                    [
                        str(fixed_path),
                        "--form-id",
                        "01000A01",
                        "--format",
                        "json",
                        "--check-no-head-on-node",
                        "Chest",
                        "--require-part-type",
                        "LookAt",
                        "--require-node-part-type",
                        "EyeStalk_0=Head1",
                    ]
                )
            self.assertEqual(rc_fixed, 0, msg=err_buf.getvalue())
            parsed = json.loads(out_buf.getvalue())
            self.assertEqual(len(parsed), 1)
            self.assertEqual(parsed[0]["edid"], "SyntheticHoverBotBptd")
            parts_by_node = {p["bpnn"]: p["data"]["part_type"] for p in parsed[0]["parts"]}
            self.assertEqual(parts_by_node["Chest"], 0x00)
            self.assertEqual(parts_by_node["EyeStalk_0"], 0x01)
            self.assertEqual(parts_by_node["EyeStalk_1"], 0x03)

    def test_localized_bptn_and_tsv_output(self) -> None:
        raw_esm = _build_synthetic_esm(
            [
                {
                    "form_id": 0x00001111,
                    "edid": "SyntheticLocalizedBptd",
                    "parts": [
                        {
                            "bpnn": "HeadNode",
                            "bpnt": "HeadTarget",
                            "bpni": "HeadIK",
                            "nam4": "GoreBone",
                            "bpd2": _pack_bpd2(part_type=0x01, damage_mult=2.0),
                        }
                    ],
                }
            ],
            localized=True,
        )
        with tempfile.TemporaryDirectory(prefix="test_bptd_loc_") as td:
            p = Path(td) / "loc.esm"
            p.write_bytes(raw_esm)
            recs = dec.read_bptd_records(p)
            self.assertEqual(len(recs), 1)
            self.assertTrue(recs[0].localized)
            self.assertEqual(recs[0].parts[0].bptn, "strid:0x00001000")
            self.assertEqual(recs[0].parts[0].bpni, "HeadIK")
            self.assertEqual(recs[0].parts[0].nam4, "GoreBone")
            tsv = dec.format_tsv(recs)
            lines = tsv.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn("HeadNode\tHeadTarget\tHeadIK\tBPD2\t0x01\tHead1", lines[1])

    def test_validation_fails_when_no_bptd_matched(self) -> None:
        raw_esm = _build_synthetic_esm(
            [
                {
                    "form_id": 0x01000A02,
                    "edid": "SyntheticOnlyOne",
                    "parts": [{"bpnn": "Root", "bpd2": _pack_bpd2(part_type=0x12)}],
                }
            ]
        )
        with tempfile.TemporaryDirectory(prefix="test_bptd_miss_") as td:
            p = Path(td) / "one.esm"
            p.write_bytes(raw_esm)
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = dec.main(
                    [
                        str(p),
                        "--form-id",
                        "01000FFF",
                        "--check-no-head-on-node",
                        "Chest",
                    ]
                )
            self.assertEqual(rc, 1)
            self.assertIn("no matching BPTD records found", err_buf.getvalue())

    def test_bpnn_only_multipart_does_not_drop_parts_or_false_pass(self) -> None:
        payload = (
            _sub(b"EDID", _zstr("SyntheticNoBptnMulti"))
            + _sub(b"BPNN", _zstr("EyeStalk_0"))
            + _sub(b"BPD2", _pack_bpd2(part_type=0x03))
            + _sub(b"BPNN", _zstr("Chest"))
            + _sub(b"BPD2", _pack_bpd2(part_type=0x01))
        )
        rec = dec._decode_bptd_record(0x01000A10, 0, 581, payload, False)
        self.assertEqual(len(rec.parts), 2)
        self.assertEqual(rec.parts[0].bpnn, "EyeStalk_0")
        self.assertEqual(rec.parts[0].data.part_type, 0x03)
        self.assertEqual(rec.parts[1].bpnn, "Chest")
        self.assertEqual(rec.parts[1].data.part_type, 0x01)
        errs = dec.validate_bptd_records([rec], no_head_on_nodes=["Chest"], require_part_types=[0x03])
        self.assertEqual(len(errs), 1)
        self.assertIn("forbidden PartType=0x01", errs[0])

    def test_malformed_subrecords_and_xxxx_extended_size(self) -> None:
        # Trailing truncated subrecord header must raise
        with self.assertRaises(ValueError):
            dec._parse_subrecords(_sub(b"EDID", _zstr("Trail")) + b"BPD")
        # Dangling XXXX at EOF must raise
        with self.assertRaises(ValueError):
            dec._parse_subrecords(_sub(b"EDID", _zstr("Dangling")) + _sub(b"XXXX", struct.pack("<I", 12)))
        # Valid XXXX extended-size subrecord must decode cleanly
        big_text = b"A" * 70 + b"\x00"
        subs = dec._parse_subrecords(
            _sub(b"XXXX", struct.pack("<I", len(big_text)))
            + b"EDID"
            + struct.pack("<H", 0)
            + big_text
        )
        self.assertEqual(subs, [(b"EDID", big_text)])

    def test_truncated_grup_and_compressed_size_mismatch_raise(self) -> None:
        tes4 = _make_record(b"TES4", 0, _sub(b"HEDR", struct.pack("<fII", 0.96, 2, 0x800)), flags=0x01)
        r_a = _make_record(
            b"BPTD",
            0x01000A20,
            _sub(b"EDID", _zstr("RecA"))
            + _sub(b"BPTN", _zstr("Eye"))
            + _sub(b"BPNN", _zstr("Eye"))
            + _sub(b"BPD2", _pack_bpd2(part_type=0x03)),
        )
        r_b = _make_record(
            b"BPTD",
            0x01000A21,
            _sub(b"EDID", _zstr("RecB"))
            + _sub(b"BPTN", _zstr("Chest"))
            + _sub(b"BPNN", _zstr("Chest"))
            + _sub(b"BPD2", _pack_bpd2(part_type=0x01)),
        )
        full_grup = _make_grup(b"BPTD", r_a + r_b)
        trunc_esm = tes4 + full_grup[: -len(r_b)]

        # Compressed record whose 4-byte uncompressed length disagrees with zlib output
        raw_pay = (
            _sub(b"EDID", _zstr("BadComp"))
            + _sub(b"BPTN", _zstr("Root"))
            + _sub(b"BPNN", _zstr("Root"))
            + _sub(b"BPD2", _pack_bpd2(part_type=0x12))
        )
        bad_comp_body = struct.pack("<I", len(raw_pay) + 10) + zlib.compress(raw_pay)
        bad_comp_rec = struct.pack(
            "<4sIIIIHH", b"BPTD", len(bad_comp_body), dec.COMPRESSED_RECORD_FLAG, 0x01000A22, 0, 581, 0
        ) + bad_comp_body
        bad_comp_esm = tes4 + _make_grup(b"BPTD", bad_comp_rec)

        with tempfile.TemporaryDirectory(prefix="test_bptd_trunc_") as td:
            p1 = Path(td) / "trunc.esm"
            p1.write_bytes(trunc_esm)
            with self.assertRaises(ValueError):
                dec.read_bptd_records(p1)

            p2 = Path(td) / "bad_comp.esm"
            p2.write_bytes(bad_comp_esm)
            with self.assertRaises(ValueError):
                dec.read_bptd_records(p2)

    def test_check_unique_part_types_catches_duplicates(self) -> None:
        dup_esm = _build_synthetic_esm(
            [
                {
                    "form_id": 0x01000A30,
                    "edid": "SyntheticDupTorso",
                    "parts": [
                        {"bpnn": "Chest", "bpd2": _pack_bpd2(part_type=0x00)},
                        {"bpnn": "Spine2", "bpd2": _pack_bpd2(part_type=0x00)},
                        {"bpnn": "EyeStalk_0", "bpd2": _pack_bpd2(part_type=0x01)},
                        {"bpnn": "EyeStalk_1", "bpd2": _pack_bpd2(part_type=0x03)},
                    ],
                }
            ]
        )
        uniq_esm = _build_synthetic_esm(
            [
                {
                    "form_id": 0x01000A30,
                    "edid": "SyntheticUniqueParts",
                    "parts": [
                        {"bpnn": "Chest", "bpd2": _pack_bpd2(part_type=0x00)},
                        {"bpnn": "Spine2", "bpd2": _pack_bpd2(part_type=0x10)},
                        {"bpnn": "EyeStalk_0", "bpd2": _pack_bpd2(part_type=0x01)},
                        {"bpnn": "EyeStalk_1", "bpd2": _pack_bpd2(part_type=0x03)},
                    ],
                }
            ]
        )
        with tempfile.TemporaryDirectory(prefix="test_bptd_uniq_") as td:
            p_dup = Path(td) / "dup.esm"
            p_uniq = Path(td) / "uniq.esm"
            p_dup.write_bytes(dup_esm)
            p_uniq.write_bytes(uniq_esm)

            out_buf, err_buf = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc_dup = dec.main(
                    [
                        str(p_dup),
                        "--quiet",
                        "--check-no-head-on-node",
                        "Chest",
                        "--require-part-type",
                        "LookAt",
                        "--check-unique-part-types",
                    ]
                )
            self.assertEqual(rc_dup, 1)
            self.assertIn("duplicate PartType=0x00 (Torso)", err_buf.getvalue())

            out_buf, err_buf = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc_uniq = dec.main(
                    [
                        str(p_uniq),
                        "--quiet",
                        "--check-no-head-on-node",
                        "Chest",
                        "--require-part-type",
                        "LookAt",
                        "--check-unique-part-types",
                    ]
                )
            self.assertEqual(rc_uniq, 0, msg=err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
