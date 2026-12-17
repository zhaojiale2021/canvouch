"""Captured-frame vectors for vendor checksums (WCBS ESP3/ESP4, EPS_SAS).

Covers the 2026-12 BAIC B81VS special algorithms:
* 0x640 WCBS_ESP_3: CRC8/H2F over Byte0..Byte4 (ascending), checksum Byte5.
* 0x650 WCBS_ESP_4: CRC8/H2F over Byte7..Byte3 (descending), checksum Byte2.
* 0x180 EPS_SAS: XOR(B1..B4) folded high/low nibble XOR counter nibble.
"""

from crc_checker.core.models import CanFrame, CRCRange
from crc_checker.crc.presets import get_preset
from crc_checker.dbc.models import DBCProtectionMap, MessageProtection, SignalInfo
from crc_checker.protect.checksum import CRCVerifier


def _verify(frame_id, data, cs_start, cs_length, crc_range, preset):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    """Run the real verifier on one captured frame."""
    prot = MessageProtection(frame_id=frame_id, frame_name="SPECIAL", dlc=8)
    prot.checksum_signal = SignalInfo(
        name="Special_CRC", start_bit=cs_start, length=cs_length,
        byte_order="big_endian")
    prot.crc_params = get_preset(preset)
    prot.crc_range = crc_range
    frame = CanFrame(timestamp=0.0, arbitration_id=frame_id, dlc=8, data=data)
    return CRCVerifier().verify(frame, prot)


def test_wcbs_esp3_captured_frame():
    """WCBS_ESP_3 (0x640): CRC8/H2F over bytes 0..4 ascending."""
    data = bytes.fromhex("000000006f420000")
    verdict = _verify(
        0x640, data, 40, 8,
        CRCRange(mode="custom_range", start_byte=0, end_byte=5),
        "CRC8/H2F")
    assert verdict.is_pass, verdict.detail
    assert verdict.actual_value == 0x42


def test_wcbs_esp4_descending_range_captured_frame():
    """WCBS_ESP_4 (0x650): CRC8/H2F over bytes 7..3 descending."""
    data = bytes.fromhex("00006d6e00000000")
    crc_range = CRCRange(mode="custom_range", start_byte=3, end_byte=8,
                         reverse_range=True)
    verdict = _verify(0x650, data, 16, 8, crc_range, "CRC8/H2F")
    assert verdict.is_pass, verdict.detail
    assert verdict.actual_value == 0x6D
    # Ascending order (without reverse_range) must not match this frame.
    ascending = CRCRange(mode="custom_range", start_byte=3, end_byte=8)
    assert not _verify(0x650, data, 16, 8, ascending, "CRC8/H2F").is_pass


def test_eps_sas_nibble_checksum_captured_frame():
    """EPS_SAS (0x180): folded nibble XOR of B1..B4 plus counter nibble."""
    data = bytes.fromhex("ed03001e78000000")
    crc_range = CRCRange(mode="custom_range", start_byte=1, end_byte=5,
                         trailer_byte=0, trailer_mask=0x0F)
    verdict = _verify(0x180, data, 0, 4, crc_range, "XOR8/NIBBLE")
    assert verdict.is_pass, verdict.detail
    assert verdict.expected_value == 0xE == verdict.actual_value


def test_explicit_override_revives_comment_dropped_checksum():
    """crc.overrides can verify a checksum the comment classifier dropped."""
    pm = DBCProtectionMap()
    prot = MessageProtection(frame_id=0x640, frame_name="WCBS_ESP_3", dlc=8)
    prot.checksum_signal = SignalInfo(
        name="WCBS_ESP3_Checksum", start_bit=40, length=8,
        byte_order="big_endian")
    prot.checksum_comment = "CRC8，算法另附文件"
    pm.messages = {0x640: [prot]}
    pm.apply_comment_classification(None)
    assert prot.checksum_signal is None
    assert prot.unavailable_checksum_signal is not None

    pm.apply_crc_overrides({"0x640": "CRC8/H2F"})
    pm.apply_range_overrides({"0x640": {
        "mode": "custom_range", "start_byte": 0, "end_byte": 5}})
    assert prot.checksum_signal is not None
    assert prot.crc_params.name == "CRC8/H2F"
    assert prot.crc_range.mode == "custom_range"
