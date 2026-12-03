"""``canvouch recalc`` / ``canvouch protect`` — write expected checksums."""

from __future__ import annotations

import re
from pathlib import Path

import click

from cli.common import guard_output_path, parse_ids, write_json_output
from crc_checker.config import load_config
from crc_checker.core.models import CanFrame
from crc_checker.protect.base import filter_by_dlc
from crc_checker.protect.writer import (
    expected_checksum,
    protect_payload,
    rewrite_trace,
)
from crc_checker.verify.runner import RunnerError, build_protection_map


def _build_setup(config_path, trace_sample):
    try:
        cfg = load_config(config_path)
        setup = build_protection_map(cfg, trace_sample=trace_sample)
    except (OSError, ValueError, KeyError, TypeError, re.error,
            RunnerError) as exc:
        raise click.ClickException(str(exc)) from exc
    return cfg, setup


@click.command("recalc")
@click.option("-c", "--config", "config_path", required=True,
              type=click.Path(exists=True, dir_okay=False))
@click.option("-t", "--trace", "trace_files", multiple=True,
              type=click.Path(exists=True, dir_okay=False),
              help="Trace(s) to rewrite; defaults to the config's traces.")
@click.option("-o", "--output", required=True,
              type=click.Path(file_okay=True, dir_okay=True),
              help="Output file, or directory when several traces are rewritten.")
@click.option("--id", "ids", multiple=True,
              help="Only rewrite this CAN id (0x123 or 291; repeatable).")
def recalc_cmd(config_path, trace_files, output, ids):  # pylint: disable=too-many-locals
    """Recompute checksums and rewrite the trace (ASC/BLF)."""
    traces = list(trace_files)
    try:
        cfg = load_config(config_path)
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not traces:
        traces = list(cfg.traces)
    if not traces:
        raise click.ClickException("No trace configured; pass -t/--trace.")
    cfg, setup = _build_setup(config_path, traces)
    id_filter = parse_ids(ids)

    out = Path(output)
    targets: list[tuple[str, Path]] = []
    if len(traces) > 1:
        if not out.is_dir():
            raise click.ClickException(
                "With several traces, -o/--output must be a directory.")
        targets = [(path, out / Path(path).name) for path in traces]
    else:
        target = out / Path(traces[0]).name if out.is_dir() else out
        targets = [(traces[0], target)]

    seen: set[Path] = set()
    for _source, target in targets:
        resolved = target.resolve()
        if resolved in seen:
            raise click.ClickException(
                f"Output path collision: {target} would be written twice.")
        seen.add(resolved)

    for source, target in targets:
        try:
            stats = rewrite_trace(
                source, str(target), setup.protection_map, ids=id_filter,
                default_params=cfg.build_crc_params())
        except (ValueError, OSError) as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(f"{source} -> {target}")
        click.echo(f"  frames: {stats.frames}, rewritten: "
                   f"{stats.modified_frames}, checksums: {stats.checksums}")
        if stats.unconverged_frames:
            click.echo(f"  WARNING: {stats.unconverged_frames} frame(s) have "
                       "overlapping checksum ranges without a fixed point; "
                       "their checksums may not verify.", err=True)


def _parse_payload(value: str) -> bytes:
    cleaned = re.sub(r'0[xX]|[\s,;:_-]', '', value)
    try:
        data = bytes.fromhex(cleaned)
    except ValueError as exc:
        raise click.BadParameter(
            f"{value!r} is not a hex payload") from exc
    if not data:
        raise click.BadParameter("payload is empty")
    return data


@click.command("protect")
@click.option("-c", "--config", "config_path", required=True,
              type=click.Path(exists=True, dir_okay=False))
@click.option("--id", "frame_id", required=True,
              help="CAN id (0x123 or 291).")
@click.option("--data", "payload", required=True,
              help="Input payload as hex ('00 01 02 ...' or '000102...').")
@click.option("--channel", default=0, show_default=True, type=int)
@click.option("-t", "--trace", "trace_files", multiple=True,
              type=click.Path(exists=True, dir_okay=False),
              help="Trace sample for per-channel DBC selection (multi-DBC).")
@click.option("--json", "json_path", type=click.Path(dir_okay=False),
              default=None)
def protect_cmd(config_path, frame_id, payload, channel, trace_files, json_path):  # pylint: disable=too-many-locals,too-many-arguments,too-many-positional-arguments
    """Compute checksums for one payload and print the protected frame."""
    try:
        numeric_id = int(frame_id, 0)
    except ValueError as exc:
        raise click.BadParameter(
            f"{frame_id!r} is not a CAN id (use 0x123 or 291)") from exc
    data = _parse_payload(payload)
    guard_output_path(json_path, [config_path, *trace_files])
    cfg, setup = _build_setup(config_path, list(trace_files) or None)
    default_params = cfg.build_crc_params()
    protections = setup.protection_map.get_protections(numeric_id, channel)
    protections = filter_by_dlc(protections, len(data))
    if not protections:
        raise click.ClickException(
            f"No protection group for 0x{numeric_id:03X} (channel {channel}).")

    frame = CanFrame(timestamp=0.0, arbitration_id=numeric_id,
                     dlc=len(data), data=data, is_fd=len(data) > 8,
                     channel=channel)
    protected, written, converged = protect_payload(
        frame, protections, default_params)
    groups = []
    for protection in protections:
        result = expected_checksum(frame, protection, default_params)
        if protection.checksum_signal is None or result is None:
            continue
        groups.append({
            "signal": protection.checksum_signal.name,
            "algorithm": (protection.crc_params.name
                          if protection.crc_params else ""),
            "value": result[0],
            "hex": f"0x{result[0]:X}",
            "dataid": protection.dataid,
        })

    click.echo(f"0x{numeric_id:03X} ch={channel} len={len(data)} "
               f"checksums={written}")
    click.echo("  input:     " + " ".join(f"{byte:02X}" for byte in data))
    click.echo("  protected: " + " ".join(f"{byte:02X}" for byte in protected))
    for group in groups:
        click.echo(f"  {group['signal']}: {group['algorithm']} -> "
                   f"{group['hex']}")
    if not converged:
        click.echo("  WARNING: overlapping checksum ranges did not converge; "
                   "the protected frame may not verify.", err=True)

    if json_path:
        write_json_output(json_path, {
            "frame_id": f"0x{numeric_id:03X}",
            "channel": channel,
            "input": " ".join(f"{byte:02X}" for byte in data),
            "protected": " ".join(f"{byte:02X}" for byte in protected),
            "groups": groups,
        })
        click.echo(f"JSON: {json_path}")
