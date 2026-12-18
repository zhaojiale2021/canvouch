"""Neutral value types shared by the leaf modules.

The DBC, CRC and trace layers all need these types. Keeping them here means
``dbc`` does not import ``crc`` and ``crc`` does not import ``trace`` — the
dependency direction stays one-way even as the modules evolve.
"""

from __future__ import annotations

# CRCRange intentionally mirrors E2EProfile's layout field declarations;
# the two dataclasses have different immutability/inheritance constraints.
# pylint: disable=duplicate-code

from dataclasses import dataclass, field

VALID_RANGE_MODES = frozenset({
    "full_payload", "exclude_crc", "custom_range", "segment",
})
CHECKSUM_TYPES = frozenset({"crc", "sum", "sum_xor", "xor_seed", "xor_nibble"})


# pylint: disable=too-many-instance-attributes
@dataclass(frozen=True)
class CRCParams:
    """Complete CRC algorithm parameters."""
    width: int              # 8, 16, 32
    polynomial: int         # e.g. 0x2F for CRC8/AUTOSAR
    initial_value: int      # e.g. 0xFF
    final_xor: int          # e.g. 0xFF
    reflect_in: bool = False
    reflect_out: bool = False
    name: str = ""
    # "crc" | "sum" | "sum_xor" | "xor_seed" | "xor_nibble" (non-CRC checksums)
    checksum_type: str = "crc"

    def __post_init__(self):
        # Lookup-table construction shifts by (width - 8); widths below 8
        # raise an obscure "negative shift count" from deep inside it.
        if isinstance(self.width, bool) or not isinstance(self.width, int):
            raise ValueError(f"CRC width must be an integer, got {self.width!r}")
        if not 8 <= self.width <= 64:
            raise ValueError(
                f"CRC width must be between 8 and 64 bits, got {self.width}")
        if not isinstance(self.checksum_type, str):
            raise ValueError(
                f"Unknown checksum type {self.checksum_type!r}. "
                f"Expected one of: {', '.join(sorted(CHECKSUM_TYPES))}")
        if self.checksum_type not in CHECKSUM_TYPES:
            raise ValueError(
                f"Unknown checksum type '{self.checksum_type}'. "
                f"Expected one of: {', '.join(sorted(CHECKSUM_TYPES))}")


@dataclass
class CRCRange:
    """Defines which bytes of the CAN payload participate in CRC calculation."""
    mode: str = "full_payload"   # "full_payload" | "exclude_crc" | "custom_range" | "segment"
    start_byte: int = 0
    end_byte: int = -1           # -1 means end of payload
    segment_size: int = 8        # bytes per segment (for "segment" mode)
    exclude_signals: list = field(default_factory=list)
    dataid: int | None = None    # 16-bit DataID value from AUTOSAR E2E config
    dataid_position: str = "prepend"  # "prepend" (before payload) | "append" (after payload)
    dataid_byte_order: str = "lo_hi"  # "lo_hi" (low byte first) | "hi_lo" (high byte first)
    dataid_width: int = 2        # bytes of DataID entering the CRC: 2 = both, 1 = low only (P02)
    # "" = legacy behaviour from dataid_width. "both" = low+high byte,
    # "low" = low byte only, "alt" = low/high chosen by counter parity
    # (resolved by CRCVerifier), "nibble" = low byte followed by 0x00 (P11
    # DATAID_NIBBLE, the high nibble travels in the payload).
    dataid_mode: str = ""
    # False = the DataID sits in the payload and is covered as ordinary bytes
    # (Profile 4). The configured DataID value must not be injected again.
    dataid_in_crc: bool = True
    # >= 0: index a per-message 16-byte DataIDList by the low nibble of this
    # payload byte (Profile 2 uses byte 1). -1 = use the rolling-counter signal.
    dataid_list_index_byte: int = -1
    # E2E header field checks (bytes, relative to the header start).
    # CRCRange mirrors E2EProfile.layout_range() as a flat dataclass so the
    # verifier can copy it per frame without pulling in the profile table:
    #   header_crc_offset  — CRC field offset inside the header (P04 = 8)
    #   length_field       — (offset, size) of the transmitted length field
    #   dataid_field       — (offset, size) of the transmitted DataID
    #   dataid_nibble_offset — byte whose high nibble carries the DataID nibble
    header_crc_offset: int = 0
    length_field: tuple[int, int] | None = None
    dataid_field: tuple[int, int] | None = None
    dataid_nibble_offset: int = -1
    # >= 0: a payload byte outside the protected range that still takes part
    # in the CRC, appended after the range bytes and before an appended
    # DataID (vendor P05 variant: payload, then the rolling-counter byte,
    # then the DataID). The byte must not sit inside the range or the CRC
    # field itself. trailer_mask selects which bits of that byte enter the
    # input (0xFF = whole byte; a nibble mask can share the CRC byte when the
    # checksum itself occupies the other nibble, e.g. EPS_SAS).
    trailer_byte: int = -1
    trailer_mask: int = 0xFF
    # Reverse the extracted range bytes before they enter the CRC (vendor
    # WCBS_ESP_4: descending Byte7..Byte3).
    reverse_range: bool = False
    crc_byte_swap: bool = False  # True = byte-swap computed CRC before comparison (Profile 5)

    @classmethod
    # pylint: disable=too-many-arguments,too-many-positional-arguments
    def for_segment(cls, checksum_start_bit: int, segment_size: int = 8,
                    dataid: int | None = None,
                    dataid_position: str = "prepend",
                    dataid_byte_order: str = "lo_hi",
                    dataid_width: int = 2,
                    crc_byte_swap: bool = False) -> "CRCRange":
        """Create a CRCRange that covers the segment containing the checksum signal.

        The segment is an aligned block of `segment_size` bytes. The checksum
        is at the first byte of the segment (typically).

        Args:
            checksum_start_bit: canmatrix start_bit of the checksum signal.
            segment_size: bytes per segment (default 8 for CAN FD multiplexing).
            dataid: optional DataID for AUTOSAR E2E.
            dataid_position: "prepend" (Profile 1) or "append" (Profile 5).
            dataid_byte_order: "lo_hi" or "hi_lo".
            dataid_width: bytes of DataID entering the CRC (P02 = 1 byte).
            crc_byte_swap: True = byte-swap computed CRC before comparison.
        """
        seg_start_byte = (checksum_start_bit // (segment_size * 8)) * segment_size
        return cls(
            mode="segment",
            start_byte=seg_start_byte,
            end_byte=seg_start_byte + segment_size,
            segment_size=segment_size,
            dataid=dataid,
            dataid_position=dataid_position,
            dataid_byte_order=dataid_byte_order,
            dataid_width=dataid_width,
            crc_byte_swap=crc_byte_swap,
        )


@dataclass
class CanFrame:
    """A single CAN data frame extracted from a trace file."""
    timestamp: float
    arbitration_id: int
    dlc: int
    data: bytes
    is_fd: bool = False
    is_extended: bool = False
    channel: int = 0
    # 1-based trace position assigned by VerifyEngine so verdicts from
    # duplicate-timestamp frames keep their own payload/hex dump.
    frame_index: int = 0
