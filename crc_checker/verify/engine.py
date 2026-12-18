"""Verification orchestration engine."""

from __future__ import annotations
from typing import TYPE_CHECKING
from crc_checker.trace.reader import TraceReader
from crc_checker.dbc.models import DBCProtectionMap
from crc_checker.verify.cancellation import CancellationToken
from crc_checker.verify.models import VerifyReport
from crc_checker.protect.base import filter_by_dlc, filter_by_mux
from crc_checker.protect.rolling_counter import RollingCounterVerifier

if TYPE_CHECKING:
    from crc_checker.protect.base import ProtectionAlgorithm


class VerifyEngine:
    """Orchestrates verification across all frames and protection algorithms.

    Assembles protection algorithms (CRC, Rolling Counter, etc.) and runs them
    against every frame in a trace, grouped by CAN ID.
    """

    def __init__(self,
                 protection_map: DBCProtectionMap,
                 algorithms: list[ProtectionAlgorithm] | None = None):
        self.protection_map = protection_map
        self.algorithms: list[ProtectionAlgorithm] = algorithms or []

    @staticmethod
    def _filter_by_dlc(protections: list, frame) -> list:
        """Keep protection groups whose DLC fits the frame.

        A frame whose length differs from the DBC definition is a same-ID
        message from another bus (mixed traces: radar DBC vs vehicle CANFD,
        e.g. 64B P05 frames colliding with 30B radar P01 messages) — verify
        it with the wrong config and every frame fails. Groups with DLC 0
        (unknown) are never gated.
        """
        return filter_by_dlc(protections, frame.dlc)

    def run(self, reader: TraceReader,  # pylint: disable=too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-nested-blocks,too-many-statements
            frame_ids: list[int] | None = None,
            max_frames: int | None = None,
            progress_callback=None,
            cancellation_token: CancellationToken | None = None) -> VerifyReport:
        """Run verification on all frames in the trace.

        Args:
            reader: TraceReader yielding CanFrame objects.
            frame_ids: Optional list of CAN IDs to filter (None = all).
            max_frames: Optional limit on total frames processed.
            progress_callback: Optional callback(processed_count, total_count).
            cancellation_token: Optional cooperative cancellation signal. The
                frame loop checks it at every eligible frame boundary.

        Returns:
            VerifyReport with all verification results.
        """
        report = VerifyReport(
            dbc_path=self.protection_map.dbc_path,
            trace_path=reader.file_path,
        )
        # RC series are per-run: continuity state may span several trace files
        # (algorithms are reused), but each report's trend data must reflect
        # only its own trace.
        self._reset_rc_series()
        # Pre-populate frame names and DBC sources from protection map
        for fid, prots in self.protection_map.messages.items():
            if prots:
                report.set_frame_name(fid, prots[0].frame_name)
                if prots[0].dbc_source:
                    report.set_frame_dbc_source(fid, prots[0].dbc_source)

        target_ids = set(frame_ids) if frame_ids else set()
        frame_count = 0
        frame_positions: dict[tuple, int] = {}

        # pylint: disable=too-many-nested-blocks
        for frame in reader.frames():
            # Filter by CAN ID (empty set = no filter)
            if target_ids and frame.arbitration_id not in target_ids:
                continue

            # Cancellation is cooperative: parser iteration and the current
            # frame are not interrupted, but every eligible frame boundary is
            # checked, including frames with no protection groups.
            if cancellation_token is not None:
                cancellation_token.raise_if_cancelled(frame_count)

            # Reaching this branch means at least one more frame exists, so
            # the report can honestly say the trace was cut short.
            if max_frames and frame_count >= max_frames:
                report.frames_truncated = True
                report.frame_limit = max_frames
                break

            frame_count += 1
            frame.frame_index = frame_count
            report.total_frames = frame_count
            channel = frame.channel
            report.channel_frames[channel] = (
                report.channel_frames.get(channel, 0) + 1)
            report.channel_observed_ids.setdefault(
                channel, set()).add(frame.arbitration_id)

            # Find protection groups for this frame (channel-aware)
            protections = self.protection_map.get_protections(
                frame.arbitration_id, channel=frame.channel)
            if protections:
                matched = self._filter_by_dlc(protections, frame)
                if not matched:
                    report.dlc_mismatch_skipped += 1
                protections = matched
            if protections:
                protections = filter_by_mux(protections, frame.data)
            if not protections:
                if progress_callback:
                    progress_callback(frame_count, None)
                if cancellation_token is not None:
                    cancellation_token.raise_if_cancelled(frame_count)
                continue

            report.channel_verified_frames[channel] = (
                report.channel_verified_frames.get(channel, 0) + 1)
            report.channel_verified_ids.setdefault(
                channel, set()).add(frame.arbitration_id)

            # Store frame data for hex-dump display (include channel). Only
            # frames with protection groups can appear in the report, so
            # buffering every ordinary frame wasted memory on large traces.
            frame_positions.setdefault(
                (frame.timestamp, frame.arbitration_id, frame.channel),
                frame_count)
            report.add_frame_data(frame.timestamp, frame.arbitration_id, frame.data,
                                  channel=frame.channel, frame_index=frame_count)
            # Channel-aware labels: the same ID can come from different DBCs
            # on different buses (vehicle + radar) with different names.
            report.set_frame_name(frame.arbitration_id, protections[0].frame_name,
                                  frame.channel)
            if protections[0].dbc_source:
                report.set_frame_dbc_source(frame.arbitration_id,
                                            protections[0].dbc_source,
                                            frame.channel)

            # Run each algorithm on each protection group
            current_key = (frame.timestamp, frame.arbitration_id, frame.channel)
            for prot in protections:
                for algo in self.algorithms:
                    result = algo.verify(frame, prot)
                    if result is not None:
                        verdicts = result if isinstance(result, list) else [result]
                        for verdict in verdicts:
                            if verdict.protection_group_id is None:
                                verdict.protection_group_id = id(prot)
                            # Built-in algorithms stamp the current frame's
                            # frame_index at verdict creation, so a folded RC
                            # verdict keeps the frame it started on (and
                            # duplicate-timestamp frames stay separate).
                            self._stamp_frame_index(
                                verdict, current_key, frame_count, frame_positions)
                        report.verdicts.extend(verdicts)
                        report.total_verdicts += len(verdicts)

            if progress_callback:
                progress_callback(frame_count, None)
            if cancellation_token is not None:
                cancellation_token.raise_if_cancelled(frame_count)

        # Emit verdicts that stateful algorithms held back for folding.
        for algo in self.algorithms:
            pending = algo.flush()
            if pending:
                for verdict in pending:
                    # Folded verdicts are created inside the stateful algorithm
                    # and normally carry the original frame_index; fall back to
                    # the timestamp map for custom algorithms.
                    if not getattr(verdict, "frame_index", 0):
                        verdict.frame_index = frame_positions.get(
                            (verdict.timestamp, verdict.frame_id,
                             verdict.channel), 0)
                report.verdicts.extend(pending)
                report.total_verdicts += len(pending)

        # Folded RC repeats produce no verdict, so their payloads are never
        # rendered; keeping them would retain one frame copy per stuck counter.
        report.prune_frame_data()

        # Collect the RC value series (every frame) for the HTML trend charts
        self._collect_rc_series(report)
        self._collect_coverage(report)

        return report

    @staticmethod
    def _stamp_frame_index(verdict, current_key: tuple, current_index: int,
                           frame_positions: dict) -> None:
        """Give a verdict its source frame's trace position.

        Built-in algorithms already set ``frame_index`` from the frame they
        created the verdict for. Custom algorithms may leave it at 0: a verdict
        matching the frame being processed belongs to that frame, otherwise fall
        back to the first frame with the same timestamp/id/channel.
        """
        if getattr(verdict, "frame_index", 0):
            return
        key = (verdict.timestamp, verdict.frame_id, verdict.channel)
        verdict.frame_index = (current_index if key == current_key
                               else frame_positions.get(key, current_index))

    def _reset_rc_series(self) -> None:
        """Drop RC series state (per-run; RC continuity state survives)."""
        for algo in self.algorithms:
            if isinstance(algo, RollingCounterVerifier):
                algo.reset_series()

    def _collect_rc_series(self, report: VerifyReport) -> None:
        """Copy the RC verifiers' per-signal value series onto the report."""
        for algo in self.algorithms:
            if isinstance(algo, RollingCounterVerifier):
                for key, points in algo.get_series().items():
                    report.rc_series.setdefault(key, []).extend(points)
                report.rc_series_meta.update(algo.get_series_meta())

    def _collect_coverage(self, report: VerifyReport) -> None:
        """Summarise which IDs/feeds were actually verified per channel.

        A trace whose second channel starts after the DBC-sampling window can
        otherwise look clean while nothing on that channel was checked. The
        per-channel ratios and ``coverage_warnings`` make that explicit.
        """
        id_map = self.protection_map.channel_frame_ids()
        names = self.protection_map.channel_dbc_names()
        fallback_ids = id_map.get(None)
        for channel in sorted(report.channel_frames):
            protected = id_map.get(channel, fallback_ids)
            protected = protected if protected is not None else set()
            observed = report.channel_observed_ids.get(channel, set())
            verified = report.channel_verified_ids.get(channel, set())
            # An ID is unverified only when no frame of it ever reached a
            # protection group: one DLC/mux-skipped frame must not erase a
            # verified ID from the matched set.
            report.channel_unverified_ids[channel] = observed - verified
            matched = protected & verified
            report.channel_protected_ids[channel] = len(protected)
            report.channel_matched_ids[channel] = len(matched)
            report.channel_dbc[channel] = names.get(
                channel, names.get(None, ""))
            frames = report.channel_frames[channel]
            if protected and len(matched) / len(protected) < 0.5:
                report.coverage_warnings.append({
                    "channel": channel, "code": "low_match",
                    "matched": len(matched), "protected": len(protected)})
            if not protected and frames:
                report.coverage_warnings.append({
                    "channel": channel, "code": "no_protection",
                    "frames": frames})
        # Channels that have a DBC but no frames in this trace: reported, not
        # silently omitted (the road-map's late-starting second channel).
        for channel in sorted(key for key in id_map if key is not None):
            if channel in report.channel_frames:
                continue
            protected = id_map[channel]
            report.channel_protected_ids[channel] = len(protected)
            report.channel_matched_ids[channel] = 0
            report.channel_dbc[channel] = names.get(channel, "")
            if protected:
                report.coverage_warnings.append({
                    "channel": channel, "code": "no_frames",
                    "protected": len(protected)})

    def reset(self):
        """Reset all stateful algorithms (e.g., RC state)."""
        for algo in self.algorithms:
            algo.reset()
