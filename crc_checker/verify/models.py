"""Verification data models."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class VerifyVerdict:  # pylint: disable=too-many-instance-attributes
    """Verification result for a single protection algorithm on a single frame."""
    frame_id: int
    timestamp: float
    algorithm: str                # 'crc', 'rolling_counter'
    signal_name: str              # e.g. "Checksum_ACC1"
    expected_value: int
    actual_value: int
    is_pass: bool
    detail: str = ""
    # Signal position info for hex-dump highlighting (set by verifier)
    start_bit: int = 0
    length: int = 0
    byte_order: str = "little_endian"
    dataid: int | None = None       # DataID for this protection group (from E2E config)
    dataid_name: str = ""           # DataID entry name (message/signal name) for display
    dataid_profile: str = ""        # E2E profile hint (e.g. "Profile Variant 1A")
    crc_algorithm: str = ""         # CRC algorithm name used (e.g. "CRC16/CCITT")
    # Richer E2E status (AUTOSAR-style): Ok / OkSomeLost / Repeated /
    # WrongSequence / CrcError / DataIdError / DataLengthError / Invalid.
    # Empty for verdicts produced by algorithms that do not model E2E status.
    e2e_status: str = ""
    repeat_count: int = 1           # Consecutive failing frames folded into this verdict
    channel: int = 0                # Trace channel the frame came from
    frame_index: int = 0            # 1-based trace position (disambiguates duplicate timestamps)
    # For DataIdError/DataLengthError: (byte offset, byte size) of the
    # offending header field, so the report highlights the header byte rather
    # than painting the (correct) CRC bytes red.
    failure_field: tuple[int, int] | None = None
    protection_group_id: int | None = field(default=None, repr=False, compare=False)

    def __str__(self) -> str:
        status = "PASS" if self.is_pass else "FAIL"
        return (f"[{status}] ID=0x{self.frame_id:03X} @ {self.timestamp:.6f}s "
                f"{self.signal_name}: expected=0x{self.expected_value:02X} "
                f"actual=0x{self.actual_value:02X} {self.detail}")


@dataclass
class VerifyReport:  # pylint: disable=too-many-instance-attributes
    """Aggregated verification report for a complete trace run."""
    verdicts: list[VerifyVerdict] = field(default_factory=list)
    dbc_path: str = ""                              # backward compat: display string
    dbc_paths: list[str] = field(default_factory=list)  # all DBC source files
    trace_path: str = ""
    total_frames: int = 0
    total_verdicts: int = 0
    dlc_mismatch_skipped: int = 0                   # frames skipped by the DLC gate
    frames_truncated: bool = False                  # stopped at the frame cap
    frame_limit: int | None = None                  # the cap that was hit
    _frame_data: dict = field(default_factory=dict)  # (ch, ts, id, index) -> bytes
    _frame_names: dict = field(default_factory=dict)  # (frame_id, channel) -> frame_name
    _frame_channels: dict = field(default_factory=dict)  # (ch, ts, id, index) -> ch
    _frame_dbc_sources: dict = field(default_factory=dict)  # (frame_id, channel) -> dbc_source
    # (frame_id, channel, signal_name) -> [(timestamp, value, is_pass, category)]
    # Every frame's RC value, recorded per-run — the source for the trend charts.
    # category is "STALE"/"RESET"/"INVALID"/"SKIP" on failures, "" otherwise.
    rc_series: dict = field(default_factory=dict)
    # (frame_id, channel, signal_name) -> {"length": bit length, "max_valid": wrap limit}
    rc_series_meta: dict = field(default_factory=dict)
    # Coverage accounting: frames per channel, frames that reached a
    # protection group, observed/protected/matched CAN IDs and the IDs that
    # were left unverified. Serialised by report_to_dict and shown in the
    # HTML/web result; ``coverage_warnings`` calls out a silently clean channel.
    channel_frames: dict = field(default_factory=dict)
    channel_verified_frames: dict = field(default_factory=dict)
    channel_observed_ids: dict = field(default_factory=dict)
    channel_verified_ids: dict = field(default_factory=dict)
    channel_unverified_ids: dict = field(default_factory=dict)
    channel_protected_ids: dict = field(default_factory=dict)
    channel_matched_ids: dict = field(default_factory=dict)
    channel_dbc: dict = field(default_factory=dict)
    coverage_warnings: list = field(default_factory=list)

    def add_frame_data(self, timestamp: float, frame_id: int, data: bytes,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                       channel: int = 0, frame_index: int = 0):
        """Store raw frame data and channel for hex-dump display.

        The channel is part of the key: the same frame ID can appear on several
        channels at the same timestamp (gateway / mixed-format traces), and
        keying without it made one channel's bytes overwrite the other's.
        ``frame_index`` disambiguates two distinct frames that share a
        timestamp on the same channel.
        """
        key = (channel, timestamp, frame_id, frame_index)
        self._frame_data[key] = data
        self._frame_channels[key] = channel

    def get_frame_data(self, timestamp: float, frame_id: int,
                       channel: int = 0, frame_index: int = 0) -> bytes | None:
        """Get raw frame data by (channel, timestamp, frame_id, position) key."""
        return self._frame_data.get((channel, timestamp, frame_id, frame_index))

    def get_frame_channel(self, timestamp: float, frame_id: int,
                          channel: int = 0, frame_index: int = 0) -> int:
        """Get the stored channel for a frame (defaults to ``channel``)."""
        return self._frame_channels.get(
            (channel, timestamp, frame_id, frame_index), channel)

    def set_frame_dbc_source(self, frame_id: int, dbc_source: str,
                             channel: int | None = None):
        """Store which DBC file a frame's protection group came from.

        The channel is part of the key: the same CAN ID may come from two
        different DBCs on two buses (vehicle + radar), and a frame-id-only key
        displayed one bus's source for both.
        """
        self._frame_dbc_sources[(frame_id, channel)] = dbc_source

    def get_frame_dbc_source(self, frame_id: int,
                             channel: int | None = None) -> str:
        """Get source DBC filename for a frame on ``channel`` (id-only fallback)."""
        if channel is not None:
            source = self._frame_dbc_sources.get((frame_id, channel))
            if source:
                return source
        return self._frame_dbc_sources.get((frame_id, None), "")

    def set_frame_name(self, frame_id: int, name: str,
                       channel: int | None = None):
        """Store frame name from DBC (per channel when known)."""
        self._frame_names[(frame_id, channel)] = name

    def get_frame_name(self, frame_id: int,
                       channel: int | None = None) -> str:
        """Get human-readable frame name for this channel (id-only fallback)."""
        if channel is not None:
            name = self._frame_names.get((frame_id, channel))
            if name:
                return name
        return self._frame_names.get((frame_id, None), "")

    def prune_frame_data(self) -> None:
        """Drop payloads no verdict can reference.

        Every protected frame is buffered so a folded RC episode can render
        its first frame's hex dump when it is flushed later, but repeat frames
        of a stuck counter never appear in the report. Pruning after the run
        keeps large traces from retaining one payload per folded frame.
        """
        keep = {
            (getattr(verdict, "channel", 0), verdict.timestamp,
             verdict.frame_id, getattr(verdict, "frame_index", 0))
            for verdict in self.verdicts
        }
        self._frame_data = {
            key: data for key, data in self._frame_data.items() if key in keep}
        self._frame_channels = {
            key: channel for key, channel in self._frame_channels.items()
            if key in keep}

    @property
    def passed(self) -> list[VerifyVerdict]:
        """Verdicts that passed verification."""
        return [v for v in self.verdicts if v.is_pass]

    @property
    def failed(self) -> list[VerifyVerdict]:
        """Verdicts that failed verification."""
        return [v for v in self.verdicts if not v.is_pass]

    @property
    def pass_count(self) -> int:
        """Number of passed verdicts."""
        return len(self.passed)

    @property
    def fail_count(self) -> int:
        """Number of failed verdicts."""
        return len(self.failed)

    @property
    def pass_rate(self) -> float:
        """Pass rate as a float (0.0 - 1.0)."""
        if not self.verdicts:
            return 1.0
        return self.pass_count / len(self.verdicts)

    def summary(self) -> dict:
        """Generate a summary grouped by frame_id and signal."""
        # Count failures per frame_id
        frame_stats: dict[int, dict] = {}
        for v in self.verdicts:
            fid = v.frame_id
            if fid not in frame_stats:
                frame_stats[fid] = {"total": 0, "pass": 0, "fail": 0, "signals": {}}
            frame_stats[fid]["total"] += 1
            if v.is_pass:
                frame_stats[fid]["pass"] += 1
            else:
                frame_stats[fid]["fail"] += 1

        return {
            "total_frames": self.total_frames,
            "total_verdicts": self.total_verdicts,
            "pass_count": self.pass_count,
            "fail_count": self.fail_count,
            "pass_rate": f"{self.pass_rate:.2%}",
            "frames_truncated": self.frames_truncated,
            "frame_limit": self.frame_limit,
            "frame_stats": frame_stats,
        }
