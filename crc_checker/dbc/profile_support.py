"""E2E profile application helpers shared by the DBC protection map.

Kept out of ``dbc/models.py`` (which owns the data model) so the model module
stays below the pylint line limit. These helpers mutate one
:class:`~crc_checker.dbc.models.MessageProtection` group; they never import the
map class, avoiding a circular import.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from crc_checker.core.models import CRCRange

if TYPE_CHECKING:
    from crc_checker.dbc.models import MessageProtection


def profile_counter_limit(profile, prot: "MessageProtection"):
    """Profile RC limit, ignoring the 0..14 P01 cap on a wider counter.

    Profile 1 is selected from the *CRC* width, so an 8-bit CRC next to an
    8-bit counter would otherwise cap that counter at 14 and report every
    real value above it as INVALID. The 4-bit 0..14 convention only applies
    when the counter itself is 4 bits.
    """
    limit = profile.counter_max_valid
    if limit is None:
        return None
    rc_signal = prot.rolling_counter_signal
    if (not getattr(profile, "_counter_max_explicit", False)
            and rc_signal is not None and rc_signal.length > 4):
        return None
    return limit


def profile_range(profile, prot: "MessageProtection"):
    """Profile range, anchoring ``range_from_crc`` profiles at the CRC field.

    Profile 2/22 may place the E2E header after a leading byte (transport
    type, SOME/IP header, …). Without anchoring, the built-in range starts at
    byte 0 and feeds those unprotected bytes into the CRC. ``range_from_crc``
    makes the range start where the CRC field starts; the CRC field itself is
    excluded by the normal range logic.
    """
    crc_range = profile.to_range()
    if crc_range is None or not profile.range_from_crc:
        return crc_range
    if prot.checksum_signal is None:
        return crc_range
    start = prot.checksum_signal.start_bit // 8 - profile.header_crc_offset
    return replace(crc_range, start_byte=max(0, start))


def assign_profile(prot: "MessageProtection", profile) -> None:
    """Apply one E2E profile's algorithm, layout and counter semantics."""
    prot.crc_params = profile.to_params()
    prot.e2e_profile = profile.name
    # Profile counter semantics replace any earlier guess.
    prot.rc_max_valid = (
        profile_counter_limit(profile, prot)
        if profile.counter_max_valid is not None else None)
    prot.rc_max_delta = profile.max_delta_counter
    crc_range = profile_range(profile, prot)
    if crc_range is not None:
        prot.crc_range = crc_range
    else:
        # A profile without an explicit range still owns its DataID layout
        # (P01 prepends, P05 appends). Keep the configured byte range but apply
        # the profile's layout; otherwise the global config wins and P01
        # DataIDs land on the wrong side.
        base = prot.crc_range or CRCRange()
        prot.crc_range = profile.layout_range(base)


def apply_profile_layout(prot: "MessageProtection", profile,
                         fallback_range) -> None:
    """Apply a profile's range/DataID layout, preserving an assigned DataID value.

    Used when a DBC comment names a profile but the profile table did not run
    for the group (``auto_classify`` without ``crc.profiles`` /
    ``profile_by_width``), or when the width guess was wrong and the comment
    reclassifies it.
    """
    base = prot.crc_range or fallback_range or CRCRange()
    crc_range = profile_range(profile, prot)
    if crc_range is not None:
        if base.dataid is not None:
            # The DataID *value* comes from the workbook/config; only the
            # layout belongs to the profile.
            crc_range = replace(crc_range, dataid=base.dataid)
        prot.crc_range = crc_range
    else:
        prot.crc_range = profile.layout_range(base)
    # The profile owns the counter semantics: a limit inferred from a
    # width-guessed profile must not survive a reclassification.
    prot.rc_max_valid = (
        profile_counter_limit(profile, prot)
        if profile.counter_max_valid is not None else None)
    prot.rc_max_delta = profile.max_delta_counter
