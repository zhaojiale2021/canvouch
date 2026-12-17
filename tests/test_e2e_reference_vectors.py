"""Known-answer vectors from independent AUTOSAR E2E implementations.

P01/P02/P04/P05/P06/P07/P11 vectors and CRC check values were copied from
https://github.com/zariiii9003/autosar-e2e (MIT, Copyright (c) Artur
Drogunow), tests ``test_crc.py`` / ``test_p01.py`` / ``test_p02.py`` /
``test_p04.py`` / ``test_p05.py`` / ``test_p06.py`` / ``test_p07.py`` /
``test_p11.py``. That project is an independent C implementation of the
AUTOSAR E2E protocol, so these vectors pin our CRC presets and profile
layouts to a second implementation rather than to our own assumptions.

P08 and P22 vectors were copied from
https://github.com/handohun/autosar-e2e (MIT OR Apache-2.0, Copyright (c) DoHun
Han), the ``profile8`` / ``profile22`` unit tests.

Covered: Profile 1 BOTH/ALT/LOW/NIBBLE, Profile 2, 4, 5, 6, 7, 8,
Profile 11 BOTH/NIBBLE and Profile 22. Profile 11 defines only BOTH and
NIBBLE (ALT/LOW comments are classified as ``skip``); profile numbers that are
not implemented are also skipped so they are never verified against the wrong
layout.
"""

import pytest

from crc_checker.config import (
    RunConfig, apply_crc_config, parse_dataid_list,
)
from crc_checker.core.models import CanFrame, CRCRange
from crc_checker.crc.classify import build_crc_params_from_comment, classify_crc_algo
from crc_checker.crc.diagnostics import drop_list_profiles_without_list
from crc_checker.crc.engine import CRCEngine
from crc_checker.crc.presets import get_preset
from crc_checker.crc.profiles import load_profiles, profile_key_from_hint
from crc_checker.dbc.models import (
    ChannelProtectionMap, DBCProtectionMap, MessageProtection, SignalInfo,
)
from crc_checker.protect.checksum import CRCVerifier


# ---------------------------------------------------------------------------
# CRC preset check values (reference test_crc.py)
# ---------------------------------------------------------------------------

CRC_VECTORS = {
    # preset: (check("123456789"), [(input, expected), ...])
    "CRC8/SAE-J1850": (0x4B, [
        (b"\x00\x00\x00\x00", 0x59),
        (b"\xF2\x01\x83", 0x37),
        (b"\x0F\xAA\x00\x55", 0x79),
        (b"\x00\xFF\x55\x11", 0xB8),
        (b"\x33\x22\x55\xAA\xBB\xCC\xDD\xEE\xFF", 0xCB),
        (b"\x92\x6B\x55", 0x8C),
        (b"\xFF\xFF\xFF\xFF", 0x74),
    ]),
    "CRC8/H2F": (0xDF, [
        (b"\x00\x00\x00\x00", 0x12),
        (b"\xF2\x01\x83", 0xC2),
        (b"\x0F\xAA\x00\x55", 0xC6),
        (b"\x00\xFF\x55\x11", 0x77),
        (b"\x33\x22\x55\xAA\xBB\xCC\xDD\xEE\xFF", 0x11),
        (b"\x92\x6B\x55", 0x33),
        (b"\xFF\xFF\xFF\xFF", 0x6C),
    ]),
    "CRC16/CCITT": (0x29B1, [
        (b"\x00\x00\x00\x00", 0x84C0),
        (b"\xF2\x01\x83", 0xD374),
        (b"\x0F\xAA\x00\x55", 0x2023),
        (b"\x00\xFF\x55\x11", 0xB8F9),
        (b"\x33\x22\x55\xAA\xBB\xCC\xDD\xEE\xFF", 0xF53F),
        (b"\x92\x6B\x55", 0x0745),
        (b"\xFF\xFF\xFF\xFF", 0x1D0F),
    ]),
    "CRC16/ARC": (0xBB3D, [
        (b"\x00\x00\x00\x00", 0x0000),
        (b"\xF2\x01\x83", 0xC2E1),
        (b"\x0F\xAA\x00\x55", 0x0BE3),
        (b"\x00\xFF\x55\x11", 0x6CCF),
        (b"\x33\x22\x55\xAA\xBB\xCC\xDD\xEE\xFF", 0xAE98),
        (b"\x92\x6B\x55", 0xE24E),
        (b"\xFF\xFF\xFF\xFF", 0x9401),
    ]),
    "CRC32/ETHERNET": (0xCBF43926, [
        (b"\x00\x00\x00\x00", 0x2144DF1C),
        (b"\xF2\x01\x83", 0x24AB9D77),
        (b"\x0F\xAA\x00\x55", 0xB6C9B287),
        (b"\x00\xFF\x55\x11", 0x32A06212),
        (b"\x33\x22\x55\xAA\xBB\xCC\xDD\xEE\xFF", 0xB0AE863D),
        (b"\x92\x6B\x55", 0x9CDEA29B),
        (b"\xFF\xFF\xFF\xFF", 0xFFFFFFFF),
    ]),
    "CRC32/AUTOSAR": (0x1697D06A, [
        (b"\x00\x00\x00\x00", 0x6FB32240),
        (b"\xF2\x01\x83", 0x4F721A25),
        (b"\x0F\xAA\x00\x55", 0x20662DF8),
        (b"\x00\xFF\x55\x11", 0x9BD7996E),
        (b"\x33\x22\x55\xAA\xBB\xCC\xDD\xEE\xFF", 0xA65A343D),
        (b"\x92\x6B\x55", 0xEE688A78),
        (b"\xFF\xFF\xFF\xFF", 0xFFFFFFFF),
    ]),
    "CRC64/AUTOSAR": (0x995DC9BBDF1939FA, [
        (b"\x00\x00\x00\x00", 0xF4A586351E1B9F4B),
        (b"\xF2\x01\x83", 0x319C27668164F1C6),
        (b"\x0F\xAA\x00\x55", 0x54C5D0F7667C1575),
        (b"\x00\xFF\x55\x11", 0xA63822BE7E0704E6),
        (b"\x33\x22\x55\xAA\xBB\xCC\xDD\xEE\xFF", 0x701ECEB219A8E5D5),
        (b"\x92\x6B\x55", 0x5FAA96A9B59F3E4E),
        (b"\xFF\xFF\xFF\xFF", 0xFFFFFFFF00000000),
    ]),
}


@pytest.mark.parametrize("preset", sorted(CRC_VECTORS))
def test_crc_preset_matches_reference(preset):
    """Each preset reproduces the reference check value and byte vectors."""
    check, vectors = CRC_VECTORS[preset]
    engine = CRCEngine(get_preset(preset))
    assert engine.compute(b"123456789") == check
    for data, expected in vectors:
        assert engine.compute(data) == expected, (preset, data.hex())


# ---------------------------------------------------------------------------
# Profile protect/verify vectors (reference test_pXX.py)
# ---------------------------------------------------------------------------

P05_RANGE_ALL = {
    "p05": {"range": {"mode": "custom_range", "start_byte": 0, "end_byte": -1}},
}


def _verify(profile_key, data, *, dataid=None, dataid_list=None, start_bit=0,  # pylint: disable=too-many-arguments
            length=8, byte_order="little_endian", overrides=None, dlc=None):
    """Run the real verifier for one reference frame."""
    profiles = load_profiles(overrides or {})
    profile = profiles[profile_key]
    protection = MessageProtection(
        frame_id=0x100, frame_name="REF", dlc=dlc if dlc is not None else len(data))
    protection.checksum_signal = SignalInfo(
        name="REF_CRC", start_bit=start_bit, length=length, byte_order=byte_order)
    protection.crc_params = profile.to_params()
    # Mirrors a real run where the global range was applied before the
    # profile; a profile without an explicit range only owns the layout.
    protection.crc_range = profile.layout_range()
    protection.dataid = dataid
    protection.dataid_list = dataid_list
    protection.e2e_profile = profile.name
    frame = CanFrame(
        timestamp=0.0, arbitration_id=0x100,
        dlc=dlc if dlc is not None else len(data), data=bytes(data))
    return CRCVerifier().verify(frame, protection)


# short frame, counter 0 / incremented; P05 writes the CRC little-endian while
# the DBC signal is big-endian, hence the profile's byte swap.
P05_OUTCOMES = [
    ("1cca000000000000", 0x1234, 0, 0x1CCA),
    ("cf8d010000000000", 0x1234, 0, 0xCF8D),
    # long example (SOME/IP): E2E header starts at byte 8
    ("00000000000000002891000000000000", 0x1234, 64, 0x2891),
    ("0000000000000000fbd6010000000000", 0x1234, 64, 0xFBD6),
]

# Vendor P05 radar variant (BAIC B81VS radar buses, Jira IDC310BAICREQ-4694):
# CRC16-CCITT-FALSE big-endian in bytes 0..1, rolling counter in byte 2.
# CRC input: payload[3:64], then counter byte 2, then the 16-bit DataID
# high byte first. Captured frames (0x429, DataID 0x9240).
P05R_OUTCOMES = [
    ("a2b0450000000000000000000000000000000000000000000000000000000000"
     "0000000000000000000000080000000000080400200000004000800800800800",
     0x9240, 0xA2B0),
    ("fbe0460000000000000000000000000000000000000000000000000000000000"
     "0000000000000000000000080000000000080400200000004000800800800800",
     0x9240, 0xFBE0),
]

P01_OUTCOMES = [
    # Profile 1, DATAID_BOTH: DataID 0x0123 prepended low byte first.
    ("cc00000000000000", 0x0123, 0xCC),
    ("9101000000000000", 0x0123, 0x91),
]

P01A_OUTCOMES = [
    # DATAID_ALT: low byte on even counters (0), high byte on odd (1).
    ("ce00000000000000", 0x0123, 0xCE),
    ("0201000000000000", 0x0123, 0x02),
]

P01L_OUTCOMES = [
    # DATAID_LOW: low byte only.
    ("ce00000000000000", 0x0123, 0xCE),
    ("9301000000000000", 0x0123, 0x93),
]

P01N_OUTCOMES = [
    # DATAID_NIBBLE: low byte + zero high byte; high nibble in payload byte 1.
    ("2a10000000000000", 0x0123, 0, 0x2A),
    ("7711000000000000", 0x0123, 0, 0x77),
    # long example (SOME/IP): E2E header starts at byte 8
    ("00000000000000007d10000000000000", 0x0123, 64, 0x7D),
    ("00000000000000002011000000000000", 0x0123, 64, 0x20),
]

P07_OUTCOMES = [
    # CRC(8) | length(4) | counter(4) | DataID(4) | payload; explicit DataID.
    ("1fb2e737fcedbcd900000018000000000a0b0c0d00000000",
     0x0A0B0C0D, 0, 0x1FB2E737FCEDBCD9),
    ("7bde7268b8e9bc2700000018000000010a0b0c0d00000000",
     0x0A0B0C0D, 0, 0x7BDE7268B8E9BC27),
    # long example (SOME/IP): E2E header starts at byte 8
    ("000000000000000017f7c817323865a800000020000000000a0b0c0d00000000",
     0x0A0B0C0D, 64, 0x17F7C817323865A8),
    ("0000000000000000739b5d48763c655600000020000000010a0b0c0d00000000",
     0x0A0B0C0D, 64, 0x739B5D48763C6556),
]

P08_OUTCOMES = [
    # CRC(4) | length(4) | counter(4) | DataID(4) | payload; explicit DataID.
    ("41494e5200000014000000000a0b0c0d00000000",
     0x0A0B0C0D, 0, 0x41494E52),
    # long example (SOME/IP): E2E header starts at byte 8
    ("0000000000000000e891e5a80000001c000000000a0b0c0d00000000",
     0x0A0B0C0D, 64, 0xE891E5A8),
]

P22_OUTCOMES = [
    # P22 shares the P02 CRC input, but supports a non-zero E2E offset.
    ("1b01000000000000", 0, 0x1B),
    ("9802000000000000", 0, 0x98),
    ("00000000000000001401000000000000", 64, 0x14),
]

P04_OUTCOMES = [
    # length(2) | counter(2) | DataID(4) | CRC(4) | payload
    ("001000000a0b0c0d862b055600000000", 0x0A0B0C0D, 64, 0x862B0556),
    ("001000010a0b0c0da58e680700000000", 0x0A0B0C0D, 64, 0xA58E6807),
    # long example (SOME/IP): E2E header starts at byte 8
    ("0000000000000000001800000a0b0c0d69d7502e00000000",
     0x0A0B0C0D, 128, 0x69D7502E),
    ("0000000000000000001800010a0b0c0d4a723d7f00000000",
     0x0A0B0C0D, 128, 0x4A723D7F),
]

P06_OUTCOMES = [
    # CRC(2) | length(2) | counter(1) | payload, DataID appended high byte first
    ("b155000800000000", 0x1234, 0, 0xB155),
    ("f4f5000801000000", 0x1234, 0, 0xF4F5),
    # long example (SOME/IP): E2E header starts at byte 8
    ("00000000000000004eb7001000000000", 0x1234, 64, 0x4EB7),
    ("00000000000000000b17001001000000", 0x1234, 64, 0x0B17),
]

P11_OUTCOMES = [
    # Profile 11, DATAID_BOTH is byte-compatible with Profile 1.
    ("cc00000000000000", 0x0123, 0xCC),
    ("9101000000000000", 0x0123, 0x91),
]

P11N_OUTCOMES = [
    # DATAID_NIBBLE: CRC input is [DataID low, 0x00] + payload; the high nibble
    # (0x1) travels in byte 1 / the header byte.
    ("2a10000000000000", 0x0123, 0, 0x2A),
    ("7711000000000000", 0x0123, 0, 0x77),
    # long example (SOME/IP): E2E header starts at byte 8 — counter and DataID
    # nibble are both in byte 9.
    ("00000000000000007d10000000000000", 0x0123, 64, 0x7D),
    ("00000000000000002011000000000000", 0x0123, 64, 0x20),
]

P02_OUTCOMES = [
    # CRC(1) | counter low nibble + payload; DataIDList[counter] appended.
    ("4501000000000000", bytes(16), 0x45),
    ("bc02020304050607", bytes(range(16)), 0xBC),
    ("6101020304050607", bytes(range(16)), 0x61),
]

P02_SEQUENCE = [
    # (counter, expected CRC) with DataIDList = 1..16, frame otherwise zero.
    (1, 0x1B), (2, 0x98), (3, 0x31), (4, 0x0D), (5, 0x18), (6, 0x9B),
    (7, 0x65), (8, 0x08), (9, 0x1D), (10, 0x9E), (11, 0x37), (12, 0x0B),
    (13, 0x1E), (14, 0x9D), (15, 0xCD), (0, 0x0E),
]


@pytest.mark.parametrize("frame_hex,dataid,expected", P05R_OUTCOMES)
def test_profile5_radar_variant_captured_vectors(frame_hex, dataid, expected):
    """Profile 5 radar variant: payload 3..63, counter byte 2 as trailer,
    DataID high byte first, no byte swap."""
    data = bytes.fromhex(frame_hex)
    assert len(data) == 64
    verdict = _verify(
        "p05r", data, dataid=dataid, start_bit=0, length=16,
        byte_order="big_endian", dlc=64)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,start_bit,expected", P05_OUTCOMES)
def test_profile5_reference_vectors(frame_hex, dataid, start_bit, expected):
    """Profile 5: CRC16/CCITT, DataID appended, CRC little-endian + swap."""
    overrides = P05_RANGE_ALL if len(bytes.fromhex(frame_hex)) > 8 else None
    verdict = _verify(
        "p05", bytes.fromhex(frame_hex), dataid=dataid, start_bit=start_bit,
        length=16, byte_order="big_endian", overrides=overrides)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,expected", P01_OUTCOMES)
def test_profile1_reference_vectors(frame_hex, dataid, expected):
    """Profile 1 DATAID_BOTH: CRC8/SAE-J1850-ZERO with prepended DataID."""
    verdict = _verify("p01", bytes.fromhex(frame_hex), dataid=dataid)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,expected", P01A_OUTCOMES)
def test_profile1_alt_reference_vectors(frame_hex, dataid, expected):
    """Profile 1 DATAID_ALT picks low/high DataID byte by counter parity."""
    verdict = _verify("p01a", bytes.fromhex(frame_hex), dataid=dataid)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,expected", P01L_OUTCOMES)
def test_profile1_low_reference_vectors(frame_hex, dataid, expected):
    """Profile 1 DATAID_LOW prepends only the DataID low byte."""
    verdict = _verify("p01l", bytes.fromhex(frame_hex), dataid=dataid)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,start_bit,expected", P01N_OUTCOMES)
def test_profile1_nibble_reference_vectors(frame_hex, dataid, start_bit, expected):
    """Profile 1 DATAID_NIBBLE matches the P11 nibble CRC input."""
    verdict = _verify(
        "p01n", bytes.fromhex(frame_hex), dataid=dataid, start_bit=start_bit)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,start_bit,expected", P07_OUTCOMES)
def test_profile7_reference_vectors(frame_hex, dataid, start_bit, expected):
    """Profile 7: CRC64/AUTOSAR over the header, explicit 32-bit DataID."""
    verdict = _verify(
        "p07", bytes.fromhex(frame_hex), dataid=dataid, start_bit=start_bit,
        length=64, byte_order="big_endian")
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,start_bit,expected", P08_OUTCOMES)
def test_profile8_reference_vectors(frame_hex, dataid, start_bit, expected):
    """Profile 8: CRC32/AUTOSAR over the 4/4/4/4 header, explicit DataID."""
    verdict = _verify(
        "p08", bytes.fromhex(frame_hex), dataid=dataid, start_bit=start_bit,
        length=32, byte_order="big_endian")
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,start_bit,expected", P22_OUTCOMES)
def test_profile22_reference_vectors(frame_hex, start_bit, expected):
    """Profile 22: CRC8/H2F + DataIDList[counter], like P02 but offset-aware."""
    verdict = _verify(
        "p22", bytes.fromhex(frame_hex), dataid_list=bytes(range(1, 17)),
        start_bit=start_bit)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,start_bit,expected", P04_OUTCOMES)
def test_profile4_reference_vectors(frame_hex, dataid, start_bit, expected):
    """Profile 4: CRC32/AUTOSAR over the full header, explicit DataID."""
    verdict = _verify(
        "p04", bytes.fromhex(frame_hex), dataid=dataid, start_bit=start_bit,
        length=32, byte_order="big_endian")
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,start_bit,expected", P06_OUTCOMES)
def test_profile6_reference_vectors(frame_hex, dataid, start_bit, expected):
    """Profile 6: CRC16/CCITT from the length field, DataID appended hi/lo."""
    verdict = _verify(
        "p06", bytes.fromhex(frame_hex), dataid=dataid, start_bit=start_bit,
        length=16, byte_order="big_endian")
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,expected", P11_OUTCOMES)
def test_profile11_reference_vectors(frame_hex, dataid, expected):
    """Profile 11 DATAID_BOTH: same CRC bytes as Profile 1."""
    verdict = _verify("p11", bytes.fromhex(frame_hex), dataid=dataid)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid,start_bit,expected", P11N_OUTCOMES)
def test_profile11_nibble_reference_vectors(frame_hex, dataid, start_bit, expected):
    """Profile 11 DATAID_NIBBLE: low DataID byte + zero high byte in the CRC."""
    verdict = _verify(
        "p11n", bytes.fromhex(frame_hex), dataid=dataid, start_bit=start_bit)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("frame_hex,dataid_list,expected", P02_OUTCOMES)
def test_profile2_reference_vectors(frame_hex, dataid_list, expected):
    """Profile 2: CRC8/H2F over counter+payload, DataIDList[counter] appended."""
    verdict = _verify(
        "p02", bytes.fromhex(frame_hex), dataid_list=dataid_list)
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


@pytest.mark.parametrize("counter,expected", P02_SEQUENCE)
def test_profile2_list_index_follows_counter(counter, expected):
    """The DataIDList entry is selected by the counter low nibble (0..15)."""
    frame = bytes([expected, counter, 0, 0, 0, 0, 0, 0])
    verdict = _verify("p02", frame, dataid_list=bytes(range(1, 17)))
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == expected


def test_profile2_wrong_list_entry_fails():
    """A different list entry must change the expected CRC."""
    frame = bytes.fromhex("bc02020304050607")
    good = _verify("p02", frame, dataid_list=bytes(range(16)))
    bad = _verify("p02", frame, dataid_list=bytes(range(1, 17)))
    assert good.is_pass
    assert not bad.is_pass
    assert good.expected_value != bad.expected_value


def test_profile4_does_not_inject_an_implicit_dataid():
    """Profile 4 transmits the DataID; the CRC input is unchanged.

    A mismatching configured DataID does not change the CRC value, but the
    header-field check reports DataIdError.
    """
    frame = bytes.fromhex("001000000a0b0c0d862b055600000000")
    good = _verify("p04", frame, dataid=0x0A0B0C0D, start_bit=64, length=32,
                   byte_order="big_endian")
    wrong_dataid = _verify("p04", frame, dataid=0xDEADBEEF, start_bit=64,
                           length=32, byte_order="big_endian")
    assert good.expected_value == wrong_dataid.expected_value == 0x862B0556
    assert good.is_pass
    assert not wrong_dataid.is_pass
    assert wrong_dataid.e2e_status == "DataIdError"


def test_reference_corruption_is_reported():
    """A counter change without a CRC update must fail, not be skipped."""
    verdict = _verify(
        "p04", bytes.fromhex("001000010a0b0c0d862b055600000000"),
        dataid=0x0A0B0C0D, start_bit=64, length=32, byte_order="big_endian")
    assert not verdict.is_pass
    assert "CRC mismatch" in verdict.detail


# ---------------------------------------------------------------------------
# Comment classification for the new profiles
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("comment,expected", [
    ("E2E Profile 4 CRC", "p04"),
    ("E2E Profile 6 CRC", "p06"),
    ("E2E Profile 7 CRC", "p07"),
    ("E2E Profile 8 CRC", "p08"),
    ("E2E Profile 22 CRC", "p22"),
    ("E2E Profile 11 CRC", "p11"),
    ("E2E Profile 11 NIBBLE CRC", "p11n"),
    ("E2E Profile 1A CRC", "p01"),
    ("E2E Profile 1A ALT CRC", "p01a"),
    ("E2E Profile 1A LOW CRC", "p01l"),
    ("E2E Profile 1A NIBBLE CRC", "p01n"),
    ("E2E Profile 5 CRC", "p05"),
    ("E2E Profile 2 CRC", "p02"),
    # Profile 11 defines only BOTH and NIBBLE.
    ("E2E Profile 11 ALT CRC", "skip"),
    ("E2E Profile 11 LOW CRC", "skip"),
    # Unknown profile numbers are skipped, never verified as generic CRC8.
    ("E2E Profile 9 CRC", "skip"),
])
def test_profile_comment_classification(comment, expected):
    """Profile comments map to their profile key or to 'skip'."""
    assert classify_crc_algo(comment) == expected
    if expected.startswith("p") and expected != "p01":
        # Profile 1A keeps its legacy preset here (the caller also parses the
        # DataID from the comment); the other profiles are applied by the map.
        assert build_crc_params_from_comment(comment) is None


def _comment_prot(comment, length):
    prot = MessageProtection(frame_id=0x200, frame_name="REF_2", dlc=8)
    prot.pair_suffix = "REF_2"
    prot.checksum_signal = SignalInfo(name="REF_2_CRC", start_bit=0, length=length)
    prot.checksum_comment = comment
    return prot


def test_auto_classify_applies_p04_layout():
    """A Profile 4 comment applies CRC32 + explicit-DataID layout."""
    pm = DBCProtectionMap()
    prot = _comment_prot("E2E Profile 4 CRC", 32)
    pm.messages = {0x200: [prot]}
    pm.apply_comment_classification(None)
    assert prot.crc_params.name == "CRC32/AUTOSAR"
    assert prot.e2e_profile == "Profile 4"
    assert prot.crc_range.dataid_in_crc is False
    assert (prot.crc_range.mode, prot.crc_range.start_byte) == ("custom_range", 0)


@pytest.mark.parametrize("comment,preset,profile_name", [
    ("E2E Profile 6 CRC", "CRC16/CCITT (E2E Profile 5/6)", "Profile 6"),
    ("E2E Profile 11 CRC", "CRC8/SAE-J1850-ZERO", "Profile 11"),
])
def test_auto_classify_applies_new_profile_layout(comment, preset, profile_name):
    """Profile 6/11 comments apply their CRC preset and DataID layout."""
    pm = DBCProtectionMap()
    prot = _comment_prot(comment, 16 if "6" in comment else 8)
    pm.messages = {0x200: [prot]}
    pm.apply_comment_classification(None)
    assert prot.crc_params.name == preset
    assert prot.e2e_profile == profile_name


def test_auto_classify_applies_p07_layout():
    """A Profile 7 comment applies CRC64 + explicit-DataID layout."""
    pm = DBCProtectionMap()
    prot = _comment_prot("E2E Profile 7 CRC", 64)
    pm.messages = {0x200: [prot]}
    pm.apply_comment_classification(None)
    assert prot.crc_params.name == "CRC64/AUTOSAR"
    assert prot.e2e_profile == "Profile 7"
    assert prot.crc_range.dataid_in_crc is False


def test_auto_classify_applies_p08_layout():
    """A Profile 8 comment applies CRC32 + explicit-DataID layout."""
    pm = DBCProtectionMap()
    prot = _comment_prot("E2E Profile 8 CRC", 32)
    pm.messages = {0x200: [prot]}
    pm.apply_comment_classification(None)
    assert prot.crc_params.name == "CRC32/AUTOSAR"
    assert prot.e2e_profile == "Profile 8"
    assert prot.crc_range.dataid_in_crc is False


@pytest.mark.parametrize("comment,profile_name,mode", [
    ("E2E Profile 1A ALT CRC", "Profile 1 (ALT)", "alt"),
    ("E2E Profile 1A LOW CRC", "Profile 1 (LOW)", "low"),
    ("E2E Profile 1A NIBBLE CRC", "Profile 1 (nibble)", "nibble"),
])
def test_auto_classify_applies_p01_modes(comment, profile_name, mode):
    """Profile 1 DataID-mode comments apply their variant layout."""
    pm = DBCProtectionMap()
    prot = _comment_prot(comment, 8)
    pm.messages = {0x200: [prot]}
    pm.apply_comment_classification(None)
    assert prot.e2e_profile == profile_name
    assert prot.crc_range.dataid_mode == mode


def test_unsupported_profile_comment_drops_checksum():
    """An unimplemented profile is skipped, not verified against CRC8."""
    pm = DBCProtectionMap()
    prot = _comment_prot("E2E Profile 9 CRC", 16)
    pm.messages = {0x200: [prot]}
    assert pm.apply_comment_classification(None) == 1
    assert prot.checksum_signal is None
    assert prot.crc_params is None


# ---------------------------------------------------------------------------
# Profile 2 DataIDList configuration
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value", [
    list(range(16)),
    [f"0x{i:02X}" for i in range(16)],
    "000102030405060708090a0b0c0d0e0f",
    "00 01 02 03 04 05 06 07 08 09 0a 0b 0c 0d 0e 0f",
    bytes(range(16)),
])
def test_parse_dataid_list_accepts_common_forms(value):
    """Lists, hex strings and bytes all normalize to 16 bytes."""
    assert parse_dataid_list(value) == bytes(range(16))


@pytest.mark.parametrize("value", [
    list(range(15)),
    list(range(17)),
    "0001",
    [0] * 15 + [256],
    [0] * 15 + [-1],
    [0] * 15 + [True],
    object(),
])
def test_parse_dataid_list_rejects_bad_values(value):
    """Wrong length, out-of-range or non-numeric entries fail loudly."""
    with pytest.raises(ValueError):
        parse_dataid_list(value)


def test_profile11_nibble_hint_and_comment():
    """DataID hints and DBC comments can select DATAID_NIBBLE."""
    assert profile_key_from_hint("Profile 11 NIBBLE") == "p11n"
    assert profile_key_from_hint("Profile 11") == "p11"
    assert profile_key_from_hint("Profile 1A ALT") == "p01a"
    assert profile_key_from_hint("Profile 1A LOW") == "p01l"
    assert profile_key_from_hint("Profile 1A NIBBLE") == "p01n"
    pm = DBCProtectionMap()
    prot = _comment_prot("E2E Profile 11 NIBBLE CRC", 8)
    pm.messages = {0x200: [prot]}
    pm.apply_comment_classification(None)
    assert prot.e2e_profile == "Profile 11 (nibble)"
    assert prot.crc_range.dataid_mode == "nibble"


def _p02_group(comment="E2E Profile 2 CRC"):
    prot = MessageProtection(frame_id=0x700, frame_name="P02", dlc=8)
    prot.pair_suffix = "P02"
    prot.checksum_signal = SignalInfo(name="P02_CRC", start_bit=0, length=8)
    prot.checksum_comment = comment
    return prot


def test_config_assigns_p02_list_and_verifies():
    """crc.dataid_lists feeds the per-message list and selects by counter."""
    prot = _p02_group()
    pm = DBCProtectionMap()
    pm.messages = {0x700: [prot]}
    cfg = RunConfig(
        crc_auto_classify=True,
        crc_dataid_lists={"0x700": list(range(16))},
    )
    counts = apply_crc_config(cfg, pm)
    assert counts["dataid_lists"] == 1
    assert counts["dataid_list_dropped"] == 0
    assert prot.e2e_profile == "Profile 2"
    assert prot.dataid_list == bytes(range(16))

    frame = CanFrame(
        timestamp=0.0, arbitration_id=0x700, dlc=8,
        data=bytes.fromhex("bc02020304050607"))
    verdict = CRCVerifier().verify(frame, prot)
    assert verdict.is_pass, verdict.detail


def test_config_drops_p02_without_list():
    """A P02 comment without a DataIDList is dropped, never falsely verified."""
    prot = _p02_group()
    pm = DBCProtectionMap()
    pm.messages = {0x700: [prot]}
    cfg = RunConfig(crc_auto_classify=True)
    counts = apply_crc_config(cfg, pm)
    assert counts["dataid_list_dropped"] == 1
    assert prot.checksum_signal is None
    assert any("crc.dataid_lists" in warning for warning in cfg.warnings)


def test_config_drops_p22_without_list():
    """Profile 22 also requires a DataIDList and is dropped without one."""
    prot = MessageProtection(frame_id=0x710, frame_name="P22", dlc=8)
    prot.pair_suffix = "P22"
    prot.checksum_signal = SignalInfo(name="P22_CRC", start_bit=0, length=8)
    prot.checksum_comment = "E2E Profile 22 CRC"
    pm = DBCProtectionMap()
    pm.messages = {0x710: [prot]}
    cfg = RunConfig(crc_auto_classify=True)
    counts = apply_crc_config(cfg, pm)
    assert counts["dataid_list_dropped"] == 1
    assert prot.checksum_signal is None
    assert any("crc.dataid_lists" in warning for warning in cfg.warnings)


def test_config_assigns_p22_list_and_verifies():
    """Profile 22 uses the same DataIDList config as Profile 2."""
    prot = MessageProtection(frame_id=0x710, frame_name="P22", dlc=8)
    prot.pair_suffix = "P22"
    prot.checksum_signal = SignalInfo(name="P22_CRC", start_bit=0, length=8)
    prot.checksum_comment = "E2E Profile 22 CRC"
    pm = DBCProtectionMap()
    pm.messages = {0x710: [prot]}
    cfg = RunConfig(
        crc_auto_classify=True,
        crc_dataid_lists={"P22": list(range(1, 17))},
    )
    counts = apply_crc_config(cfg, pm)
    assert counts["dataid_lists"] == 1
    assert counts["dataid_list_dropped"] == 0
    assert prot.e2e_profile == "Profile 22"
    assert prot.dataid_list == bytes(range(1, 17))

    frame = CanFrame(
        timestamp=0.0, arbitration_id=0x710, dlc=8,
        data=bytes.fromhex("1b01000000000000"))
    verdict = CRCVerifier().verify(frame, prot)
    assert verdict.is_pass, verdict.detail


def test_profile_reclassification_clears_inferred_counter_limit():
    """A P01 width guess (0..14) must not cap the P22 4-bit counter."""
    prot = MessageProtection(frame_id=0x720, frame_name="P22B", dlc=8)
    prot.pair_suffix = "P22B"
    prot.checksum_signal = SignalInfo(name="P22B_CRC", start_bit=0, length=8)
    prot.rolling_counter_signal = SignalInfo(
        name="P22B_Counter", start_bit=11, length=4, byte_order="big_endian")
    prot.checksum_comment = "E2E Profile 22 CRC"
    pm = DBCProtectionMap()
    pm.messages = {0x720: [prot]}
    pm.apply_profiles(load_profiles({}), select_by_width=True)
    assert prot.e2e_profile == "Profile 1"
    assert prot.rc_max_valid == 14
    pm.apply_comment_classification(None)
    assert prot.e2e_profile == "Profile 22"
    assert prot.rc_max_valid is None


# ---------------------------------------------------------------------------
# Review regressions
# ---------------------------------------------------------------------------

def test_dataid_list_only_reaches_list_profiles():
    """A message mixing P05 and P02 must not hand the list to the P05 group."""
    p05 = MessageProtection(frame_id=0x1AE, frame_name="Mix", dlc=64)
    p05.pair_suffix = "Mix_1"
    p05.checksum_signal = SignalInfo(name="Mix_CRC_1", start_bit=0, length=16)
    p05.e2e_profile = "Profile 5"
    p02 = MessageProtection(frame_id=0x1AE, frame_name="Mix", dlc=64)
    p02.pair_suffix = "Mix_2"
    p02.checksum_signal = SignalInfo(name="Mix_CRC_2", start_bit=16, length=8)
    p02.e2e_profile = "Profile 2"
    pm = DBCProtectionMap()
    pm.messages = {0x1AE: [p05, p02]}

    assert pm.apply_dataid_lists({"Mix": bytes(range(16))}) == 1
    assert p05.dataid_list is None
    assert p02.dataid_list == bytes(range(16))


def test_diagnostics_visit_every_channel():
    """P02/P22 checksums on a non-first channel are still dropped/warned."""
    ch0 = DBCProtectionMap()
    ch0.messages = {0x700: [_p02_group()]}
    ch1 = DBCProtectionMap()
    ch1.messages = {0x700: [_p02_group()]}
    for pmap in (ch0, ch1):
        pmap.messages[0x700][0].e2e_profile = "Profile 2"
    pm = ChannelProtectionMap()
    pm.set_channel(0, ch0)
    pm.set_channel(1, ch1)

    warnings: list[str] = []
    assert drop_list_profiles_without_list(warnings, pm) == 2
    assert len(warnings) == 2
    assert all(prot.checksum_signal is None
               for pmap in (ch0, ch1)
               for prot in pmap.messages[0x700])


def test_p11_comment_dataid_is_used():
    """Profile 11 comments support the same DataID:0x.. annotation as P01."""
    pm = DBCProtectionMap()
    prot = _comment_prot("E2E Profile 11 CRC DataID:0x0123", 8)
    pm.messages = {0x200: [prot]}
    pm.apply_comment_classification(None)
    assert prot.dataid == 0x0123
    assert prot.dataid_source == "DBC comment"

    frame = CanFrame(
        timestamp=0.0, arbitration_id=0x200, dlc=8,
        data=bytes.fromhex("cc00000000000000"))
    verdict = CRCVerifier().verify(frame, prot)
    assert verdict.is_pass, verdict.detail


def test_p01_alt_keeps_the_configured_range():
    """A mode profile inherits the global range instead of forcing exclude_crc."""
    pm = DBCProtectionMap()
    prot = _comment_prot("E2E Profile 1A ALT CRC", 8)
    pm.messages = {0x200: [prot]}
    fallback = CRCRange(mode="custom_range", start_byte=0, end_byte=13)
    pm.apply_comment_classification(None, fallback_range=fallback)
    assert prot.crc_range.mode == "custom_range"
    assert (prot.crc_range.start_byte, prot.crc_range.end_byte) == (0, 13)
    assert prot.crc_range.dataid_mode == "alt"


def test_alt_dataid_mode_is_a_valid_override():
    """The built-in p01a mode can be repeated in crc.profiles."""
    profiles = load_profiles({"p01a": {"dataid_mode": "alt"}})
    assert profiles["p01a"].dataid_mode == "alt"
