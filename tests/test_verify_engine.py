"""Tests for the DLC gate in VerifyEngine: a frame whose length differs from
the DBC definition is a same-ID message from another bus (mixed traces) and
must be skipped instead of verified with the wrong protection config.

Regression for the radar-tool false CRC errors: a 5-channel bench trace
carried vehicle-CANFD 64B P05 frames colliding with 30B radar P01 message
IDs; the radar-only DBC got assigned to every channel and the CANFD frames
all failed the P01 check.
"""

from __future__ import annotations

import pytest

from crc_checker.core.models import CRCRange
from crc_checker.crc.presets import get_preset
from crc_checker.dbc.models import DBCProtectionMap, MessageProtection, SignalInfo
from crc_checker.protect.checksum import CRCVerifier
from crc_checker.protect.rolling_counter import RollingCounterVerifier
from crc_checker.report.html import write_html
from crc_checker.trace.reader import CanFrame
from crc_checker.verify.cancellation import CancellationToken, VerificationCancelled
from crc_checker.verify.engine import VerifyEngine


def _build_map(dlc: int) -> DBCProtectionMap:
    """One message with a CRC group whose DBC-defined DLC is ``dlc``."""
    pm = DBCProtectionMap()
    prot = MessageProtection(frame_id=0x160, frame_name="BCS_2_A", dlc=dlc)
    prot.pair_suffix = "BCS_2"
    prot.checksum_signal = SignalInfo(name="BCS_2_CRC", start_bit=0, length=8)
    pm.messages = {0x160: [prot]}
    return pm


def _frame(dlc: int, data: bytes | None = None, channel: int = 0) -> CanFrame:
    return CanFrame(timestamp=1.0, arbitration_id=0x160, dlc=dlc,
                    data=data or bytes(dlc), channel=channel)


class _Reader:  # pylint: disable=too-few-public-methods
    """Minimal TraceReader stand-in yielding preset frames."""

    def __init__(self, frames):
        self._frames = frames
        self.file_path = "synthetic.blf"

    def frames(self):
        """Yield the preset frames (TraceReader interface)."""
        yield from self._frames


class TestDuplicateTimestamps:
    """Two distinct frames sharing a timestamp must stay separate."""

    def test_duplicate_timestamp_frames_keep_own_payloads(self, tmp_path):
        """Each verdict points at its own frame payload and HTML section."""
        pm = DBCProtectionMap()
        prot = MessageProtection(frame_id=0x100, frame_name="Msg", dlc=8)
        prot.pair_suffix = "Msg"
        prot.checksum_signal = SignalInfo(name="Msg_CRC", start_bit=0, length=8)
        prot.crc_params = get_preset("CRC8/SAE-J1850-ZERO")
        prot.crc_range = CRCRange(mode="exclude_crc")
        pm.messages = {0x100: [prot]}
        frames = [
            CanFrame(timestamp=1.0, arbitration_id=0x100, dlc=8, data=bytes(8)),
            CanFrame(timestamp=1.0, arbitration_id=0x100, dlc=8,
                     data=b"\xaa" * 8),
        ]
        report = VerifyEngine(pm, algorithms=[CRCVerifier()]).run(_Reader(frames))
        assert [verdict.frame_index for verdict in report.verdicts] == [1, 2]
        assert report.get_frame_data(1.0, 0x100, 0, 1) == bytes(8)
        assert report.get_frame_data(1.0, 0x100, 0, 2) == b"\xaa" * 8

        path = tmp_path / "report.html"
        write_html(report, str(path))
        assert path.read_text(encoding="utf-8").count('class="frame-section') == 2

    def test_duplicate_timestamp_rc_episode_keeps_first_failure_payload(self):
        """A folded RC episode keeps the frame it started on, not the last one."""
        pm = DBCProtectionMap()
        prot = MessageProtection(frame_id=0x100, frame_name="Msg", dlc=8)
        prot.pair_suffix = "Msg"
        prot.rolling_counter_signal = SignalInfo(
            name="Msg_Cnt", start_bit=0, length=8)
        pm.messages = {0x100: [prot]}
        frames = [CanFrame(timestamp=1.0, arbitration_id=0x100, dlc=8,
                           data=bytes(8)) for _ in range(3)]
        report = VerifyEngine(
            pm, algorithms=[RollingCounterVerifier()]).run(_Reader(frames))
        assert {v.frame_index for v in report.verdicts} == {1, 2}
        folded = next(v for v in report.verdicts if v.frame_index == 2)
        assert folded.repeat_count == 2
        assert report.get_frame_data(1.0, 0x100, 0, 1) == bytes(8)
        assert report.get_frame_data(1.0, 0x100, 0, 2) == bytes(8)
        assert report.get_frame_data(1.0, 0x100, 0, 3) is None


class TestDlcGate:
    """DLC gate: same-ID foreign frames (different length) must be skipped."""

    def test_dlc_mismatch_skipped(self):
        """64B frames are foreign (vehicle CANFD) — no verdicts, counted as skipped."""
        engine = VerifyEngine(_build_map(dlc=32), algorithms=[])
        reader = _Reader([_frame(32), _frame(64), _frame(64)])
        report = engine.run(reader)
        assert not report.verdicts
        assert report.total_frames == 3
        assert report.dlc_mismatch_skipped == 2

    def test_dlc_match_verified(self):
        """Matching-dlc frames still reach the algorithms (no skip counted)."""
        engine = VerifyEngine(_build_map(dlc=32), algorithms=[])
        reader = _Reader([_frame(32)])
        report = engine.run(reader)
        # No algorithms configured → no verdicts, but the group was reached
        assert report.dlc_mismatch_skipped == 0

    def test_unknown_dlc_not_gated(self):
        """Groups with DLC 0 (unknown) verify frames of any length."""
        engine = VerifyEngine(_build_map(dlc=0), algorithms=[])
        reader = _Reader([_frame(8), _frame(64)])
        report = engine.run(reader)
        assert report.dlc_mismatch_skipped == 0

    def test_partial_match_keeps_matching_group(self):
        """Multi-group frames verify with the matching group only."""
        pm = DBCProtectionMap()
        p_radar = MessageProtection(frame_id=0x160, frame_name="BCS_2_A", dlc=32)
        p_radar.pair_suffix = "BCS_2"
        p_radar.checksum_signal = SignalInfo(name="BCS_2_CRC", start_bit=0, length=8)
        p_other = MessageProtection(frame_id=0x160, frame_name="BCS_2_C", dlc=64)
        p_other.pair_suffix = "BCS_2C"
        p_other.checksum_signal = SignalInfo(name="BCS_2C_CRC", start_bit=0, length=8)
        pm.messages = {0x160: [p_radar, p_other]}
        engine = VerifyEngine(pm, algorithms=[])
        reader = _Reader([_frame(64)])
        report = engine.run(reader)
        assert report.dlc_mismatch_skipped == 0

class TestFrameProgressAndCancellation:
    """Progress counts every eligible frame and cancellation stops iteration."""

    def test_progress_counts_frames_without_protection_groups(self):
        """Unknown frame IDs are counted and reported to progress callbacks."""
        engine = VerifyEngine(DBCProtectionMap(), algorithms=[])
        seen = []
        report = engine.run(
            _Reader([_frame(8)] * 4),
            progress_callback=lambda n, _: seen.append(n))
        assert report.total_frames == 4
        assert seen == [1, 2, 3, 4]

    def test_cancellation_stops_at_next_eligible_frame(self):
        """Cancellation from a callback prevents the following frame processing."""
        engine = VerifyEngine(DBCProtectionMap(), algorithms=[])
        token = CancellationToken()
        seen = []

        def request_cancel(processed, _total):
            seen.append(processed)
            if processed == 3:
                token.cancel()

        with pytest.raises(VerificationCancelled) as caught:
            engine.run(_Reader([_frame(8)] * 10),
                       progress_callback=request_cancel,
                       cancellation_token=token)
        assert caught.value.processed_frames == 3
        assert seen == [1, 2, 3]

    def test_cancellation_ignores_filtered_out_frame_ids(self):
        """Frame-ID filtered records do not poll or count as processed frames."""
        engine = VerifyEngine(DBCProtectionMap(), algorithms=[])
        token = CancellationToken()
        token.cancel()
        report = engine.run(_Reader([_frame(8)]), frame_ids=[0x999],
                            cancellation_token=token)
        assert report.total_frames == 0


class TestFrameCap:
    """A frame cap must be visible on the report, never silent."""

    def test_cap_marks_report_truncated(self):
        """Stopping early because another frame exists sets the flags."""
        engine = VerifyEngine(_build_map(dlc=8), algorithms=[])
        report = engine.run(_Reader([_frame(8)] * 3), max_frames=2)
        assert report.total_frames == 2
        assert report.frames_truncated is True
        assert report.frame_limit == 2

    def test_exact_cap_is_not_truncation(self):
        """A trace that ends exactly at the cap was fully verified."""
        engine = VerifyEngine(_build_map(dlc=8), algorithms=[])
        report = engine.run(_Reader([_frame(8)] * 2), max_frames=2)
        assert report.frames_truncated is False
        assert report.frame_limit is None
