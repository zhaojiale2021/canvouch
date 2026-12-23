"""``canvouch extract`` — keep selected CAN ids in a new ASC/BLF trace."""

from __future__ import annotations

from pathlib import Path

import click

from cli.common import output_targets, parse_ids
from crc_checker.protect.writer import extract_trace


@click.command("extract")
@click.option("-t", "--trace", "trace_files", multiple=True, required=True,
              type=click.Path(exists=True, dir_okay=False),
              help="Trace file(s) to read.")
@click.option("--id", "ids", multiple=True, required=True,
              help="CAN id to keep (0x123 or 291; repeatable).")
@click.option("-o", "--output", "output_path", required=True,
              type=click.Path(file_okay=True, dir_okay=True),
              help="Output .asc/.blf, or directory when several traces are given.")
def extract_cmd(trace_files, ids, output_path):
    """Extract selected CAN ids from traces into new ASC/BLF files."""
    id_filter = parse_ids(ids)
    for source, target in output_targets(trace_files, output_path):
        if Path(source).resolve() == target.resolve():
            raise click.ClickException(
                f"Refusing to overwrite input file: {source}")
        try:
            stats = extract_trace(source, str(target), id_filter)
        except (ValueError, OSError) as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(f"{source} -> {target}")
        click.echo(f"  frames: {stats.frames}, kept: {stats.kept}")
        if stats.kept == 0:
            click.echo(
                "  WARNING: no frames matched the selected CAN ids.", err=True)
