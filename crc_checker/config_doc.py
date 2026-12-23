"""Annotated example config documented next to the JSON schema."""

CONFIG_SCHEMA_DOC = """
{
  // === Required ===
  "dbc": "path/to/network.dbc",
  "traces": ["trace1.blf", "trace2.asc"],
  // "dbc_merge": true,                  // merge all DBCs into one map instead of
  //                                     // selecting a DBC per trace channel
  // "dbc_channels": {"0": "vehicle.dbc", "1": "radar.dbc"},  // explicit
  //                                     // channel → DBC mapping (skips auto-selection)

  // === CRC Algorithm (optional — RC-only if omitted) ===
  "crc": {
    "preset": "CRC8/AUTOSAR"            // Use a built-in preset
    // "byte_swap": true                // Profile 5: swap computed CRC bytes
    // "auto_classify": true            // per-message algorithm from DBC comments
    //                                   // (CRC-8 / SUM8 / SUM8-XOR / XOR-SEED)
    // "overrides": {                   // per-message algorithm override; keys
    //   "0x287": "SUM8/XOR-FF",        // are frame IDs ("0x287"/647) or frame
    //   "ICM_5": "SUM8/XOR-FF"         // names, applied after auto_classify
    // },
    // "profile_by_width": true,        // E2E profile from the CRC signal width
    //                                   // (2 bytes -> Profile 5, 1 -> Profile 1;
    //                                   // P2/P4/P6/P7/P8/P11/P22 need a comment or
    //                                   // crc.profiles key)
    // "message_profiles": {            // explicit per-message profile, for a DBC
    //   "0x400": "p02"                  // comment that does not name one (keys:
    // },                                // frame id/name or checksum signal name)
    // "profiles": {                    // per-profile overrides; unlisted fields keep
    //   "p01": {                       // the built-in value
    //     "preset": "CRC8/SAE-J1850-ZERO",   // CRC preset name
    //     "dataid_position": "prepend",      // append | prepend
    //     "dataid_byte_order": "lo_hi",      // lo_hi | hi_lo
    //     "dataid_in_crc": true,             // false = DataID is an explicit field (P4)
    //     "byte_swap": false,                // swap computed CRC bytes
    //     "counter_max_valid": 14,           // RC valid range 0..14 (15 = invalid)
    //     "range": { "mode": "custom_range", // "" (inherit config range) |
    //                "start_byte": 0, "end_byte": -1 }   // exclude_crc | custom_range
    //   },
    //   "p05": { "preset": "CRC16/CCITT", "byte_swap": true,
    //            "range": { "mode": "custom_range", "start_byte": 0, "end_byte": 56 } }
    // },
    // "range_overrides": {             // per-message/signal CRC range, e.g. the
    //   "CCU_1_CRC_2": {               // second E2E instance of one message
    //     "mode": "custom_range", "start_byte": 13, "end_byte": 32
    //     // optional: "reverse": true, "trailer_byte": 0, "trailer_mask": 15
    //   }
    // },
    // "dataid_lists": {                // Profile 2/22 only: 16 bytes, indexed by
    //   "Msg_P02": [0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15]
    //                                   // the counter low nibble; a hex string
    //                                   // "000102...0f" is accepted too
    // },
    // "skip": ["SYNC_FC_CRC"],         // frame ids/names/signals left unverified
    // OR custom:
    // "custom": {
    //   "width": 8,
    //   "poly": "0x2F",
    //   "init": "0xFF",
    //   "xor": "0xFF",
    //   "reflect_in": false,
    //   "reflect_out": false,
    //   "type": "crc"                   // "crc" | "sum" | "sum_xor" | "xor_seed" | "xor_nibble"
    // }
  },

  // === CRC Data Range ===
  "range": {
    "mode": "exclude_crc",               // full_payload | exclude_crc | custom_range
    "start_byte": 0,                     // for custom_range
    "end_byte": -1                       // -1 = end of payload
  },

  // === DataID (E2E) ===
  "dataid": {
    "xlsx": "path/to/dataid.xlsx",       // .xlsx or legacy .xls
    "json": "path/to/dataid.json",       // preprocessed (fast path, wins over xlsx)
    "sheet": "DBC_V2.5 ADAS1",           // blank = auto-detect
    "mapping": "hi_lo_two_cols",         // name from dataid_mappings.yaml or JSON object
    "mapping_file": null,                // custom YAML with named mappings
    "position": "prepend",               // prepend (Profile 1) | append (Profile 5)
    "byte_order": "lo_hi",               // lo_hi | hi_lo
    "default": null                      // DataID for unmatched groups (e.g. 0)
  },

  // === Filter ===
  "filter": {
    "frame_ids": ["0x143", "0x299"],     // null = all
    "max_frames": 6000                    // 0 = unlimited
  },

  // === Signal Detection Overrides ===
  "signals": {
    "patterns_file": null,               // custom YAML (see crc_checker/data/patterns.yaml)
    "checksum_patterns": null,           // extra checksum regexes, OR-ed together
    "rc_patterns": null,                 // extra rolling-counter regexes
    "checksum_pattern": null,            // single regex; replaces the above
    "rc_pattern": null
  },

  // === Output ===
  "output": {
    "format": "html",                    // table | html | json
    "file": "report.html",
    "language": "zh",                    // HTML report language: zh (default) | en
    "only_failures": false,
    // Frame sections per internal page of the single HTML report.
    // All pages are embedded (gzip+base64) in that one file and rendered on
    // demand, never truncated. 0 = all sections on one page; omit = 1000.
    "max_report_sections": null
  },

  // === Rolling Counter ===
  "rc": {
    "max_valid": 14,                     // Max valid RC value before wrap to 0
                                         // (null = auto: 2^length - 1)
    "max_gap": 1,                        // Missing frames tolerated per step;
                                         // 0 = strict, 1 = one dropped frame is
                                         // OkSomeLost instead of a failure
    // "max_delta": 2,                   // Legacy explicit jump limit; cannot
                                         // be combined with max_gap
    // "resync_after_s": 0.5,            // Silence longer than this (seconds)
                                         // starts a new counter baseline
    // "cycle_gap_factor": 10,           // ... or longer than N observed message
                                         // periods (late join / bus-off recovery)
    // "skip_when": {                    // Skip continuity checking for protocol
    //   "0x400": [0, 8, 8]              // companion frames that repeat the counter
    // }                                 // (e.g. CanTSyn FUP: byte0 bit 0x08).
                                         // Keys: frame id/name or RC signal name;
                                         // value: [byte, mask, value] or
                                         // {"byte":0,"mask":8,"value":8}.
  }
}
"""
