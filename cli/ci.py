"""CI report writing and baseline comparison shared by ``run`` and ``verify``."""

from __future__ import annotations

import json
from pathlib import Path

import click

from cli.common import write_json_output, write_text_output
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
    return diff
