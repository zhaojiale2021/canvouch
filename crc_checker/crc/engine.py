"""Parameterized CRC computation engine using lookup tables.

Supports CRC8/16/32 with both reflected (right-shifting) and non-reflected
(left-shifting) algorithms, plus XOR checksums.
"""

from crc_checker.core.models import CRCParams, CRCRange, CanFrame


def reflect_bits(value: int, width: int) -> int:
    """Reverse the low ``width`` bits of ``value``."""
    result = 0
    for bit in range(width):
        if value & (1 << bit):
            result |= 1 << (width - 1 - bit)
    return result


class CRCEngine:
    """Parameterized CRC calculator supporting CRC8/16/32 with lookup tables."""

    def __init__(self, params: CRCParams):
        self.params = params
        self._mask = (1 << params.width) - 1
        self._table = self._build_table()

    @property
    def lookup_table(self) -> list[int]:
        """The 256-entry lookup table built from ``params``."""
        return list(self._table)

    def _build_table(self) -> list[int]:
        """Build 256-entry lookup table.

        For reflect_in=False: uses left-shifting algorithm.
        For reflect_in=True: uses right-shifting algorithm with reflected polynomial.
        """
        table = []
        poly = self.params.polynomial
        width = self.params.width
        mask = self._mask

        if self.params.reflect_in:
            # Reflected (right-shifting) algorithm
            # Use reflected polynomial
            reflected_poly = reflect_bits(poly, width)
            for i in range(256):
                crc = i
                for _ in range(8):
                    if crc & 1:
                        crc = (crc >> 1) ^ reflected_poly
                    else:
                        crc >>= 1
                table.append(crc & mask)
        else:
            # Non-reflected (left-shifting) algorithm
            for i in range(256):
                value = i << (width - 8)
                for _ in range(8):
                    if value & (1 << (width - 1)):
                        value = ((value << 1) ^ poly) & mask
                    else:
                        value = (value << 1) & mask
                table.append(value & mask)

        return table

    def compute(self, data: bytes) -> int:
        """Compute CRC over arbitrary bytes."""
        if self.params.checksum_type != "crc" or self.params.polynomial == 0:
            return self._compute_non_crc(data)
        mask = self._mask
        width = self.params.width
        if self.params.reflect_in:
            crc = self._compute_reflected(data)
            # The right-shifting algorithm produces the *reflected* result.
            # reflect_out=False means the caller wants the non-reflected form,
            # so undo it (reflect_in and reflect_out are independent).
            if not self.params.reflect_out:
                crc = reflect_bits(crc, width)
        else:
            crc = self._compute_non_reflected(data)
            if self.params.reflect_out:
                crc = reflect_bits(crc, width)
        crc ^= self.params.final_xor
        return crc & mask

    def _compute_non_crc(self, data: bytes) -> int:
        """Non-CRC checksum families (sum / sum_xor / xor_seed / xor_nibble)."""
        mask = self._mask
        kind = self.params.checksum_type
        if kind in ("sum", "sum_xor"):
            # Plain additive sum; sum_xor adds a final XOR (crc_calculatecrcxor).
            result = 0
            for byte in data:
                result = (result + byte) & mask
            if kind == "sum_xor":
                result ^= self.params.final_xor
            return result & mask
        if kind == "xor_nibble":
            # Byte-wise XOR folded to one nibble: high nibble XOR low nibble.
            # EPS_SAS shares byte 0 between high-nibble checksum and low-nibble
            # counter; the masked trailer (0x0F) adds the counter nibble.
            result = self.params.initial_value & mask
            for byte in data:
                result ^= byte
            folded = ((result >> 4) ^ (result & 0x0F)) & 0x0F
            return (folded ^ self.params.final_xor) & 0x0F
        # xor_seed and XOR8 (crc type with poly 0): seed XOR every byte.
        result = self.params.initial_value & mask
        for byte in data:
            result ^= byte
        if kind == "xor_seed":
            return result & mask
        return (result ^ self.params.final_xor) & mask

    def _compute_reflected(self, data: bytes) -> int:
        """Right-shifting (reflected) CRC computation.

        ``initial_value`` follows the Rocksoft catalogue convention (the
        MSB-first register value), so the LSB-first implementation must start
        from its bit-reversed form. All shipped reflected presets use 0 or
        all-ones init (palindromic), which hid this for a long time.
        """
        crc = reflect_bits(
            self.params.initial_value, self.params.width) & self._mask
        for byte in data:
            idx = (crc ^ byte) & 0xFF
            crc = ((crc >> 8) ^ self._table[idx]) & self._mask
        return crc

    def _compute_non_reflected(self, data: bytes) -> int:
        """Left-shifting (non-reflected) CRC computation."""
        crc = self.params.initial_value & self._mask
        width = self.params.width
        for byte in data:
            if width <= 8:
                idx = (crc ^ byte) & 0xFF
                crc = self._table[idx] & self._mask
            else:
                idx = ((crc >> (width - 8)) ^ byte) & 0xFF
                crc = ((crc << 8) ^ self._table[idx]) & self._mask
        return crc

    def input_for_frame(self, frame: CanFrame, crc_range: CRCRange,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                        checksum_start_bit: int, checksum_length: int,
                        byte_order: str = "little_endian") -> bytes:  # pylint: disable=unused-argument
        """Build the byte sequence fed to the CRC for a CAN frame.

        The CRC byte itself is excluded from the input data (not zeroed).
        If crc_range.dataid is set, the 16-bit DataID bytes are added
        to the payload data per AUTOSAR E2E convention.

        DataID positioning is controlled by crc_range.dataid_position:
          - "prepend": DataID goes before payload (default)
          - "append":  DataID goes after payload (AUTOSAR E2E Profile 5/1)

        Byte order is controlled by crc_range.dataid_byte_order:
          - "lo_hi": low byte first (default)
          - "hi_lo": high byte first (E2E byte-swapped)

        Args:
            frame: The CAN frame with payload data.
            crc_range: Defines which bytes participate in the CRC.
            checksum_start_bit: Start bit of the CRC field within payload.
            checksum_length: Length in bits of the CRC field.
            byte_order: "little_endian" (Intel) or "big_endian" (Motorola).
        """
        data = bytearray(frame.data)

        # Compute the CRC byte position(s) so we can exclude them.
        # A checksum field occupies every byte its bits touch. With canmatrix
        # start-bit semantics (Intel = LSB, Motorola = inverted MSB) the last
        # touched byte is (start_bit + length - 1) // 8, so the exclusive end
        # is (start_bit + length + 7) // 8. Deriving it from ceil(length/8)
        # alone (``start_bit // 8 + ...``) drops the trailing CRC byte
        # whenever start_bit is not byte-aligned — the CRC then partially
        # feeds on its own bits (both Intel and Motorola).
        crc_byte_start = checksum_start_bit // 8
        if self.params.checksum_type != "crc" and checksum_length > 8:
            # 8-bit checksum on a >8-bit field: skip only
            # the byte at crc_index (crc_calculatecrcxor's crc_index), the rest
            # of the field participates in the sum.
            crc_byte_end = crc_byte_start + 1
        else:
            crc_byte_end = (checksum_start_bit + checksum_length + 7) // 8

        # Determine which bytes to use for CRC (exclude CRC bytes)
        compute_bytes = self._extract_range(bytes(data), crc_range, len(data),
                                            crc_byte_start, crc_byte_end)
        if crc_range.reverse_range:
            compute_bytes = compute_bytes[::-1]

        # A trailer byte sits outside the protected range but still takes
        # part in the CRC, appended after the range bytes (vendor P05
        # variant: payload bytes, then the rolling-counter byte, then the
        # DataID; EPS_SAS: low nibble of the checksum byte). Injected before
        # the DataID so the DataID stays last.
        compute_bytes = self._append_trailer(
            compute_bytes, data, crc_range,
            (checksum_start_bit, checksum_length, byte_order))
        return self._inject_dataid(compute_bytes, crc_range)

    @staticmethod
    def _inject_dataid(compute_bytes: bytes, crc_range: CRCRange) -> bytes:
        """Prepend/append the DataID bytes per AUTOSAR E2E layout."""
        if crc_range.dataid is None or not crc_range.dataid_in_crc:
            return compute_bytes
        dataid_lo = crc_range.dataid & 0xFF
        dataid_hi = (crc_range.dataid >> 8) & 0xFF
        if crc_range.dataid_mode == "low" or (
                not crc_range.dataid_mode and crc_range.dataid_width == 1):
            # P02: the CRC input is the single DataIDList[counter] byte
            dataid_bytes = bytes([dataid_lo])
        elif crc_range.dataid_mode == "nibble":
            # P11 DATAID_NIBBLE: low byte, then a zero placeholder for the
            # high byte (the high nibble travels inside the payload).
            dataid_bytes = (bytes([0x00, dataid_lo])
                            if crc_range.dataid_byte_order == "hi_lo"
                            else bytes([dataid_lo, 0x00]))
        elif crc_range.dataid_byte_order == "hi_lo":
            dataid_bytes = bytes([dataid_hi, dataid_lo])
        else:
            dataid_bytes = bytes([dataid_lo, dataid_hi])
        if not dataid_bytes:
            return compute_bytes
        if crc_range.dataid_position == "append":
            return compute_bytes + dataid_bytes
        return dataid_bytes + compute_bytes

    def compute_for_frame(self, frame: CanFrame, crc_range: CRCRange,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                          checksum_start_bit: int, checksum_length: int,
                          byte_order: str = "little_endian") -> int:
        """Compute the CRC value for a CAN frame."""
        return self.compute(self.input_for_frame(
            frame, crc_range, checksum_start_bit, checksum_length, byte_order))

    def _extract_range(self, data: bytes, crc_range: CRCRange, full_length: int,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                       crc_byte_start: int = 0, crc_byte_end: int = 1) -> bytes:
        """Extract bytes for CRC, excluding the CRC field bytes."""
        if crc_range.mode in ("full_payload", "exclude_crc"):
            # The two names are aliases: a CRC cannot include its own field,
            # so both mean "all payload bytes except the CRC field". Kept for
            # backward compatibility with existing configs.
            return data[:crc_byte_start] + data[crc_byte_end:]
        if crc_range.mode == "custom_range":
            end = crc_range.end_byte if crc_range.end_byte >= 0 else full_length
            payload = data[crc_range.start_byte:end]
            # Exclude CRC byte(s) relative to the range
            rel_start = crc_byte_start - crc_range.start_byte
            rel_end = crc_byte_end - crc_range.start_byte
            if 0 <= rel_start < len(payload):
                return payload[:rel_start] + payload[rel_end:]
            return payload
        if crc_range.mode == "segment":
            if crc_range.end_byte >= 0:
                end = crc_range.end_byte
            else:
                end = crc_range.start_byte + crc_range.segment_size
            payload = data[crc_range.start_byte:end]
            # Exclude the CRC byte(s) at their real position within the
            # segment — not the segment head. A checksum is not always the
            # first byte of its 8-byte block (e.g. CRC at byte13 of a segment
            # starting at byte8, or a 16-bit CRC spanning bytes 0-1).
            rel_start = crc_byte_start - crc_range.start_byte
            rel_end = crc_byte_end - crc_range.start_byte
            if 0 <= rel_start < len(payload):
                return payload[:rel_start] + payload[rel_end:]
            return payload
        raise ValueError(f"Unknown CRC range mode: {crc_range.mode!r}")

    @staticmethod
    def _signal_byte_mask(start_bit: int, length: int, byte_order: str,
                          byte_index: int) -> int:
        """Bit mask (LSB = bit0) a checksum field occupies in one byte."""
        mask = 0
        if byte_order == "big_endian":
            byte_idx = start_bit // 8
            bit = 7 - (start_bit % 8)
            for _ in range(length):
                if byte_idx == byte_index:
                    mask |= 1 << bit
                if bit == 0:
                    bit = 7
                    byte_idx += 1
                else:
                    bit -= 1
            return mask
        for offset in range(length):
            pos = start_bit + offset
            if pos // 8 == byte_index:
                mask |= 1 << (pos % 8)
        return mask

    @staticmethod
    def _append_trailer(compute_bytes: bytes, data: bytearray,
                        crc_range: CRCRange, checksum: tuple) -> bytes:
        """Append the optional trailer byte outside the protected range.

        Vendor P05 radar variant: the rolling-counter byte sits before the
        protected payload (range starts after it) but still feeds the CRC,
        after the payload bytes and before an appended DataID. EPS_SAS shares
        byte 0 between the high-nibble checksum and low-nibble counter; a
        masked trailer (0x0F) is allowed when its mask does not overlap the
        checksum field bits.
        """
        trailer = crc_range.trailer_byte
        if trailer < 0 or trailer >= len(data):
            return compute_bytes
        mask = crc_range.trailer_mask & 0xFF
        if mask == 0:
            return compute_bytes
        start_bit, length, byte_order = checksum
        crc_bits = CRCEngine._signal_byte_mask(
            start_bit, length, byte_order, trailer)
        if crc_bits & mask:
            return compute_bytes
        return compute_bytes + bytes([data[trailer] & mask])
