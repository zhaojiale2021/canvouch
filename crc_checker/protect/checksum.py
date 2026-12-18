"""CRC/Checksum verification algorithm."""

from __future__ import annotations
from dataclasses import replace
from crc_checker.protect.base import ProtectionAlgorithm
from crc_checker.core.models import CanFrame
from crc_checker.dbc.models import MessageProtection
from crc_checker.crc.engine import CRCEngine
from crc_checker.core.models import CRCParams, CRCRange
from crc_checker.bit_utils import extract_signal_bits
from crc_checker.verify.models import VerifyVerdict


def _dataid_list_index(frame: CanFrame, protection: MessageProtection,
                       crc_range: CRCRange, cs_signal) -> int | None:
    """Counter index into a Profile-2/22 DataIDList (low nibble, 0..15).

    ``dataid_list_index_byte`` is relative to the CRC field, so an E2E header
    at a non-zero offset still reads the byte after the CRC (byte 1 of the
    header).
    """
    byte_index = crc_range.dataid_list_index_byte
    if byte_index >= 0:
        byte_index += cs_signal.start_bit // 8
        return frame.data[byte_index] & 0x0F if byte_index < len(frame.data) else None
    rc_signal = protection.rolling_counter_signal
    if rc_signal is not None:
        return extract_signal_bits(
            frame.data, rc_signal.start_bit, rc_signal.length,
            rc_signal.byte_order) & 0x0F
    return None


def _counter_nibble(frame: CanFrame, protection: MessageProtection,
                    cs_signal) -> int | None:
    """Counter low nibble for Profile 1 DATAID_ALT.

    Prefers the DBC rolling-counter signal; falls back to the byte after the
    CRC field, which is where Profile 1/11 place the counter.
    """
    rc_signal = protection.rolling_counter_signal
    if rc_signal is not None:
        return extract_signal_bits(
            frame.data, rc_signal.start_bit, rc_signal.length,
            rc_signal.byte_order) & 0x0F
    byte_index = (cs_signal.start_bit + cs_signal.length) // 8
    if 0 <= byte_index < len(frame.data):
        return frame.data[byte_index] & 0x0F
    return None


def _check_header_fields(frame: CanFrame, protection: MessageProtection,  # pylint: disable=too-many-locals,too-many-branches
                         crc_range: CRCRange, cs_signal) -> tuple[str, str]:
    """Check transmitted E2E header fields (length / DataID / DataID nibble).

    Returns ``("Ok", "", None)`` or ``(status, detail, field)`` with an
    AUTOSAR-style status (``DataLengthError`` / ``DataIdError``). Fields are
    relative to the E2E header, whose start is derived from the CRC field
    position. ``field`` is the ``(byte_offset, byte_size)`` of the offending
    header field, used by the report to highlight the right bytes.
    """
    header_start = cs_signal.start_bit // 8 - crc_range.header_crc_offset
    data = frame.data
    if header_start < 0 or header_start >= len(data):
        return "Ok", "", None

    if crc_range.length_field is not None:
        offset, size = crc_range.length_field
        start = header_start + offset
        if start + size <= len(data):
            declared = int.from_bytes(data[start:start + size], "big")
            if declared != len(data):
                return ("DataLengthError",
                        f"DataLengthError: declared length {declared} != "
                        f"frame length {len(data)}", (start, size))

    # A DataID filled from dataid.default or a cross-channel fallback is a
    # weak guess, not an expected transmitted value; do not turn it into a
    # DataIdError.
    source = (protection.dataid_source or "").lower()
    has_expected_dataid = (protection.dataid is not None
                           and "default" not in source
                           and "fallback" not in source)

    if has_expected_dataid and crc_range.dataid_field is not None:
        offset, size = crc_range.dataid_field
        start = header_start + offset
        if start + size <= len(data):
            declared = int.from_bytes(data[start:start + size], "big")
            expected = protection.dataid
            if size == 4 and expected <= 0xFFFF:
                # Profile 4/7/8 transmit a 32-bit DataID, but DataID tables
                # are 16-bit; compare the low half instead of failing on the
                # high bytes.
                declared &= 0xFFFF
                expected &= 0xFFFF
                width = 4
            else:
                mask = (1 << (size * 8)) - 1
                declared &= mask
                expected &= mask
                width = size * 2
            if declared != expected:
                return ("DataIdError",
                        f"DataIdError: DataID 0x{declared:0{width}X} != "
                        f"configured 0x{expected:0{width}X}", (start, size))

    nibble_offset = crc_range.dataid_nibble_offset
    if nibble_offset < 0 and crc_range.dataid_mode == "nibble":
        # A crc.profiles override may switch to nibble mode without spelling
        # out the AUTOSAR byte position (byte 1 of the header).
        nibble_offset = 1
    if has_expected_dataid and nibble_offset >= 0:
        index = header_start + nibble_offset
        if index < len(data):
            actual_nibble = data[index] >> 4
            expected_nibble = (protection.dataid >> 8) & 0x0F
            if actual_nibble != expected_nibble:
                return ("DataIdError",
                        "DataIdError: DataID nibble "
                        f"0x{actual_nibble:X} != configured "
                        f"0x{expected_nibble:X}", (index, 1))
    return "Ok", "", None


def resolve_crc_range(frame: CanFrame, protection: MessageProtection,
                      cs_signal, explicit_range: CRCRange | None = None,
                      ) -> tuple[CRCRange | None, int | None]:
    """Resolve the effective CRC range and DataID value for one frame.

    Shared by the verifier and the trace writer/protect helpers so both apply
    the same auto-detection, segment upgrade, DataIDList selection and
    DATAID_ALT parity rules.

    Returns:
        ``(range, selected_dataid)``; ``range`` is None when the frame cannot
        be resolved (missing DataIDList index or ALT counter).
    """
    crc_range = protection.crc_range or explicit_range
    dataid_source = (protection.dataid_source or "").lower()
    weak_dataid = "default" in dataid_source or "fallback" in dataid_source
    if crc_range is None:
        # Auto-detect:
        # - CAN FD (DLC > 8) with DataID → segment mode (8-byte blocks)
        # - Standard CAN or no DataID → exclude CRC field (full payload)
        if protection.dataid is not None and frame.dlc > 8:
            crc_range = CRCRange.for_segment(
                cs_signal.start_bit, dataid=protection.dataid)
        else:
            crc_range = CRCRange(mode="exclude_crc")
    elif (crc_range.mode in ("exclude_crc", "full_payload")
          and protection.dataid is not None and frame.dlc > 8
          and not crc_range.dataid_mode and not weak_dataid):
        # Override: if explicit range is default exclude_crc but we have DataID + CAN FD,
        # use segment mode instead (the explicit default shouldn't override smarter
        # behavior). Profiles that name their DataID mode own the layout — a
        # P11 nibble (or P11 BOTH) frame must keep the profile's range.
        # A dataid.default / cross-channel fallback is only a guess, so it must
        # not silently rewrite the configured protected range into one segment.
        crc_range = CRCRange.for_segment(
            cs_signal.start_bit, dataid=protection.dataid,
            dataid_position=crc_range.dataid_position,
            dataid_byte_order=crc_range.dataid_byte_order,
            dataid_width=crc_range.dataid_width,
            crc_byte_swap=crc_range.crc_byte_swap)

    # Inject DataID into CRC range if available on this protection group.
    # Profile 2 selects one byte from the per-message DataIDList using the
    # counter low nibble; other profiles use the configured DataID value.
    selected_dataid = protection.dataid
    if (protection.dataid_list is not None
            and crc_range.dataid_list_index_byte >= 0):
        index = _dataid_list_index(frame, protection, crc_range, cs_signal)
        if index is None:
            return None, None
        selected_dataid = protection.dataid_list[index]
    if crc_range.dataid_mode == "alt" and selected_dataid is not None:
        # DATAID_ALT: low DataID byte on even counters, high byte on odd.
        counter = _counter_nibble(frame, protection, cs_signal)
        if counter is None:
            return None, None
        selected_dataid = ((selected_dataid & 0xFF) if counter % 2 == 0
                           else ((selected_dataid >> 8) & 0xFF))
        crc_range = replace(crc_range, dataid_mode="low")
    if selected_dataid is not None and crc_range.dataid is None:
        crc_range = replace(crc_range, dataid=selected_dataid)

    # Propagate DataID position/byte_order from protection-level range
    if selected_dataid is not None and protection.crc_range:
        for attr in ("dataid_position", "dataid_byte_order"):
            p_val = getattr(protection.crc_range, attr)
            if getattr(crc_range, attr) != p_val:
                crc_range = replace(crc_range, **{attr: p_val})
    return crc_range, selected_dataid


class CRCVerifier(ProtectionAlgorithm):
    """Verifies CRC/Checksum values in CAN frames.

    Extracts the actual CRC value from the frame payload, computes the expected
    value using the configured CRC algorithm, and compares them.
    """

    algorithm_type = "crc"

    def __init__(self, params: CRCParams | None = None, crc_range: CRCRange | None = None):
        self.params = params
        self._explicit_range = crc_range  # None = auto-detect
        # Per-message parameters → engine cache. Building the 256-entry table
        # is a shift loop; rebuilding it per frame dominated large-trace runs.
        # CRCParams is a frozen dataclass, so it is a safe value key.
        # ``params`` may be None when CRC is configured only per-message via
        # profiles/overrides; engines are then built lazily on first use.
        self.engine = CRCEngine(params) if params is not None else None
        self._engines: dict[CRCParams, CRCEngine] = {}
        if params is not None:
            self._engines[params] = self.engine

    def _engine_for(self, params: CRCParams) -> CRCEngine:
        """CRC engine for this (per-message) parameter set, built at most once."""
        engine = self._engines.get(params)
        if engine is None:
            engine = CRCEngine(params)
            self._engines[params] = engine
        return engine

    def verify(self, frame: CanFrame, protection: MessageProtection) -> VerifyVerdict | None:  # pylint: disable=too-many-branches,too-many-locals
        """Verify CRC for a frame."""
        cs_signal = protection.checksum_signal
        if cs_signal is None:
            return None

        # Determine CRC parameters (use message-level override if set, else default)
        params = protection.crc_params or self.params
        if params is None:
            # No CRC configured for this group (RC-only run, or every CRC
            # algorithm lives in per-message config that didn't match).
            return None

        if cs_signal.start_bit + cs_signal.length > len(frame.data) * 8:
            # The checksum field lies outside the payload (truncated/padded
            # frame, or a DBC range bug). Reading it as zeros would compare a
            # computed CRC against a phantom value — skip instead of emitting
            # a false verdict (the writer already refuses to write this case).
            return None

        # Determine CRC range + effective DataID (shared with the writers).
        crc_range, selected_dataid = resolve_crc_range(
            frame, protection, cs_signal, self._explicit_range)
        if crc_range is None:
            return None

        # Engine for this message's params (cached — never rebuilt per frame)
        engine = self.engine if params is self.params else self._engine_for(params)

        # Extract actual value from payload (using correct Motorola/Intel bit order)
        actual_value = extract_signal_bits(
            frame.data, cs_signal.start_bit, cs_signal.length, cs_signal.byte_order
        )
        # Non-CRC 8-bit checksums on >8-bit signals: only
        # (crc_calculatecrcxor) compares only the byte at crc_index (e.g. a
        # 16-bit Checksum<ID> field where only the low byte carries the value
        # and the high byte is ignored), so align the actual value to that byte.
        if (cs_signal.length > 8 and params.checksum_type != "crc"
                and params.width < 16):
            crc_byte = cs_signal.start_bit // 8
            actual_value = frame.data[crc_byte] if crc_byte < len(frame.data) else 0

        # Compute expected value
        expected_value = engine.compute_for_frame(
            frame, crc_range, cs_signal.start_bit, cs_signal.length, cs_signal.byte_order
        )

        # Apply byte-swap for comparison if configured (Profile 5: CRC computed LE,
        # but DBC defines signal as BE; OEM byte-swaps before transmission).
        # Reverse ALL bytes of the parameter width — a hardcoded 16-bit swap
        # corrupts CRC32 values and pointlessly moves an 8-bit CRC to the high
        # byte while the actual value sits in the low byte.
        if crc_range.crc_byte_swap and cs_signal.length > 8:
            width_bytes = max(1, (params.width + 7) // 8)
            expected_value = int.from_bytes(
                (expected_value & ((1 << params.width) - 1)).to_bytes(
                    width_bytes, "little"),
                "big")

        is_pass = expected_value == actual_value
        e2e_status = "Ok" if is_pass else "CrcError"
        detail = ""
        failure_field = None
        if not is_pass:
            detail = (f"CRC mismatch in {protection.frame_name} "
                      f"({protection.pair_suffix}): "
                      f"expected 0x{expected_value:02X}, got 0x{actual_value:02X}")
        else:
            field_status, field_detail, failure_field = _check_header_fields(
                frame, protection, crc_range, cs_signal)
            if field_status != "Ok":
                is_pass = False
                detail = field_detail
                e2e_status = field_status

        return VerifyVerdict(
            frame_id=frame.arbitration_id,
            timestamp=frame.timestamp,
            algorithm=self.algorithm_type,
            signal_name=cs_signal.name,
            expected_value=expected_value,
            actual_value=actual_value,
            is_pass=is_pass,
            detail=detail,
            start_bit=cs_signal.start_bit,
            length=cs_signal.length,
            byte_order=cs_signal.byte_order,
            dataid=selected_dataid,
            dataid_name=protection.dataid_name,
            dataid_profile=protection.crc_profile,
            crc_algorithm=params.name,
            e2e_status=e2e_status,
            channel=frame.channel,
            frame_index=frame.frame_index,
            failure_field=failure_field,
        )
