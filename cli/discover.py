"""``canvouch discover`` — recover a project configuration from DBC + trace."""

from __future__ import annotations

import json
from pathlib import Path

import click

from cli.common import guard_output_path, prepare_output_path, write_json_output
from crc_checker.config import RunConfig, load_config
from crc_checker.discover import (CONFIDENT_PASS_RATE, DEFAULT_MAX_FRAMES,
                                  DEFAULT_MIN_FRAMES, discover_groups,
                                  write_discovered_config)


def _build_config(config_path, dbc_paths, trace_paths, dataid_json):
    """RunConfig + optional raw base config for the discovered output."""
    if config_path:
        raw = json.loads(Path(config_path).read_text(encoding="utf-8"))
        cfg = load_config(config_path)
        if dbc_paths:
            cfg.dbc = ""
            cfg.dbcs = list(dbc_paths)
        if dataid_json:
            cfg.dataid_json = dataid_json
        if trace_paths:
            cfg.traces = list(trace_paths)
        return cfg, raw
    if not dbc_paths:
        raise click.UsageError("Provide --dbc (or --config).")
    cfg = RunConfig()
    cfg.dbcs = list(dbc_paths)
    cfg.traces = list(trace_paths)
    # Start from the DBC's own hints: comments name profiles/algorithms and
    # the checksum width narrows the profile guess to P01/P05.
    cfg.crc_auto_classify = True
    cfg.crc_profile_by_width = True
    if dataid_json:
        cfg.dataid_json = dataid_json
    return cfg, None


def _print_group(group) -> None:
    state = "OK" if group.confident else ("AMBIGUOUS" if group.ambiguous else "??")
    channel = f" channel={group.channel}" if group.channel is not None else ""
    click.echo(f"[{state}]{channel} 0x{group.frame_id:03X} {group.frame_name} / "
               f"{group.checksum_name} ({group.signal_length} bits, "
               f"{group.frames_available} frames)")
    for index, candidate in enumerate(group.candidates[:3]):
        marker = "->" if index == 0 and group.confident else "  "
        profile = f" profile={candidate.profile}" if candidate.profile else ""
        preset = candidate.preset or "custom"
        dataid = (f" DataID=0x{candidate.dataid:04X}"
                  if candidate.dataid is not None else "")
        range_text = candidate.crc_range.mode if candidate.crc_range else "auto"
        click.echo(f"  {marker} {preset}{profile}{dataid} "
                   f"[{range_text}] {candidate.matched}/{candidate.frames} "
                   f"({candidate.pass_rate:.1%})")
    if group.warning:
        click.echo(f"     warning: {group.warning}")


@click.command("discover")
@click.option("-c", "--config", "config_path",
              type=click.Path(exists=True, dir_okay=False), default=None,
              help="Existing config to use as the starting point.")
@click.option("-d", "--dbc", "dbc_paths", multiple=True,
              type=click.Path(exists=True),
              help="DBC file or directory (repeatable).")
@click.option("-t", "--trace", "trace_paths", multiple=True, required=True,
              type=click.Path(exists=True, dir_okay=False),
              help="Trace file to inspect (repeatable).")
@click.option("--dataid-json", type=click.Path(exists=True, dir_okay=False),
              default=None, help="Preprocessed DataID JSON.")
@click.option("--max-frames", default=DEFAULT_MAX_FRAMES, show_default=True,
              type=click.IntRange(min=1),
              help="Frames inspected per protection group.")
@click.option("--min-frames", default=DEFAULT_MIN_FRAMES, show_default=True,
              type=click.IntRange(min=1),
              help="Frames below which a candidate is not trusted.")
@click.option("--min-pass-rate", default=CONFIDENT_PASS_RATE, show_default=True,
              type=click.FloatRange(min=0.0, max=1.0),
              help="Share of frames a candidate must reproduce.")
@click.option("-o", "--output", "output_path", default="discovered_config.json",
              show_default=True, type=click.Path(dir_okay=False),
              help="Write the discovered configuration here.")
@click.option("--json", "json_path", type=click.Path(dir_okay=False),
              default=None, help="Write the full candidate table as JSON.")
def discover_cmd(config_path, dbc_paths, trace_paths, dataid_json,  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
                 max_frames, min_frames, min_pass_rate, output_path,
                 json_path):
    """Infer the protection configuration a DBC + trace actually uses.

    Ranks presets, built-in E2E profiles and CRCRanges by the share of frames
    they reproduce, then writes a ready-to-run config. Groups without a
    confident candidate are listed as skipped instead of guessed.
    """
    try:
        cfg, base_raw = _build_config(config_path, dbc_paths, trace_paths,
                                      dataid_json)
        cfg.resolve_paths()
        resolved_traces = cfg.get_trace_paths()
        report = discover_groups(
            cfg, resolved_traces, max_frames=max_frames,
            min_frames=min_frames, min_pass_rate=min_pass_rate)
    except (OSError, ValueError, TypeError) as exc:
        raise click.ClickException(f"Cannot discover configuration: {exc}") from exc

    if not report.groups:
        click.echo("No checksum signal was found in the DBC.")
        return

    for group in report.groups:
        _print_group(group)

    guard_output_path(output_path, [*cfg.get_dbc_paths(), *resolved_traces,
                                    config_path or ""])
    prepare_output_path(output_path)
    try:
        written_config = write_discovered_config(report, output_path, base_raw)
    except OSError as exc:
        raise click.ClickException(
            f"Cannot write {output_path}: {exc}") from exc

    confident = len(report.confident_groups)
    click.echo(f"\nDiscovered {confident}/{len(report.groups)} group(s) "
               f"confidently.")
    click.echo(f"Config: {output_path}")
    if json_path:
        write_json_output(json_path, report.to_dict())
        click.echo(f"JSON: {json_path}")
    if written_config["crc"].get("skip"):
        click.echo("Skipped groups are explicit in crc.skip; review them "
                   "before relying on the generated config. Global config keys "
                   "shared by conflicting groups are also skipped.")
