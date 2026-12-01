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

# Order matters: sum-XOR is matched before generic XOR-seed.
_LITERAL_HEX = re.compile(r'0[xX][0-9A-Fa-f]+')
# Profile 1A DataID: "DataID:0x00EB" (full-width colon tolerated)
_DATAID_RE = re.compile(r'DataID\s*[：:=]?\s*0[xX]([0-9A-Fa-f]+)', re.IGNORECASE)
# Sum-checksum byte list: "byte1+byte2+…+byte 7" / "Byte0+Byte1+...+Byte6"
_BYTE_INDEX_RE = re.compile(r'BYTE\s*(\d+)', re.IGNORECASE)
# Compact range "byte1..7" (end index has no leading "byte").
_BYTE_RANGE_RE = re.compile(r'BYTE\s*(\d+)\s*\.\.\s*(\d+)', re.IGNORECASE)
# E2E profile number after the word PROFILE, e.g. "E2E Profile 11 CRC".
_PROFILE_NUMBER_RE = re.compile(r'PROFILE[^0-9]{0,12}([0-9]+)')


def classify_crc_algo(comment: str) -> str:  # pylint: disable=too-many-return-statements
    """Classify a checksum signal's algorithm from its DBC comment.

    Returns one of "crc8" | "sum" | "sum_xor" | "xor_seed" | "p01" | "p02" |
    "p04" | "p05" | "p06" | "p11" | "p11n" | "skip" ('' if not classified).
    """
    desc = comment or ''
    desc_u = desc.upper()

    # Profile 11 DATAID_NIBBLE is a supported profile mode even though the
    # comment contains "nibble". Check it before the generic sub-byte skip.
    profile_hit = _PROFILE_NUMBER_RE.search(desc_u)
    if ('PROFILE' in desc_u and 'NIBBLE' in desc_u and profile_hit
            and int(profile_hit.group(1)) == 11):
        return 'p11n'

    # Algorithm described in an external file, or a sub-byte (nibble)
    # checksum — not auto-generatable.
    if '另附' in desc or 'NIBBLE' in desc_u:
        return 'skip'

    # E2E Profile 1A: description mentions Profile 1A + DataID. Match the
    # profile *number* ("Profile 1" / "1A"), not the bare substring "1A" —
    # "Profile 5 ... DataID:0x01A5" contains "1A" inside the DataID literal
    # and was wrongly classified as Profile 1A.
    # The digit boundary matters: without it "Profile 11" matched the "1"
    # branch and was verified as Profile 1A.
    if 'PROFILE' in desc_u and re.search(r'PROFILE[^0-9]{0,12}1[AB]?(?![0-9])',
                                         desc_u):
        return 'p01'

    # AUTOSAR E2E Profile 5 ("E2E Profile 5 CRC"): the description names a
    # profile, not a CRC polynomial. The algorithm/range/DataID layout come
    # from the profile table (crc/profiles.py), so this must not fall through
    # to the generic "CRC" → crc8 branch below.
    if 'PROFILE' in desc_u and re.search(r'PROFILE[^0-9]{0,12}5(?![0-9])', desc_u):
        return 'p05'

    # Other profile numbers. Profiles 2/4/6/11 have implementations in
    # crc/profiles.py; any other E2E profile (7, 8, 22, ...) has a layout we
    # cannot compute yet, so it must be skipped — falling through to the
    # generic CRC8 branch would verify every frame against the wrong layout.
    if profile_hit:
        profile_number = int(profile_hit.group(1))
        if profile_number in (2, 4, 6, 11):
            return f'p{profile_number:02d}'
        return 'skip'

    # Sum checksums list the participating bytes ("byte0/byte1/...") and AND
    # the result with 0xFF. A checksum may start at byte1 when the CRC sits in
    # byte0, so match any 'BYTE' reference, not just BYTE0. The XOR form wins
    # over the plain "and 0xFF" form: "XOR 0xFF" means sum then final XOR,
    # while a bare "and 0xFF" is a plain additive sum.
    if 'BYTE' in desc_u and 'XOR' in desc_u and '0XFF' in desc_u:
        return 'sum_xor'
    if 'BYTE' in desc_u and 'AND 0XFF' in desc_u:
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
    # Compact "byte1..7" range form first (the upper bound has no "byte" stem,
    # so the plain index regex would miss it and read "1" alone).
    range_hit = _BYTE_RANGE_RE.search(comment or '')
    if range_hit:
        return (int(range_hit.group(1)), int(range_hit.group(2)))
    indices = [int(n) for n in _BYTE_INDEX_RE.findall(comment or '')]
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
