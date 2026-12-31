"""CI gate evaluation shared by the CLI and the web API.

Every function is pure: it returns whether the gate failed plus the
human-readable lines describing why, and leaves printing to the caller.
"""

from __future__ import annotations

from pathlib import Path

from crc_checker.report.trends import check_sample_stats


def coverage_gate(reports, minimum: float | None) -> tuple[bool, list[str]]:
    """Check frame coverage independently for every report and channel."""
    if minimum is None:
        return False, []
    failed = not reports
    lines: list[str] = []
    for report in reports:
        channels = set(report.channel_frames) | set(report.channel_protected_ids)
        if not channels:
            failed = True
        checked_channels = {verdict.channel for verdict in report.verdicts}
        for channel in sorted(channels):
            frames = report.channel_frames.get(channel, 0)
            verified = report.channel_verified_frames.get(channel, 0)
            protected = report.channel_protected_ids.get(channel, 0)
            rate = 100.0 * verified / frames if frames else 0.0
            if not frames or not protected or not verified or channel not in checked_channels \
                    or rate < minimum:
                failed = True
                lines.append(
                    f"Coverage gate: {Path(report.trace_path).name} CH{channel}: "
                    f"{verified}/{frames} frames ({rate:.2f}%), "
                    f"{protected} protected ID(s); required {minimum:g}% "
                    "and at least one check.")
    return failed, lines


def protected_id_coverage_gate(reports, minimum: float | None) -> tuple[bool, list[str]]:
    """Gate the fraction of protected IDs reaching a group, not algorithms."""
    if minimum is None:
        return False, []
    failed = not reports
    lines: list[str] = []
    for report in reports:
        channels = set(report.channel_frames) | set(report.channel_protected_ids)
        if not channels:
            failed = True
            lines.append(f"Protected ID coverage: {Path(report.trace_path).name}: "
                         "no channels with frames or protection.")
        for channel in sorted(channels):
            frames = report.channel_frames.get(channel, 0)
            protected = report.channel_protected_ids.get(channel, 0)
            matched = report.channel_matched_ids.get(channel, 0)
            rate = 100.0 * matched / protected if protected else 0.0
            lines.append(
                f"Protected ID coverage: {Path(report.trace_path).name} CH{channel}: "
                f"{matched}/{protected} matched protected IDs ({rate:.2f}%), "
                f"{frames} frames; required {minimum:g}%. "
                "Matching means a frame reached a protection group, "
                "not that any algorithm was checked.")
            if not frames or not protected or rate < minimum:
                failed = True
    return failed, lines


def _channel_signal_targets(protection_map, channel, frame_ids):
    targets = {"crc": {}, "rolling_counter": {}}
    for frame_id in sorted(frame_ids):
        for index, group in enumerate(
                protection_map.get_protections(frame_id, channel), start=1):
            for algorithm, signal in (
                    ("crc", group.checksum_signal or group.unavailable_checksum_signal),
                    ("rolling_counter", group.rolling_counter_signal)):
                if signal is not None:
                    key = (id(group), algorithm, signal.name)
                    targets[algorithm][key] = (
                        f"0x{frame_id:03X}/{signal.name}/group{index}")
    return targets


def _signal_channel_coverage(report, channel, expected, minimum, lines):
    observed = {(v.protection_group_id, v.algorithm, v.signal_name)
                for v in report.verdicts if v.channel == channel}
    frames = report.channel_frames.get(channel, 0)
    failed = not frames or not any(expected.values())
    for algorithm, signals in expected.items():
        missing = set(signals) - observed
        total = len(signals)
        matched = total - len(missing)
        rate = 100.0 * matched / total if total else None
        lines.append(
            f"Signal coverage: {Path(report.trace_path).name} CH{channel} "
            f"{algorithm}: {matched}/{total} "
            f"({f'{rate:.2f}%' if rate is not None else 'N/A'}); "
            f"{frames} frames; required {minimum:g}% when present. "
            "A verdict counts whether passing or failing.")
        if total and rate < minimum:
            failed = True
        for key in sorted(missing, key=signals.get):
            lines.append(f"  UNOBSERVED: {signals[key]} "
                         "(no verdict; may be filtered, skipped or unavailable)")
    return failed


def signal_coverage_gate(reports, protection_map,
                         minimum: float | None) -> tuple[bool, list[str]]:
    """Gate actual verdicts for each configured protection group and algorithm."""
    if minimum is None:
        return False, []
    failed = not reports
    lines: list[str] = []
    id_map = protection_map.channel_frame_ids()
    for report in reports:
        channels = set(report.channel_frames) | {ch for ch in id_map if ch is not None}
        if not channels:
            failed = True
            lines.append(f"Signal coverage: {Path(report.trace_path).name}: no channels.")
        for channel in sorted(channels):
            frame_ids = id_map.get(channel, id_map.get(None, set()))
            expected = _channel_signal_targets(protection_map, channel, frame_ids)
            if _signal_channel_coverage(report, channel, expected, minimum, lines):
                failed = True
    return failed, lines


def exit_failures(  # pylint: disable=too-many-arguments
        reports, fail_on_failure: bool, min_pass_rate: float | None,
                  allow_empty: bool = False, allow_truncated: bool = False, *,
                  gate_requested: bool = False, coverage_failure: bool = False,
                  require_each_report: bool = False) -> list[str]:
    """Reasons the run should fail a CI gate (empty list = pass).

    ``fail_on_failure`` catches any failed check; ``min_pass_rate`` applies to
    the aggregate across all reports. Gated runs with no checks or a truncated
    trace fail closed unless explicitly allowed.
    """
    stats = [check_sample_stats(report) for report in reports]
    passed = sum(item[0] for item in stats)
    total = sum(item[1] for item in stats)
    failed = total - passed
    gate_requested = (gate_requested or fail_on_failure
                      or min_pass_rate is not None)
    rate = (passed / total * 100.0) if total else 100.0
    reasons: list[str] = []
    if gate_requested and not allow_empty and (
            total == 0 or (require_each_report and any(item[1] == 0 for item in stats))):
        reasons.append("no checks were performed")
    if (gate_requested and not allow_truncated
            and any(report.frames_truncated for report in reports)):
        reasons.append("a trace hit its frame cap")
    if coverage_failure:
        reasons.append("coverage gate failed")
    if fail_on_failure and failed:
        reasons.append(f"{failed} check(s) failed")
    if min_pass_rate is not None and rate < min_pass_rate:
        reasons.append(f"pass rate {rate:.2f}% is below {min_pass_rate:g}%")
    return reasons
