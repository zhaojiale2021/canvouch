"""Write/protect helpers: recompute checksums in frames and rewrite traces."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import can
from can.util import channel2int

from crc_checker.bit_utils import set_signal_bits
from crc_checker.core.models import CRCParams, CanFrame
from crc_checker.crc.engine import CRCEngine
from crc_checker.protect.base import filter_by_dlc, filter_by_mux
from crc_checker.protect.checksum import resolve_crc_range
from crc_checker.trace.reader import open_log_reader

_SUPPORTED_SUFFIXES = {".asc", ".blf"}
_MAX_PASSES = 8


@dataclass
class RewriteStats:
    """What a trace rewrite changed."""
    frames: int = 0
    modified_frames: int = 0
    checksums: int = 0
    unconverged_frames: int = 0


def expected_checksum(frame: CanFrame, protection,
                      default_params: CRCParams | None = None,
                      ) -> tuple[int, int, int] | None:
    """Return ``(value_to_write, bit_length, start_bit)`` for one group.

    ``default_params`` mirrors ``CRCVerifier``: a protection without its own
    params falls back to the run-wide algorithm. The CLI/web always populate
    per-group params, so this only matters to direct API callers.
    """
    cs_signal = protection.checksum_signal
    params = protection.crc_params or default_params
    if cs_signal is None or params is None:
        return None
    crc_range, _dataid = resolve_crc_range(frame, protection, cs_signal)
    if crc_range is None:
        return None
    engine = CRCEngine(params)
    value = engine.compute_for_frame(
        frame, crc_range, cs_signal.start_bit, cs_signal.length,
        cs_signal.byte_order)
    if crc_range.crc_byte_swap and cs_signal.length > 8:
        width_bytes = max(1, (params.width + 7) // 8)
        value = int.from_bytes(
            (value & ((1 << params.width) - 1)).to_bytes(width_bytes, "little"),
            "big")
    # The verifier compares non-CRC sub-width checksums on one byte only
    # (crc_calculatecrcxor's crc_index), so write just that byte at its
    # byte-aligned position.
    length = cs_signal.length
    start_bit = cs_signal.start_bit
    if (cs_signal.length > 8 and params.checksum_type != "crc"
            and params.width < 16):
        length = params.width
        start_bit = (cs_signal.start_bit // 8) * 8
    start_byte = start_bit // 8
    if start_byte + (length + 7) // 8 > len(frame.data):
        return None
    return value, length, start_bit


def protect_payload(frame: CanFrame, protections,  # pylint: disable=too-many-locals
                    default_params: CRCParams | None = None,
                    ) -> tuple[bytes, int, bool]:
    """Compute and write every checksum into a copy of the frame payload.

    Groups whose ranges overlap are recomputed until the payload stops
    changing (``converged=True``). A frame with no fixed point (e.g. two
    checksums covering each other) is returned with ``converged=False`` so the
    caller can warn instead of claiming success.

    Returns:
        ``(data, checksums_written, converged)``.
    """
    groups = filter_by_mux(
        filter_by_dlc(protections, len(frame.data)), frame.data)
    target = bytearray(frame.data)
    written_groups: set[int] = set()

    converged = False
    for _pass in range(_MAX_PASSES):
        changed = False
        current = CanFrame(
            timestamp=frame.timestamp, arbitration_id=frame.arbitration_id,
            dlc=len(target), data=bytes(target), is_fd=frame.is_fd,
            is_extended=frame.is_extended, channel=frame.channel)
        for protection in groups:
            cs_signal = protection.checksum_signal
            result = expected_checksum(current, protection, default_params)
            if cs_signal is None or result is None:
                continue
            value, length, start_bit = result
            written_groups.add(id(protection))
            before = bytes(target)
            set_signal_bits(target, start_bit, length, value,
                            cs_signal.byte_order)
            if bytes(target) != before:
                changed = True
        if not changed:
            converged = True
            break
    return bytes(target), len(written_groups), converged


class _TimestampASCWriter(can.ASCWriter):  # pylint: disable=too-many-ancestors
    """ASCWriter whose ``date`` header is the first frame's timestamp.

    python-can writes ``date <now>`` when the writer is constructed and puts
    the real start only in ``Begin Triggerblock``. Tools that derive absolute
    timestamps from the ``date`` line therefore shift a rewritten BLF's epoch
    timestamps to the rewrite time. Rewriting the header once the first
    message arrives keeps the absolute start (millisecond header precision);
    the message timestamps themselves stay relative, as ASC requires.
    """

    def log_event(self, message, timestamp=None):
        if not self.header_written:
            start = timestamp if timestamp is not None else 0.0
            self.file.seek(0)
            self.file.truncate()
            fixed = datetime.fromtimestamp(start)
            self.file.write(f"date {self._format_header_datetime(fixed)}\n")
            self.file.write("base hex  timestamps absolute\n")
            self.file.write("internal events logged\n")
        elif (timestamp is not None and timestamp < getattr(self, "started", 0.0)):
            # A frame before the first message has no representable negative
            # ASC time; clamp it to the start instead of writing an absolute
            # epoch value into the relative column (which readers add to the
            # start again).
            timestamp = self.started
        super().log_event(message, timestamp)

    def on_error(self, exc):
        """Surface reader errors instead of silently swallowing them."""
        raise exc


def _writer_for(path: Path):
    if path.suffix.lower() == ".asc":
        return _TimestampASCWriter(str(path))
    return can.BLFWriter(str(path))


@dataclass
class ExtractStats:
    """What a trace extraction read and kept."""
    frames: int = 0
    kept: int = 0


def extract_trace(input_path: str, output_path: str,
                  ids: set[int]) -> ExtractStats:
    """Copy only frames whose CAN id is in ``ids`` into an ASC/BLF trace.

    Frames from any supported input format (BLF, ASC, MF4, TRC, CSV, LOG,
    SQLite) can be extracted; the output is a rebuilt ASC or BLF trace that
    preserves channels, FD flags, payloads, timestamps and frame order.
    """
    source = Path(input_path)
    target = Path(output_path)
    if not ids:
        raise ValueError("extract requires at least one CAN id")
    if target.suffix.lower() not in _SUPPORTED_SUFFIXES:
        raise ValueError(
            "extract output must be .asc or .blf, got "
            f"{target.suffix or '(no suffix)'}")
    if source.resolve() == target.resolve():
        raise ValueError("extract output must not be the input trace")
    target.parent.mkdir(parents=True, exist_ok=True)

    stats = ExtractStats()
    reader = open_log_reader(str(source))
    writer = _writer_for(target)
    try:
        for message in reader:
            if (message.is_error_frame or message.is_remote_frame
                    or message.data is None):
                continue
            stats.frames += 1
            if message.arbitration_id not in ids:
                continue
            writer.on_message_received(message)
            stats.kept += 1
    finally:
        writer.stop()
        reader.stop()
    return stats


def rewrite_trace(input_path: str, output_path: str, protection_map,  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
                  ids: set[int] | None = None,
                  default_params: CRCParams | None = None) -> RewriteStats:
    """Rewrite every protected frame in a trace with recalculated checksums.

    Only ASC and BLF are supported. The output is a rebuilt trace: channels,
    FD flags, payloads and frame order are preserved. BLF keeps absolute
    timestamps exactly. ASC stores timestamps relative to the first frame (the
    format's contract); the absolute start is written into the ``date`` and
    ``Begin Triggerblock`` headers, and a frame earlier than the first one is
    clamped to the start (ASC has no negative time).
    """
    source = Path(input_path)
    target = Path(output_path)
    if source.suffix.lower() not in _SUPPORTED_SUFFIXES:
        raise ValueError(
            f"recalc supports ASC/BLF, got {source.suffix or '(no suffix)'}")
    if target.suffix.lower() not in _SUPPORTED_SUFFIXES:
        raise ValueError(
            f"output must be .asc or .blf, got {target.suffix or '(no suffix)'}")

    target.parent.mkdir(parents=True, exist_ok=True)
    same_file = source.resolve() == target.resolve()
    write_path = target
    temp_path = None
    if same_file:
        with tempfile.NamedTemporaryFile(
                delete=False, suffix=target.suffix,
                dir=str(target.parent)) as handle:
            temp_path = Path(handle.name)
        write_path = temp_path

    stats = RewriteStats()
    reader = open_log_reader(str(source))
    writer = _writer_for(write_path)
    try:
        for message in reader:
            if message.is_error_frame or message.is_remote_frame:
                writer.on_message_received(message)
                continue
            if message.data is None:
                writer.on_message_received(message)
                continue
            stats.frames += 1
            if ids is not None and message.arbitration_id not in ids:
                writer.on_message_received(message)
                continue
            channel = channel2int(getattr(message, "channel", None))
            if channel is None:
                channel = 0
            # Use the actual payload length: python-can readers expose a DLC
            # *code* for some formats (TRC v2.0 CAN FD), which must not be
            # compared with the DBC byte size.
            dlc = len(message.data)
            protections = filter_by_mux(
                filter_by_dlc(
                    protection_map.get_protections(
                        message.arbitration_id, channel),
                    dlc),
                bytes(message.data))
            if not protections:
                writer.on_message_received(message)
                continue
            frame = CanFrame(
                timestamp=message.timestamp,
                arbitration_id=message.arbitration_id,
                dlc=dlc,
                data=bytes(message.data),
                is_fd=getattr(message, "is_fd", False),
                is_extended=message.is_extended_id,
                channel=channel,
            )
            data, written, converged = protect_payload(
                frame, protections, default_params)
            if not converged:
                # Overlapping ranges without a fixed point: keep the original
                # frame rather than writing a value that still fails.
                stats.unconverged_frames += 1
                writer.on_message_received(message)
                continue
            stats.checksums += written
            if written and data != frame.data:
                message.data = data
                stats.modified_frames += 1
            writer.on_message_received(message)
    finally:
        writer.stop()
        reader.stop()

    if temp_path is not None:
        os.replace(temp_path, target)
    return stats
