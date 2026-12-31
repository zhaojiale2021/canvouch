"""Shared exception types.

They subclass the built-ins they replace (``ValueError`` / ``KeyError``) so
existing ``except`` clauses keep working while callers can catch a single
semantic type.
"""

from __future__ import annotations


class CheckerError(Exception):
    """Base class for errors caused by user input or input data."""


class PresetError(CheckerError, KeyError):
    """An unknown CRC/checksum preset name was requested."""
