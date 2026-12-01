"""Small shared helpers for the click commands."""

from __future__ import annotations

import click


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
