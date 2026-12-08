"""JSON configuration file support — pre-define all parameters in one file.

Example config (all fields optional except dbc and traces):

{
  "dbc": "test_dbc/network.dbc",
  "traces": ["test_data/trace.blf"],
  "crc": {
    "preset": "CRC8/AUTOSAR"
  },
  "range": {
    "mode": "exclude_crc"
  },
  "dataid": {
    "xlsx": "test_dbc/dataid.xlsx",
    "sheet": "DBC_V2.5 ADAS1"
  },
  "filter": {
    "frame_ids": ["0x143", "0x299"],
    "max_frames": 5000
  },
  "output": {
    "format": "html",
    "file": "report.html",
    "only_failures": true
  }
}
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from crc_checker.core.models import CRCParams, CRCRange, VALID_RANGE_MODES
from crc_checker.file_types import TRACE_EXTENSIONS
from crc_checker.crc.presets import get_preset
from crc_checker.crc.custom import parse_custom_crc
from crc_checker.crc.diagnostics import (
    drop_list_profiles_without_list,
    parse_dataid_list,
    parse_rc_skip_gate,
    warn_crc_width_mismatches,
)
from crc_checker.crc.profiles import (
    BUILTIN_PROFILES, load_profiles, profile_key_from_hint,
)
from crc_checker.dataid.parser import (
    DataIDMap,
    load_dataid_mappings,
    match_sheet_to_dbc,
    parse_dataid_xlsx,
    parse_dataid_xlsx_multi,
)
from crc_checker.patterns import NamingPatterns, load_naming_patterns
from crc_checker.config_example import generate_example_config  # pylint: disable=unused-import


def _get_xlsx_sheet_names(xlsx_path: str) -> list[str]:
    """Get sheet names from an .xlsx/.xls file (avoids openpyxl bugs)."""
    # pylint: disable=import-outside-toplevel
    from crc_checker.dataid.parser import get_sheet_names
    return get_sheet_names(xlsx_path)


# ---------------------------------------------------------------------------
# Config dataclass
# ---------------------------------------------------------------------------

DEFAULT_MAX_FRAMES = 6000   # Default frame cap (bounds report/memory; 0 = unlimited)


@dataclass
# pylint: disable=too-many-instance-attributes
class RunConfig:
    """All parameters for a CRC verification run.

    Can be constructed from a JSON file via `load_config()`.
    """
    dbc: str = ""                               # Path to DBC file or directory (required)
    dbcs: list[str] = field(default_factory=list)  # Explicit list of DBC paths (files or dirs)
    dbc_merge: bool = False                     # Merge all DBCs into one map (vs per-channel)
    traces: list[str] = field(default_factory=list)  # Trace file paths (required)
    crc_preset: str = ""                        # Preset name, e.g. "CRC8/AUTOSAR"
    crc_custom: dict | None = None              # Custom CRC params dict
    crc_byte_swap: bool = False                 # Byte-swap computed CRC (Profile 5 LE→BE)
    crc_auto_classify: bool = False             # per-message algo from DBC comments
    crc_overrides: dict[str, str] = field(default_factory=dict)  # frame id/name → preset
    crc_profiles: dict = field(default_factory=dict)  # profile key → field overrides
    crc_profile_by_width: bool = False          # select profile from CRC signal width
    crc_message_profiles: dict = field(default_factory=dict)  # frame/signal → profile key
    crc_range_overrides: dict = field(default_factory=dict)  # frame/signal → range dict
    crc_dataid_lists: dict = field(default_factory=dict)  # frame/signal → 16-byte P02 DataIDList
    crc_skip: list = field(default_factory=list)  # frame ids/names/signals to skip
    range_mode: str = "exclude_crc"             # full_payload | exclude_crc | custom_range
    range_start: int = 0
    range_end: int = -1
    dataid_position: str = "prepend"    # "prepend" (Profile 1) | "append" (Profile 5)
    dataid_byte_order: str = "lo_hi"    # "lo_hi" | "hi_lo" (high byte first)
    dataid_xlsx: str = ""                       # DataID Excel path
    dataid_sheet: str = ""                      # Sheet name(s), comma-separated ("" = auto)
    dataid_mapping: str = ""                    # Column mapping name/JSON
    dataid_json: str = ""                       # Preprocessed DataID JSON path (fast load)
    dataid_default: int | None = None           # Fallback DataID value (0x0000) when not found
    frame_ids: list[int] | None = None          # CAN ID filter
    max_frames: int | None = DEFAULT_MAX_FRAMES  # Frame limit (0 = unlimited)
    checksum_pattern: str | None = None         # Single regex override
    rc_pattern: str | None = None               # Single regex override
    patterns_file: str = ""                     # YAML naming-pattern file
    checksum_patterns: list[str] | None = None  # Extra checksum regexes
    rc_patterns: list[str] | None = None        # Extra counter regexes
    dataid_mapping_file: str = ""               # Custom DataID mapping YAML
    output_format: str = "table"                # table | html | json
    output_file: str = ""                       # Output path
    only_failures: bool = False                 # Show failures only
    max_report_sections: int | None = None      # Per-report section cap (0 = unlimited)
    rc_max_valid: int | None = None             # Max valid RC value (None = auto from bit length)
    rc_max_delta: int = 1                       # Max accepted counter jump (OkSomeLost up to this)
    rc_skip_when: dict = field(default_factory=dict)  # frame/signal → (byte, mask, value) skip gate

    # Derived / resolved fields
    _resolved_paths: dict = field(default_factory=dict, repr=False)
    warnings: list[str] = field(default_factory=list, repr=False)

    def resolve_paths(self, base_dir: str | None = None):
        """Resolve relative paths against config file location or CWD."""
        base = Path(base_dir) if base_dir else Path.cwd()

        def _resolve(p: str) -> str:
            if not p:
                return p
            path = Path(p)
            if path.is_absolute():
                return str(path)
            resolved = (base / path).resolve()
            return str(resolved)

        self.dbc = _resolve(self.dbc) if self.dbc else self.dbc
        self.dbcs = [_resolve(p) for p in self.dbcs]
        self.traces = [_resolve(t) for t in self.traces]
        if self.dataid_xlsx:
            self.dataid_xlsx = _resolve(self.dataid_xlsx)
        if self.dataid_json:
            self.dataid_json = _resolve(self.dataid_json)
        if self.dataid_mapping_file:
            self.dataid_mapping_file = _resolve(self.dataid_mapping_file)
        if self.patterns_file:
            self.patterns_file = _resolve(self.patterns_file)
        if self.output_file:
            # Reports are inputs/config-relative like every other path; leaving
            # this unresolved wrote them to the process CWD instead.
            self.output_file = _resolve(self.output_file)

    def get_dbc_paths(self) -> list[str]:
        """Get the flat list of DBC file paths (after directory expansion)."""
        # pylint: disable=import-outside-toplevel
        from crc_checker.dbc.parser import DBCParser
        paths = []
        if self.dbc:
            paths.append(self.dbc)
        paths.extend(self.dbcs)
        # pylint: disable=protected-access
        return DBCParser._collect_dbc_files(paths) if paths else []

    _TRACE_EXTENSIONS = TRACE_EXTENSIONS

    def get_trace_paths(self) -> list[str]:
        """Get the flat list of trace file paths (after directory expansion)."""
        result: list[str] = []
        for p in self.traces:
            path = Path(p)
            if path.is_dir():
                files = sorted(
                    f for f in path.iterdir()
                    if f.suffix.lower() in self._TRACE_EXTENSIONS
                )
                if not files:
                    raise FileNotFoundError(f"No trace files found in directory: {p}")
                result.extend(str(f) for f in files)
            elif path.is_file():
                result.append(str(path))
            else:
                raise FileNotFoundError(f"Trace path not found: {p}")
        return result

    def _resolve_dataid_mapping(self, mapping):
        """Expand a named mapping using ``dataid.mapping_file`` when set."""
        if mapping and self.dataid_mapping_file:
            custom = load_dataid_mappings(self.dataid_mapping_file)
            if isinstance(mapping, str) and mapping in custom:
                return custom[mapping]
        return mapping

    def load_dataid(self, dbc_name: str = "", allow_json: bool = True):  # pylint: disable=too-many-branches
        """Load DataID map using smart auto-generate logic.

        If dbc_name is provided, auto-match the best sheet to the DBC name.

        Priority:
        1. dataid_json exists → fast load from JSON
        2. dataid_json specified but missing + dataid_xlsx present → parse xlsx, save JSON
        3. dataid_xlsx only → slow path (backward compat)
        4. Neither → None

        ``allow_json=False`` skips both the fast path and JSON generation. The
        per-channel runner uses it when the JSON is missing: the first channel
        would otherwise generate a JSON for *its* sheet and every later channel
        would load that same file instead of its own sheet.
        """
        log = logging.getLogger("crc_checker")

        # Fast path: JSON exists
        if allow_json and self.dataid_json and Path(self.dataid_json).exists():
            log.debug("Loading DataID from JSON: %s", self.dataid_json)
            return DataIDMap.from_json(self.dataid_json)

        # Resolve sheets: auto-match to DBC name if no explicit sheet specified
        if self.dataid_sheet:
            sheets = [
                s.strip() for s in self.dataid_sheet.split(",") if s.strip()
            ]
        else:
            sheets = None
        if not sheets and dbc_name and self.dataid_xlsx:
            all_sheets = _get_xlsx_sheet_names(self.dataid_xlsx)
            matched = match_sheet_to_dbc(dbc_name, all_sheets)
            if matched:
                sheets = [matched]
                log.info(
                    "Auto-matched sheet '%s' for DBC '%s'", matched, dbc_name
                )

        mapping = self._resolve_dataid_mapping(self.dataid_mapping or None)

        # Auto-generate: JSON specified but missing, xlsx available
        if allow_json and self.dataid_json and self.dataid_xlsx:
            log.info("Generating DataID JSON: %s", self.dataid_json)
            dm = parse_dataid_xlsx_multi(self.dataid_xlsx, sheets, mapping=mapping)
            if len(dm) > 0 and not dbc_name:
                # A per-channel map is sheet-specific — never cache it under
                # the shared JSON path other channels would then reuse.
                dm.to_json(
                    self.dataid_json,
                    source=self.dataid_xlsx,
                    mapping=self.dataid_mapping,
                    sheets=sheets,
                )
                log.info(
                    "DataID JSON saved: %s (%d entries)",
                    self.dataid_json, len(dm),
                )
            return dm

        # Slow path: xlsx only (backward compat, with auto-match)
        if self.dataid_xlsx:
            if not sheets and dbc_name:
                all_sheets = _get_xlsx_sheet_names(self.dataid_xlsx)
                matched = match_sheet_to_dbc(dbc_name, all_sheets)
                if matched:
                    sheets = [matched]
                    log.info(
                        "Auto-matched sheet '%s' for DBC '%s'", matched, dbc_name
                    )
            if sheets and len(sheets) > 1:
                return parse_dataid_xlsx_multi(
                    self.dataid_xlsx, sheets, mapping=mapping,
                )
            sheet_name = sheets[0] if sheets else None
            return parse_dataid_xlsx(
                self.dataid_xlsx, sheet_name, mapping=mapping,
            )

        # Per-channel request but no xlsx to re-match against — the JSON is
        # all we have, so use it rather than silently dropping every DataID.
        if self.dataid_json and Path(self.dataid_json).exists():
            log.debug("Loading DataID from JSON (no xlsx): %s", self.dataid_json)
            return DataIDMap.from_json(self.dataid_json)

        return None

    def load_dataid_for_dbcs(self, dbc_names: list[str]):
        """Load DataID entries for a merged multi-DBC run.

        A merged protection map has one ``dataid.sheet`` slot but may carry
        messages from several DBCs. Auto-match one sheet per DBC and merge
        them, instead of loading only the first DBC's sheet (every other DBC's
        messages then got no DataID and all their CRCs failed).

        A pre-generated ``dataid_json`` is assumed to already contain the union
        of the sheets and is used as-is.
        """
        if self.dataid_json and Path(self.dataid_json).exists():
            return DataIDMap.from_json(self.dataid_json)
        if not self.dataid_xlsx:
            first = dbc_names[0] if dbc_names else ""
            return self.load_dataid(dbc_name=first, allow_json=False)
        if self.dataid_sheet:
            # Explicit sheet list applies to the whole run.
            return self.load_dataid(dbc_name="", allow_json=False)

        all_sheets = _get_xlsx_sheet_names(self.dataid_xlsx)
        sheets: list[str] = []
        for name in dbc_names:
            matched = match_sheet_to_dbc(name, all_sheets)
            if matched and matched not in sheets:
                sheets.append(matched)

        mapping = self._resolve_dataid_mapping(self.dataid_mapping or None)
        return parse_dataid_xlsx_multi(
            self.dataid_xlsx, sheets or None, mapping=mapping)

    def build_crc_params(self) -> CRCParams | None:
        """Build CRCParams from config."""

        if self.crc_custom:
            return parse_custom_crc(self.crc_custom)
        if self.crc_preset:
            return get_preset(self.crc_preset)
        return None

    def build_naming_patterns(self) -> NamingPatterns:
        """Resolve signal-name patterns: YAML file -> inline lists -> regex.

        ``signals.patterns_file`` points at a custom YAML file. The inline
        ``signals.checksum_patterns`` / ``signals.rc_patterns`` lists extend the
        prefix rules (and replace the suffix rules for that category). The
        single-regex ``signals.checksum_pattern`` / ``signals.rc_pattern``
        overrides win over everything.
        """
        naming = load_naming_patterns(self.patterns_file or None)

        def _patterns(value) -> tuple[str, ...]:
            """Normalize a string/list config value (a bare string is one regex)."""
            if not value:
                return ()
            if isinstance(value, str):
                return (value,)
            if isinstance(value, (list, tuple)) and all(
                    isinstance(item, str) for item in value):
                return tuple(value)
            raise ValueError(
                "signals.checksum_patterns / signals.rc_patterns must be a "
                "string or a list of strings")

        extra_checksum = _patterns(self.checksum_patterns)
        extra_rc = _patterns(self.rc_patterns)
        if extra_checksum or extra_rc:
            # Documented behaviour: inline patterns *extend* the prefix rules
            # and replace the suffix rules for that category. ``tuple("^x")``
            # used to split a bare string into characters, so the ``^`` branch
            # matched every signal.
            checksum_prefix = naming.checksum_prefix + extra_checksum
            checksum_suffix = (() if extra_checksum
                               else naming.checksum_suffix)
            counter_prefix = naming.rolling_counter_prefix + extra_rc
            counter_suffix = (() if extra_rc
                              else naming.rolling_counter_suffix)
            naming = NamingPatterns(
                checksum_prefix=checksum_prefix,
                checksum_suffix=checksum_suffix,
                rolling_counter_prefix=counter_prefix,
                rolling_counter_suffix=counter_suffix,
                rolling_counter_exclude=naming.rolling_counter_exclude,
                bus_suffix=naming.bus_suffix,
                min_suffix_matches=naming.min_suffix_matches,
            )
        return naming.with_overrides(self.checksum_pattern, self.rc_pattern)

    def build_crc_range(self) -> CRCRange:
        """Build CRCRange from config."""
        if self.range_mode not in VALID_RANGE_MODES:
            raise ValueError(
                f"Unknown CRC range mode '{self.range_mode}'. Expected one of: "
                f"{', '.join(sorted(VALID_RANGE_MODES))}")
        return CRCRange(
            mode=self.range_mode,
            start_byte=self.range_start,
            end_byte=self.range_end,
            dataid_position=self.dataid_position,
            dataid_byte_order=self.dataid_byte_order,
            crc_byte_swap=self.crc_byte_swap,
        )


def apply_crc_config(cfg: "RunConfig", protection_map) -> dict[str, int]:
    """Apply every CRC-related section of a RunConfig to a protection map.

    Shared by the ``run`` CLI command and by tests/tools so both drive the
    protection map in the same order. Order matters:

    1. global params + range (the baseline for every group),
    2. E2E profiles (per-group algorithm/range/DataID layout),
    2b. drop checksums whose hint names an unimplemented E2E profile,
    3. per-message DataIDLists (Profile 2),
    4. skip list (signals that only look protected),
    5. DBC-comment auto-classification,
    6. explicit per-message profiles (`crc.message_profiles`),
    7. per-message range overrides, then explicit per-message overrides,
    8. drop Profile-2 checksums that still have no DataIDList,
    9. per-message rolling-counter skip gates (protocol companion frames).

    Range overrides run after auto-classification so an explicit user range
    always wins over the global range that a reclassified group falls back to.

    Returns:
        Counts per step, for verbose logging (keys: profiles, dataid_lists,
        dataid_list_dropped, range_overrides, skip, auto_classify, overrides,
        message_profiles, rc_skip, profile_unsupported).
    """
    counts = {"profiles": 0, "dataid_lists": 0, "dataid_list_dropped": 0,
              "range_overrides": 0, "skip": 0, "auto_classify": 0,
              "overrides": 0, "message_profiles": 0, "rc_skip": 0, "profile_unsupported": 0}

    crc_params = cfg.build_crc_params()
    if crc_params:
        protection_map.apply_crc_params(crc_params)
        # Legacy profile handling (Profile 1 → CRC8/SAE-J1850-ZERO) kept for
        # configs that predate crc.profiles
        protection_map.apply_profile_crc_params(crc_params)
    global_range = cfg.build_crc_range()
    protection_map.apply_crc_range(global_range)

    profiles = load_profiles(cfg.crc_profiles)
    if cfg.crc_profiles or cfg.crc_profile_by_width:
        counts["profiles"] = protection_map.apply_profiles(
            profiles, select_by_width=cfg.crc_profile_by_width)

    # A hint that names an unimplemented profile ("Profile 9") must never be
    # verified with the default/width-guessed layout. This runs even when no
    # profile table is configured, because the hint may come from the DataID
    # workbook remark column.
    counts["profile_unsupported"] = (
        protection_map.apply_unsupported_profile_skip(profiles))

    if cfg.crc_skip:
        counts["skip"] = protection_map.apply_skip(cfg.crc_skip)

    # Per-message algorithm from DBC comments (overrides the defaults above).
    # Pass the merged profile table: a comment-selected P05/P01 must honor
    # configured range/layout/counter overrides, not the built-in defaults.
    if cfg.crc_auto_classify:
        counts["auto_classify"] = protection_map.apply_comment_classification(
            crc_params, fallback_range=global_range, profiles=profiles)

    # Explicit per-message profiles win over a generic DBC comment, but run
    # before DataIDLists so the newly assigned P02/P22 group receives one.
    if cfg.crc_message_profiles:
        counts["message_profiles"] = protection_map.apply_message_profiles(
            cfg.crc_message_profiles, profiles)

    # After classification, so lists only land on P02/P22 groups (a message
    # may carry several E2E instances with different profiles).
    if cfg.crc_dataid_lists:
        parsed_lists = {
            key: parse_dataid_list(value)
            for key, value in cfg.crc_dataid_lists.items()
        }
        counts["dataid_lists"] = protection_map.apply_dataid_lists(parsed_lists)

    if cfg.crc_range_overrides:
        counts["range_overrides"] = protection_map.apply_range_overrides(
            cfg.crc_range_overrides)

    # Explicit per-message overrides win over everything above
    if cfg.crc_overrides:
        counts["overrides"] = protection_map.apply_crc_overrides(cfg.crc_overrides)

    counts["dataid_list_dropped"] = drop_list_profiles_without_list(
        cfg.warnings, protection_map)

    protection_map.apply_rc_config(
        max_valid=cfg.rc_max_valid, max_delta=cfg.rc_max_delta)
    if cfg.rc_skip_when:
        counts["rc_skip"] = protection_map.apply_rc_skip(cfg.rc_skip_when)

    warn_crc_width_mismatches(cfg.warnings, protection_map)

    return counts


# ---------------------------------------------------------------------------
# JSON schema (for validation / documentation)
# ---------------------------------------------------------------------------

CONFIG_SCHEMA_DOC = """
{
  // === Required ===
  "dbc": "path/to/network.dbc",
  "traces": ["trace1.blf", "trace2.asc"],
  // "dbc_merge": true,                  // merge all DBCs into one map instead of
  //                                     // selecting a DBC per trace channel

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
    //   "type": "crc"                   // "crc" | "sum" | "sum_xor" | "xor_seed"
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
    "only_failures": false,
    // Frame-section cap per report (a per-frame hex dump is ~1KB/section).
    // Beyond it the report first downgrades to failures-only, then truncates,
    // saying so at the top. 0 = unlimited; omit = built-in default.
    "max_report_sections": null
  },

  // === Rolling Counter ===
  "rc": {
    "max_valid": 14,                     // Max valid RC value before wrap to 0
                                         // (null = auto: 2^length - 1)
    "max_delta": 1,                      // Max accepted counter jump; 1 = strict,
                                         // >1 reports small gaps as OkSomeLost
    // "skip_when": {                    // Skip continuity checking for protocol
    //   "0x400": [0, 8, 8]              // companion frames that repeat the counter
    // }                                 // (e.g. CanTSyn FUP: byte0 bit 0x08).
                                         // Keys: frame id/name or RC signal name;
                                         // value: [byte, mask, value] or
                                         // {"byte":0,"mask":8,"value":8}.
  }
}
"""


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------

_TOP_LEVEL_KEYS = {
    "dbc", "dbcs", "dbc_merge", "traces", "crc", "range", "dataid",
    "filter", "signals", "output", "rc",
}
_SECTION_KEYS = {
    "crc": {
        "preset", "custom", "byte_swap", "auto_classify", "overrides",
        "profiles", "profile_by_width", "range_overrides", "dataid_lists",
        "message_profiles", "skip",
    },
    "range": {"mode", "start_byte", "end_byte"},
    "dataid": {
        "xlsx", "json", "sheet", "mapping", "mapping_file", "position",
        "byte_order", "default",
    },
    "filter": {"frame_ids", "max_frames"},
    "signals": {
        "patterns_file", "checksum_pattern", "rc_pattern",
        "checksum_patterns", "rc_patterns",
    },
    "output": {"format", "file", "only_failures", "max_report_sections"},
    "rc": {"max_valid", "max_delta", "skip_when"},
}
_CHECKSUM_TYPES = {"crc", "sum", "sum_xor", "xor_seed"}


def _warn_unknown_keys(mapping: dict, known: set[str], prefix: str,
                       warnings: list[str]) -> None:
    """Record (do not reject) misspelled/obsolete keys so they aren't silent."""
    for key in mapping:
        if key.startswith(("_", "$")) or key in known:
            continue
        warnings.append(f"{prefix}{key} is not a recognized option (ignored)")


def _require_mapping(data: dict, section: str) -> dict:
    value = data.get(section, {})
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"Config section '{section}' must be a JSON object")
    return value


def _require_int(value, label: str, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an integer")
    if minimum is not None and value < minimum:
        raise ValueError(f"{label} must be >= {minimum}")
    return value


def _optional_type(value, expected: type | tuple[type, ...], label: str):
    """Reject a present-but-wrong-typed option at load time.

    Without this, e.g. ``crc.profiles: [1]`` reached the profile loader as a
    list and crashed with ``AttributeError`` mid-run instead of a config error.
    """
    if value is not None and not isinstance(value, expected):
        names = (expected.__name__ if isinstance(expected, type)
                 else " or ".join(t.__name__ for t in expected))
        raise ValueError(f"{label} must be {names}")
    return value


# pylint: disable=too-many-locals,too-many-branches,too-many-statements
def load_config(config_path: str) -> RunConfig:
    """Load and validate a JSON configuration file.

    Unknown keys are reported on ``RunConfig.warnings`` instead of being
    silently ignored; values that would only crash mid-run are rejected here.

    Args:
        config_path: Path to a .json configuration file.

    Returns:
        RunConfig with all parameters resolved.

    Raises:
        FileNotFoundError: config file doesn't exist.
        ValueError: invalid or missing required fields.
    """
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError("Config root must be a JSON object")

    cfg = RunConfig()
    base_dir = str(path.parent)

    _warn_unknown_keys(data, _TOP_LEVEL_KEYS, "", cfg.warnings)
    for section, known in _SECTION_KEYS.items():
        _warn_unknown_keys(_require_mapping(data, section),
                           known, f"{section}.", cfg.warnings)

    # Required
    cfg.dbc = data.get("dbc", "")
    _optional_type(cfg.dbc, str, "dbc")
    # NEW: dbcs array
    dbcs_raw = data.get("dbcs", [])
    if isinstance(dbcs_raw, str):
        dbcs_raw = [dbcs_raw]
    cfg.dbcs = dbcs_raw
    if not isinstance(cfg.dbcs, list) or not all(
            isinstance(item, str) for item in cfg.dbcs):
        raise ValueError("dbcs must be a path string or a list of path strings")
    if any(not item.strip() for item in cfg.dbcs):
        # Path("") is the process CWD: an empty entry silently scans the
        # current directory for DBCs instead of failing.
        raise ValueError("dbcs entries must be non-empty paths")
    # Merge all DBCs into a single map instead of per-channel DBC selection
    # (use when every trace channel can carry frames from every DBC)
    raw_merge = data.get("dbc_merge", False)
    if not isinstance(raw_merge, bool):
        raise ValueError("dbc_merge must be true or false")
    cfg.dbc_merge = raw_merge

    traces_raw = data.get("traces", [])
    if isinstance(traces_raw, str):
        traces_raw = [traces_raw]
    cfg.traces = traces_raw
    if not isinstance(cfg.traces, list) or not all(
            isinstance(item, str) for item in cfg.traces):
        raise ValueError("traces must be a path string or a list of path strings")
    if any(not item.strip() for item in cfg.traces):
        raise ValueError("traces entries must be non-empty paths")

    if not cfg.dbc and not cfg.dbcs:
        raise ValueError("Config must specify 'dbc' or 'dbcs' path.")
    if not cfg.traces:
        raise ValueError("Config must specify at least one 'traces' entry.")

    # CRC
    crc = _require_mapping(data, "crc")
    if crc:
        cfg.crc_preset = crc.get("preset", "")
        cfg.crc_custom = crc.get("custom")
        cfg.crc_byte_swap = crc.get("byte_swap", False)
        _optional_type(cfg.crc_byte_swap, bool, "crc.byte_swap")
        # Auto-classify per-message algorithm from DBC comments
        cfg.crc_auto_classify = crc.get("auto_classify", False)
        _optional_type(cfg.crc_auto_classify, bool, "crc.auto_classify")
        # Per-message algorithm overrides (frame id/name → preset), applied
        # after auto-classification so they always win.
        cfg.crc_overrides = crc.get("overrides") or {}
        _optional_type(cfg.crc_overrides, dict, "crc.overrides")
        # E2E profile table (one bus can mix Profile 5 and Profile 1).
        # "profile_by_width" selects the profile from the CRC signal width the
        # way the firmware does (2-byte CRC → Profile 5, 1-byte → Profile 1).
        cfg.crc_profiles = crc.get("profiles") or {}
        _optional_type(cfg.crc_profiles, dict, "crc.profiles")
        cfg.crc_profile_by_width = crc.get("profile_by_width", False)
        _optional_type(cfg.crc_profile_by_width, bool, "crc.profile_by_width")
        # Per-message CRC range overrides (frame id/name/signal → range dict).
        cfg.crc_range_overrides = crc.get("range_overrides") or {}
        _optional_type(cfg.crc_range_overrides, dict, "crc.range_overrides")
        # Per-message 16-byte DataIDLists for Profile 2 (frame id/name/signal).
        cfg.crc_dataid_lists = crc.get("dataid_lists") or {}
        _optional_type(cfg.crc_dataid_lists, dict, "crc.dataid_lists")
        for key, value in cfg.crc_dataid_lists.items():
            try:
                parse_dataid_list(value)
            except ValueError as exc:
                raise ValueError(f"crc.dataid_lists[{key!r}]: {exc}") from exc
        # Protection groups to leave unverified (frame ids/names/signal names).
        cfg.crc_skip = crc.get("skip") or []
        _optional_type(cfg.crc_skip, list, "crc.skip")
        for key, preset_name in cfg.crc_overrides.items():
            if not isinstance(preset_name, str):
                raise ValueError(f"crc.overrides[{key!r}] must be a preset name")
            try:
                get_preset(preset_name)
            except KeyError as exc:
                raise ValueError(str(exc.args[0])) from exc
        for key, profile in cfg.crc_profiles.items():
            _optional_type(profile, dict, f"crc.profiles[{key!r}]")
        # Validate nested profile fields/domains (preset, layout, counter max).
        load_profiles(cfg.crc_profiles)
        # Explicit per-message profile assignment (frame id/name/signal → profile).
        # Needed when the DBC comment does not name the E2E profile (e.g. a bare
        # "CRC" comment on a CanTSyn message whose layout is Profile 2/22).
        raw_message_profiles = crc.get("message_profiles") or {}
        _optional_type(raw_message_profiles, dict, "crc.message_profiles")
        available_profiles = set(BUILTIN_PROFILES) | {
            str(key).lower() for key in cfg.crc_profiles}
        cfg.crc_message_profiles = {}
        for key, hint in raw_message_profiles.items():
            _optional_type(hint, str, f"crc.message_profiles[{key!r}]")
            resolved = (hint.lower() if hint.lower() in available_profiles
                        else profile_key_from_hint(hint))
            if resolved is None or resolved not in available_profiles:
                raise ValueError(
                    f"crc.message_profiles[{key!r}]: unknown profile {hint!r}")
            cfg.crc_message_profiles[key] = resolved
        for key, override in cfg.crc_range_overrides.items():
            _optional_type(override, dict, f"crc.range_overrides[{key!r}]")
            unknown = set(override) - {"mode", "start_byte", "end_byte"}
            if unknown:
                raise ValueError(
                    f"crc.range_overrides[{key!r}]: unknown field(s) "
                    f"{', '.join(sorted(unknown))}")
            if "mode" in override:
                _optional_type(override["mode"], str,
                               f"crc.range_overrides[{key!r}].mode")
                if override["mode"] not in VALID_RANGE_MODES:
                    raise ValueError(
                        f"crc.range_overrides[{key!r}].mode must be one of: "
                        f"{', '.join(sorted(VALID_RANGE_MODES))}")
            for field_name, minimum in (("start_byte", 0), ("end_byte", -1)):
                if field_name in override:
                    _require_int(override[field_name],
                                 f"crc.range_overrides[{key!r}].{field_name}",
                                 minimum=minimum)
            if ("start_byte" in override and "end_byte" in override
                    and 0 <= override["end_byte"] <= override["start_byte"]):
                raise ValueError(
                    f"crc.range_overrides[{key!r}].end_byte must be greater "
                    "than start_byte (exclusive)")
        if cfg.crc_preset:
            _optional_type(cfg.crc_preset, str, "crc.preset")
            try:
                get_preset(cfg.crc_preset)
            except KeyError as exc:
                raise ValueError(str(exc.args[0])) from exc
        if cfg.crc_custom is not None:
            if not isinstance(cfg.crc_custom, dict):
                raise ValueError("crc.custom must be a JSON object")
            missing = {"width", "poly"} - set(cfg.crc_custom)
            if missing:
                raise ValueError(
                    "crc.custom is missing required field(s): "
                    + ", ".join(sorted(missing)))
            checksum_type = cfg.crc_custom.get("type", "crc")
            _optional_type(checksum_type, str, "crc.custom.type")
            if checksum_type not in _CHECKSUM_TYPES:
                raise ValueError(
                    f"crc.custom.type must be one of: "
                    f"{', '.join(sorted(_CHECKSUM_TYPES))}")
            # Validate width/poly/init/xor/reflect values too (this also
            # rejects ambiguous non-0x numeric strings).
            parse_custom_crc(cfg.crc_custom)

    # Range
    rng = _require_mapping(data, "range")
    if rng:
        cfg.range_mode = rng.get("mode", "exclude_crc")
        _optional_type(cfg.range_mode, str, "range.mode")
        if cfg.range_mode not in VALID_RANGE_MODES:
            raise ValueError(
                f"Unknown range.mode '{cfg.range_mode}'. Expected one of: "
                f"{', '.join(sorted(VALID_RANGE_MODES))}")
        cfg.range_start = _require_int(rng.get("start_byte", 0),
                                       "range.start_byte", minimum=0)
        cfg.range_end = _require_int(rng.get("end_byte", -1),
                                     "range.end_byte", minimum=-1)
        if cfg.range_mode == "custom_range" and cfg.range_end >= 0:
            if cfg.range_end <= cfg.range_start:
                raise ValueError(
                    "range.end_byte must be greater than range.start_byte (exclusive)")

    # DataID
    did = _require_mapping(data, "dataid")
    if did:
        cfg.dataid_xlsx = did.get("xlsx", "")
        sheet_raw = did.get("sheet", "")
        if isinstance(sheet_raw, list):
            _optional_type(sheet_raw, list, "dataid.sheet")
            if not all(isinstance(item, str) for item in sheet_raw):
                raise ValueError("dataid.sheet entries must be strings")
            cfg.dataid_sheet = ",".join(sheet_raw)
        else:
            _optional_type(sheet_raw, str, "dataid.sheet")
            cfg.dataid_sheet = sheet_raw
        cfg.dataid_mapping = did.get("mapping", "")
        _optional_type(cfg.dataid_mapping, (str, dict), "dataid.mapping")
        cfg.dataid_mapping_file = did.get("mapping_file") or ""
        cfg.dataid_json = did.get("json", "")
        for value, label in ((cfg.dataid_xlsx, "dataid.xlsx"),
                             (cfg.dataid_mapping_file, "dataid.mapping_file"),
                             (cfg.dataid_json, "dataid.json")):
            _optional_type(value, str, label)
        cfg.dataid_position = did.get("position", "prepend")
        if cfg.dataid_position not in ("prepend", "append"):
            raise ValueError(
                "dataid.position must be 'prepend' or 'append'")
        cfg.dataid_byte_order = did.get("byte_order", "lo_hi")
        if cfg.dataid_byte_order not in ("lo_hi", "hi_lo"):
            raise ValueError(
                "dataid.byte_order must be 'lo_hi' or 'hi_lo'")
        # Convert now — a string reaching the verify loop crashes mid-run on
        # `dataid & 0xFF` instead of failing at load time.
        raw_default = did.get("default")
        if isinstance(raw_default, str):
            cfg.dataid_default = (
                int(raw_default, 16) if raw_default.lower().startswith("0x")
                else int(raw_default)
            )
        elif raw_default is not None:
            cfg.dataid_default = raw_default
        _optional_type(cfg.dataid_default, int, "dataid.default")
        if cfg.dataid_default is not None and not 0 <= cfg.dataid_default <= 0xFFFF:
            raise ValueError("dataid.default must be between 0 and 0xFFFF")

    # Filter
    flt = _require_mapping(data, "filter")
    if flt:
        raw_ids = flt.get("frame_ids")
        if raw_ids:
            _optional_type(raw_ids, list, "filter.frame_ids")
            try:
                cfg.frame_ids = [
                    int(x, 16) if isinstance(x, str) and x.lower().startswith("0x")
                    else int(x)
                    for x in raw_ids
                ]
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "filter.frame_ids entries must be integers or 0x-prefixed "
                    "strings") from exc
        raw_max = flt.get("max_frames")
        if raw_max is not None:
            cfg.max_frames = _require_int(raw_max, "filter.max_frames",
                                          minimum=0)

    # Signals
    sig = _require_mapping(data, "signals")
    if sig:
        cfg.checksum_pattern = sig.get("checksum_pattern")
        cfg.rc_pattern = sig.get("rc_pattern")
        cfg.patterns_file = sig.get("patterns_file") or ""
        cfg.checksum_patterns = sig.get("checksum_patterns") or None
        cfg.rc_patterns = sig.get("rc_patterns") or None
        for value, label in ((cfg.checksum_pattern, "signals.checksum_pattern"),
                             (cfg.rc_pattern, "signals.rc_pattern"),
                             (cfg.patterns_file, "signals.patterns_file")):
            _optional_type(value, str, label)
        for value, label in ((cfg.checksum_patterns, "signals.checksum_patterns"),
                             (cfg.rc_patterns, "signals.rc_patterns")):
            if value is not None:
                _optional_type(value, (list, str), label)

    # Output
    out = _require_mapping(data, "output")
    if out:
        cfg.output_format = out.get("format", "table")
        if cfg.output_format not in ("table", "html", "json"):
            raise ValueError("output.format must be 'table', 'html', or 'json'")
        cfg.output_file = out.get("file", "")
        _optional_type(cfg.output_file, str, "output.file")
        cfg.only_failures = out.get("only_failures", False)
        _optional_type(cfg.only_failures, bool, "output.only_failures")
        raw_sections = out.get("max_report_sections")
        if raw_sections is not None:
            cfg.max_report_sections = _require_int(
                raw_sections, "output.max_report_sections", minimum=0)

    # RC config
    rc_cfg = _require_mapping(data, "rc")
    if rc_cfg:
        cfg.rc_max_valid = rc_cfg.get("max_valid")
        if cfg.rc_max_valid is not None:
            cfg.rc_max_valid = _require_int(cfg.rc_max_valid, "rc.max_valid",
                                            minimum=0)
        raw_delta = rc_cfg.get("max_delta")
        if raw_delta is not None:
            cfg.rc_max_delta = _require_int(raw_delta, "rc.max_delta",
                                            minimum=1)
        raw_skip = rc_cfg.get("skip_when")
        if raw_skip:
            _optional_type(raw_skip, dict, "rc.skip_when")
            cfg.rc_skip_when = {}
            for key, gate in raw_skip.items():
                try:
                    cfg.rc_skip_when[key] = parse_rc_skip_gate(gate)
                except ValueError as exc:
                    raise ValueError(f"rc.skip_when[{key!r}]: {exc}") from exc

    # Resolve relative paths
    cfg.resolve_paths(base_dir)

    return cfg
