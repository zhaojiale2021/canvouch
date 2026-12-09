"""CI report writing and baseline comparison shared by ``run`` and ``verify``."""

from __future__ import annotations

import json
import re
from pathlib import Path

import click

from cli.common import guard_output_path, write_json_output, write_text_output
from crc_checker.report.ci import build_junit, build_sarif, compare_baseline
from crc_checker.report.serializer import reports_to_dict


def write_ci_reports(reports, junit_path: str | None,
                     sarif_path: str | None, err: bool = False) -> None:
    """Write JUnit XML and/or SARIF for a finished run."""
    if junit_path:
        write_text_output(junit_path, build_junit(reports))
        click.echo(f"JUnit: {junit_path}", err=err)
    if sarif_path:
        write_json_output(sarif_path, build_sarif(reports))
        click.echo(f"SARIF: {sarif_path}", err=err)


def _format_key(key: tuple) -> str:
    trace, frame_id, channel, signal, algorithm = key
    return (f"{trace} 0x{int(frame_id or 0):03X} ch{channel} "
            f"{signal} [{algorithm}]")


def baseline_diff(reports, baseline_path: str, err: bool = False):
    """Compare this run with a previous ``--output json`` document."""
    try:
        payload = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise click.ClickException(
            f"Cannot read baseline {baseline_path}: {exc}") from exc
    if payload.get("schema_version") != 1 or "reports" not in payload:
        raise click.ClickException(
            f"Baseline {baseline_path} is not a canvouch JSON run document "
            "(schema_version 1)")
    current = {"schema_version": 1, **reports_to_dict(reports)}
    diff = compare_baseline(current, payload)
    click.echo(diff.describe(), err=err)
    for key in sorted(diff.new):
        click.echo(f"  NEW: {_format_key(key)}", err=err)
    for key in sorted(diff.fixed):
        click.echo(f"  FIXED: {_format_key(key)}", err=err)
    for key in sorted(diff.unobserved):
        click.echo(f"  UNOBSERVED: {_format_key(key)}", err=err)
    return diff


def guard_baseline_outputs(baseline_path, outputs, html_paths=()):
    """Prevent any output, including split HTML pages, overwriting the baseline."""
    if not baseline_path:
        return
    for output in [*outputs, *html_paths]:
        guard_output_path(output, [baseline_path])
    baseline = Path(baseline_path).resolve()
    for output in html_paths:
        path = Path(output).resolve()
        for existing in path.parent.glob(f"{path.stem}_p*{path.suffix}"):
            if re.fullmatch(re.escape(path.stem) + r"_p[0-9]+",
                            existing.stem, re.IGNORECASE):
                guard_output_path(str(existing), [baseline_path])
        if (baseline.parent == path.parent and baseline.suffix == path.suffix
                and re.fullmatch(re.escape(path.stem) + r"_p[0-9]+",
                                 baseline.stem, re.IGNORECASE)):
            raise click.ClickException(
                f"Refusing to overwrite input file: {baseline_path}")


def coverage_gate(reports, minimum: float | None, err: bool = False) -> bool:
    """Check frame coverage independently for every report and channel."""
    if minimum is None:
        return False
    failed = not reports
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
                click.echo(
                    f"Coverage gate: {Path(report.trace_path).name} CH{channel}: "
                    f"{verified}/{frames} frames ({rate:.2f}%), "
                    f"{protected} protected ID(s); required {minimum:g}% "
                    "and at least one check.", err=err)
    return failed


def protected_id_coverage_gate(reports, minimum: float | None,
                               err: bool = False) -> bool:
    """Gate the fraction of protected IDs reaching a group, not algorithms."""
    if minimum is None:
        return False
    failed = not reports
    for report in reports:
        channels = set(report.channel_frames) | set(report.channel_protected_ids)
        if not channels:
            failed = True
            click.echo(f"Protected ID coverage: {Path(report.trace_path).name}: "
                       "no channels with frames or protection.", err=err)
        for channel in sorted(channels):
            frames = report.channel_frames.get(channel, 0)
            protected = report.channel_protected_ids.get(channel, 0)
            matched = report.channel_matched_ids.get(channel, 0)
            rate = 100.0 * matched / protected if protected else 0.0
            click.echo(
                f"Protected ID coverage: {Path(report.trace_path).name} CH{channel}: "
                f"{matched}/{protected} matched protected IDs ({rate:.2f}%), "
                f"{frames} frames; required {minimum:g}%. "
                "Matching means a frame reached a protection group, "
                "not that any algorithm was checked.", err=err)
            if not frames or not protected or rate < minimum:
                failed = True
    return failed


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


def _signal_channel_coverage(report, channel, expected, minimum, err):
    observed = {(v.protection_group_id, v.algorithm, v.signal_name)
                for v in report.verdicts if v.channel == channel}
    frames = report.channel_frames.get(channel, 0)
    failed = not frames or not any(expected.values())
    for algorithm, signals in expected.items():
        missing = set(signals) - observed
        total = len(signals)
        matched = total - len(missing)
        rate = 100.0 * matched / total if total else None
        click.echo(
            f"Signal coverage: {Path(report.trace_path).name} CH{channel} "
            f"{algorithm}: {matched}/{total} "
            f"({f'{rate:.2f}%' if rate is not None else 'N/A'}); "
            f"{frames} frames; required {minimum:g}% when present. "
            "A verdict counts whether passing or failing.", err=err)
        if total and rate < minimum:
            failed = True
        for key in sorted(missing, key=signals.get):
            click.echo(f"  UNOBSERVED: {signals[key]} "
                       "(no verdict; may be filtered, skipped or unavailable)",
                       err=err)
    return failed


def signal_coverage_gate(reports, protection_map, minimum: float | None,
                         err: bool = False) -> bool:
    """Gate actual verdicts for each configured protection group and algorithm."""
    if minimum is None:
        return False
    failed = not reports
    id_map = protection_map.channel_frame_ids()
    for report in reports:
        channels = set(report.channel_frames) | {ch for ch in id_map if ch is not None}
        if not channels:
            failed = True
            click.echo(f"Signal coverage: {Path(report.trace_path).name}: no channels.",
                       err=err)
        for channel in sorted(channels):
            frame_ids = id_map.get(channel, id_map.get(None, set()))
            expected = _channel_signal_targets(protection_map, channel, frame_ids)
            if _signal_channel_coverage(report, channel, expected, minimum, err):
                failed = True
    return failed
