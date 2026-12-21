"""Unified trace file reader supporting BLF, ASC, MF4, TRC, and other formats via python-can."""

from __future__ import annotations

from pathlib import Path

import can
from can.util import channel2int
from crc_checker.trace.models import CanFrame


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
    """Dispatch to the right python-can reader.

    Use this for any direct trace-file access that needs one python-can
    reader instance (sampling helpers, ...) — never ``can.LogReader`` directly.
    Optional-dependency gaps (MF4/MDF need asammdf) become actionable errors.
    """
    suffix = Path(file_path).suffix.lower()
    if suffix == ".asc":
        # python-can >= 4.7 handles CANoe 7.x FD field order and keeps the
        # first data frame after header comments.
        return can.ASCReader(file_path)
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
