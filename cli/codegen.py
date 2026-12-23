"""``canvouch codegen`` — generate a C header for a CRC preset or custom CRC."""

from __future__ import annotations

import json

import click

from cli.common import write_text_output
from crc_checker.crc.codegen import c_identifier, generate_c_header
from crc_checker.crc.custom import parse_custom_crc
from crc_checker.crc.presets import get_preset
from crc_checker.errors import PresetError


def _params_from_options(preset: str | None, custom_crc: str | None):
    if bool(preset) == bool(custom_crc):
        raise click.UsageError(
            "Pass exactly one of --preset or --custom-crc.")
    if custom_crc:
        try:
            data = json.loads(custom_crc)
        except json.JSONDecodeError as exc:
            raise click.BadParameter(
                f"Invalid --custom-crc JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise click.BadParameter("--custom-crc must be a JSON object.")
        try:
            params = parse_custom_crc(data)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        return params, params.name if params.name != "custom" else "custom_crc"
    try:
        params = get_preset(preset)
    except PresetError as exc:
        message = exc.args[0] if exc.args else str(exc)
        raise click.ClickException(str(message)) from exc
    return params, preset


@click.command("codegen")
@click.option("-p", "--preset", default=None,
              help="Preset name (e.g. CRC16/CCITT).")
@click.option("--custom-crc", default=None,
              help="Custom CRC params as JSON string.")
@click.option("--symbol", default=None,
              help="C identifier prefix (default: derived from the preset).")
@click.option("--no-table", is_flag=True,
              help="Use a bitwise loop instead of a 256-entry lookup table.")
@click.option("-o", "--output", "output_path",
              type=click.Path(dir_okay=False), default=None,
              help="Write the header to this path (default: stdout).")
def codegen_cmd(preset, custom_crc, symbol, no_table, output_path):
    """Generate a C header with CRC constants, table and functions."""
    params, default_symbol = _params_from_options(preset, custom_crc)
    symbol_id = c_identifier(symbol or default_symbol)
    header = generate_c_header(params, symbol=symbol_id, use_table=not no_table)
    if output_path:
        write_text_output(output_path, header)
        click.echo(f"Wrote {output_path} ({len(header.splitlines())} lines, "
                   f"symbol {symbol_id})")
    else:
        click.echo(header, nl=False)
