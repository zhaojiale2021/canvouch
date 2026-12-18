"""Backend for the web E2E lab (protect/verify a pasted PDU)."""

from __future__ import annotations

from dataclasses import replace

from crc_checker.core.models import CanFrame, CRCRange
from crc_checker.crc.engine import CRCEngine
from crc_checker.crc.profiles import BUILTIN_PROFILES, load_profiles
from crc_checker.crc.steps import crc_steps
from crc_checker.dbc.models import MessageProtection, SignalInfo
from crc_checker.protect.checksum import CRCVerifier, resolve_crc_range
from crc_checker.protect.writer import expected_checksum, protect_payload

_PROFILES = load_profiles({})


class LabError(ValueError):
    """User-facing E2E lab input error (rendered as HTTP 400)."""


_MAX_BYTES = 64


# Multi-byte AUTOSAR CRC headers are transmitted big-endian (P05's byte_swap
# reverses its little-endian CRC to the same wire layout); only 8-bit CRCs
# are endian-neutral. Deriving from the width also covers p05/p05r.
def _byte_order(profile) -> str:
    """Multi-byte AUTOSAR CRC headers are big-endian; 8-bit ones are neutral."""
    return "big_endian" if profile.crc_width > 8 else "little_endian"


def profile_entries() -> list[dict]:
    """The built-in profile table for the lab's picker."""
    entries = []
    for key, profile in BUILTIN_PROFILES.items():
        entries.append({
            "key": key,
            "name": profile.name,
            "crc_width": profile.crc_width,
            "preset": profile.preset,
            "dataid_position": profile.dataid_position,
            "dataid_mode": profile.dataid_mode,
            "byte_swap": profile.byte_swap,
            "range_mode": profile.range_mode,
            "range_start": profile.range_start,
            "range_end": profile.range_end,
            "header_crc_offset": profile.header_crc_offset,
            "length_field": (list(profile.length_field)
                             if profile.length_field else None),
            "dataid_field": (list(profile.dataid_field)
                             if profile.dataid_field else None),
            "dataid_nibble_offset": profile.dataid_nibble_offset,
            "counter_max_valid": profile.counter_max_valid,
        })
    return entries


def _parse_hex(value: str) -> bytes:
    cleaned = "".join(value.split())
    if cleaned.startswith("0x"):
        cleaned = cleaned[2:]
    try:
        data = bytes.fromhex(cleaned)
    except ValueError as exc:
        raise LabError("数据必须是十六进制字节,例如 '00 01 02 …'") from exc
    if not data:
        raise LabError("数据不能为空")
    if len(data) > _MAX_BYTES:
        raise LabError(f"数据最多 {_MAX_BYTES} 字节")
    return data


def _hex(data: bytes) -> str:
    return " ".join(f"{byte:02X}" for byte in data)


def _layout(profile, crc_offset: int, length: int) -> dict:
    header_start = crc_offset - profile.header_crc_offset
    layout = {
        "range_mode": profile.range_mode or "inherit",
        "range_start": profile.range_start,
        "range_end": profile.range_end,
        "dataid_position": profile.dataid_position,
        "dataid_mode": profile.dataid_mode,
        "header_crc_offset": profile.header_crc_offset,
        "length_field": None,
        "dataid_field": None,
        "dataid_nibble_byte": None,
        "crc_bytes": [crc_offset, crc_offset + (profile.crc_width + 7) // 8],
    }
    if header_start < 0:
        return layout

    def absolute(field):
        if field is None:
            return None
        offset, size = field
        return [header_start + offset, header_start + offset + size]

    layout["length_field"] = absolute(profile.length_field)
    layout["dataid_field"] = absolute(profile.dataid_field)
    if profile.dataid_nibble_offset >= 0:
        layout["dataid_nibble_byte"] = (
            header_start + profile.dataid_nibble_offset)
    ends = [header_start + profile.header_crc_offset
            + (profile.crc_width + 7) // 8]
    for field in (profile.length_field, profile.dataid_field):
        if field is not None:
            ends.append(header_start + field[0] + field[1])
    if profile.dataid_nibble_offset >= 0:
        ends.append(header_start + profile.dataid_nibble_offset + 1)
    layout["header_end"] = min(max(ends), length)
    return layout


def _build(request):
    profile = _PROFILES.get(request.profile)
    if profile is None:
        raise LabError(f"未知 E2E Profile: {request.profile}")
    data = _parse_hex(request.data)
    crc_offset = (request.crc_offset if request.crc_offset is not None
                  else profile.header_crc_offset)
    width_bytes = (profile.crc_width + 7) // 8
    if crc_offset < 0 or crc_offset + width_bytes > len(data):
        raise LabError(
            f"CRC 字段（{width_bytes} 字节，偏移 {crc_offset}）超出数据范围")

    if request.profile in ("p02", "p22") and request.dataid_list is None:
        raise LabError("Profile 2/22 需要 16 字节 DataIDList")
    dataid_list = None
    if request.dataid_list is not None:
        if (len(request.dataid_list) != 16
                or any(not 0 <= value <= 255 for value in request.dataid_list)):
            raise LabError("DataIDList 必须是 16 个 0..255 的字节")
        dataid_list = bytes(request.dataid_list)

    byte_order = _byte_order(profile)
    cs_signal = SignalInfo(
        name="LAB_CRC", start_bit=crc_offset * 8,
        length=profile.crc_width, byte_order=byte_order)
    base_range = CRCRange(mode="custom_range", start_byte=0, end_byte=len(data))
    crc_range = profile.layout_range(base_range)
    if profile.range_from_crc:
        # P02/P22: bytes before the E2E header (e.g. a leading token byte)
        # are not protected. The CRC field itself is excluded later.
        crc_range = replace(
            crc_range,
            start_byte=max(0, crc_offset - profile.header_crc_offset))
    protection = MessageProtection(
        frame_id=0x7FF, frame_name="LAB", dlc=len(data),
        checksum_signal=cs_signal,
        crc_params=profile.to_params(),
        crc_range=crc_range,
        dataid=request.dataid,
        dataid_list=dataid_list,
        e2e_profile=profile.name,
    )
    frame = CanFrame(timestamp=0.0, arbitration_id=0x7FF, dlc=len(data),
                     data=data, is_fd=len(data) > 8, channel=0)
    return profile, protection, cs_signal, frame, byte_order


def run_lab(request) -> dict:  # pylint: disable=too-many-locals
    """Protect or verify one payload and return steps + layout for the lab."""
    if request.action not in ("protect", "verify"):
        raise LabError("action 必须是 protect 或 verify")
    profile, protection, cs_signal, frame, byte_order = _build(request)
    params = protection.crc_params

    if request.action == "protect":
        protected, written, _converged = protect_payload(frame, [protection])
        if not written:
            raise LabError("该 Profile 无法计算 CRC，请检查数据/DataID")
        result_frame = CanFrame(
            timestamp=0.0, arbitration_id=frame.arbitration_id,
            dlc=len(protected), data=protected, is_fd=len(protected) > 8)
        passed = None
        e2e_status = ""
        detail = ""
        expected = actual = None
    else:
        verdict = CRCVerifier().verify(frame, protection)
        if verdict is None:
            raise LabError("无法校验该数据（缺少 DataIDList 索引或计数器）")
        protected = frame.data
        result_frame = frame
        passed = verdict.is_pass
        e2e_status = verdict.e2e_status
        detail = verdict.detail
        expected = verdict.expected_value
        actual = verdict.actual_value

    groups = []
    checksum = expected_checksum(frame, protection)
    if checksum is not None:
        groups.append({
            "signal": cs_signal.name,
            "algorithm": params.name,
            "value": checksum[0],
            "hex": f"0x{checksum[0]:X}",
            "dataid": protection.dataid,
        })

    crc_range, _dataid = resolve_crc_range(result_frame, protection, cs_signal)
    steps = []
    if crc_range is not None:
        engine = CRCEngine(params)
        input_bytes = engine.input_for_frame(
            result_frame, crc_range, cs_signal.start_bit, cs_signal.length,
            cs_signal.byte_order)
        steps = crc_steps(params, input_bytes)

    return {
        "profile": request.profile,
        "action": request.action,
        "input_hex": _hex(frame.data),
        "output_hex": _hex(protected),
        "crc_offset": cs_signal.start_bit // 8,
        "byte_order": byte_order,
        "crc_width": profile.crc_width,
        "groups": groups,
        "steps": steps,
        "passed": passed,
        "e2e_status": e2e_status,
        "detail": detail,
        "expected": expected,
        "actual": actual,
        "layout": _layout(profile, cs_signal.start_bit // 8, len(frame.data)),
    }
