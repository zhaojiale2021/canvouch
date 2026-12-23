"""Small shared helpers for the click commands."""

from __future__ import annotations

import json
from pathlib import Path

import click


def prepare_output_path(path: str) -> Path:
    """Create the parent directory and return the path (as a Path)."""
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise click.ClickException(
            f"Cannot create output directory for {path}: {exc}") from exc
    return target


def write_text_output(path: str, text: str) -> None:
    """Write text, creating parent directories and reporting OSError as usage."""
    target = prepare_output_path(path)
    try:
        target.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise click.ClickException(f"Cannot write {path}: {exc}") from exc


def write_json_output(path: str, payload, indent: int = 2) -> None:
    """Serialize ``payload`` as JSON to ``path`` with the shared error handling."""
    write_text_output(path, json.dumps(payload, indent=indent,
                                       ensure_ascii=False) + "\n")


def guard_output_path(output: str, inputs) -> None:
    """Refuse to overwrite an input file (protect/infer/verify outputs)."""
    if not output:
        return
    target = Path(output).resolve()
    for item in inputs:
        if not item:
            continue
        try:
            source = Path(str(item)).resolve()
        except OSError:
            continue
        try:
            same_file = source == target or (
                source.exists() and target.exists() and source.samefile(target))
        except OSError:
            same_file = source == target
        if same_file:
            raise click.ClickException(
                f"Refusing to overwrite input file: {item}")


def parse_ids(values) -> set[int] | None:
    """Parse repeated CAN-id options (``0x123`` / ``291``)."""
    if not values:
        return None
    ids = set()
    for value in values:
        try:
            ids.add(int(value, 0))
        except ValueError as exc:
            raise click.BadParameter(
                f"{value!r} is not a CAN id (use 0x123 or 291)") from exc
    return ids


def output_targets(sources, output) -> list[tuple[str, Path]]:
    """Pair input traces with output files, rejecting duplicate targets.

    With several sources ``output`` must be an existing directory; a single
    source may target a file or go into a directory under its own name.
    """
    out = Path(output)
    if len(sources) > 1:
        if not out.is_dir():
            raise click.ClickException(
                "With several traces, -o/--output must be a directory.")
        targets = [(source, out / Path(source).name) for source in sources]
    else:
        target = out / Path(sources[0]).name if out.is_dir() else out
        targets = [(sources[0], target)]
    seen: set[Path] = set()
    for _source, target in targets:
        resolved = target.resolve()
        if resolved in seen:
            raise click.ClickException(
                f"Output path collision: {target} would be written twice.")
        seen.add(resolved)
    return targets
