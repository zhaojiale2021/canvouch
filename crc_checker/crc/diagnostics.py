"""Run-time CRC configuration helpers and Profile-2/22 DataIDList parsing.

Kept out of ``config.py`` so the loader stays compact. These helpers inspect a
built protection map; they never read files or traces.
"""

from __future__ import annotations

import re

from crc_checker.crc.profiles import profile_key_from_hint


def parse_dataid_list(value) -> bytes:
    """Parse a 16-byte AUTOSAR DataIDList (Profile 2/22) from config JSON.

    Accepts a 16-element list/tuple (ints or ``"0x.."`` strings), a 32-digit
    hex string (spaces, commas, colons, dashes and ``0x`` prefixes tolerated),
    or ``bytes``. Raises ValueError when the value is not exactly 16 bytes.
    """
    if isinstance(value, (bytes, bytearray)):
        data = bytes(value)
    elif isinstance(value, str):
        cleaned = re.sub(r'0[xX]|[\s,;:_-]', '', value)
        try:
            data = bytes.fromhex(cleaned)
        except ValueError as exc:
            raise ValueError(
                f"DataIDList must be a hex byte string, got {value!r}") from exc
    elif isinstance(value, (list, tuple)):
        items = []
        for item in value:
            if isinstance(item, bool):
                raise ValueError("DataIDList entries must be integers 0..255")
            if isinstance(item, str):
                try:
                    item = int(item, 0)
                except ValueError as exc:
                    raise ValueError(
                        f"DataIDList entry {item!r} is not an integer") from exc
            if not isinstance(item, int) or not 0 <= item <= 0xFF:
                raise ValueError(
                    f"DataIDList entry {item!r} must be an integer 0..255")
            items.append(item)
        data = bytes(items)
    else:
        raise ValueError(
            "DataIDList must be a list, hex string or bytes, got "
            f"{type(value).__name__}")
    if len(data) != 16:
        raise ValueError(
            f"DataIDList must contain exactly 16 bytes, got {len(data)}")
    return data


def parse_rc_skip_gate(value) -> tuple[int, int, int]:
    """Parse one ``rc.skip_when`` gate as ``(byte, mask, value)``.

    A gate skips rolling-counter continuity checking for frames matching
    ``(data[byte] & mask) == value``. It is for protocol companion frames that
    repeat the previous counter (e.g. CanTSyn FUP, where byte 0 bit 0x08 marks
    the follow-up that reuses the SYNC sequence counter).

    Accepts ``[byte, mask, value]`` or ``{"byte": .., "mask": .., "value": ..}``.
    Raises ValueError for a malformed gate so a typo fails at config load.
    """
    if isinstance(value, dict):
        unknown = set(value) - {"byte", "mask", "value"}
        if unknown:
            raise ValueError(
                "RC skip gate has unknown field(s): "
                + ", ".join(sorted(map(str, unknown))))
        missing = {"byte", "mask", "value"} - set(value)
        if missing:
            raise ValueError(
                "RC skip gate is missing field(s): "
                + ", ".join(sorted(missing)))
        parts = (value["byte"], value["mask"], value["value"])
    elif isinstance(value, (list, tuple)) and len(value) == 3:
        parts = tuple(value)
    else:
        raise ValueError(
            "RC skip gate must be [byte, mask, value] or an object with "
            "byte/mask/value")

    if any(isinstance(part, bool) or not isinstance(part, int) for part in parts):
        raise ValueError("RC skip gate fields must be integers")
    byte, mask, expected = parts
    if byte < 0:
        raise ValueError("RC skip gate byte must be >= 0")
    if not 1 <= mask <= 0xFF:
        raise ValueError("RC skip gate mask must be 1..255")
    if not 0 <= expected <= 0xFF:
        raise ValueError("RC skip gate value must be 0..255")
    if expected & ~mask & 0xFF:
        raise ValueError(
            "RC skip gate value has bits outside the mask "
            f"(value 0x{expected:02X}, mask 0x{mask:02X})")
    return (byte, mask, expected)


def drop_list_profiles_without_list(warnings: list[str], protection_map) -> int:
    """Drop Profile-2/22 checksums that have no DataIDList.

    The list is a mandatory input for both profiles; verifying without it
    would compare every frame against a CRC computed over the wrong input.
    """
    dropped = 0
    for prot in protection_map.iter_groups():
        if (prot.checksum_signal is not None
                and profile_key_from_hint(prot.e2e_profile) in ('p02', 'p22')
                and prot.dataid_list is None):
            warnings.append(
                f"{prot.frame_name}.{prot.checksum_signal.name}: "
                "Profile 2/22 needs crc.dataid_lists (16 bytes); "
                "checksum dropped")
            prot.checksum_signal = None
            dropped += 1
    return dropped


def warn_crc_width_mismatches(warnings: list[str], protection_map) -> None:
    """Warn when a CRC preset's width differs from the DBC signal width.

    A 16-bit ``*_CRC`` signal checked with an 8-bit preset fails on every
    frame, and the table shows only ``expected 0x65, got 0x93AB`` — easy to
    mistake for a firmware bug. ``crc.profile_by_width`` / ``crc.profiles``
    are the supported way to pick the algorithm per message.
    """
    reported: set[tuple[str, str, int, int]] = set()
    for protection in protection_map.iter_groups():
        signal = protection.checksum_signal
        params = protection.crc_params
        if signal is None or params is None or params.checksum_type != "crc":
            continue
        if signal.length == params.width:
            continue
        key = (protection.frame_name, signal.name, params.width, signal.length)
        if key in reported:
            continue
        reported.add(key)
        warnings.append(
            f"{protection.frame_name}.{signal.name}: DBC signal is "
            f"{signal.length} bits but {params.name} is {params.width} bits "
            "(use crc.profiles / crc.overrides to pick the right algorithm)")
