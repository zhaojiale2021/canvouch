"""AUTOSAR E2E profile definitions — per-group CRC algorithm, range and DataID layout.

One bus can mix several E2E profiles (selected per message):

* Profile 5 — 16-bit CRC16/CCITT, DataID appended little-endian, protect
  ``min(frame_len, 56)`` bytes (CAN FD 64 B frames protect bytes 0..55).
* Profile 1 — 8-bit CRC8/SAE-J1850-ZERO (poly 0x1D, init 0x00, no final
  XOR — the AUTOSAR "zero" variant), DataID prepended little-endian,
  CRC in the first byte of the protected view. ``p01`` is DATAID_BOTH;
  ``p01a``/``p01l``/``p01n`` are ALT/LOW/NIBBLE.
* Profile 2 — 8-bit CRC8/H2F over ``counter | payload``, appending
  ``DataIDList[counter]``. The protected range starts at the CRC field's byte
  (the E2E header may follow a leading transport/type byte), so bytes before
  the header stay outside the CRC. The 16-byte list is per message
  (``crc.dataid_lists``).
* Profile 4 — 32-bit CRC32/AUTOSAR over ``length | counter | DataID |
  payload``; the DataID is an explicit header field, so it is not injected.
* Profile 6 — 16-bit CRC16/CCITT over ``length | counter | payload`` with the
  DataID appended high byte first.
* Profile 7 — 64-bit CRC64/AUTOSAR over ``length(4) | counter(4) | DataID(4) |
  payload`` with an explicit DataID.
* Profile 8 — 32-bit CRC32/AUTOSAR over the same 4/4/4/4 header layout.
* Profile 22 — 8-bit CRC8/H2F like Profile 2, with DataIDList[counter] and
  support for a non-zero E2E offset.
* Profile 11 — 8-bit CRC8/SAE-J1850-ZERO like Profile 1, with a 4-bit counter
  in the low nibble of byte 1. ``p11`` is DATAID_BOTH; ``p11n`` is
  DATAID_NIBBLE (high DataID nibble travels in byte 1).

The profile can also be picked from the **CRC signal width** (16 bits → P05,
8 bits → P01) instead of the DBC comment; this matches common AUTOSAR
implementations that select the profile from the CRC field size. Profiles
4/6/11 are never guessed from the width — there is no unambiguous mapping —
so they require an explicit DBC comment or DataID hint.

Profiles are applied per protection group (``DBCProtectionMap.apply_profiles``)
so a project can mix profiles, and so the DataID position can differ per group
(append for P05/P06, prepend for P01/P11) — something a single global
``dataid.position`` in the JSON config cannot express.
"""

from __future__ import annotations

# CRCRange intentionally mirrors E2EProfile's layout field declarations;
# the two dataclasses have different immutability/inheritance constraints.
# pylint: disable=duplicate-code

import re
from dataclasses import dataclass, field, fields, replace

from crc_checker.core.models import CRCParams, CRCRange
from crc_checker.crc.presets import get_preset


@dataclass(frozen=True)
class E2EProfile:  # pylint: disable=too-many-instance-attributes
    """Algorithm + frame layout of one AUTOSAR E2E profile.

    ``range_mode == ""`` means "inherit the global range from the config"
    (used by the built-in Profile 1 so existing configs keep their
    historical range handling).
    """
    key: str
    name: str
    preset: str                     # CRC preset name
    crc_width: int = 16             # CRC signal width in bits (profile selection)
    dataid_position: str = "append"    # "append" (P05/P06) | "prepend" (P01/P11)
    dataid_byte_order: str = "lo_hi"   # "lo_hi" | "hi_lo"
    dataid_mode: str = ""              # "" legacy | both | low (P02) | alt (P01) | nibble (P11)
    dataid_in_crc: bool = True         # False = DataID is an explicit payload field (P04)
    dataid_list_index_byte: int = -1   # P02: DataIDList index = low nibble of this byte
    # Transmitted header fields, relative to the start of the E2E header.
    header_crc_offset: int = 0         # CRC field offset inside the header (P04 = 8)
    length_field: tuple[int, int] | None = None   # (offset, size) of the length field
    dataid_field: tuple[int, int] | None = None   # (offset, size) of the explicit DataID
    dataid_nibble_offset: int = -1     # byte whose high nibble carries the DataID nibble
    # >= 0: payload byte outside the protected range that still feeds the
    # CRC, appended after the range bytes (vendor P05 radar variant).
    trailer_byte: int = -1
    byte_swap: bool = False            # swap computed CRC bytes before compare
    range_mode: str = ""               # "" = inherit | exclude_crc | custom_range
    range_start: int = 0
    range_end: int = -1                # -1 = end of payload
    # Start the protected range at the CRC field byte instead of byte 0.
    # Profiles 2/22 allow the E2E header at a non-zero offset (e.g. a leading
    # transport/type byte), and bytes before the header are not protected.
    # The CRC field itself is still excluded from the CRC input as usual.
    range_from_crc: bool = False
    counter_max_valid: int | None = None   # max rolling counter value (None = 2^n - 1)
    max_delta_counter: int | None = None   # max accepted counter jump (None = global)
    # True when counter_max_valid came from crc.profiles, so the width
    # heuristic must not discard an explicit limit on a wider counter.
    _counter_max_explicit: bool = field(default=False, repr=False, compare=False)

    def to_params(self) -> CRCParams:
        """CRC parameters for this profile."""
        return get_preset(self.preset)

    def to_range(self) -> CRCRange | None:
        """Explicit CRC range for this profile (None = inherit the config range)."""
        if not self.range_mode:
            return None
        return CRCRange(mode=self.range_mode, start_byte=self.range_start,
                        end_byte=self.range_end, **self._range_layout())

    def layout_range(self, base: CRCRange | None = None) -> CRCRange:
        """This profile's range, or its DataID layout applied to ``base``.

        Used when a profile inherits the global configured range.
        """
        explicit = self.to_range()
        if explicit is not None:
            return explicit
        return replace(base or CRCRange(), **self._range_layout())

    def _range_layout(self) -> dict:
        """Layout fields copied onto a CRCRange."""
        return {
            "dataid_position": self.dataid_position,
            "dataid_byte_order": self.dataid_byte_order,
            "dataid_mode": self.dataid_mode,
            "dataid_in_crc": self.dataid_in_crc,
            "dataid_list_index_byte": self.dataid_list_index_byte,
            "header_crc_offset": self.header_crc_offset,
            "length_field": self.length_field,
            "dataid_field": self.dataid_field,
            "dataid_nibble_offset": self.dataid_nibble_offset,
            "trailer_byte": self.trailer_byte,
            "crc_byte_swap": self.byte_swap,
        }


# Field names accepted in a profile override (validated by load_profiles).
# Internal fields (leading underscore) are never user-settable.
_PROFILE_FIELDS = frozenset(
    f.name for f in fields(E2EProfile) if not f.name.startswith("_"))

_INT_PROFILE_FIELDS = frozenset({"crc_width", "range_start", "range_end",
                                 "dataid_list_index_byte", "header_crc_offset",
                                 "dataid_nibble_offset", "trailer_byte"})
_BOOL_PROFILE_FIELDS = frozenset({"byte_swap", "dataid_in_crc", "range_from_crc"})
_FIELD_RANGE_FIELDS = frozenset({"length_field", "dataid_field"})
_ENUM_PROFILE_FIELDS = {
    "dataid_position": ("append", "prepend"),
    "dataid_byte_order": ("lo_hi", "hi_lo"),
    "dataid_mode": ("", "both", "low", "alt", "nibble"),
    "range_mode": ("", "exclude_crc", "custom_range", "segment", "full_payload"),
}


def _validate_profile_value(key: str, field_name: str, value) -> None:  # pylint: disable=too-many-return-statements,too-many-branches
    """Reject a wrongly typed or out-of-domain profile override value."""
    label = f"profile '{key}': '{field_name}'"
    if field_name in _INT_PROFILE_FIELDS:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{label} must be an integer")
        if field_name in ("range_start", "header_crc_offset") and value < 0:
            raise ValueError(f"{label} must be >= 0")
        if field_name in ("range_end", "dataid_list_index_byte",
                          "dataid_nibble_offset", "trailer_byte") and value < -1:
            raise ValueError(f"{label} must be >= -1")
        if field_name == "crc_width" and value <= 0:
            raise ValueError(f"{label} must be > 0")
        return
    if field_name in _BOOL_PROFILE_FIELDS:
        if not isinstance(value, bool):
            raise ValueError(f"{label} must be true or false")
        return
    if field_name == "counter_max_valid":
        if value is None:
            return
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{label} must be a non-negative integer or null")
        return
    if field_name == "max_delta_counter":
        if value is None:
            return
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{label} must be a positive integer or null")
        return
    if field_name in _FIELD_RANGE_FIELDS:
        if value is None:
            return
        if (not isinstance(value, (list, tuple)) or len(value) != 2
                or any(isinstance(v, bool) or not isinstance(v, int) for v in value)):
            raise ValueError(f"{label} must be null or [offset, size]")
        if value[0] < 0 or value[1] <= 0:
            raise ValueError(f"{label} must have offset >= 0 and size > 0")
        return
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    allowed = _ENUM_PROFILE_FIELDS.get(field_name)
    if allowed is not None and value not in allowed:
        raise ValueError(
            f"{label} must be one of: {', '.join(repr(v) for v in allowed)}")


# Built-in profiles. "Profile 1A" is CRC8/SAE-J1850-ZERO with a prepended
# DataID; Profile 5 is CRC16/CCITT with the DataID appended and a 0..56 byte
# segment. Profiles 4/6/11 follow the AUTOSAR layouts verified against the
# reference vectors in tests/test_e2e_reference_vectors.py.
BUILTIN_PROFILES: dict[str, E2EProfile] = {
    "p01": E2EProfile(
        key="p01", name="Profile 1", preset="CRC8/SAE-J1850-ZERO", crc_width=8,
        dataid_position="prepend", dataid_mode="both", byte_swap=False,
        # AUTOSAR P01: 4-bit counter, 0..14 valid — 15 means "invalid"
        counter_max_valid=14,
    ),
    "p01a": E2EProfile(
        key="p01a", name="Profile 1 (ALT)", preset="CRC8/SAE-J1850-ZERO",
        crc_width=8,
        # DATAID_ALT: the low byte on even counters, the high byte on odd ones.
        dataid_position="prepend", dataid_mode="alt", byte_swap=False,
        counter_max_valid=14,
    ),
    "p01l": E2EProfile(
        key="p01l", name="Profile 1 (LOW)", preset="CRC8/SAE-J1850-ZERO",
        crc_width=8, dataid_position="prepend", dataid_mode="low",
        byte_swap=False, counter_max_valid=14,
    ),
    "p01n": E2EProfile(
        key="p01n", name="Profile 1 (nibble)", preset="CRC8/SAE-J1850-ZERO",
        crc_width=8,
        # DATAID_NIBBLE: low byte + zero high byte in the CRC; the high nibble
        # travels in payload byte 1.
        dataid_position="prepend", dataid_mode="nibble", byte_swap=False,
        dataid_nibble_offset=1, counter_max_valid=14,
    ),
    "p02": E2EProfile(
        key="p02", name="Profile 2", preset="CRC8/H2F", crc_width=8,
        # Header: CRC(1) | counter low nibble + payload. The CRC covers byte 1
        # onwards and appends DataIDList[counter] (one byte). The list is
        # supplied per message through crc.dataid_lists; the counter is the low
        # nibble of byte 1 (the DBC RC signal, when present, is not needed).
        dataid_position="append", dataid_mode="low", dataid_list_index_byte=1,
        byte_swap=False, range_mode="custom_range", range_start=0, range_end=-1,
        range_from_crc=True,
    ),
    "p04": E2EProfile(
        key="p04", name="Profile 4", preset="CRC32/AUTOSAR", crc_width=32,
        # Header layout: length(2) | counter(2) | DataID(4) | CRC(4).
        # The DataID is transmitted, so it must not be injected a second time;
        # it is covered by the range like every other payload byte.
        dataid_position="prepend", dataid_in_crc=False, byte_swap=False,
        header_crc_offset=8, length_field=(0, 2), dataid_field=(4, 4),
        range_mode="custom_range", range_start=0, range_end=-1,
    ),
    "p05": E2EProfile(
        key="p05", name="Profile 5", preset="CRC16/CCITT", crc_width=16,
        dataid_position="append", dataid_mode="both", byte_swap=True,
        range_mode="custom_range", range_start=0, range_end=56,
    ),
    "p06": E2EProfile(
        key="p06", name="Profile 6", preset="CRC16/CCITT", crc_width=16,
        # Header layout: CRC(2) | length(2) | counter(1); the CRC covers the
        # length field onwards. The range starts at byte 0 and lets the CRC
        # field exclusion do the skipping, so a non-zero E2E offset (header
        # not at byte 0) still covers the bytes before the CRC correctly.
        dataid_position="append", dataid_byte_order="hi_lo",
        dataid_mode="both", byte_swap=False,
        header_crc_offset=0, length_field=(2, 2),
        range_mode="custom_range", range_start=0, range_end=-1,
    ),
    "p05r": E2EProfile(
        key="p05r", name="Profile 5 (radar)",
        preset="CRC16/CCITT", crc_width=16,
        # Vendor P05 radar variant (BAIC B81VS front/radar buses, 64-byte
        # frames): CRC16-CCITT-FALSE big-endian in bytes 0..1, rolling
        # counter in byte 2. The CRC input is payload bytes 3..63, then the
        # counter byte 2 appended last, then the 16-bit DataID high byte
        # first (no byte swap, no transmitted length field).
        dataid_position="append", dataid_byte_order="hi_lo",
        dataid_mode="both", byte_swap=False,
        trailer_byte=2,
        range_mode="custom_range", range_start=3, range_end=-1,
    ),
    "p07": E2EProfile(
        key="p07", name="Profile 7", preset="CRC64/AUTOSAR", crc_width=64,
        # Header layout: CRC(8) | length(4) | counter(4) | DataID(4).
        # DataID is transmitted explicitly, like Profile 4.
        dataid_position="prepend", dataid_in_crc=False, byte_swap=False,
        header_crc_offset=0, length_field=(8, 4), dataid_field=(16, 4),
        range_mode="custom_range", range_start=0, range_end=-1,
    ),
    "p08": E2EProfile(
        key="p08", name="Profile 8", preset="CRC32/AUTOSAR", crc_width=32,
        # Header layout: CRC(4) | length(4) | counter(4) | DataID(4).
        # DataID is explicit; a 32-bit counter carries the sequence.
        dataid_position="prepend", dataid_in_crc=False, byte_swap=False,
        header_crc_offset=0, length_field=(4, 4), dataid_field=(12, 4),
        range_mode="custom_range", range_start=0, range_end=-1,
    ),
    "p11": E2EProfile(
        key="p11", name="Profile 11", preset="CRC8/SAE-J1850-ZERO", crc_width=8,
        # CRC in byte 0, counter low nibble of byte 1, implicit DataID
        # prepended (DATAID_BOTH). Counter 15 is invalid (0..14), as in P01.
        dataid_position="prepend", dataid_mode="both", byte_swap=False,
        counter_max_valid=14,
    ),
    "p11n": E2EProfile(
        key="p11n", name="Profile 11 (nibble)", preset="CRC8/SAE-J1850-ZERO",
        crc_width=8,
        # DATAID_NIBBLE: CRC input starts with the DataID low byte and a zero
        # high byte; the DataID high nibble travels in payload byte 1 and is
        # covered by the range. Counter is still the low nibble of byte 1.
        dataid_position="prepend", dataid_mode="nibble", byte_swap=False,
        dataid_nibble_offset=1, counter_max_valid=14,
    ),
    "p22": E2EProfile(
        key="p22", name="Profile 22", preset="CRC8/H2F", crc_width=8,
        # Header: CRC(1) | counter low nibble + payload, like Profile 2 but
        # with DataIDList[counter] and support for a non-zero E2E offset.
        dataid_position="append", dataid_mode="low", dataid_list_index_byte=1,
        byte_swap=False, range_mode="custom_range", range_start=0, range_end=-1,
        range_from_crc=True,
    ),
}

# "Profile 1A", "Profile Variant 1A", "E2E Profile 5" → the digit is the profile number
_PROFILE_NUMBER = re.compile(r'PROFILE[^0-9]{0,12}([0-9]+)', re.IGNORECASE)
# CRC signal names as used in the DataID Remark column ("CCU_1_CRC2", "ADC_1_CRC").
# The underscore before CRC is optional — a bare "CRC" / "CRC2" remark names the
# signal just as well.
_CRC_SIGNAL_NAME = re.compile(r'^[A-Za-z0-9_]*_?CRC[_]?[0-9]*$', re.IGNORECASE)

# Range fields accepted in a profile override's nested "range" object
_RANGE_FIELDS = {
    "mode": "range_mode",
    "start_byte": "range_start",
    "end_byte": "range_end",
}


def profile_number(text: str) -> int | None:
    """Extract the E2E profile number from a hint/comment ("Profile 11" → 11)."""
    match = _PROFILE_NUMBER.search(text or '')
    return int(match.group(1)) if match else None


def has_dataid_mode(text: str, mode: str) -> bool:
    """True for ALT/LOW/NIBBLE as a DataID-mode token.

    Standalone words ("Profile 1A NIBBLE") count, but the same word used to
    describe the *counter* ("counter in low nibble of byte 1") must not: that
    wording is common in P01/P11 comments and used to flip the group to the
    DATAID_NIBBLE/ALT layout, failing every frame.
    """
    upper = (text or '').upper()
    for match in re.finditer(rf'(?<![A-Z]){mode}(?![A-Z])', upper):
        # The clause leading up to the mode word decides the subject.
        clause = re.split(r'[.,;:()]', upper[max(0, match.start() - 48):
                                            match.start()])[-1]
        if 'DATAID' in clause or 'DATA ID' in clause:
            return True
        if 'COUNTER' in clause:
            continue
        return True
    return False


def profile_key_from_hint(hint: str) -> str | None:  # pylint: disable=too-many-return-statements
    """Map a profile hint string to a profile key ("Profile 1A" → "p01").

    DataID modes select their variants: ``ALT``/``LOW``/``NIBBLE`` map P01 to
    ``p01a``/``p01l``/``p01n``, and ``NIBBLE`` maps P11 to ``p11n``.
    """
    number = profile_number(hint)
    if number is None:
        return None
    key = f"p{number:02d}"
    if number == 1:
        if has_dataid_mode(hint, 'NIBBLE'):
            return 'p01n'
        if has_dataid_mode(hint, 'ALT'):
            return 'p01a'
        if has_dataid_mode(hint, 'LOW'):
            return 'p01l'
    elif number == 11 and has_dataid_mode(hint, 'NIBBLE'):
        return 'p11n'
    return key


def profile_hint_supported(hint: str, profiles: dict | None = None) -> bool:
    """True when a hint names no profile number or one we can compute.

    Hints without a number ("E2E CRC") are not judged here. An explicit
    unimplemented number ("Profile 9") returns False so callers can skip the
    checksum instead of guessing a layout from its width.
    """
    key = profile_key_from_hint(hint)
    available = BUILTIN_PROFILES if profiles is None else profiles
    return key is None or key in available


def profile_key_from_width(width: int) -> str | None:
    """Map a CRC signal width in bits to a legacy profile key (16 → "p05", 8 → "p01").

    Only the two width-unambiguous legacy profiles are guessed. Profiles
    2/4/6/7/8/11/22 share widths with them, so they always need an explicit hint.
    """
    return {8: "p01", 16: "p05"}.get(width)


def is_crc_signal_name(name: str) -> bool:
    """True when ``name`` looks like a CRC signal (used for DataID Remark names)."""
    return bool(name) and bool(_CRC_SIGNAL_NAME.match(name.strip()))


def load_profiles(overrides: dict | None = None) -> dict[str, E2EProfile]:  # pylint: disable=too-many-branches
    """Built-in profiles merged with config overrides.

    Args:
        overrides: ``{"p01": {"preset": "CRC8/SAE-J1850", "range": {"mode": ...}}}``.
            Unknown field names raise ValueError so typos in config.json fail loudly.

    Returns:
        Dict of profile key → E2EProfile.
    """
    profiles = dict(BUILTIN_PROFILES)
    for key, field_values in (overrides or {}).items():
        profile_key = str(key).lower()
        if field_values is not None and not isinstance(field_values, dict):
            raise ValueError(f"profile '{key}' must be an object")
        base = profiles.get(profile_key, E2EProfile(key=profile_key, name=str(key), preset=""))
        updates = {}
        for field_name, value in (field_values or {}).items():
            if field_name == "range":
                if not isinstance(value, dict):
                    raise ValueError(f"profile '{key}': 'range' must be an object")
                for range_key, range_value in value.items():
                    if range_key not in _RANGE_FIELDS:
                        raise ValueError(
                            f"profile '{key}': unknown range field '{range_key}'")
                    updates[_RANGE_FIELDS[range_key]] = range_value
                continue
            if field_name not in _PROFILE_FIELDS:
                raise ValueError(f"profile '{key}': unknown field '{field_name}'")
            if field_name in _FIELD_RANGE_FIELDS and isinstance(value, list):
                value = tuple(value)
            updates[field_name] = value
        for field_name, value in updates.items():
            _validate_profile_value(str(key), field_name, value)
        if "counter_max_valid" in updates:
            updates["_counter_max_explicit"] = True
        profile = replace(base, **updates)
        if not profile.preset:
            raise ValueError(
                f"profile '{key}': 'preset' is required for a custom profile")
        try:
            get_preset(profile.preset)
        except KeyError as exc:
            raise ValueError(
                f"profile '{key}': unknown preset '{profile.preset}'") from exc
        if (profile.range_mode == "custom_range"
                and 0 <= profile.range_end <= profile.range_start):
            raise ValueError(
                f"profile '{key}': range.end_byte must be greater than "
                "range.start_byte (exclusive)")
        profiles[profile_key] = profile
    return profiles
