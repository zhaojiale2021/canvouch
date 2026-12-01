"""E2E status model, counter delta tolerance and header-field checks."""

from dataclasses import replace

import pytest

from crc_checker.config import RunConfig, apply_crc_config
from crc_checker.core.models import CanFrame, CRCRange
from crc_checker.crc.engine import CRCEngine
from crc_checker.crc.profiles import load_profiles
from crc_checker.dbc.models import DBCProtectionMap, MessageProtection, SignalInfo
from crc_checker.protect.checksum import CRCVerifier
from crc_checker.protect.rolling_counter import RollingCounterVerifier
from crc_checker.report.serializer import report_to_dict
from crc_checker.verify.models import VerifyReport, VerifyVerdict


# ---------------------------------------------------------------------------
# Rolling counter E2E status
# ---------------------------------------------------------------------------

def _rc_protection(*, length=4, start_bit=8, max_valid=None, max_delta=None):
    prot = MessageProtection(frame_id=0x300, frame_name="RC", dlc=16)
    prot.rolling_counter_signal = SignalInfo(
        name="RC_Counter", start_bit=start_bit, length=length,
        byte_order="big_endian")
    prot.rc_max_valid = max_valid
    prot.rc_max_delta = max_delta
    return prot


def _rc_frame(value, *, length=4, start_bit=8, timestamp=0.0):
    data = bytearray(16)
    byte = start_bit // 8
    if length == 4:
        data[byte] = (value & 0x0F) << 4   # high nibble at start_bit=8
    else:
        data[byte:byte + length // 8] = value.to_bytes(length // 8, "big")
    return CanFrame(timestamp=timestamp, arbitration_id=0x300, dlc=16,
                    data=bytes(data))


def _run_rc(values, protection):
    verifier = RollingCounterVerifier()
    verdicts = []
    for index, value in enumerate(values):
        frame = _rc_frame(
            value,
            length=protection.rolling_counter_signal.length,
            start_bit=protection.rolling_counter_signal.start_bit,
            timestamp=float(index))
        result = verifier.verify(frame, protection)
        if result is None:
            continue
        verdicts.extend(result if isinstance(result, list) else [result])
    verdicts.extend(verifier.flush())
    return verdicts


def _statuses(verdicts):
    return [(v.actual_value, v.is_pass, v.e2e_status) for v in verdicts]


def test_counter_statuses_strict_default():
    """Default max_delta=1 keeps the historical strict verdicts."""
    verdicts = _run_rc([0, 1, 1, 3], _rc_protection())
    assert _statuses(verdicts) == [
        (0, True, "Ok"),
        (1, True, "Ok"),
        (1, False, "Repeated"),
        (3, False, "WrongSequence"),
    ]


def test_counter_ok_some_lost_with_max_delta():
    """A small gap within max_delta is accepted and reported as OkSomeLost."""
    verdicts = _run_rc([0, 1, 3], _rc_protection(max_delta=2))
    assert _statuses(verdicts) == [
        (0, True, "Ok"),
        (1, True, "Ok"),
        (3, True, "OkSomeLost"),
    ]
    assert verdicts[-1].detail.startswith("LOST:")


def test_counter_invalid_value():
    """A 4-bit counter value 15 is invalid when max_valid=14."""
    verdicts = _run_rc([15], _rc_protection(max_valid=14))
    assert _statuses(verdicts) == [(15, False, "Invalid")]


def test_counter_wrap_32bit():
    """A 32-bit counter wraps FFFFFFFF -> 0 without a false WrongSequence."""
    prot = _rc_protection(length=32, start_bit=64)
    verdicts = _run_rc([0xFFFFFFFE, 0xFFFFFFFF, 0], prot)
    assert _statuses(verdicts) == [
        (0xFFFFFFFE, True, "Ok"),
        (0xFFFFFFFF, True, "Ok"),
        (0, True, "Ok"),
    ]


def test_counter_32bit_gap_uses_max_delta():
    """A two-step jump on a 32-bit counter is OkSomeLost only with max_delta=2."""
    prot = _rc_protection(length=32, start_bit=64, max_delta=2)
    verdicts = _run_rc([0xFFFFFFFE, 0], prot)
    assert _statuses(verdicts)[-1] == (0, True, "OkSomeLost")

    strict = _run_rc([0xFFFFFFFE, 0], _rc_protection(length=32, start_bit=64))
    assert _statuses(strict)[-1] == (0, False, "WrongSequence")


def test_config_applies_global_max_delta_but_profile_wins():
    """rc.max_delta fills unset groups; a profile override is preserved."""
    profile_group = MessageProtection(
        frame_id=0x100, frame_name="P", dlc=8,
        checksum_signal=SignalInfo(name="P_CRC", start_bit=0, length=8),
        rolling_counter_signal=SignalInfo(
            name="P_Counter", start_bit=8, length=4))
    plain_group = MessageProtection(
        frame_id=0x200, frame_name="Q", dlc=8,
        rolling_counter_signal=SignalInfo(
            name="Q_Counter", start_bit=8, length=4))
    pm = DBCProtectionMap()
    pm.messages = {0x100: [profile_group], 0x200: [plain_group]}

    profiles = load_profiles({"p01": {"max_delta_counter": 2}})
    pm.apply_profiles(profiles, select_by_width=True)
    apply_crc_config(
        RunConfig(crc_profiles={"p01": {"max_delta_counter": 2}},
                  rc_max_delta=5),
        pm)
    assert profile_group.rc_max_delta == 2
    assert plain_group.rc_max_delta == 5


# ---------------------------------------------------------------------------
# CRC header-field checks
# ---------------------------------------------------------------------------

def _protection(profile_key, *, start_bit, signal_length, dataid=None):
    profile = load_profiles({})[profile_key]
    prot = MessageProtection(frame_id=0x400, frame_name="F", dlc=0)
    prot.checksum_signal = SignalInfo(
        name="F_CRC", start_bit=start_bit, length=signal_length,
        byte_order="big_endian")
    prot.crc_params = profile.to_params()
    prot.crc_range = profile.layout_range()
    prot.dataid = dataid
    prot.e2e_profile = profile.name
    return prot


def _resign(profile_key, data, *, start_bit, signal_length, dataid=None):
    """Recompute the CRC over a (possibly edited) frame and return protection."""
    prot = _protection(profile_key, start_bit=start_bit,
                       signal_length=signal_length, dataid=dataid)
    crc_range = prot.crc_range
    if dataid is not None:
        crc_range = replace(crc_range, dataid=dataid)
    frame = CanFrame(timestamp=0.0, arbitration_id=0x400, dlc=len(data),
                     data=bytes(data))
    value = CRCEngine(prot.crc_params).compute_for_frame(
        frame, crc_range, start_bit, signal_length, "big_endian")
    width = (prot.crc_params.width + 7) // 8
    start = start_bit // 8
    data[start:start + width] = value.to_bytes(width, "big")
    prot.dlc = len(data)
    return prot, bytes(data)


def _verify(prot, data):
    frame = CanFrame(timestamp=0.0, arbitration_id=prot.frame_id,
                     dlc=len(data), data=data)
    return CRCVerifier().verify(frame, prot)


def test_p04_length_field_error():
    """A CRC-correct frame with a wrong declared length fails as DataLengthError."""
    frame = bytearray(16)
    frame[0:2] = (15).to_bytes(2, "big")          # frame is actually 16 bytes
    frame[4:8] = (0x0A0B0C0D).to_bytes(4, "big")
    prot, data = _resign("p04", frame, start_bit=64, signal_length=32,
                         dataid=0x0A0B0C0D)
    verdict = _verify(prot, data)
    assert not verdict.is_pass
    assert verdict.e2e_status == "DataLengthError"
    assert "declared length 15" in verdict.detail


def test_p04_dataid_field_error():
    """A CRC-correct frame with a different explicit DataID fails as DataIdError."""
    frame = bytearray(16)
    frame[0:2] = (16).to_bytes(2, "big")
    frame[4:8] = (0xDEADBEEF).to_bytes(4, "big")
    prot, data = _resign("p04", frame, start_bit=64, signal_length=32,
                         dataid=0x0A0B0C0D)
    verdict = _verify(prot, data)
    assert not verdict.is_pass
    assert verdict.e2e_status == "DataIdError"


def test_p07_length_field_error():
    """Profile 7's 32-bit length field is checked too."""
    frame = bytearray(24)
    frame[8:12] = (23).to_bytes(4, "big")         # frame is actually 24 bytes
    frame[16:20] = (0x0A0B0C0D).to_bytes(4, "big")
    prot, data = _resign("p07", frame, start_bit=0, signal_length=64,
                         dataid=0x0A0B0C0D)
    verdict = _verify(prot, data)
    assert not verdict.is_pass
    assert verdict.e2e_status == "DataLengthError"


def test_p11_nibble_dataid_error():
    """Profile 1/11 NIBBLE checks the transmitted DataID high nibble."""
    frame = bytearray(8)
    frame[1] = 0x20                            # high nibble 2, expected 1
    prot, data = _resign("p01n", frame, start_bit=0, signal_length=8,
                         dataid=0x0123)
    verdict = _verify(prot, data)
    assert not verdict.is_pass
    assert verdict.e2e_status == "DataIdError"
    assert "nibble" in verdict.detail


@pytest.mark.parametrize("profile_key,frame_hex,start_bit,length,dataid", [
    ("p04", "001000000a0b0c0d0000000000000000", 64, 32, 0x0A0B0C0D),
    ("p07", "000000000000000000000018000000000a0b0c0d00000000",
     0, 64, 0x0A0B0C0D),
])
def test_header_field_checks_pass_on_valid_frames(profile_key, frame_hex,
                                                  start_bit, length, dataid):
    """Valid length/DataID fields keep the verdict green and status Ok."""
    prot, data = _resign(profile_key, bytearray.fromhex(frame_hex),
                         start_bit=start_bit, signal_length=length,
                         dataid=dataid)
    verdict = _verify(prot, data)
    assert verdict.is_pass, verdict.detail
    assert verdict.e2e_status == "Ok"


def test_serializer_includes_e2e_status():
    """JSON output carries the richer E2E status."""
    report = VerifyReport()
    report.verdicts = [VerifyVerdict(
        frame_id=0x400, timestamp=0.0, algorithm="crc", signal_name="F_CRC",
        expected_value=0, actual_value=0, is_pass=True,
        e2e_status="OkSomeLost")]
    data = report_to_dict(report)
    assert data["verdicts"][0]["e2e_status"] == "OkSomeLost"


def test_p04_16bit_table_dataid_matches_low_half():
    """A 16-bit DataID-table value may describe a 32-bit transmitted DataID."""
    frame = bytearray(16)
    frame[0:2] = (16).to_bytes(2, "big")
    frame[4:8] = (0x0A0B0C0D).to_bytes(4, "big")
    prot, data = _resign("p04", frame, start_bit=64, signal_length=32,
                         dataid=0x0A0B0C0D)
    prot.dataid = 0x0C0D          # low half of the transmitted 32-bit DataID
    prot.dataid_source = "workbook"
    verdict = _verify(prot, data)
    assert verdict.is_pass, verdict.detail


def test_p04_default_dataid_is_not_checked():
    """A dataid.default fallback must not produce a DataIdError."""
    frame = bytearray(16)
    frame[0:2] = (16).to_bytes(2, "big")
    frame[4:8] = (0x0A0B0C0D).to_bytes(4, "big")
    prot, data = _resign("p04", frame, start_bit=64, signal_length=32,
                         dataid=0x0A0B0C0D)
    prot.dataid = 0xDEAD
    prot.dataid_source = "default"
    verdict = _verify(prot, data)
    assert verdict.is_pass, verdict.detail


def test_p06_length_field_error():
    """Profile 6's 2-byte length field is checked too."""
    frame = bytearray(8)
    frame[2:4] = (7).to_bytes(2, "big")          # frame is actually 8 bytes
    prot, data = _resign("p06", frame, start_bit=0, signal_length=16,
                         dataid=0x1234)
    verdict = _verify(prot, data)
    assert not verdict.is_pass
    assert verdict.e2e_status == "DataLengthError"


def test_nibble_mode_override_still_checks_the_nibble():
    """crc.profiles p01 dataid_mode=nibble implies the AUTOSAR byte-1 nibble."""
    profiles = load_profiles({"p01": {"dataid_mode": "nibble"}})
    profile = profiles["p01"]
    prot = MessageProtection(frame_id=0x400, frame_name="F", dlc=8)
    prot.checksum_signal = SignalInfo(name="F_CRC", start_bit=0, length=8)
    prot.crc_params = profile.to_params()
    prot.crc_range = profile.layout_range()
    prot.dataid = 0x0123
    prot.e2e_profile = profile.name

    frame = bytearray(8)
    frame[1] = 0x20                            # high nibble 2, expected 1
    crc_range = replace(prot.crc_range, dataid=0x0123)
    can_frame = CanFrame(timestamp=0.0, arbitration_id=0x400, dlc=8,
                         data=bytes(frame))
    value = CRCEngine(prot.crc_params).compute_for_frame(
        can_frame, crc_range, 0, 8, "big_endian")
    frame[0] = value & 0xFF
    verdict = _verify(prot, bytes(frame))
    assert not verdict.is_pass
    assert verdict.e2e_status == "DataIdError"


def test_stuck_invalid_counter_is_one_episode():
    """15,15,15 with max_valid=14 is one folded INVALID verdict."""
    verdicts = _run_rc([15, 15, 15], _rc_protection(max_valid=14))
    assert len(verdicts) == 1
    assert verdicts[0].e2e_status == "Invalid"
    assert verdicts[0].repeat_count == 3


def test_reclassification_clears_profile_max_delta():
    """A width-guessed P01 max_delta must not survive a SUM reclassification."""
    prot = MessageProtection(
        frame_id=0x800, frame_name="M", dlc=8,
        checksum_signal=SignalInfo(name="M_CRC", start_bit=0, length=8),
        rolling_counter_signal=SignalInfo(
            name="M_Counter", start_bit=8, length=4),
        checksum_comment="Checksum = (Byte0+Byte1) AND 0xFF")
    pm = DBCProtectionMap()
    pm.messages = {0x800: [prot]}
    pm.apply_profiles(
        load_profiles({"p01": {"max_delta_counter": 3}}), select_by_width=True)
    assert prot.rc_max_delta == 3
    pm.apply_comment_classification(
        None, fallback_range=CRCRange(mode="exclude_crc"))
    assert prot.e2e_profile == ""
    assert prot.rc_max_delta is None
