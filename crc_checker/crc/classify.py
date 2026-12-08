"""Classify checksum algorithms from DBC signal comments.

Some matrices describe the algorithm in the checksum signal's comment instead
of encoding it in a separate table. The rules below are generic:

  * "Checksum(SAE J1850 CRC-8)" / "CRC (SAE J1850 CRC-8)" / plain "CRC"
      -> CRC-8 (CRC8/SAE-J1850)
  * "((Byte0+Byte1+...+Byte6) AND 0xFF) XOR 0xFF" -> SUM8/XOR-FF
  * "0x01 XOR 0x27 XOR Byte0 XOR ... XOR Byte6" -> XOR8/SEED with the seed
      taken from the literal 0xNN constants in the comment
  * "Checksum = (byte0+...+byteN) and 0xFF" -> SUM8 (sum AND 0xFF, no XOR)
  * "CRC checksum ... Profile 1A ... DataID 0x00EB" -> Profile 1A
      (CRC8/SAE-J1850-ZERO + DataID parsed from the comment)
  * "algorithm in a separate file" or sub-byte checksum -> 'skip'
    (the caller drops the checksum signal; it cannot be auto-verified)
"""

from __future__ import annotations

import re

from crc_checker.core.models import CRCParams
from crc_checker.crc.presets import get_preset
from crc_checker.crc.profiles import has_dataid_mode, profile_number

# Order matters: sum-XOR is matched before generic XOR-seed.
_LITERAL_HEX = re.compile(r'0[xX][0-9A-Fa-f]+')
# Profile 1A DataID: "DataID:0x00EB" (full-width colon tolerated)
_DATAID_RE = re.compile(r'DataID\s*[：:=]?\s*0[xX]([0-9A-Fa-f]+)', re.IGNORECASE)
# Sum-checksum byte list: "byte1+byte2+…+byte 7" / "Byte0+Byte1+...+Byte6"
_BYTE_INDEX_RE = re.compile(r'BYTE\s*(\d+)', re.IGNORECASE)
# Compact range "byte1..7" / "byte1...7" / "bytes 1-7" / "byte 1 to 7"
# (the upper bound often has no "byte" stem).
_BYTE_RANGE_RE = re.compile(
    r'BYTES?\s*(\d+)\s*(?:\.{2,}|-|~|TO)\s*(\d+)', re.IGNORECASE)
# "(... ) and 0xFF" / "... and (0xFF)" — optional parentheses around the mask.
_AND_MASK_RE = re.compile(r'AND\s*\(?\s*0XFF', re.IGNORECASE)
# Where the checksum itself lives ("checksum lives in byte0", "校验和放在byte0").
# That byte is not part of a summed byte list, so it is removed before the
# enumerated fallback below; a trailing "+byte1"/"..7" keeps the byte in place
# because it is part of a range expression.
_CHECKSUM_LOCATION_RE = re.compile(
    r'(?:(?:CHECKSUM|CRC)\s+(?:LIVES|RESIDES|SITS)\s+(?:IN|AT)'
    r'|(?:CHECKSUM|CRC)\s+IS\s+(?:STORED|LOCATED)\s+(?:IN|AT)'
    r'|(?:CHECKSUM|CRC)\s+(?:IS\s+)?(?:IN|AT)'
    r'|(?:校验和|校验|CRC)\s*(?:位于|放在|在))'
    r'\s*BYTE\s*\d+'
    r'(?!\s*(?:\+|~|-|\.\.|…)\s*(?:BYTE\s*)?\d)',
    re.IGNORECASE,
)


def _profile_key_from_comment(number: int, desc_u: str) -> str:  # pylint: disable=too-many-return-statements
    """Map an E2E profile number (and DataID-mode words) to a profile key."""
    if number == 1:
        if has_dataid_mode(desc_u, 'NIBBLE'):
            return 'p01n'
        if has_dataid_mode(desc_u, 'ALT'):
            return 'p01a'
        if has_dataid_mode(desc_u, 'LOW'):
            return 'p01l'
        return 'p01'
    if number == 11:
        if has_dataid_mode(desc_u, 'NIBBLE'):
            return 'p11n'
        if has_dataid_mode(desc_u, 'ALT') or has_dataid_mode(desc_u, 'LOW'):
            # Profile 11 defines only DATAID_BOTH and DATAID_NIBBLE.
            return 'skip'
        return 'p11'
    if number in (2, 4, 5, 6, 7, 8, 22):
        return f'p{number:02d}'
    # Any other E2E profile has a layout we cannot compute yet; falling
    # through to generic CRC8 would verify every frame wrongly.
    return 'skip'


def classify_crc_algo(comment: str) -> str:  # pylint: disable=too-many-return-statements
    """Classify a checksum signal's algorithm from its DBC comment.

    Returns one of "crc8" | "sum" | "sum_xor" | "xor_seed" | "p01" | "p01a" |
    "p01l" | "p01n" | "p02" | "p04" | "p05" | "p06" | "p07" | "p08" | "p11" |
    "p11n" | "p22" | "skip" ('' if not classified).
    """
    desc = comment or ''
    desc_u = desc.upper()

    # Algorithm described in an external file: not auto-generatable.
    if '另附' in desc:
        return 'skip'

    profile_no = profile_number(desc_u)
    if profile_no is not None:
        return _profile_key_from_comment(profile_no, desc_u)

    # A sub-byte (nibble) checksum outside a named E2E profile is not
    # auto-generatable.
    if 'NIBBLE' in desc_u:
        return 'skip'

    # Sum checksums list the participating bytes ("byte0/byte1/...") and AND
    # the result with 0xFF. A checksum may start at byte1 when the CRC sits in
    # byte0, so match any 'BYTE' reference, not just BYTE0. The XOR form wins
    # over the plain "and 0xFF" form only when it really is an additive sum
    # followed by a final XOR ("+ ... XOR 0xFF" or "... AND 0xFF) XOR ..."):
    # a pure byte-wise XOR with a 0xFF seed must stay XOR8/SEED.
    if ('BYTE' in desc_u and 'XOR' in desc_u and '0XFF' in desc_u
            and ('+' in desc or _AND_MASK_RE.search(desc))):
        return 'sum_xor'
    if 'BYTE' in desc_u and _AND_MASK_RE.search(desc):
        return 'sum'
    if 'BYTE' in desc_u and 'XOR' in desc_u:
        return 'xor_seed'
    if 'CRC' in desc_u or 'CHECKSUM' in desc_u:
        return 'crc8'
    return ''


def parse_crc_seed(comment: str) -> int:
    """XOR of all literal 0xNN constants in the comment (YAS style)."""
    seed = 0
    for m in _LITERAL_HEX.findall(comment or ''):
        seed ^= int(m, 16)
    return seed


def parse_dataid_from_comment(comment: str) -> int | None:
    """Extract a Profile 1A DataID ("DataID:0x00EB") from a comment."""
    m = _DATAID_RE.search(comment or '')
    return int(m.group(1), 16) if m else None


def parse_sum_byte_range(comment: str) -> tuple[int, int] | None:
    """Extract the covered byte range from a sum-checksum comment.

    Comments list the summed bytes in absolute frame positions, e.g.
    "Checksum = (byte1+byte2+…+byte 7) and 0xFF". Multi-segment CAN FD frames
    name each segment's range
    (byte1..7, byte9..15, byte17..23, …), so the range is what tells the checker
    which 8-byte block a checksum covers.

    Returns:
        Inclusive (start_byte, end_byte), or None when the comment lists no bytes.
    """
    text = comment or ''
    # Drop a "the checksum lives in byte N" clause: that byte stores the
    # checksum and must not widen the summed range. Example: "byte1+...+byte7
    # are summed; the checksum is stored in byte0" covers bytes 1..7, not 0..7.
    location = _CHECKSUM_LOCATION_RE.search(text)
    if location:
        text = f"{text[:location.start()]} {text[location.end():]}"
    # Compact "byte1..7" / "bytes 1-7" range form first (the upper bound often
    # has no "byte" stem, so the plain index regex would miss it and read "1"
    # alone).
    range_hit = _BYTE_RANGE_RE.search(text)
    if range_hit:
        return (int(range_hit.group(1)), int(range_hit.group(2)))
    indices = [int(n) for n in _BYTE_INDEX_RE.findall(text)]
    return (min(indices), max(indices)) if indices else None


def build_crc_params_from_comment(comment: str,
                                  default_params: CRCParams | None = None) -> CRCParams | None:
    """Build CRCParams for a checksum signal from its DBC comment.

    Returns None when the comment does not describe a known algorithm
    (caller should keep the default params). For 'p01'/'skip' the caller
    handles DataID/skipping separately (see DBCProtectionMap.
    apply_comment_classification).

    Args:
        comment: DBC CM_ SG_ comment of the checksum signal.
        default_params: Fallback params (used for the "crc8" class). If None,
            CRC8/SAE-J1850 is used.
    """
    algo = classify_crc_algo(comment)
    if not algo or algo == 'skip' or (algo.startswith('p') and algo != 'p01'):
        # skip: the caller drops the checksum signal (no auto-verification).
        # pXX (except p01): the comment names an E2E profile; params come from
        # DBCProtectionMap.apply_profiles (crc/profiles.py). Profile 1A keeps
        # returning its preset here because the p01 branch below also parses
        # its DataID from the comment.
        return None
    if algo in ('sum', 'sum_xor'):
        # "and 0xFF": plain additive sum, no final XOR. "XOR 0xFF": sum then
        # final XOR — a different checksum type.
        return get_preset('SUM8' if algo == 'sum' else 'SUM8/XOR-FF')
    if algo == 'xor_seed':
        seed = parse_crc_seed(comment)
        base = get_preset('XOR8/SEED')
        return CRCParams(
            width=base.width, polynomial=base.polynomial,
            initial_value=seed, final_xor=base.final_xor,
            reflect_in=base.reflect_in, reflect_out=base.reflect_out,
            name=f'XOR8/SEED (seed=0x{seed:02X})', checksum_type='xor_seed',
        )
    if algo == 'p01':
        # Profile 1A: CRC8/SAE-J1850-ZERO (DataID applied by caller)
        return get_preset('CRC8/SAE-J1850-ZERO')
    # crc8
    return default_params or get_preset('CRC8/SAE-J1850')
