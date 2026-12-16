"""JSON Schema definition and semantic validator for the MQ102 closing scene spec.

Pure Python standard library only. Contains zero game data, zero FormIDs from
any game plugin, and zero owner-specific filesystem paths.

Usage:
  python.exe -I -B scripts/quests/validate_mq102_closing_spec.py --spec <spec.json>
  python.exe -I -B scripts/quests/validate_mq102_closing_spec.py --spec <spec.json> --verify-files
  python.exe -I -B scripts/quests/validate_mq102_closing_spec.py --spec <spec.json> --selftest
  python.exe -I -B scripts/quests/validate_mq102_closing_spec.py --write-schema <out.schema.json>
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

REQUIRED_SLOTS = ("positive", "negative", "neutral", "question")
REQUIRED_SLOTS_SET = frozenset(REQUIRED_SLOTS)

# Regexes rejecting local plugin FormIDs (01xxxxxx / 02xxxxxx or 0xBE* / 0xBA* / 0xBF* allocations).
# Hex lookaround prevents false hits inside 64-char SHA-256 hex digests.
_RE_OWNED_FULL_FID = re.compile(
    r"(?<![0-9A-Fa-f])(?:0x0?[12][0-9A-Fa-f]{6}|0[12]0[0-9A-Fa-f]{5})(?![0-9A-Fa-f])",
    re.IGNORECASE,
)
_RE_OWNED_SHORT_FID = re.compile(r"(?<![0-9A-Fa-f])0x(?:00)?(?:ba|be|bf)[0-9A-Fa-f](?![0-9A-Fa-f])", re.IGNORECASE)

_FO4_ID_PATTERN = r"^[0-9A-Fa-f]{8}$"
_FO4_ID_OR_EMPTY_PATTERN = r"^(?:[0-9A-Fa-f]{8})?$"
_CLIP_ID_PATTERN = r"^[0-9a-f]{8}$"
_SHA256_PATTERN = r"^[0-9A-F]{64}$"

MQ102_CLOSING_SPEC_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "MQ102ClosingSceneSpec",
    "description": "Data-only two-wheel dialogue specification for the closing robot search scene.",
    "type": "object",
    "additionalProperties": False,
    "required": [
        "schema_version",
        "allocation_policy",
        "fo4_source",
        "fix3b_handoff",
        "forced_greet",
        "wheel_1",
        "wheel_2",
        "farewell_search03",
        "sir_mum_pairs",
        "all_37_infos_index",
        "clips_catalog",
    ],
    "properties": {
        "_private": {"type": "string", "minLength": 1},
        "schema_version": {"const": "1.0"},
        "allocation_policy": {"const": "claude_assigns_new_ids_in_mission_esm"},
        "fo4_source": {"$ref": "#/$defs/fo4Source"},
        "fix3b_handoff": {"$ref": "#/$defs/fix3bHandoff"},
        "forced_greet": {"$ref": "#/$defs/forcedGreet"},
        "wheel_1": {"$ref": "#/$defs/wheel1"},
        "wheel_2": {"$ref": "#/$defs/wheel2"},
        "farewell_search03": {"$ref": "#/$defs/farewellSearch03"},
        "companion_sections": {"$ref": "#/$defs/companionSections"},
        "sir_mum_pairs": {
            "type": "array",
            "minItems": 6,
            "items": {"$ref": "#/$defs/sirMumPair"},
        },
        "all_37_infos_index": {
            "type": "array",
            "minItems": 1,
            "items": {"$ref": "#/$defs/infoIndexEntry"},
        },
        "clips_catalog": {
            "type": "array",
            "minItems": 1,
            "items": {"$ref": "#/$defs/clipCatalogEntry"},
        },
    },
    "$defs": {
        "fo4Source": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "esm",
                "scene_id",
                "scene_edid",
                "greeting_dial_id",
                "return_home_pack_id",
                "return_home_pack_edid",
            ],
            "properties": {
                "esm": {"type": "string", "minLength": 1},
                "esm_sha256": {"type": "string", "pattern": _SHA256_PATTERN},
                "quest_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "quest_edid": {"type": "string", "minLength": 1},
                "main_quest_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "main_quest_edid": {"type": "string", "minLength": 1},
                "scene_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "scene_edid": {"type": "string", "minLength": 1},
                "scene_flags_hex": {"type": "string", "pattern": r"^0x[0-9A-Fa-f]{8}$"},
                "scene_flag_names": {"type": "array", "items": {"type": "string"}},
                "scene_scqs": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["on_begin_stage", "on_end_stage"],
                    "properties": {
                        "on_begin_stage": {"type": "integer"},
                        "on_end_stage": {"type": "integer"},
                    },
                },
                "greeting_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "farewell_scene_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "farewell_scene_edid": {"type": "string", "minLength": 1},
                "return_home_pack_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "return_home_pack_edid": {"type": "string", "minLength": 1},
                "forcegreet_pack_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "forcegreet_pack_edid": {"type": "string", "minLength": 1},
            },
        },
        "fix3bHandoff": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "codsworth_quest_edid",
                "farewell_stage",
                "voice_type_edid",
                "walk_home_behavior",
                "starfield_runtime_voice_playback",
                "starfield_runtime_two_wheel_loop",
            ],
            "properties": {
                "target_plugin": {"type": "string", "minLength": 1},
                "target_voice_archive": {"type": "string", "minLength": 1},
                "codsworth_quest_edid": {"type": "string", "minLength": 1},
                "codsworth_npc_edid": {"type": "string", "minLength": 1},
                "codsworth_keeper_quest_edid": {"type": "string", "minLength": 1},
                "min00_quest_edid": {"type": "string", "minLength": 1},
                "farewell_stage": {"type": "integer", "minimum": 1},
                "voice_type_edid": {"type": "string", "minLength": 1},
                "player_voice_policy": {"type": "string", "minLength": 1},
                "walk_home_behavior": {"type": "string", "minLength": 1},
                "walk_home_symbolic_refs": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "walk_home_pack_edid",
                        "yard_sandbox_pack_edid",
                        "home_marker_edid",
                        "home_mode_global_edid",
                    ],
                    "properties": {
                        "walk_home_pack_edid": {"type": "string", "minLength": 1},
                        "yard_sandbox_pack_edid": {"type": "string", "minLength": 1},
                        "home_marker_edid": {"type": "string", "minLength": 1},
                        "home_mode_global_edid": {"type": "string", "minLength": 1},
                    },
                },
                "red_rocket_reveal_behavior": {"type": "string", "minLength": 1},
                "duplicate_audio_note": {"type": "string", "minLength": 1},
                "starfield_runtime_voice_playback": {"enum": ["UNKNOWN", "MEASURED"]},
                "starfield_runtime_two_wheel_loop": {"enum": ["UNKNOWN", "MEASURED"]},
                "starfield_runtime_gendered_getissex": {"enum": ["UNKNOWN", "MEASURED"]},
                "starfield_runtime_walk_home_handoff": {"enum": ["UNKNOWN", "MEASURED"]},
                "starfield_runtime_red_rocket_addtomap": {"enum": ["UNKNOWN", "MEASURED"]},
            },
        },
        "condition": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "function_id",
                "function_name",
                "run_on",
                "param1",
                "param2",
                "operator",
                "comparison_value",
                "logic",
                "expr",
            ],
            "properties": {
                "function_id": {"type": "integer", "minimum": 0},
                "function_name": {"type": "string", "minLength": 1},
                "run_on": {"type": "string", "minLength": 1},
                "run_on_type": {"type": "integer", "minimum": 0},
                "reference_fo4_id": {"type": ["string", "null"], "pattern": _FO4_ID_PATTERN},
                "param1": {"type": "integer"},
                "param1_label": {"type": "string"},
                "param2": {"type": "integer"},
                "param2_label": {"type": "string"},
                "operator": {"enum": ["==", "!=", ">", ">=", "<", "<="]},
                "comparison_value": {"type": "number"},
                "logic": {"enum": ["AND", "OR"]},
                "expr": {"type": "string", "minLength": 1},
            },
        },
        "tiqsPair": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "required": ["on_begin_stage", "on_end_stage"],
            "properties": {
                "on_begin_stage": {"type": "integer"},
                "on_end_stage": {"type": "integer"},
            },
        },
        "questStageTarget": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "required": ["quest_edid", "stage"],
            "properties": {
                "quest_edid": {"type": "string", "minLength": 1},
                "stage": {"type": "integer", "minimum": 1},
            },
        },
        "groupHeader": {
            "type": "object",
            "additionalProperties": False,
            "required": ["fo4_info_id", "conditions", "enam_flags"],
            "properties": {
                "fo4_info_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "enam_flags": {"type": "string"},
                "enam_flags_raw": {"type": "integer", "minimum": 0},
                "conditions": {"type": "array", "items": {"$ref": "#/$defs/condition"}},
            },
        },
        "forcedGreetBranch": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "order",
                "fo4_info_id",
                "fo4_dial_id",
                "speaker",
                "voicing",
                "voice_clip_id",
                "voice_file",
                "duration_sec",
                "text",
                "conditions",
                "starts_scene_fo4_id",
                "player_sex",
            ],
            "properties": {
                "order": {"type": "integer", "minimum": 1},
                "fo4_info_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "gnam_group_fo4_id": {"type": "string", "pattern": _FO4_ID_OR_EMPTY_PATTERN},
                "speaker": {"const": "Codsworth"},
                "voicing": {"const": "voiced_codsworth"},
                "voice_clip_id": {"type": "string", "pattern": _CLIP_ID_PATTERN},
                "voice_file": {"type": "string", "minLength": 1},
                "duration_sec": {"type": "number", "exclusiveMinimum": 0},
                "text": {"type": "string", "minLength": 1},
                "conditions": {"type": "array", "items": {"$ref": "#/$defs/condition"}},
                "starts_scene_fo4_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "tiqs_fo4": {"$ref": "#/$defs/tiqsPair"},
                "enam_flags": {"type": "string"},
                "enam_flags_raw": {"type": "integer", "minimum": 0},
                "player_sex": {"enum": ["male", "female", None]},
            },
        },
        "forcedGreet": {
            "type": "object",
            "additionalProperties": False,
            "required": ["group_header", "branches"],
            "properties": {
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "dial_subtype": {"type": "string", "minLength": 1},
                "group_header": {"$ref": "#/$defs/groupHeader"},
                "branches": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"$ref": "#/$defs/forcedGreetBranch"},
                },
            },
        },
        "optionalPlayerClips": {
            "type": "object",
            "additionalProperties": False,
            "required": ["female", "male"],
            "properties": {
                "female": {"type": "string", "pattern": _CLIP_ID_PATTERN},
                "male": {"type": "string", "pattern": _CLIP_ID_PATTERN},
            },
        },
        "playerLine": {
            "type": "object",
            "additionalProperties": False,
            "required": ["fo4_info_id", "speaker", "voicing", "text", "conditions"],
            "properties": {
                "fo4_info_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "speaker": {"const": "Player"},
                "voicing": {"enum": ["player_unvoiced", "player_voiced"]},
                "voice_clip_id": {"type": ["string", "null"], "pattern": _CLIP_ID_PATTERN},
                "optional_player_clips": {"$ref": "#/$defs/optionalPlayerClips"},
                "rnam_prompt": {"type": "string"},
                "text": {"type": "string", "minLength": 1},
                "conditions": {"type": "array", "items": {"$ref": "#/$defs/condition"}},
                "enam_flags": {"type": "string"},
                "enam_flags_raw": {"type": "integer", "minimum": 0},
            },
        },
        "wheel1NpcReply": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "order",
                "fo4_info_id",
                "fo4_dial_id",
                "speaker",
                "voicing",
                "player_sex",
                "voice_clip_id",
                "voice_file",
                "duration_sec",
                "text",
                "conditions",
                "next_phase",
            ],
            "properties": {
                "order": {"type": "integer", "minimum": 1},
                "fo4_info_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "speaker": {"const": "Codsworth"},
                "voicing": {"const": "voiced_codsworth"},
                "player_sex": {"enum": ["male", "female", None]},
                "voice_clip_id": {"type": "string", "pattern": _CLIP_ID_PATTERN},
                "voice_file": {"type": "string", "minLength": 1},
                "duration_sec": {"type": "number", "exclusiveMinimum": 0},
                "text": {"type": "string", "minLength": 1},
                "conditions": {"type": "array", "items": {"$ref": "#/$defs/condition"}},
                "enam_flags": {"type": "string"},
                "enam_flags_raw": {"type": "integer", "minimum": 0},
                "next_phase": {"const": "wheel_2"},
            },
        },
        "wheel1Branch": {
            "type": "object",
            "additionalProperties": False,
            "required": ["slot", "order", "fo4_dial_id", "rnam_prompt", "player_line", "npc_replies"],
            "properties": {
                "slot": {"enum": list(REQUIRED_SLOTS)},
                "order": {"type": "integer", "minimum": 1, "maximum": 4},
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_player_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_npc_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "rnam_prompt": {"type": "string", "minLength": 1},
                "player_line": {"$ref": "#/$defs/playerLine"},
                "npc_replies": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"$ref": "#/$defs/wheel1NpcReply"},
                },
            },
        },
        "wheel1": {
            "type": "object",
            "additionalProperties": False,
            "required": ["phase_index", "fo4_phase_name", "branches"],
            "properties": {
                "phase_index": {"const": 0},
                "fo4_phase_name": {"type": "string"},
                "fo4_action_index": {"type": "integer", "minimum": 1},
                "branches": {
                    "type": "array",
                    "minItems": 4,
                    "maxItems": 4,
                    "items": {"$ref": "#/$defs/wheel1Branch"},
                },
            },
        },
        "wheel2NpcReply": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "order",
                "fo4_info_id",
                "fo4_dial_id",
                "speaker",
                "voicing",
                "player_sex",
                "voice_clip_id",
                "voice_file",
                "duration_sec",
                "text",
                "conditions",
                "ends_scene",
                "loops_to_phase",
            ],
            "properties": {
                "order": {"type": "integer", "minimum": 1},
                "fo4_info_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "speaker": {"const": "Codsworth"},
                "voicing": {"const": "voiced_codsworth"},
                "player_sex": {"enum": ["male", "female", None]},
                "voice_clip_id": {"type": "string", "pattern": _CLIP_ID_PATTERN},
                "voice_file": {"type": "string", "minLength": 1},
                "duration_sec": {"type": "number", "exclusiveMinimum": 0},
                "text": {"type": "string", "minLength": 1},
                "conditions": {"type": "array", "items": {"$ref": "#/$defs/condition"}},
                "enam_flags": {"type": "string"},
                "enam_flags_raw": {"type": "integer", "minimum": 0},
                "tiqs_fo4": {"$ref": "#/$defs/tiqsPair"},
                "fo4_nam0_phase_jump": {"type": "string"},
                "fo4_tif_fragment": {"type": "string"},
                "map_marker_reveal": {"type": ["string", "null"]},
                "loops_to_phase": {"enum": ["wheel_2", None]},
                "ends_scene": {"type": "boolean"},
                "sets_quest_stage": {"$ref": "#/$defs/questStageTarget"},
            },
        },
        "wheel2Branch": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "slot",
                "order",
                "fo4_dial_id",
                "rnam_prompt",
                "ends_scene",
                "loops_to_phase",
                "player_line",
                "npc_replies",
            ],
            "properties": {
                "slot": {"enum": list(REQUIRED_SLOTS)},
                "order": {"type": "integer", "minimum": 1, "maximum": 4},
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_player_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_npc_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "rnam_prompt": {"type": "string", "minLength": 1},
                "ends_scene": {"type": "boolean"},
                "loops_to_phase": {"enum": ["wheel_2", None]},
                "fo4_nam0_phase_jump": {"type": "string"},
                "map_marker_reveal": {"type": ["string", "null"]},
                "sets_quest_stage": {"$ref": "#/$defs/questStageTarget"},
                "player_line": {"$ref": "#/$defs/playerLine"},
                "npc_replies": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"$ref": "#/$defs/wheel2NpcReply"},
                },
            },
        },
        "wheel2": {
            "type": "object",
            "additionalProperties": False,
            "required": ["phase_index", "fo4_phase_name", "branches"],
            "properties": {
                "phase_index": {"const": 1},
                "fo4_phase_name": {"type": "string", "minLength": 1},
                "fo4_action_index": {"type": "integer", "minimum": 1},
                "branches": {
                    "type": "array",
                    "minItems": 4,
                    "maxItems": 4,
                    "items": {"$ref": "#/$defs/wheel2Branch"},
                },
            },
        },
        "simpleNpcLine": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "fo4_info_id",
                "fo4_dial_id",
                "speaker",
                "voicing",
                "voice_clip_id",
                "voice_file",
                "duration_sec",
                "text",
                "conditions",
            ],
            "properties": {
                "fo4_info_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "shared_dnam_fo4_id": {"type": "string", "pattern": _FO4_ID_OR_EMPTY_PATTERN},
                "gnam_group_fo4_id": {"type": "string", "pattern": _FO4_ID_OR_EMPTY_PATTERN},
                "starts_scene_fo4_id": {"type": "string", "pattern": _FO4_ID_OR_EMPTY_PATTERN},
                "tiqs_fo4": {"$ref": "#/$defs/tiqsPair"},
                "speaker": {"const": "Codsworth"},
                "voicing": {"const": "voiced_codsworth"},
                "player_sex": {"enum": ["male", "female", None]},
                "voice_clip_id": {"type": "string", "pattern": _CLIP_ID_PATTERN},
                "voice_file": {"type": "string", "minLength": 1},
                "duration_sec": {"type": "number", "exclusiveMinimum": 0},
                "text": {"type": "string", "minLength": 1},
                "conditions": {"type": "array", "items": {"$ref": "#/$defs/condition"}},
                "enam_flags": {"type": "string"},
                "enam_flags_raw": {"type": "integer", "minimum": 0},
                "slot": {"type": "string"},
            },
        },
        "farewellSearch03": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "fo4_scene_id",
                "fo4_scene_edid",
                "fo4_return_home_pack_id",
                "fo4_return_home_pack_edid",
                "fix3b_reconciliation",
                "line",
            ],
            "properties": {
                "fo4_scene_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_scene_edid": {"type": "string", "minLength": 1},
                "fo4_return_home_pack_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_return_home_pack_edid": {"type": "string", "minLength": 1},
                "fix3b_reconciliation": {"type": "string", "minLength": 1},
                "line": {"$ref": "#/$defs/simpleNpcLine"},
            },
        },
        "companionSections": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "alt_entry_already_searched": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["player_line", "npc_replies"],
                    "properties": {
                        "note": {"type": "string"},
                        "player_line": {"$ref": "#/$defs/playerLine"},
                        "npc_replies": {
                            "type": "array",
                            "items": {"$ref": "#/$defs/simpleNpcLine"},
                        },
                    },
                },
                "post_closing_hello": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["group_header", "lines"],
                    "properties": {
                        "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                        "group_header": {"$ref": "#/$defs/groupHeader"},
                        "lines": {
                            "type": "array",
                            "items": {"$ref": "#/$defs/simpleNpcLine"},
                        },
                    },
                },
                "context_search01": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["fo4_scene_id", "fo4_scene_edid", "lines"],
                    "properties": {
                        "fo4_scene_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                        "fo4_scene_edid": {"type": "string", "minLength": 1},
                        "lines": {
                            "type": "array",
                            "items": {"$ref": "#/$defs/simpleNpcLine"},
                        },
                    },
                },
            },
        },
        "sirMumPair": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "pair_index",
                "section",
                "slot",
                "male_fo4_info_id",
                "male_voice_clip_id",
                "male_sex_value",
                "female_fo4_info_id",
                "female_voice_clip_id",
                "female_sex_value",
            ],
            "properties": {
                "pair_index": {"type": "integer", "minimum": 1},
                "section": {"enum": ["forced_greet", "wheel_1", "wheel_2"]},
                "slot": {"enum": ["greeting", "positive", "negative", "neutral", "question"]},
                "male_fo4_info_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "male_voice_clip_id": {"type": "string", "pattern": _CLIP_ID_PATTERN},
                "male_sex_value": {"const": 0},
                "female_fo4_info_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "female_voice_clip_id": {"type": "string", "pattern": _CLIP_ID_PATTERN},
                "female_sex_value": {"const": 1},
            },
        },
        "infoIndexEntry": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "row_index",
                "section",
                "spec_section",
                "fo4_dial_id",
                "fo4_info_id",
                "speaker",
                "voicing",
                "clip_ids",
            ],
            "properties": {
                "row_index": {"type": "integer", "minimum": 1},
                "section": {"type": "string", "minLength": 1},
                "spec_section": {
                    "enum": [
                        "forced_greet",
                        "wheel_1",
                        "wheel_2",
                        "farewell_search03",
                        "alt_entry_already_searched",
                        "post_closing_hello",
                        "context_search01",
                    ]
                },
                "fo4_scene_id": {"type": "string", "pattern": _FO4_ID_OR_EMPTY_PATTERN},
                "fo4_dial_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "fo4_info_id": {"type": "string", "pattern": _FO4_ID_PATTERN},
                "shared_dnam_fo4_id": {"type": "string", "pattern": _FO4_ID_OR_EMPTY_PATTERN},
                "speaker": {"enum": ["Codsworth", "Player", "GroupCond"]},
                "voicing": {"enum": ["voiced_codsworth", "player_unvoiced", "player_voiced", "group_header"]},
                "player_sex": {"enum": ["male", "female", None]},
                "clip_ids": {"type": "array", "items": {"type": "string", "pattern": _CLIP_ID_PATTERN}},
            },
        },
        "clipCatalogEntry": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "index",
                "clip_id",
                "speaker_role",
                "fo4_fuz_path",
                "ba2_rel_path",
                "staged_source_path",
                "size_bytes",
                "sha256",
                "duration_sec",
            ],
            "properties": {
                "index": {"type": "integer", "minimum": 1},
                "clip_id": {"type": "string", "pattern": _CLIP_ID_PATTERN},
                "speaker_role": {"enum": ["codsworth", "player_female", "player_male"]},
                "required_for_mission_ba2": {"type": "boolean"},
                "fo4_fuz_path": {"type": "string", "minLength": 1},
                "ba2_rel_path": {"type": "string", "minLength": 1},
                "staged_source_path": {"type": "string", "minLength": 1},
                "size_bytes": {"type": "integer", "minimum": 44},
                "sha256": {"type": "string", "pattern": _SHA256_PATTERN},
                "duration_sec": {"type": "number", "exclusiveMinimum": 0},
                "vorb_samples": {"type": "integer", "minimum": 1},
                "sample_rate": {"const": 44100},
                "channels": {"const": 1},
                "format_tag_hex": {"const": "0xFFFF"},
                "duplicate_audio_note": {"type": ["string", "null"]},
            },
        },
    },
}


# ---------------------------------------------------------------------------
# Pure Python stdlib JSON Schema validator
# ---------------------------------------------------------------------------

def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    return False


def _resolve_ref(ref: str, root_schema: dict[str, Any]) -> dict[str, Any]:
    if not ref.startswith("#/"):
        raise ValueError(f"Unsupported external $ref: {ref}")
    cur: Any = root_schema
    for part in ref[2:].split("/"):
        cur = cur[part]
    if not isinstance(cur, dict):
        raise ValueError(f"$ref did not resolve to object schema: {ref}")
    return cur


def validate_json_schema(
    instance: Any,
    schema: dict[str, Any],
    *,
    root_schema: dict[str, Any] | None = None,
    path: str = "$",
) -> list[str]:
    """Validate a decoded JSON value against a JSON Schema subset using stdlib only."""
    root = schema if root_schema is None else root_schema
    errors: list[str] = []

    if "$ref" in schema:
        target = _resolve_ref(schema["$ref"], root)
        errors.extend(validate_json_schema(instance, target, root_schema=root, path=path))
        return errors

    if "const" in schema:
        exp_const = schema["const"]
        if instance != exp_const or type(instance) is not type(exp_const):
            errors.append(f"{path}: expected const {exp_const!r}, got {instance!r}")
            return errors

    if "enum" in schema:
        allowed = schema["enum"]
        if not any(instance == opt and type(instance) is type(opt) for opt in allowed):
            errors.append(f"{path}: value {instance!r} not in enum {allowed!r}")
            return errors

    if "type" in schema:
        expected_types = schema["type"]
        if isinstance(expected_types, str):
            expected_types = [expected_types]
        if not any(_matches_type(instance, t) for t in expected_types):
            errors.append(f"{path}: expected type {expected_types!r}, got {type(instance).__name__}")
            return errors

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: string length {len(instance)} < minLength {schema['minLength']}")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append(f"{path}: string length {len(instance)} > maxLength {schema['maxLength']}")
        if "pattern" in schema and re.search(schema["pattern"], instance) is None:
            errors.append(f"{path}: string {instance!r} failed pattern {schema['pattern']!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: value {instance} < minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: value {instance} > maximum {schema['maximum']}")
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: value {instance} <= exclusiveMinimum {schema['exclusiveMinimum']}")
        if "exclusiveMaximum" in schema and instance >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: value {instance} >= exclusiveMaximum {schema['exclusiveMaximum']}")

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: array length {len(instance)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: array length {len(instance)} > maxItems {schema['maxItems']}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, elem in enumerate(instance):
                errors.extend(validate_json_schema(elem, item_schema, root_schema=root, path=f"{path}[{idx}]"))

    if isinstance(instance, dict):
        for req in schema.get("required", []):
            if req not in instance:
                errors.append(f"{path}: missing required property {req!r}")
        props = schema.get("properties", {})
        addl = schema.get("additionalProperties", True)
        for key, val in instance.items():
            if key in props:
                errors.extend(validate_json_schema(val, props[key], root_schema=root, path=f"{path}.{key}"))
            elif addl is False:
                errors.append(f"{path}: unexpected additional property {key!r}")
            elif isinstance(addl, dict):
                errors.extend(validate_json_schema(val, addl, root_schema=root, path=f"{path}.{key}"))

    return errors


# ---------------------------------------------------------------------------
# WEM binary header check (for --verify-files)
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def parse_wem_header_bytes(data: bytes, label: str) -> tuple[list[str], dict[str, int]]:
    """Verify RIFF/WAVE Vorbis 0xFFFF 44.1 kHz mono header and return (errors, meta)."""
    errs: list[str] = []
    meta: dict[str, int] = {}
    if len(data) < 44:
        return [f"{label}: truncated WEM ({len(data)} bytes)"], meta
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return [f"{label}: bad RIFF/WAVE magic"], meta
    (riff_sz,) = struct.unpack_from("<I", data, 4)
    if riff_sz + 8 != len(data):
        errs.append(f"{label}: RIFF size {riff_sz + 8} != file size {len(data)}")
    chunks: dict[str, bytes] = {}
    pos = 12
    while pos + 8 <= len(data):
        cid = data[pos : pos + 4].decode("latin-1")
        (sz,) = struct.unpack_from("<I", data, pos + 4)
        if pos + 8 + sz > len(data):
            errs.append(f"{label}: truncated chunk {cid!r}")
            break
        chunks[cid] = data[pos + 8 : pos + 8 + sz]
        pos += 8 + sz + (sz & 1)
    if "fmt " not in chunks:
        errs.append(f"{label}: missing 'fmt ' chunk")
    else:
        fmt = chunks["fmt "]
        if len(fmt) < 0x1C:
            errs.append(f"{label}: short 'fmt ' chunk ({len(fmt)} bytes)")
        else:
            tag, ch, rate = struct.unpack_from("<HHI", fmt, 0)
            (vorb_samples,) = struct.unpack_from("<I", fmt, 0x18)
            meta = {"tag": tag, "channels": ch, "sample_rate": rate, "vorb_samples": vorb_samples}
            if tag != 0xFFFF:
                errs.append(f"{label}: fmt tag 0x{tag:04X} != 0xFFFF")
            if ch != 1:
                errs.append(f"{label}: channels {ch} != 1")
            if rate != 44100:
                errs.append(f"{label}: sample_rate {rate} != 44100")
            if vorb_samples <= 0:
                errs.append(f"{label}: vorb_samples {vorb_samples} <= 0")
    if "data" not in chunks or len(chunks["data"]) == 0:
        errs.append(f"{label}: missing or empty 'data' chunk")
    return errs, meta


# ---------------------------------------------------------------------------
# Semantic invariant validator
# ---------------------------------------------------------------------------

def _has_get_is_sex(conditions: Sequence[dict[str, Any]], expected_sex: int) -> bool:
    for cond in conditions:
        if not isinstance(cond, dict):
            continue
        if (
            cond.get("function_id") == 70
            and cond.get("function_name") == "GetIsSex"
            and cond.get("param1") == expected_sex
            and cond.get("operator") == "=="
            and abs(float(cond.get("comparison_value", -1.0)) - 1.0) < 1e-6
        ):
            return True
    return False


def _scan_owned_formids(spec: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    blob = json.dumps(spec, ensure_ascii=False)
    for m in _RE_OWNED_FULL_FID.finditer(blob):
        errs.append(f"owned-formid: disallowed local FormID token {m.group(0)!r} found in serialized spec")
    for m in _RE_OWNED_SHORT_FID.finditer(blob):
        errs.append(f"owned-formid: disallowed short allocation FormID token {m.group(0)!r} found in serialized spec")
    return errs


def _walk_fo4_ids(obj: Any, path: str, errs: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            sub = f"{path}.{k}"
            if isinstance(v, str) and v and (
                k.endswith("_fo4_id")
                or k in ("scene_id", "quest_id", "main_quest_id", "greeting_dial_id", "farewell_scene_id",
                         "return_home_pack_id", "forcegreet_pack_id", "fo4_dial_id", "fo4_player_dial_id",
                         "fo4_npc_dial_id", "fo4_info_id", "fo4_scene_id", "fo4_return_home_pack_id",
                         "male_fo4_info_id", "female_fo4_info_id", "reference_fo4_id")
            ):
                if not v.startswith("00"):
                    errs.append(f"{sub}: source FormID {v!r} must have master index 00")
            else:
                _walk_fo4_ids(v, sub, errs)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _walk_fo4_ids(item, f"{path}[{idx}]", errs)


def _check_npc_line(
    line: dict[str, Any],
    loc: str,
    catalog: dict[str, dict[str, Any]],
    referenced_clips: set[str],
    errs: list[str],
) -> None:
    if line.get("speaker") != "Codsworth":
        errs.append(f"{loc}: NPC line must have speaker 'Codsworth' (got {line.get('speaker')!r})")
    if line.get("voicing") != "voiced_codsworth":
        errs.append(f"{loc}: NPC line must be voiced_codsworth (got {line.get('voicing')!r})")
    cid = line.get("voice_clip_id")
    if not isinstance(cid, str) or cid not in catalog:
        errs.append(f"{loc}: NPC line voice_clip_id {cid!r} not found in clips_catalog")
        return
    referenced_clips.add(cid)
    centry = catalog[cid]
    if centry.get("speaker_role") != "codsworth":
        errs.append(f"{loc}: clip {cid!r} has speaker_role {centry.get('speaker_role')!r}, expected 'codsworth'")
    if line.get("voice_file") != centry.get("ba2_rel_path"):
        errs.append(f"{loc}: voice_file {line.get('voice_file')!r} != catalog ba2_rel_path {centry.get('ba2_rel_path')!r}")
    dur = line.get("duration_sec")
    cdur = centry.get("duration_sec")
    if not isinstance(dur, (int, float)) or isinstance(dur, bool) or dur <= 0:
        errs.append(f"{loc}: duration_sec must be > 0 (got {dur!r})")
    elif isinstance(cdur, (int, float)) and abs(float(dur) - float(cdur)) > 0.002:
        errs.append(f"{loc}: duration_sec {dur} != catalog duration_sec {cdur}")


def _check_player_line(
    pline: dict[str, Any],
    loc: str,
    catalog: dict[str, dict[str, Any]],
    referenced_clips: set[str],
    errs: list[str],
) -> None:
    if pline.get("speaker") != "Player":
        errs.append(f"{loc}: player line speaker must be 'Player' (got {pline.get('speaker')!r})")
    voicing = pline.get("voicing")
    if voicing == "player_voiced":
        cid = pline.get("voice_clip_id")
        if not isinstance(cid, str) or cid not in catalog:
            errs.append(f"{loc}: player_voiced line missing valid voice_clip_id in clips_catalog (got {cid!r})")
        else:
            referenced_clips.add(cid)
    elif voicing != "player_unvoiced":
        errs.append(f"{loc}: player line must be 'player_unvoiced' or 'player_voiced' (got {voicing!r})")

    opt = pline.get("optional_player_clips")
    if isinstance(opt, dict):
        for gender, role in (("female", "player_female"), ("male", "player_male")):
            cid = opt.get(gender)
            if not isinstance(cid, str) or cid not in catalog:
                errs.append(f"{loc}.optional_player_clips.{gender}: clip {cid!r} missing from clips_catalog")
            else:
                referenced_clips.add(cid)
                if catalog[cid].get("speaker_role") != role:
                    errs.append(f"{loc}.optional_player_clips.{gender}: clip {cid!r} role != {role!r}")


def validate_semantics(spec: dict[str, Any], *, verify_files: bool = False) -> list[str]:
    """Run all semantic and referential invariant checks on a decoded closing spec."""
    errs: list[str] = []

    # 1. Zero owned FormIDs anywhere in serialized spec + source FormIDs start with 00
    errs.extend(_scan_owned_formids(spec))
    _walk_fo4_ids(spec, "$", errs)

    # 2. Build clips_catalog lookup & verify catalog self-consistency
    catalog_list = spec.get("clips_catalog")
    catalog: dict[str, dict[str, Any]] = {}
    if not isinstance(catalog_list, list) or not catalog_list:
        errs.append("$.clips_catalog: must be a non-empty list")
        return errs

    for expected_idx, entry in enumerate(catalog_list, 1):
        loc = f"$.clips_catalog[{expected_idx - 1}]"
        if not isinstance(entry, dict):
            errs.append(f"{loc}: entry must be an object")
            continue
        if entry.get("index") != expected_idx:
            errs.append(f"{loc}: index {entry.get('index')!r} != expected {expected_idx}")
        cid = entry.get("clip_id")
        if not isinstance(cid, str) or not cid:
            errs.append(f"{loc}: missing clip_id")
            continue
        if cid in catalog:
            errs.append(f"{loc}: duplicate clip_id {cid!r}")
        catalog[cid] = entry
        if "vorb_samples" in entry and isinstance(entry.get("duration_sec"), (int, float)):
            calc = round(entry["vorb_samples"] / 44100.0, 3)
            if abs(float(entry["duration_sec"]) - calc) > 0.002:
                errs.append(f"{loc}: duration_sec {entry['duration_sec']} != vorb_samples/44100 ({calc})")

        if verify_files:
            src_path = Path(str(entry.get("staged_source_path", "")))
            if not src_path.is_file():
                errs.append(f"{loc}: staged_source_path missing on disk: {src_path}")
            else:
                raw = src_path.read_bytes()
                if len(raw) != entry.get("size_bytes"):
                    errs.append(f"{loc}: disk size {len(raw)} != catalog size_bytes {entry.get('size_bytes')}")
                digest = hashlib.sha256(raw).hexdigest().upper()
                if digest != entry.get("sha256"):
                    errs.append(f"{loc}: disk sha256 {digest} != catalog sha256 {entry.get('sha256')}")
                wem_errs, meta = parse_wem_header_bytes(raw, f"{loc}({cid})")
                errs.extend(wem_errs)
                if meta and "vorb_samples" in entry and meta["vorb_samples"] != entry["vorb_samples"]:
                    errs.append(f"{loc}: disk vorb_samples {meta['vorb_samples']} != catalog {entry['vorb_samples']}")

    referenced_clips: set[str] = set()
    inline_infos: dict[str, dict[str, Any]] = {}
    section_slot_replies: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}

    fo4_src = spec.get("fo4_source") or {}
    scene_id = fo4_src.get("scene_id")

    # 3. Forced Greet
    fg = spec.get("forced_greet")
    if not isinstance(fg, dict):
        errs.append("$.forced_greet: missing or invalid object")
    else:
        gh = fg.get("group_header")
        if isinstance(gh, dict) and isinstance(gh.get("fo4_info_id"), str):
            inline_infos[gh["fo4_info_id"]] = {"speaker": "GroupCond", "voicing": "group_header", "clip_ids": []}
        else:
            errs.append("$.forced_greet.group_header: missing or invalid")
        fg_branches = fg.get("branches")
        if not isinstance(fg_branches, list) or not fg_branches:
            errs.append("$.forced_greet.branches: must contain at least one branch")
        else:
            slot_map = section_slot_replies.setdefault(("forced_greet", "greeting"), {})
            for idx, br in enumerate(fg_branches, 1):
                loc = f"$.forced_greet.branches[{idx - 1}]"
                if br.get("order") != idx:
                    errs.append(f"{loc}: order {br.get('order')!r} != expected {idx}")
                if scene_id and br.get("starts_scene_fo4_id") != scene_id:
                    errs.append(f"{loc}: starts_scene_fo4_id {br.get('starts_scene_fo4_id')!r} != scene_id {scene_id!r}")
                _check_npc_line(br, loc, catalog, referenced_clips, errs)
                iid = br.get("fo4_info_id")
                if isinstance(iid, str):
                    slot_map[iid] = br
                    inline_infos[iid] = {
                        "speaker": br.get("speaker"),
                        "voicing": br.get("voicing"),
                        "clip_ids": [br.get("voice_clip_id")] if br.get("voice_clip_id") else [],
                    }

    # 4. Wheel 1
    w1 = spec.get("wheel_1")
    if not isinstance(w1, dict):
        errs.append("$.wheel_1: missing or invalid object")
    else:
        branches = w1.get("branches") or []
        seen_slots: set[str] = set()
        for idx, br in enumerate(branches, 1):
            loc = f"$.wheel_1.branches[{idx - 1}]"
            slot = br.get("slot")
            if slot in seen_slots:
                errs.append(f"{loc}: duplicate slot {slot!r}")
            seen_slots.add(str(slot))
            if br.get("order") != idx:
                errs.append(f"{loc}: order {br.get('order')!r} != expected {idx}")
            pline = br.get("player_line")
            if isinstance(pline, dict):
                _check_player_line(pline, f"{loc}.player_line", catalog, referenced_clips, errs)
                piid = pline.get("fo4_info_id")
                if isinstance(piid, str):
                    pclips = []
                    opt = pline.get("optional_player_clips")
                    if isinstance(opt, dict):
                        for gk in ("female", "male"):
                            if isinstance(opt.get(gk), str):
                                pclips.append(opt[gk])
                    elif isinstance(pline.get("voice_clip_id"), str):
                        pclips.append(pline["voice_clip_id"])
                    inline_infos[piid] = {"speaker": pline.get("speaker"), "voicing": pline.get("voicing"), "clip_ids": pclips}
            else:
                errs.append(f"{loc}.player_line: missing object")

            replies = br.get("npc_replies") or []
            if not replies:
                errs.append(f"{loc}.npc_replies: must be non-empty")
            slot_map = section_slot_replies.setdefault(("wheel_1", str(slot)), {})
            for ridx, rep in enumerate(replies, 1):
                rloc = f"{loc}.npc_replies[{ridx - 1}]"
                if rep.get("order") != ridx:
                    errs.append(f"{rloc}: order {rep.get('order')!r} != expected {ridx}")
                if rep.get("next_phase") != "wheel_2":
                    errs.append(f"{rloc}: next_phase must be 'wheel_2' (got {rep.get('next_phase')!r})")
                _check_npc_line(rep, rloc, catalog, referenced_clips, errs)
                riid = rep.get("fo4_info_id")
                if isinstance(riid, str):
                    slot_map[riid] = rep
                    inline_infos[riid] = {
                        "speaker": rep.get("speaker"),
                        "voicing": rep.get("voicing"),
                        "clip_ids": [rep.get("voice_clip_id")] if rep.get("voice_clip_id") else [],
                    }
        missing_w1 = REQUIRED_SLOTS_SET - seen_slots
        if missing_w1:
            errs.append(f"$.wheel_1.branches: missing required slots {sorted(missing_w1)}")

    # 5. Wheel 2
    w2 = spec.get("wheel_2")
    if not isinstance(w2, dict):
        errs.append("$.wheel_2: missing or invalid object")
    else:
        branches = w2.get("branches") or []
        seen_slots = set()
        loop_count = 0
        exit_count = 0
        for idx, br in enumerate(branches, 1):
            loc = f"$.wheel_2.branches[{idx - 1}]"
            slot = br.get("slot")
            if slot in seen_slots:
                errs.append(f"{loc}: duplicate slot {slot!r}")
            seen_slots.add(str(slot))
            if br.get("order") != idx:
                errs.append(f"{loc}: order {br.get('order')!r} != expected {idx}")

            is_loop = br.get("loops_to_phase") == "wheel_2"
            is_exit = br.get("ends_scene") is True
            if is_loop and is_exit:
                errs.append(f"{loc}: branch cannot both loop to wheel_2 and end scene")
            if not is_loop and not is_exit:
                errs.append(f"{loc}: wheel_2 branch must either loop to 'wheel_2' or set ends_scene=true")
            if is_loop:
                loop_count += 1
                if not br.get("fo4_nam0_phase_jump"):
                    errs.append(f"{loc}: looping wheel_2 branch must specify non-empty fo4_nam0_phase_jump")
            if is_exit:
                exit_count += 1
                sqs = br.get("sets_quest_stage")
                if not isinstance(sqs, dict) or not sqs.get("quest_edid") or not isinstance(sqs.get("stage"), int):
                    errs.append(f"{loc}: exiting wheel_2 branch must define sets_quest_stage")

            pline = br.get("player_line")
            if isinstance(pline, dict):
                _check_player_line(pline, f"{loc}.player_line", catalog, referenced_clips, errs)
                piid = pline.get("fo4_info_id")
                if isinstance(piid, str):
                    pclips = []
                    opt = pline.get("optional_player_clips")
                    if isinstance(opt, dict):
                        for gk in ("female", "male"):
                            if isinstance(opt.get(gk), str):
                                pclips.append(opt[gk])
                    elif isinstance(pline.get("voice_clip_id"), str):
                        pclips.append(pline["voice_clip_id"])
                    inline_infos[piid] = {"speaker": pline.get("speaker"), "voicing": pline.get("voicing"), "clip_ids": pclips}
            else:
                errs.append(f"{loc}.player_line: missing object")

            replies = br.get("npc_replies") or []
            if not replies:
                errs.append(f"{loc}.npc_replies: must be non-empty")
            slot_map = section_slot_replies.setdefault(("wheel_2", str(slot)), {})
            for ridx, rep in enumerate(replies, 1):
                rloc = f"{loc}.npc_replies[{ridx - 1}]"
                if rep.get("order") != ridx:
                    errs.append(f"{rloc}: order {rep.get('order')!r} != expected {ridx}")
                if rep.get("loops_to_phase") != br.get("loops_to_phase"):
                    errs.append(f"{rloc}: loops_to_phase {rep.get('loops_to_phase')!r} != branch {br.get('loops_to_phase')!r}")
                if rep.get("ends_scene") != br.get("ends_scene"):
                    errs.append(f"{rloc}: ends_scene {rep.get('ends_scene')!r} != branch {br.get('ends_scene')!r}")
                _check_npc_line(rep, rloc, catalog, referenced_clips, errs)
                riid = rep.get("fo4_info_id")
                if isinstance(riid, str):
                    slot_map[riid] = rep
                    inline_infos[riid] = {
                        "speaker": rep.get("speaker"),
                        "voicing": rep.get("voicing"),
                        "clip_ids": [rep.get("voice_clip_id")] if rep.get("voice_clip_id") else [],
                    }

        missing_w2 = REQUIRED_SLOTS_SET - seen_slots
        if missing_w2:
            errs.append(f"$.wheel_2.branches: missing required slots {sorted(missing_w2)}")
        if loop_count < 1:
            errs.append("$.wheel_2.branches: missing required looping branch (loops_to_phase == 'wheel_2')")
        if exit_count < 1:
            errs.append("$.wheel_2.branches: missing required farewell exit branch (ends_scene == true)")

    # 6. Farewell Search03
    f03 = spec.get("farewell_search03")
    if isinstance(f03, dict) and isinstance(f03.get("line"), dict):
        line = f03["line"]
        _check_npc_line(line, "$.farewell_search03.line", catalog, referenced_clips, errs)
        iid = line.get("fo4_info_id")
        if isinstance(iid, str):
            inline_infos[iid] = {
                "speaker": line.get("speaker"),
                "voicing": line.get("voicing"),
                "clip_ids": [line.get("voice_clip_id")] if line.get("voice_clip_id") else [],
            }
    else:
        errs.append("$.farewell_search03: missing line")

    # 7. Companion sections (optional supplementary INFOs)
    comp = spec.get("companion_sections")
    if isinstance(comp, dict):
        alt = comp.get("alt_entry_already_searched")
        if isinstance(alt, dict):
            ap = alt.get("player_line")
            if isinstance(ap, dict):
                _check_player_line(ap, "$.companion_sections.alt_entry_already_searched.player_line", catalog, referenced_clips, errs)
                piid = ap.get("fo4_info_id")
                if isinstance(piid, str):
                    pclips = []
                    opt = ap.get("optional_player_clips")
                    if isinstance(opt, dict):
                        for gk in ("female", "male"):
                            if isinstance(opt.get(gk), str):
                                pclips.append(opt[gk])
                    inline_infos[piid] = {"speaker": ap.get("speaker"), "voicing": ap.get("voicing"), "clip_ids": pclips}
            for ridx, rep in enumerate(alt.get("npc_replies") or []):
                _check_npc_line(rep, f"$.companion_sections.alt_entry_already_searched.npc_replies[{ridx}]", catalog, referenced_clips, errs)
                riid = rep.get("fo4_info_id")
                if isinstance(riid, str):
                    inline_infos[riid] = {
                        "speaker": rep.get("speaker"),
                        "voicing": rep.get("voicing"),
                        "clip_ids": [rep.get("voice_clip_id")] if rep.get("voice_clip_id") else [],
                    }
        pch = comp.get("post_closing_hello")
        if isinstance(pch, dict):
            gh = pch.get("group_header")
            if isinstance(gh, dict) and isinstance(gh.get("fo4_info_id"), str):
                inline_infos[gh["fo4_info_id"]] = {"speaker": "GroupCond", "voicing": "group_header", "clip_ids": []}
            for lidx, ln in enumerate(pch.get("lines") or []):
                _check_npc_line(ln, f"$.companion_sections.post_closing_hello.lines[{lidx}]", catalog, referenced_clips, errs)
                liid = ln.get("fo4_info_id")
                if isinstance(liid, str):
                    inline_infos[liid] = {
                        "speaker": ln.get("speaker"),
                        "voicing": ln.get("voicing"),
                        "clip_ids": [ln.get("voice_clip_id")] if ln.get("voice_clip_id") else [],
                    }
        cs1 = comp.get("context_search01")
        if isinstance(cs1, dict):
            for lidx, ln in enumerate(cs1.get("lines") or []):
                _check_npc_line(ln, f"$.companion_sections.context_search01.lines[{lidx}]", catalog, referenced_clips, errs)
                liid = ln.get("fo4_info_id")
                if isinstance(liid, str):
                    inline_infos[liid] = {
                        "speaker": ln.get("speaker"),
                        "voicing": ln.get("voicing"),
                        "clip_ids": [ln.get("voice_clip_id")] if ln.get("voice_clip_id") else [],
                    }

    # 8. Six distinct valid sir/mum pairs cross-matched to inline replies & GetIsSex 0/1 CTDAs
    pairs = spec.get("sir_mum_pairs") or []
    if len(pairs) < 6:
        errs.append(f"$.sir_mum_pairs: expected >= 6 gendered pairs, got {len(pairs)}")
    seen_pair_keys: set[tuple[str, str]] = set()
    seen_pair_infos: set[str] = set()
    for idx, pair in enumerate(pairs, 1):
        loc = f"$.sir_mum_pairs[{idx - 1}]"
        if pair.get("pair_index") != idx:
            errs.append(f"{loc}: pair_index {pair.get('pair_index')!r} != expected {idx}")
        sec = pair.get("section")
        slot = pair.get("slot")
        pkey = (str(sec), str(slot))
        if pkey in seen_pair_keys:
            errs.append(f"{loc}: duplicate (section, slot) pair {pkey!r}")
        seen_pair_keys.add(pkey)

        m_iid = pair.get("male_fo4_info_id")
        f_iid = pair.get("female_fo4_info_id")
        m_cid = pair.get("male_voice_clip_id")
        f_cid = pair.get("female_voice_clip_id")
        if m_iid == f_iid:
            errs.append(f"{loc}: male and female info IDs must differ ({m_iid!r})")
        if m_cid == f_cid:
            errs.append(f"{loc}: male and female clip IDs must differ ({m_cid!r})")
        if pair.get("male_sex_value") != 0:
            errs.append(f"{loc}: male_sex_value must be 0")
        if pair.get("female_sex_value") != 1:
            errs.append(f"{loc}: female_sex_value must be 1")
        for info_id in (m_iid, f_iid):
            if info_id in seen_pair_infos:
                errs.append(f"{loc}: duplicate INFO ID {info_id!r} across sir_mum_pairs")
            if isinstance(info_id, str):
                seen_pair_infos.add(info_id)
        for clip_id in (m_cid, f_cid):
            if clip_id not in catalog:
                errs.append(f"{loc}: clip_id {clip_id!r} missing from clips_catalog")

        slot_replies = section_slot_replies.get(pkey, {})
        m_rep = slot_replies.get(str(m_iid))
        f_rep = slot_replies.get(str(f_iid))
        if m_rep is None:
            errs.append(f"{loc}: male_fo4_info_id {m_iid!r} not found inline in {pkey!r}")
        else:
            if m_rep.get("player_sex") != "male":
                errs.append(f"{loc}: inline male reply {m_iid!r} player_sex != 'male'")
            if m_rep.get("voice_clip_id") != m_cid:
                errs.append(f"{loc}: inline male reply {m_iid!r} clip {m_rep.get('voice_clip_id')!r} != {m_cid!r}")
            if not _has_get_is_sex(m_rep.get("conditions") or [], 0):
                errs.append(f"{loc}: inline male reply {m_iid!r} lacks GetIsSex(0) == 1 condition")
        if f_rep is None:
            errs.append(f"{loc}: female_fo4_info_id {f_iid!r} not found inline in {pkey!r}")
        else:
            if f_rep.get("player_sex") != "female":
                errs.append(f"{loc}: inline female reply {f_iid!r} player_sex != 'female'")
            if f_rep.get("voice_clip_id") != f_cid:
                errs.append(f"{loc}: inline female reply {f_iid!r} clip {f_rep.get('voice_clip_id')!r} != {f_cid!r}")
            if not _has_get_is_sex(f_rep.get("conditions") or [], 1):
                errs.append(f"{loc}: inline female reply {f_iid!r} lacks GetIsSex(1) == 1 condition")

    # 9. all_37_infos_index consistency & zero orphaned clips
    idx_rows = spec.get("all_37_infos_index") or []
    seen_index_infos: dict[str, dict[str, Any]] = {}
    for expected_row, row in enumerate(idx_rows, 1):
        loc = f"$.all_37_infos_index[{expected_row - 1}]"
        if row.get("row_index") != expected_row:
            errs.append(f"{loc}: row_index {row.get('row_index')!r} != expected {expected_row}")
        iid = row.get("fo4_info_id")
        if iid in seen_index_infos:
            errs.append(f"{loc}: duplicate fo4_info_id {iid!r}")
        if isinstance(iid, str):
            seen_index_infos[iid] = row
        spk = row.get("speaker")
        vc = row.get("voicing")
        cids = row.get("clip_ids") or []
        if spk == "Codsworth":
            if vc != "voiced_codsworth" or len(cids) != 1:
                errs.append(f"{loc}: Codsworth row must be voiced_codsworth with exactly 1 clip_id")
        elif spk == "Player":
            if vc not in ("player_unvoiced", "player_voiced"):
                errs.append(f"{loc}: Player row has invalid voicing {vc!r}")
            if vc == "player_voiced" and not cids:
                errs.append(f"{loc}: player_voiced row must list at least 1 clip_id")
        elif spk == "GroupCond":
            if vc != "group_header" or cids:
                errs.append(f"{loc}: GroupCond row must be group_header with empty clip_ids")
        for cid in cids:
            if cid not in catalog:
                errs.append(f"{loc}: clip_id {cid!r} not in clips_catalog")
            else:
                referenced_clips.add(cid)

    for iid, meta in inline_infos.items():
        if iid not in seen_index_infos:
            errs.append(f"$.all_37_infos_index: inline INFO {iid!r} missing from index")
        else:
            row = seen_index_infos[iid]
            if row.get("speaker") != meta["speaker"]:
                errs.append(f"$.all_37_infos_index({iid}): speaker {row.get('speaker')!r} != inline {meta['speaker']!r}")
            if row.get("voicing") != meta["voicing"]:
                errs.append(f"$.all_37_infos_index({iid}): voicing {row.get('voicing')!r} != inline {meta['voicing']!r}")
            if sorted(row.get("clip_ids") or []) != sorted(meta["clip_ids"]):
                errs.append(f"$.all_37_infos_index({iid}): clip_ids {row.get('clip_ids')!r} != inline {meta['clip_ids']!r}")

    unreferenced = sorted(set(catalog) - referenced_clips)
    if unreferenced:
        errs.append(f"$.clips_catalog: unreferenced clip_id(s): {unreferenced}")

    return errs


def validate_spec(
    spec: dict[str, Any],
    *,
    schema: dict[str, Any] | None = None,
    verify_files: bool = False,
) -> list[str]:
    """Run full JSON Schema validation plus semantic invariant validation."""
    active_schema = MQ102_CLOSING_SPEC_SCHEMA if schema is None else schema
    schema_errs = validate_json_schema(spec, active_schema)
    sem_errs = validate_semantics(spec, verify_files=verify_files)
    return schema_errs + sem_errs


# ---------------------------------------------------------------------------
# Built-in FL-13 self-test against a real or synthetic spec + planted faults
# ---------------------------------------------------------------------------

def _plant_faults(base_spec: dict[str, Any]) -> list[tuple[str, dict[str, Any], str]]:
    """Return [(fault_name, mutated_spec, expected_error_substring), ...]."""
    faults: list[tuple[str, dict[str, Any], str]] = []

    # 1. Missing branch on wheel_1
    f1 = copy.deepcopy(base_spec)
    f1["wheel_1"]["branches"] = f1["wheel_1"]["branches"][:-1]
    faults.append(("fault_1_missing_wheel1_branch", f1, "wheel_1"))

    # 2. Missing wheel_2 loop
    f2 = copy.deepcopy(base_spec)
    for br in f2["wheel_2"]["branches"]:
        if br.get("loops_to_phase") == "wheel_2":
            br["loops_to_phase"] = None
            br["ends_scene"] = True
            br["sets_quest_stage"] = {"quest_edid": f2["fix3b_handoff"]["codsworth_quest_edid"], "stage": 100}
            for rep in br["npc_replies"]:
                rep["loops_to_phase"] = None
                rep["ends_scene"] = True
                rep["sets_quest_stage"] = {"quest_edid": f2["fix3b_handoff"]["codsworth_quest_edid"], "stage": 100}
    faults.append(("fault_2_missing_wheel2_loop", f2, "looping branch"))

    # 3. Unvoiced Codsworth line
    f3 = copy.deepcopy(base_spec)
    f3["wheel_1"]["branches"][0]["npc_replies"][0]["voicing"] = "unvoiced"
    f3["wheel_1"]["branches"][0]["npc_replies"][0]["voice_clip_id"] = ""
    faults.append(("fault_3_unvoiced_codsworth_line", f3, "voiced_codsworth"))

    # 4. Unlabelled player line with no clip
    f4 = copy.deepcopy(base_spec)
    f4["wheel_1"]["branches"][0]["player_line"]["voicing"] = "unlabelled"
    f4["wheel_1"]["branches"][0]["player_line"].pop("optional_player_clips", None)
    faults.append(("fault_4_unlabelled_player_line", f4, "player"))

    # 5. Broken sir/mum pair (remove Female GetIsSex==1 reply from wheel_2 positive)
    f5 = copy.deepcopy(base_spec)
    w2_pos = next(b for b in f5["wheel_2"]["branches"] if b["slot"] == "positive")
    w2_pos["npc_replies"] = [r for r in w2_pos["npc_replies"] if r.get("player_sex") != "female"]
    faults.append(("fault_5_broken_sir_mum_pair", f5, "female_fo4_info_id"))

    # 6. Planted owned FormID (8-hex local FormID 01000BEA)
    f6 = copy.deepcopy(base_spec)
    f6["fix3b_handoff"]["walk_home_behavior"] = "allocates_from_01000BEA"
    faults.append(("fault_6_planted_owned_formid_01000BEA", f6, "owned-formid"))

    # 7. Planted short allocation FormID (0xBE6)
    f7 = copy.deepcopy(base_spec)
    f7["fix3b_handoff"]["walk_home_behavior"] = "reuses_pack_0xBE6"
    faults.append(("fault_7_planted_owned_formid_0xBE6", f7, "owned-formid"))

    # 8. JSON Schema violation (wrong type + unexpected property)
    f8 = copy.deepcopy(base_spec)
    f8["wheel_1"]["phase_index"] = "zero"
    f8["unexpected_extra_key"] = True
    faults.append(("fault_8_schema_violation", f8, "unexpected additional property"))

    # 9. Missing clip in clips_catalog
    f9 = copy.deepcopy(base_spec)
    f9["wheel_1"]["branches"][3]["npc_replies"][0]["voice_clip_id"] = "00f4c3ff"
    faults.append(("fault_9_missing_catalog_clip", f9, "not found in clips_catalog"))

    return faults


def run_selftest(
    spec_path: Path,
    *,
    schema_path: Path | None = None,
    verify_files: bool = False,
) -> tuple[bool, list[str]]:
    """Run real spec PASS check + 9 planted fault FAIL checks (+ WEM tamper check if verify_files)."""
    lines: list[str] = []
    schema = MQ102_CLOSING_SPEC_SCHEMA
    if schema_path is not None:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        # Verify on-disk schema matches canonical schema (ignoring optional _private annotation).
        disk_clean = {k: v for k, v in schema.items() if k != "_private"}
        if disk_clean != MQ102_CLOSING_SPEC_SCHEMA:
            lines.append(f"FAIL: schema_sync_check ({schema_path} differs from canonical MQ102_CLOSING_SPEC_SCHEMA)")
            lines.append("SELFTEST: FAIL")
            return False, lines
        lines.append(f"PASS: schema_sync_check ({schema_path} matches canonical schema)")

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    base_errs = validate_spec(spec, schema=schema, verify_files=verify_files)
    all_ok = len(base_errs) == 0
    if all_ok:
        lines.append(
            f"PASS: real_spec_valid ({spec_path.name}; infos={len(spec['all_37_infos_index'])}, "
            f"clips={len(spec['clips_catalog'])}, sir_mum_pairs={len(spec['sir_mum_pairs'])}, "
            f"verify_files={verify_files}, errors=0)"
        )
    else:
        lines.append(f"FAIL: real_spec_valid ({len(base_errs)} errors: {base_errs[:5]})")

    for name, mutated, expected_sub in _plant_faults(spec):
        errs = validate_spec(mutated, schema=schema, verify_files=False)
        caught = bool(errs) and any(expected_sub.lower() in e.lower() for e in errs)
        all_ok = all_ok and caught
        tag = "PASS" if caught else "FAIL"
        sample = errs[0] if errs else "NO ERROR"
        lines.append(f"{tag}: {name} (expected=FAIL, got={'FAIL' if errs else 'PASS'}, count={len(errs)}, sample={sample})")

    if verify_files:
        with tempfile.TemporaryDirectory(prefix="mq102_wem_fault_") as td:
            bad_wem = Path(td) / "corrupt.wem"
            bad_wem.write_bytes(b"RIFF" + struct.pack("<I", 40) + b"WAVE" + b"fmt " + struct.pack("<I", 28) + b"\x01\x00" + b"\x00" * 26)
            f10 = copy.deepcopy(spec)
            f10["clips_catalog"][0]["staged_source_path"] = str(bad_wem)
            errs = validate_spec(f10, schema=schema, verify_files=True)
            caught = bool(errs) and any("disk size" in e or "fmt tag" in e or "sha256" in e for e in errs)
            all_ok = all_ok and caught
            tag = "PASS" if caught else "FAIL"
            sample = errs[0] if errs else "NO ERROR"
            lines.append(f"{tag}: fault_10_corrupted_wem_disk_file (expected=FAIL, got={'FAIL' if errs else 'PASS'}, count={len(errs)}, sample={sample})")

    lines.append("SELFTEST: " + ("PASS" if all_ok else "FAIL"))
    return all_ok, lines


def write_schema_file(out_path: Path, *, private_banner: str | None = None) -> None:
    payload: dict[str, Any] = {}
    if private_banner:
        payload["_private"] = private_banner
    payload.update(MQ102_CLOSING_SPEC_SCHEMA)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Validate an MQ102 closing scene specification JSON.")
    ap.add_argument("--spec", type=Path, help="Path to mq102-closing-spec.json")
    ap.add_argument("--schema", type=Path, default=None, help="Optional external JSON Schema path")
    ap.add_argument("--verify-files", action="store_true", help="Re-hash and verify RIFF/WAVE headers of staged .wem files on disk")
    ap.add_argument("--selftest", action="store_true", help="Run PASS check on --spec plus planted fault FAIL checks")
    ap.add_argument("--write-schema", type=Path, default=None, help="Materialize MQ102_CLOSING_SPEC_SCHEMA to a JSON file")
    ap.add_argument("--private-banner", type=str, default=None, help="Optional _private annotation value for --write-schema")
    args = ap.parse_args(argv)

    if args.write_schema is not None:
        write_schema_file(args.write_schema, private_banner=args.private_banner)
        print(f"WROTE SCHEMA: {args.write_schema}")
        if args.spec is None and not args.selftest:
            return 0

    if args.spec is None:
        ap.error("--spec is required unless only --write-schema is passed")
    if not args.spec.is_file():
        print(f"ERROR: spec file not found: {args.spec}")
        return 2
    if args.schema is not None and not args.schema.is_file():
        print(f"ERROR: schema file not found: {args.schema}")
        return 2

    if args.selftest:
        ok, report_lines = run_selftest(args.spec, schema_path=args.schema, verify_files=args.verify_files)
        for ln in report_lines:
            print(ln)
        return 0 if ok else 1

    schema = json.loads(args.schema.read_text(encoding="utf-8")) if args.schema is not None else MQ102_CLOSING_SPEC_SCHEMA
    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    errs = validate_spec(spec, schema=schema, verify_files=args.verify_files)
    if errs:
        print(f"VALIDATE: FAIL ({len(errs)} error(s))")
        for err in errs:
            print("  - " + err)
        return 1
    print(
        f"VALIDATE: PASS (infos={len(spec['all_37_infos_index'])}, "
        f"clips={len(spec['clips_catalog'])}, sir_mum_pairs={len(spec['sir_mum_pairs'])}, "
        f"verify_files={args.verify_files})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
