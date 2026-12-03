"""``canvouch infer`` — no-DBC E2E parameter inference."""

from __future__ import annotations

import struct

import click

from cli.common import guard_output_path, parse_ids, write_json_output
from crc_checker.infer import infer_dataid_rules, load_payloads


def _dataid_text(candidate) -> str:
    order = "lo_hi" if candidate.dataid_byte_order == "little" else "hi_lo"
    suffix = " (ambiguous)" if candidate.dataid_ambiguous else ""
    return (f"0x{candidate.dataid:04X} {candidate.dataid_position} {order}, "
            f"{candidate.matched}/{candidate.total}{suffix}")


@click.command("infer")
@click.option("-t", "--trace", "trace_files", multiple=True, required=True,
              type=click.Path(exists=True, dir_okay=False),
              help="Trace file (repeatable).")
@click.option("--id", "ids", multiple=True,
              help="Only inspect this CAN id (0x123 or 291; repeatable).")
@click.option("--max-frames", default=2000, show_default=True,
              type=click.IntRange(min=1),
              help="Frames kept per CAN id.")
@click.option("--min-frames", default=10, show_default=True,
              type=click.IntRange(min=1),
              help="Skip ids with fewer frames.")
@click.option("--max-ids", default=20, show_default=True,
              type=click.IntRange(min=1),
              help="Inspect at most this many ids (busiest first).")
@click.option("--json", "json_path", type=click.Path(dir_okay=False),
              default=None, help="Write the full result as JSON.")
def infer_cmd(trace_files, ids, max_frames, min_frames, max_ids, json_path):  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    """Infer CRC/counter/DataID parameters from a trace without a DBC."""
    guard_output_path(json_path, trace_files)
    try:
        results = load_payloads(
            trace_files, max_frames=max_frames, ids=parse_ids(ids),
            min_frames=min_frames, max_ids=max_ids)
    except (OSError, ValueError, TypeError, struct.error, KeyError) as exc:
        raise click.ClickException(f"Cannot read trace: {exc}") from exc
    if not results:
        click.echo(f"No CAN id with at least {min_frames} frames was found.")
        return

    for result in results:
        ext = " ext" if result.is_extended else ""
        click.echo(f"0x{result.frame_id:03X} ch={result.channel}{ext} "
                   f"len={result.length} frames={result.frames}")
        for counter in result.counters:
            click.echo(f"  counter: byte {counter.offset} step "
                       f"{counter.step:+d} ({counter.ratio:.0%})")
        if result.crc is None:
            click.echo(f"  CRC: not found ({result.candidates_tried} candidates)")
            continue
        crc = result.crc
        click.echo(f"  CRC: byte {crc.offset}, {crc.width}-bit "
                   f"{crc.preset}, {crc.byte_order}-endian, "
                   f"range 0..{crc.range_end}, "
                   f"{crc.matched}/{crc.total}")
        if crc.dataid is not None:
            click.echo(f"  DataID: {_dataid_text(crc)}")
        if crc.dataid_list is not None:
            listing = " ".join(f"{byte:02X}" for byte in crc.dataid_list)
            suffix = " (ambiguous)" if crc.dataid_list_ambiguous else ""
            click.echo(f"  DataIDList: {listing}{suffix} "
                       f"indexed by byte {crc.dataid_index_byte} "
                       f"{crc.dataid_index_mode}")

    rules = infer_dataid_rules(results)
    if rules:
        click.echo("\nDataID rules:")
        for rule in rules:
            click.echo(f"  {rule.description} ({rule.matched}/{rule.total})")

    if json_path:
        payload = {
            "traces": list(trace_files),
            "results": [
                {
                    "frame_id": f"0x{result.frame_id:03X}",
                    "channel": result.channel,
                    "extended": result.is_extended,
                    "length": result.length,
                    "frames": result.frames,
                    "counters": [
                        {"offset": counter.offset, "step": counter.step,
                         "ratio": counter.ratio}
                        for counter in result.counters
                    ],
                    "crc": None if result.crc is None else {
                        "offset": result.crc.offset,
                        "width": result.crc.width,
                        "preset": result.crc.preset,
                        "byte_order": result.crc.byte_order,
                        "range_end": result.crc.range_end,
                        "matched": result.crc.matched,
                        "total": result.crc.total,
                        "dataid": (None if result.crc.dataid is None
                                   else f"0x{result.crc.dataid:04X}"),
                        "dataid_position": result.crc.dataid_position,
                        "dataid_byte_order": result.crc.dataid_byte_order,
                        "dataid_ambiguous": result.crc.dataid_ambiguous,
                        "dataid_list": (None if result.crc.dataid_list is None
                                        else result.crc.dataid_list.hex()),
                        "dataid_index_byte": result.crc.dataid_index_byte,
                        "dataid_index_mode": result.crc.dataid_index_mode,
                        "dataid_list_ambiguous": result.crc.dataid_list_ambiguous,
                        "linear_consistency": result.crc.linear_consistency,
                        "reason": result.crc.reason,
                    },
                    "candidates_tried": result.candidates_tried,
                }
                for result in results
            ],
            "dataid_rules": [
                {"description": rule.description,
                 "matched": rule.matched, "total": rule.total}
                for rule in rules
            ],
        }
        write_json_output(json_path, payload)
        click.echo(f"JSON: {json_path}")
