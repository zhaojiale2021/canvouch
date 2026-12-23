"""Annotated example configuration writer for ``canvouch gen-config``."""

from __future__ import annotations

import json


def generate_example_config(output_path: str):
    """Write an annotated example config file."""
    example = {
        "_comment": "CanVouch configuration file. Remove _comment fields before use.",
        "dbc": "dbc/",
        "dbcs": [],
        "dbc_merge": False,
        "traces": ["test_data/trace.blf"],
        "crc": {
            "_comment": "Use 'preset' for built-in, or 'custom' for custom algorithm.",
            # A validated preset: the starter config must not warn that its
            # default algorithm was never checked against real data.
            "preset": "CRC8/SAE-J1850",
            "byte_swap": False,
            "profile_by_width": False,
            "_profiles_comment": (
                "Optional per-profile overrides; unlisted fields keep the built-in value. "
                "Profile keys: p01/p01a/p01l/p01n (Profile 1 BOTH/ALT/LOW/NIBBLE), "
                "p02 (Profile 2, needs dataid_lists), p04 (Profile 4), p05 (Profile 5), "
                "p05r (Profile 5 radar variant: counter byte trailer), "
                "p06 (Profile 6), p07 (Profile 7, CRC64), p08 (Profile 8), "
                "p11/p11n (Profile 11 BOTH/NIBBLE), p22 (Profile 22, needs dataid_lists). "
                "Example: {\"p01\": {\"preset\": \"CRC8/SAE-J1850-ZERO\", "
                "\"dataid_position\": \"prepend\", \"byte_swap\": false, "
                "\"counter_max_valid\": 14, "
                "\"range\": {\"mode\": \"custom_range\", \"start_byte\": 0, \"end_byte\": -1}}}"
            ),
            "profiles": {},
            "_message_profiles_comment": (
                "Explicit per-message E2E profile when the DBC comment does not "
                "name one (e.g. CanTSyn: Byte0 type, CRC at byte1, Profile 2). "
                "Keys are frame ids/names or checksum signal names, values are "
                "profile keys/hints. Example: {\"0x400\": \"p02\"}"
            ),
            "message_profiles": {},
            "_dataid_lists_comment": (
                "Profile 2/22 only: a 16-byte DataIDList per message, indexed by the "
                "counter low nibble. Example: "
                "{\"Msg_P02\": [0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15]}"
            ),
            "dataid_lists": {},
            "_range_overrides_comment": (
                "Per-message/signal CRC range, keyed by frame id/name or checksum signal "
                "name. Example: {\"CCU_1_CRC_2\": {\"mode\": \"custom_range\", "
                "\"start_byte\": 13, \"end_byte\": 32}}"
            ),
            "range_overrides": {},
            "skip": [],
            "overrides": {}
        },
        "range": {
            "_comment": "mode: full_payload | exclude_crc | custom_range | segment",
            "mode": "exclude_crc",
            "start_byte": 0,
            "end_byte": -1
        },
        "dataid": {
            "_comment": "Optional E2E DataID. Use 'json' for fast preprocessed format.",
            "xlsx": "test_dbc/dataid.xlsx",
            "sheet": ["DBC_V2.5 ADAS1", "DBC_V2.5 ADAS2"],
            "mapping": "hi_lo_two_cols",
            "mapping_file": None,
            "json": "test_dbc/dataid.json"
        },
        "filter": {
            "_comment": "Optional. max_frames: omitted/null = default 6000, 0 = unlimited.",
            "frame_ids": None,
            "max_frames": 6000
        },
        "output": {
            "_comment": "language: HTML report language, zh (default) or en.",
            "format": "html",
            "file": "report.html",
            "language": "zh",
            "only_failures": False,
            "max_report_sections": None
        },
        "rc": {
            "_comment": "Optional RC range config. Remove to auto-detect from bit length.",
            "max_valid": None,
            "max_delta": 1,
            "_skip_when_comment": (
                "Skip continuity checking for protocol companion frames that repeat "
                "the counter, e.g. CanTSyn FUP: {\"0x400\": [0, 8, 8]}. Keys are "
                "frame ids/names or RC signal names; value = [byte, mask, value]."
            ),
            "skip_when": {}
        }
    }
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(example, f, indent=2, ensure_ascii=False)
