"""Unified trace file reader supporting BLF, ASC, MF4, TRC, and other formats via python-can."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import can
from can.util import channel2int, dlc2len
from crc_checker.trace.models import CanFrame

logger = logging.getLogger(__name__)


class _CanoeAscReader(can.ASCReader):  # pylint: disable=too-few-public-methods
    """ASCReader that also accepts CANoe 7.x CANFD lines (id before direction).

    CANoe 7.x writes ``CANFD <ch> <id> <dir> <brs> <esi> [<d>] <dlc> <len> <data>``
    while python-can only expects ``CANFD <ch> <dir> <id> <brs> <esi> <dlc> <len> <data>``.
    Classic CAN lines are unaffected and still go through python-can's own parser.
    """

    def _extract_header(self) -> None:  # pylint: disable=too-many-locals
        # python-can's version breaks on the first non-header line and drops it,
        # so the first data line after a '// version' comment gets swallowed.
        # Stop at the first message line and seek back to it instead.
        while True:
            pos = self.file.tell()
            line = self.file.readline()
            if not line:
                break
            line = line.strip()
            datetime_match = re.match(
                r"date\s+\w+\s+(?P<datetime_string>.+)", line, re.IGNORECASE
            )
            base_match = re.match(
                r"base\s+(?P<base>hex|dec)(?:\s+timestamps\s+"
                r"(?P<timestamp_format>absolute|relative))?",
                line,
                re.IGNORECASE,
            )
            if datetime_match:
                self.date = datetime_match.group("datetime_string")
                if not self.relative_timestamp:
                    # python-can 4.7 added a required tz argument; keep working
                    # with older releases whose helper takes the date alone.
                    args = (self.date,)
                    if hasattr(self, "_timezone"):
                        args = (self.date, self._timezone)
                    self.start_time = self._datetime_to_timestamp(*args)
            elif base_match:
                self.base = base_match.group("base")
                self._converted_base = self._check_base(self.base)
                self.timestamps_format = base_match.group("timestamp_format") or "absolute"
            elif not line or line.startswith("//"):
                continue
            elif re.match(r"(?P<no_events>no)?\s*internal\s+events\s+logged",
                          line, re.IGNORECASE):
                self.internal_events_logged = line.lower().startswith("internal")
            else:
                # First data line — push it back for __iter__
                self.file.seek(pos)
                break

    def _process_fd_can_frame(self, line: str, msg_kwargs: dict) -> can.Message:  # pylint: disable=too-many-locals
        tokens = line.split(None, 3)
        if tokens[1][:10].lower() == "errorframe":
            # CANFD error frame (python-can's own layout puts the direction first,
            # so it cannot reach its errorframe branch here)
            msg_kwargs["channel"] = int(tokens[0]) - 1
            msg_kwargs["is_error_frame"] = True
            return can.Message(**msg_kwargs)
        if tokens[1] in ("Rx", "Tx"):
            # Standard layout (direction before id) → python-can's own parser
            return super()._process_fd_can_frame(line, msg_kwargs)
        # CANoe 7.x layout: <ch> <id> <dir> <brs> <esi> [<d>] <dlc> <len> <data...>
        channel, can_id_str, direction, rest_of_message = tokens
        msg_kwargs["channel"] = int(channel) - 1
        msg_kwargs["is_rx"] = direction == "Rx"
        self._extract_can_id(can_id_str, msg_kwargs)
        parts = rest_of_message.split(None, 5)
        brs, esi = parts[0], parts[1]
        idx = 2
        if not parts[idx].isdigit():
            idx += 1  # data-frame marker 'd' (FD has no remote frames in practice)
        dlc_str, data_length_str = parts[idx], parts[idx + 1]
        # Everything after the length token is the payload (space-separated
        # bytes). With the ``d`` marker maxsplit leaves it in one token; without
        # it, parts[idx + 2] holds only the FIRST byte and the final token holds
        # the rest — join them or the frame data is silently truncated.
        data = " ".join(parts[idx + 2:]) if idx + 2 < len(parts) else ""
        msg_kwargs["bitrate_switch"] = brs == "1"
        msg_kwargs["error_state_indicator"] = esi == "1"
        data_length = int(data_length_str)
        dlc = self._parse_fd_dlc(dlc_str, data_length)
        if data_length == 0:
            msg_kwargs["is_remote_frame"] = True
            msg_kwargs["dlc"] = dlc
        else:
            if dlc2len(dlc) != data_length:
                logger.warning(
                    "DLC vs Data Length mismatch %d[%d] != %d",
                    dlc,
                    dlc2len(dlc),
                    data_length,
                )
            msg_kwargs["dlc"] = data_length
        # python-can dropped the _process_data_string helper in 4.7; parse the
        # payload here so both the old and new base-aware parsers agree.
        msg_kwargs["data"] = bytearray(
            int(byte, self._converted_base)
            for byte in data.split()[:data_length]
        )
        return can.Message(**msg_kwargs)

    def _parse_fd_dlc(self, dlc_str: str, data_length: int) -> int:
        """Parse the FD DLC code, tolerant of both hex- and decimal-written logs.

        python-can writes the DLC code in hex (``{dlc:x}``: 32 bytes → ``c``),
        while CANoe 7.x writes it in decimal even in hex-base logs
        (``13`` → 32 bytes). The separate ``<len>`` field is the authoritative
        byte count, so prefer whichever base makes ``dlc2len(code)`` match it.
        """
        candidates: list[int] = []
        for base in (self._converted_base, 10):
            try:
                code = int(dlc_str, base)
            except ValueError:
                continue
            if code not in candidates:
                candidates.append(code)
        if not candidates:
            return 0
        for code in candidates:
            if dlc2len(code) == data_length:
                return code
        # No interpretation matches the byte count — keep the base-aware parse
        # and let the caller's mismatch warning fire.
        return candidates[0]


def _reject_mdf3(file_path: str) -> None:
    """Fail clearly for MDF3 files, which python-can's MF4Reader cannot read.

    python-can only extracts CAN bus logging from MDF4 containers. asammdf can
    open MDF3, but the conformance layer around it does not, so silently
    routing ``.mdf`` here produced an error during iteration instead of at
    open time. The header is ``"MDF     "`` + an 8-byte version string.
    """
    try:
        with open(file_path, "rb") as handle:
            header = handle.read(16)
    except OSError:
        return  # the reader below produces the normal file-not-found error
    if not header.startswith(b"MDF"):
        return
    version = header[8:].lstrip(b"\x00 ")
    if version.startswith(b"3"):
        raise ValueError(
            f"MDF3 is not supported by python-can's MF4Reader: {file_path}. "
            "Convert the file to MDF4, or export a BLF/ASC trace instead.")


def open_log_reader(file_path: str):
    """Dispatch to the right python-can reader, with CANoe 7.x ASC fallback.

    Use this for any direct trace-file access that needs one python-can
    reader instance (sampling helpers, ...) — never ``can.LogReader`` directly.
    Optional-dependency gaps (MF4/MDF need asammdf) become actionable errors.
    """
    suffix = Path(file_path).suffix.lower()
    if suffix == ".asc":
        return _CanoeAscReader(file_path)
    try:
        if suffix in (".mf4", ".mdf"):
            # python-can's LogReader only knows ".mf4"; asammdf's MDF loader
            # accepts MDF4 containers regardless of the extension. MDF3 is
            # rejected up front (its conformance layer only supports MDF4).
            _reject_mdf3(file_path)
            return can.MF4Reader(file_path)
        return can.LogReader(file_path)
    except (ImportError, NotImplementedError) as exc:
        if suffix in (".mf4", ".mdf"):
            raise ValueError(
                "MF4/MDF support needs the optional asammdf dependency; install it "
                "with: pip install \"python-can[mf4]\""
            ) from exc
        raise ValueError(f"Cannot open trace {file_path}: {exc}") from exc


class TraceReader:
    """Reads CAN trace files in various formats using python-can.

    Supports: BLF, ASC, TRC, MF4/MDF4, CSV, LOG, SQLite (python-can readers).
    MDF3 is rejected with a clear error (the reader only handles MDF4).
    Uses iterator pattern to handle large files without loading everything into memory.
    """

    def __init__(self, file_path: str):
        self.file_path = file_path
        self._reader = None
        self._total_count: int | None = None

    def __enter__(self):
        self._reader = open_log_reader(self.file_path)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._reader:
            self._reader.stop()
        return False

    def frames(self):
        """Iterate over all valid CAN data frames.

        Yields:
            CanFrame: Each valid data frame from the trace.
            Skips error frames and remote frames.
        """
        if self._reader is None:
            raise RuntimeError(
                "TraceReader must be used as a context manager or opened with open()"
            )

        for msg in self._reader:
            # Skip error frames and remote frames
            if msg.is_error_frame or msg.is_remote_frame:
                continue
            # Skip frames without valid data
            if msg.data is None:
                continue

            data = bytes(msg.data)
            # python-can is inconsistent across readers: CSV/SQLite leave
            # ``channel`` as None, canutils logs may carry a string name, and
            # TRC v2.0 stores a DLC *code* (64 bytes -> 15) in ``dlc``. The
            # report and the DLC gate need a real 0-based int channel and the
            # actual payload length.
            channel = channel2int(getattr(msg, 'channel', None))
            if channel is None:
                channel = 0
            # TRC uses CANoe's 1-based bus numbers; ASC/BLF/CSV are 0-based.
            if channel >= 1 and str(self.file_path).lower().endswith(".trc"):
                channel -= 1
            yield CanFrame(
                timestamp=msg.timestamp,
                arbitration_id=msg.arbitration_id,
                dlc=len(data),
                data=data,
                is_fd=getattr(msg, 'is_fd', False),
                is_extended=msg.is_extended_id,
                channel=channel,
            )

    def open(self):
        """Open the reader (non-context-manager usage)."""
        self._reader = open_log_reader(self.file_path)

    def close(self):
        """Close the reader."""
        if self._reader:
            self._reader.stop()
            self._reader = None


def read_trace(file_path: str):
    """Convenience generator to read frames from a trace file."""
    with TraceReader(file_path) as reader:
        yield from reader.frames()
