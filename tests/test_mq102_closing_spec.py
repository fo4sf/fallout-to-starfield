"""Synthetic unit tests for scripts/quests/validate_mq102_closing_spec.py.

Uses purely synthetic placeholder records, text, and temporary synthetic WEM
buffers; contains zero real game data, zero real FormIDs, and zero local paths.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO / "scripts" / "quests"))

import validate_mq102_closing_spec as val  # noqa: E402


def _make_synthetic_wem(vorb_samples: int = 88200, *, fmt_tag: int = 0xFFFF, channels: int = 1, rate: int = 44100) -> bytes:
    """Build a minimal synthetic RIFF/WAVE Vorbis WEM buffer for offline unit tests."""
    fmt_payload = bytearray(66)
    struct.pack_into("<HHI", fmt_payload, 0, fmt_tag, channels, rate)
    struct.pack_into("<I", fmt_payload, 0x18, vorb_samples)
    data_payload = b"\x55" * 64
    chunks = (
        b"fmt " + struct.pack("<I", len(fmt_payload)) + bytes(fmt_payload)
        + b"data" + struct.pack("<I", len(data_payload)) + data_payload
    )
    return b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks


def _sex_cond(sex_val: int) -> dict:
    lbl = "0:Male" if sex_val == 0 else "1:Female"
    return {
        "function_id": 70,
        "function_name": "GetIsSex",
        "run_on": "Reference(00000014:SynthPlayerRef)",
        "run_on_type": 2,
        "reference_fo4_id": "00000014",
        "param1": sex_val,
        "param1_label": lbl,
        "param2": 0,
        "param2_label": "",
        "operator": "==",
        "comparison_value": 1.0,
        "logic": "AND",
        "expr": f"Reference(00000014:SynthPlayerRef).GetIsSex({lbl}) == 1",
    }


def _build_synthetic_spec(wem_dir: Path | None = None) -> dict:
    """Construct a complete, schema-valid synthetic two-wheel closing scene spec."""
    clips_catalog: list[dict] = []
    clip_by_id: dict[str, dict] = {}

    def add_clip(cid: str, role: str, samples: int = 88200) -> dict:
        idx = len(clips_catalog) + 1
        raw = _make_synthetic_wem(samples)
        digest = hashlib.sha256(raw).hexdigest().upper()
        folder = {
            "codsworth": "synth_robotvoice",
            "player_female": "synth_playerfemale",
            "player_male": "synth_playermale",
        }[role]
        staged_path = (wem_dir / f"{cid}.wem") if wem_dir is not None else Path(f"/synthetic/{folder}/{cid}.wem")
        if wem_dir is not None:
            staged_path.write_bytes(raw)
        entry = {
            "index": idx,
            "clip_id": cid,
            "speaker_role": role,
            "required_for_mission_ba2": role == "codsworth",
            "fo4_fuz_path": f"Sound/Voice/Synth.esm/{folder}/{cid}_1.fuz",
            "ba2_rel_path": f"sound/voice/synthmission.esm/{folder}/{cid}.wem",
            "staged_source_path": str(staged_path),
            "size_bytes": len(raw),
            "sha256": digest,
            "duration_sec": round(samples / 44100.0, 3),
            "vorb_samples": samples,
            "sample_rate": 44100,
            "channels": 1,
            "format_tag_hex": "0xFFFF",
            "duplicate_audio_note": None,
        }
        clips_catalog.append(entry)
        clip_by_id[cid] = entry
        return entry

    # Create 17 synthetic Codsworth clips + 8 female player + 8 male player clips
    c_greet_0 = add_clip("00aa0001", "codsworth", 88200)
    c_greet_m = add_clip("00aa0002", "codsworth", 66150)
    c_greet_f = add_clip("00aa0003", "codsworth", 66150)

    c_w1_pos_m = add_clip("00aa0004", "codsworth", 110250)
    c_w1_pos_f = add_clip("00aa0005", "codsworth", 110250)
    c_w1_neg_m = add_clip("00aa0006", "codsworth", 110250)
    c_w1_neg_f = add_clip("00aa0007", "codsworth", 110250)
    c_w1_neu_m = add_clip("00aa0008", "codsworth", 110250)
    c_w1_neu_f = add_clip("00aa0009", "codsworth", 110250)
    c_w1_qst_0 = add_clip("00aa000a", "codsworth", 110250)

    c_w2_pos_m = add_clip("00aa000b", "codsworth", 99225)
    c_w2_pos_f = add_clip("00aa000c", "codsworth", 99225)
    c_w2_neg_m = add_clip("00aa000d", "codsworth", 99225)
    c_w2_neg_f = add_clip("00aa000e", "codsworth", 99225)
    c_w2_neu_0 = add_clip("00aa000f", "codsworth", 99225)
    c_w2_qst_0 = add_clip("00aa0010", "codsworth", 132300)
    c_farewell = add_clip("00aa0011", "codsworth", 77175)

    p_f_clips = [add_clip(f"00aa010{i}", "player_female", 44100) for i in range(1, 9)]
    p_m_clips = [add_clip(f"00aa020{i}", "player_male", 44100) for i in range(1, 9)]

    index_rows: list[dict] = []

    def add_idx(sec: str, ssec: str, sc_id: str, d_id: str, i_id: str, spk: str, vc: str, sex: str | None, cids: list[str]) -> None:
        index_rows.append(
            {
                "row_index": len(index_rows) + 1,
                "section": sec,
                "spec_section": ssec,
                "fo4_scene_id": sc_id,
                "fo4_dial_id": d_id,
                "fo4_info_id": i_id,
                "shared_dnam_fo4_id": "",
                "speaker": spk,
                "voicing": vc,
                "player_sex": sex,
                "clip_ids": cids,
            }
        )

    add_idx("GroupHeader:SynthGreet", "forced_greet", "00AA1000", "00AA0100", "00AA0101", "GroupCond", "group_header", None, [])
    add_idx("SynthGreet", "forced_greet", "00AA1000", "00AA0100", "00AA0102", "Codsworth", "voiced_codsworth", None, [c_greet_0["clip_id"]])
    add_idx("SynthGreet", "forced_greet", "00AA1000", "00AA0100", "00AA0103", "Codsworth", "voiced_codsworth", "male", [c_greet_m["clip_id"]])
    add_idx("SynthGreet", "forced_greet", "00AA1000", "00AA0100", "00AA0104", "Codsworth", "voiced_codsworth", "female", [c_greet_f["clip_id"]])

    def make_w1_branch(slot: str, order: int, idx_p: int, pdial: str, ndial: str, pinfo: str, replies_spec: list[tuple[str, str | None, dict]]) -> dict:
        pf = p_f_clips[idx_p]["clip_id"]
        pm = p_m_clips[idx_p]["clip_id"]
        add_idx("SynthWheel", "wheel_1", "00AA1000", pdial, pinfo, "Player", "player_unvoiced", None, [pf, pm])
        reps = []
        for rord, (riid, sex, clip) in enumerate(replies_spec, 1):
            conds = [_sex_cond(0 if sex == "male" else 1)] if sex else []
            reps.append(
                {
                    "order": rord,
                    "fo4_info_id": riid,
                    "fo4_dial_id": ndial,
                    "speaker": "Codsworth",
                    "voicing": "voiced_codsworth",
                    "player_sex": sex,
                    "voice_clip_id": clip["clip_id"],
                    "voice_file": clip["ba2_rel_path"],
                    "duration_sec": clip["duration_sec"],
                    "text": f"Synthetic wheel 1 reply {slot} {sex or 'neutral'}.",
                    "conditions": conds,
                    "enam_flags": "0x0000",
                    "enam_flags_raw": 0,
                    "next_phase": "wheel_2",
                }
            )
            add_idx("SynthWheel", "wheel_1", "00AA1000", ndial, riid, "Codsworth", "voiced_codsworth", sex, [clip["clip_id"]])
        return {
            "slot": slot,
            "order": order,
            "fo4_dial_id": pdial,
            "fo4_player_dial_id": pdial,
            "fo4_npc_dial_id": ndial,
            "rnam_prompt": f"Synth W1 {slot}",
            "player_line": {
                "fo4_info_id": pinfo,
                "fo4_dial_id": pdial,
                "speaker": "Player",
                "voicing": "player_unvoiced",
                "optional_player_clips": {"female": pf, "male": pm},
                "text": f"Synthetic player line W1 {slot}.",
                "conditions": [],
                "enam_flags": "0x4000(PlayerTopic)",
                "enam_flags_raw": 16384,
            },
            "npc_replies": reps,
        }

    w1_branches = [
        make_w1_branch("positive", 1, 0, "00AA0201", "00AA0211", "00AA0221", [("00AA0231", "male", c_w1_pos_m), ("00AA0232", "female", c_w1_pos_f)]),
        make_w1_branch("negative", 2, 1, "00AA0202", "00AA0212", "00AA0222", [("00AA0233", "male", c_w1_neg_m), ("00AA0234", "female", c_w1_neg_f)]),
        make_w1_branch("neutral", 3, 2, "00AA0203", "00AA0213", "00AA0223", [("00AA0235", "male", c_w1_neu_m), ("00AA0236", "female", c_w1_neu_f)]),
        make_w1_branch("question", 4, 3, "00AA0204", "00AA0214", "00AA0224", [("00AA0237", None, c_w1_qst_0)]),
    ]

    def make_w2_branch(slot: str, order: int, idx_p: int, pdial: str, ndial: str, pinfo: str, loops: bool, replies_spec: list[tuple[str, str | None, dict]]) -> dict:
        pf = p_f_clips[idx_p]["clip_id"]
        pm = p_m_clips[idx_p]["clip_id"]
        add_idx("SynthWheel", "wheel_2", "00AA1000", pdial, pinfo, "Player", "player_unvoiced", None, [pf, pm])
        reps = []
        stage_tgt = None if loops else {"quest_edid": "SYNTH_RobotQuest01", "stage": 100}
        for rord, (riid, sex, clip) in enumerate(replies_spec, 1):
            conds = [_sex_cond(0 if sex == "male" else 1)] if sex else []
            reps.append(
                {
                    "order": rord,
                    "fo4_info_id": riid,
                    "fo4_dial_id": ndial,
                    "speaker": "Codsworth",
                    "voicing": "voiced_codsworth",
                    "player_sex": sex,
                    "voice_clip_id": clip["clip_id"],
                    "voice_file": clip["ba2_rel_path"],
                    "duration_sec": clip["duration_sec"],
                    "text": f"Synthetic wheel 2 reply {slot} {sex or 'neutral'}.",
                    "conditions": conds,
                    "enam_flags": "0x0000",
                    "enam_flags_raw": 0,
                    "tiqs_fo4": None if loops else {"on_begin_stage": -1, "on_end_stage": 200},
                    "fo4_nam0_phase_jump": "SynthQuestions" if loops else "",
                    "fo4_tif_fragment": "SynthFragment: RevealMarker" if loops else "",
                    "map_marker_reveal": "SynthMarker_AddToMap_False" if loops else None,
                    "loops_to_phase": "wheel_2" if loops else None,
                    "ends_scene": not loops,
                    "sets_quest_stage": stage_tgt,
                }
            )
            add_idx("SynthWheel", "wheel_2", "00AA1000", ndial, riid, "Codsworth", "voiced_codsworth", sex, [clip["clip_id"]])
        return {
            "slot": slot,
            "order": order,
            "fo4_dial_id": pdial,
            "fo4_player_dial_id": pdial,
            "fo4_npc_dial_id": ndial,
            "rnam_prompt": f"Synth W2 {slot}",
            "ends_scene": not loops,
            "loops_to_phase": "wheel_2" if loops else None,
            "fo4_nam0_phase_jump": "SynthQuestions" if loops else "",
            "map_marker_reveal": "SynthMarker_AddToMap_False" if loops else None,
            "sets_quest_stage": stage_tgt,
            "player_line": {
                "fo4_info_id": pinfo,
                "fo4_dial_id": pdial,
                "speaker": "Player",
                "voicing": "player_unvoiced",
                "optional_player_clips": {"female": pf, "male": pm},
                "text": f"Synthetic player line W2 {slot}.",
                "conditions": [],
                "enam_flags": "0x4000(PlayerTopic)",
                "enam_flags_raw": 16384,
            },
            "npc_replies": reps,
        }

    w2_branches = [
        make_w2_branch("positive", 1, 4, "00AA0301", "00AA0311", "00AA0321", False, [("00AA0331", "male", c_w2_pos_m), ("00AA0332", "female", c_w2_pos_f)]),
        make_w2_branch("negative", 2, 5, "00AA0302", "00AA0312", "00AA0322", False, [("00AA0333", "male", c_w2_neg_m), ("00AA0334", "female", c_w2_neg_f)]),
        make_w2_branch("neutral", 3, 6, "00AA0303", "00AA0313", "00AA0323", False, [("00AA0335", None, c_w2_neu_0)]),
        make_w2_branch("question", 4, 7, "00AA0304", "00AA0314", "00AA0324", True, [("00AA0336", None, c_w2_qst_0)]),
    ]

    add_idx("SynthFarewell", "farewell_search03", "00AA1001", "00AA0401", "00AA0402", "Codsworth", "voiced_codsworth", None, [c_farewell["clip_id"]])

    return {
        "schema_version": "1.0",
        "allocation_policy": "claude_assigns_new_ids_in_mission_esm",
        "fo4_source": {
            "esm": "SynthSource.esm",
            "scene_id": "00AA1000",
            "scene_edid": "SYNTH_RobotSearch02",
            "greeting_dial_id": "00AA0100",
            "return_home_pack_id": "00AA1002",
            "return_home_pack_edid": "SYNTH_ReturnHomePack",
        },
        "fix3b_handoff": {
            "codsworth_quest_edid": "SYNTH_RobotQuest01",
            "farewell_stage": 100,
            "voice_type_edid": "SYNTH_RobotVoice",
            "walk_home_behavior": "reuses_fix3b_walk_home_no_duplicate_package",
            "starfield_runtime_voice_playback": "UNKNOWN",
            "starfield_runtime_two_wheel_loop": "UNKNOWN",
        },
        "forced_greet": {
            "fo4_dial_id": "00AA0100",
            "dial_subtype": "GREE",
            "group_header": {
                "fo4_info_id": "00AA0101",
                "fo4_dial_id": "00AA0100",
                "enam_flags": "0x0100",
                "enam_flags_raw": 256,
                "conditions": [],
            },
            "branches": [
                {
                    "order": 1,
                    "fo4_info_id": "00AA0102",
                    "fo4_dial_id": "00AA0100",
                    "gnam_group_fo4_id": "00AA0101",
                    "speaker": "Codsworth",
                    "voicing": "voiced_codsworth",
                    "voice_clip_id": c_greet_0["clip_id"],
                    "voice_file": c_greet_0["ba2_rel_path"],
                    "duration_sec": c_greet_0["duration_sec"],
                    "text": "Synthetic greeting neutral.",
                    "conditions": [],
                    "starts_scene_fo4_id": "00AA1000",
                    "tiqs_fo4": {"on_begin_stage": 105, "on_end_stage": -1},
                    "enam_flags": "0x0104",
                    "enam_flags_raw": 260,
                    "player_sex": None,
                },
                {
                    "order": 2,
                    "fo4_info_id": "00AA0103",
                    "fo4_dial_id": "00AA0100",
                    "gnam_group_fo4_id": "00AA0101",
                    "speaker": "Codsworth",
                    "voicing": "voiced_codsworth",
                    "voice_clip_id": c_greet_m["clip_id"],
                    "voice_file": c_greet_m["ba2_rel_path"],
                    "duration_sec": c_greet_m["duration_sec"],
                    "text": "Synthetic greeting male.",
                    "conditions": [_sex_cond(0)],
                    "starts_scene_fo4_id": "00AA1000",
                    "tiqs_fo4": None,
                    "enam_flags": "0x0100",
                    "enam_flags_raw": 256,
                    "player_sex": "male",
                },
                {
                    "order": 3,
                    "fo4_info_id": "00AA0104",
                    "fo4_dial_id": "00AA0100",
                    "gnam_group_fo4_id": "00AA0101",
                    "speaker": "Codsworth",
                    "voicing": "voiced_codsworth",
                    "voice_clip_id": c_greet_f["clip_id"],
                    "voice_file": c_greet_f["ba2_rel_path"],
                    "duration_sec": c_greet_f["duration_sec"],
                    "text": "Synthetic greeting female.",
                    "conditions": [_sex_cond(1)],
                    "starts_scene_fo4_id": "00AA1000",
                    "tiqs_fo4": None,
                    "enam_flags": "0x0100",
                    "enam_flags_raw": 256,
                    "player_sex": "female",
                },
            ],
        },
        "wheel_1": {
            "phase_index": 0,
            "fo4_phase_name": "",
            "fo4_action_index": 1,
            "branches": w1_branches,
        },
        "wheel_2": {
            "phase_index": 1,
            "fo4_phase_name": "SynthQuestions",
            "fo4_action_index": 4,
            "branches": w2_branches,
        },
        "farewell_search03": {
            "fo4_scene_id": "00AA1001",
            "fo4_scene_edid": "SYNTH_RobotSearch03",
            "fo4_return_home_pack_id": "00AA1002",
            "fo4_return_home_pack_edid": "SYNTH_ReturnHomePack",
            "fix3b_reconciliation": "reuses_fix3b_walk_home_no_duplicate_package",
            "line": {
                "fo4_info_id": "00AA0402",
                "fo4_dial_id": "00AA0401",
                "speaker": "Codsworth",
                "voicing": "voiced_codsworth",
                "player_sex": None,
                "voice_clip_id": c_farewell["clip_id"],
                "voice_file": c_farewell["ba2_rel_path"],
                "duration_sec": c_farewell["duration_sec"],
                "text": "Synthetic farewell line.",
                "conditions": [],
                "enam_flags": "0x0000",
                "enam_flags_raw": 0,
            },
        },
        "sir_mum_pairs": [
            {"pair_index": 1, "section": "forced_greet", "slot": "greeting", "male_fo4_info_id": "00AA0103", "male_voice_clip_id": c_greet_m["clip_id"], "male_sex_value": 0, "female_fo4_info_id": "00AA0104", "female_voice_clip_id": c_greet_f["clip_id"], "female_sex_value": 1},
            {"pair_index": 2, "section": "wheel_1", "slot": "positive", "male_fo4_info_id": "00AA0231", "male_voice_clip_id": c_w1_pos_m["clip_id"], "male_sex_value": 0, "female_fo4_info_id": "00AA0232", "female_voice_clip_id": c_w1_pos_f["clip_id"], "female_sex_value": 1},
            {"pair_index": 3, "section": "wheel_1", "slot": "negative", "male_fo4_info_id": "00AA0233", "male_voice_clip_id": c_w1_neg_m["clip_id"], "male_sex_value": 0, "female_fo4_info_id": "00AA0234", "female_voice_clip_id": c_w1_neg_f["clip_id"], "female_sex_value": 1},
            {"pair_index": 4, "section": "wheel_1", "slot": "neutral", "male_fo4_info_id": "00AA0235", "male_voice_clip_id": c_w1_neu_m["clip_id"], "male_sex_value": 0, "female_fo4_info_id": "00AA0236", "female_voice_clip_id": c_w1_neu_f["clip_id"], "female_sex_value": 1},
            {"pair_index": 5, "section": "wheel_2", "slot": "positive", "male_fo4_info_id": "00AA0331", "male_voice_clip_id": c_w2_pos_m["clip_id"], "male_sex_value": 0, "female_fo4_info_id": "00AA0332", "female_voice_clip_id": c_w2_pos_f["clip_id"], "female_sex_value": 1},
            {"pair_index": 6, "section": "wheel_2", "slot": "negative", "male_fo4_info_id": "00AA0333", "male_voice_clip_id": c_w2_neg_m["clip_id"], "male_sex_value": 0, "female_fo4_info_id": "00AA0334", "female_voice_clip_id": c_w2_neg_f["clip_id"], "female_sex_value": 1},
        ],
        "all_37_infos_index": index_rows,
        "clips_catalog": clips_catalog,
    }


class TestMq102ClosingSpecValidator(unittest.TestCase):
    def test_valid_synthetic_spec_passes_schema_and_semantics(self) -> None:
        spec = _build_synthetic_spec()
        errs = val.validate_spec(spec)
        self.assertEqual(errs, [])

    def test_valid_synthetic_spec_passes_with_disk_wem_verification(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mq102_test_wems_") as td:
            spec = _build_synthetic_spec(Path(td))
            errs = val.validate_spec(spec, verify_files=True)
            self.assertEqual(errs, [])

    def test_corrupted_wem_file_fails_verify_files(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mq102_test_badwem_") as td:
            td_path = Path(td)
            spec = _build_synthetic_spec(td_path)
            bad_path = Path(spec["clips_catalog"][0]["staged_source_path"])
            bad_path.write_bytes(_make_synthetic_wem(88200, fmt_tag=0x0001))
            errs = val.validate_spec(spec, verify_files=True)
            self.assertTrue(any("fmt tag" in e or "sha256" in e for e in errs), errs)

    def test_rejects_missing_forced_greet(self) -> None:
        spec = _build_synthetic_spec()
        del spec["forced_greet"]
        errs = val.validate_spec(spec)
        self.assertTrue(any("forced_greet" in e for e in errs), errs)

    def test_rejects_missing_wheel1_slot(self) -> None:
        spec = _build_synthetic_spec()
        spec["wheel_1"]["branches"].pop()
        errs = val.validate_spec(spec)
        self.assertTrue(any("minItems" in e or "missing required slots" in e for e in errs), errs)

    def test_rejects_missing_wheel2_loop(self) -> None:
        spec = _build_synthetic_spec()
        q = next(b for b in spec["wheel_2"]["branches"] if b["slot"] == "question")
        q["loops_to_phase"] = None
        q["ends_scene"] = True
        q["sets_quest_stage"] = {"quest_edid": "SYNTH_RobotQuest01", "stage": 100}
        for r in q["npc_replies"]:
            r["loops_to_phase"] = None
            r["ends_scene"] = True
            r["sets_quest_stage"] = {"quest_edid": "SYNTH_RobotQuest01", "stage": 100}
        errs = val.validate_spec(spec)
        self.assertTrue(any("looping branch" in e for e in errs), errs)

    def test_rejects_missing_farewell_exit(self) -> None:
        spec = _build_synthetic_spec()
        for b in spec["wheel_2"]["branches"]:
            b["ends_scene"] = False
            b["loops_to_phase"] = "wheel_2"
            b["fo4_nam0_phase_jump"] = "SynthQuestions"
            b["sets_quest_stage"] = None
            for r in b["npc_replies"]:
                r["ends_scene"] = False
                r["loops_to_phase"] = "wheel_2"
                r["sets_quest_stage"] = None
        errs = val.validate_spec(spec)
        self.assertTrue(any("farewell exit" in e for e in errs), errs)

    def test_rejects_unvoiced_npc_line(self) -> None:
        spec = _build_synthetic_spec()
        spec["wheel_1"]["branches"][0]["npc_replies"][0]["voicing"] = "unvoiced"
        spec["wheel_1"]["branches"][0]["npc_replies"][0]["voice_clip_id"] = ""
        errs = val.validate_spec(spec)
        self.assertTrue(any("voiced_codsworth" in e for e in errs), errs)

    def test_rejects_unlabelled_player_line_without_clip(self) -> None:
        spec = _build_synthetic_spec()
        pline = spec["wheel_1"]["branches"][0]["player_line"]
        pline["voicing"] = "unknown_mode"
        pline.pop("optional_player_clips", None)
        errs = val.validate_spec(spec)
        self.assertTrue(any("player" in e.lower() for e in errs), errs)

    def test_rejects_player_voiced_without_clip_id(self) -> None:
        spec = _build_synthetic_spec()
        pline = spec["wheel_1"]["branches"][0]["player_line"]
        pline["voicing"] = "player_voiced"
        pline["voice_clip_id"] = None
        errs = val.validate_spec(spec)
        self.assertTrue(any("player_voiced" in e for e in errs), errs)

    def test_rejects_fewer_than_six_sir_mum_pairs(self) -> None:
        spec = _build_synthetic_spec()
        spec["sir_mum_pairs"].pop()
        errs = val.validate_spec(spec)
        self.assertTrue(any("sir_mum_pairs" in e for e in errs), errs)

    def test_rejects_broken_sir_mum_get_is_sex_condition(self) -> None:
        spec = _build_synthetic_spec()
        w2_pos = next(b for b in spec["wheel_2"]["branches"] if b["slot"] == "positive")
        fem = next(r for r in w2_pos["npc_replies"] if r["player_sex"] == "female")
        fem["conditions"] = []
        errs = val.validate_spec(spec)
        self.assertTrue(any("GetIsSex(1)" in e for e in errs), errs)

    def test_rejects_owned_formids_in_multiple_formats(self) -> None:
        for bad_token in ("01000819", "01000BEA", "02010002", "0x01000BE6", "0xBEA", "0xBE9", "0xBA1"):
            with self.subTest(bad_token=bad_token):
                spec = _build_synthetic_spec()
                spec["fix3b_handoff"]["walk_home_behavior"] = f"ref_{bad_token}_test"
                errs = val.validate_spec(spec)
                self.assertTrue(any("owned-formid" in e for e in errs), f"{bad_token}: {errs}")

    def test_allows_decimal_sizes_and_sha256_digests_without_false_positive(self) -> None:
        spec = _build_synthetic_spec()
        spec["fix3b_handoff"]["walk_home_behavior"] = "date_20261215_bytes_2007222_clean"
        errs = val.validate_spec(spec)
        self.assertEqual(errs, [])

    def test_rejects_missing_catalog_clip_reference(self) -> None:
        spec = _build_synthetic_spec()
        spec["wheel_1"]["branches"][3]["npc_replies"][0]["voice_clip_id"] = "00aa9999"
        errs = val.validate_spec(spec)
        self.assertTrue(any("not found in clips_catalog" in e for e in errs), errs)

    def test_schema_validator_primitives_cover_bool_vs_int_and_additional_props(self) -> None:
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["count", "ratio"],
            "properties": {
                "count": {"type": "integer", "minimum": 1, "maximum": 5},
                "ratio": {"type": "number", "exclusiveMinimum": 0},
            },
        }
        self.assertEqual(val.validate_json_schema({"count": 3, "ratio": 0.5}, schema), [])
        self.assertTrue(val.validate_json_schema({"count": True, "ratio": 0.5}, schema))
        self.assertTrue(val.validate_json_schema({"count": 3, "ratio": 0}, schema))
        self.assertTrue(val.validate_json_schema({"count": 3, "ratio": 0.5, "extra": 1}, schema))

    def test_cli_write_schema_and_selftest_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mq102_cli_test_") as td:
            td_path = Path(td)
            spec = _build_synthetic_spec(td_path)
            spec_path = td_path / "synth-spec.json"
            schema_path = td_path / "synth.schema.json"
            spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_w = val.main(["--write-schema", str(schema_path)])
            self.assertEqual(rc_w, 0)
            self.assertTrue(schema_path.is_file())

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_s = val.main(["--spec", str(spec_path), "--schema", str(schema_path), "--verify-files", "--selftest"])
            self.assertEqual(rc_s, 0, buf.getvalue())
            self.assertIn("SELFTEST: PASS", buf.getvalue())

            # Validate CLI fail path on broken copy
            bad_spec = copy.deepcopy(spec)
            bad_spec["fix3b_handoff"]["walk_home_behavior"] = "leaks_01000BEA"
            bad_path = td_path / "bad-spec.json"
            bad_path.write_text(json.dumps(bad_spec, indent=2), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_f = val.main(["--spec", str(bad_path), "--schema", str(schema_path)])
            self.assertEqual(rc_f, 1, buf.getvalue())
            self.assertIn("VALIDATE: FAIL", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
