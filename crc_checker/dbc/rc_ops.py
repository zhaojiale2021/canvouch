"""Rolling-counter configuration applied to protection maps.

Kept separate from :mod:`crc_checker.dbc.models` so the model module stays
readable; these helpers only mutate the ``MessageProtection`` objects they are
given.
"""

from __future__ import annotations


def apply_rc_config(messages, max_valid: int | None = None,
                    max_delta: int | None = None,
                    resync_after_s: float | None = None,
                    cycle_gap_factor: float | None = None) -> None:
    """Apply the legacy global RC limits to every protection group.

    ``max_valid`` only applies to groups without a profile (profiles own their
    counter semantics, e.g. P01 0..14). ``max_delta`` applies to any group
    whose profile did not set ``max_delta_counter`` explicitly. The resync
    thresholds are capture-condition settings, not E2E semantics, so they
    apply to every group.
    """
    for prot_list in messages.values():
        for prot in prot_list:
            if max_valid is not None and not prot.e2e_profile:
                prot.rc_max_valid = max_valid
            if max_delta is not None and prot.rc_max_delta is None:
                prot.rc_max_delta = max_delta
            if resync_after_s is not None:
                prot.rc_resync_after_s = resync_after_s
            if cycle_gap_factor is not None:
                prot.rc_cycle_gap_factor = cycle_gap_factor


def apply_rc_skip(messages, overrides: dict) -> int:
    """Assign per-message rolling-counter skip gates.

    Protocol companion frames sometimes repeat the previous counter instead of
    incrementing (CanTSyn FUP repeats the SYNC sequence counter). A gate skips
    continuity checking when ``(data[offset] & mask) == value``, leaving the
    counter series and the preceding SYNC state untouched.

    Keys may be frame IDs (``"0x400"``/1024), frame names (``"CCU_TimeSync"``)
    or rolling-counter signal names (``"SYNC_FC_Sequencecnt"``, most specific
    first); values are ``(byte, mask, value)`` tuples.

    Returns:
        Number of groups that received a gate.
    """
    by_id: dict[int, tuple[int, int, int]] = {}
    by_name: dict[str, tuple[int, int, int]] = {}
    for key, gate in (overrides or {}).items():
        if isinstance(key, int):
            by_id[key] = gate
            continue
        key_str = str(key)
        try:
            by_id[int(key_str, 0)] = gate
        except ValueError:
            by_name[key_str] = gate

    applied = 0
    for prot_list in messages.values():
        for prot in prot_list:
            if prot.rolling_counter_signal is None:
                continue
            gate = by_name.get(prot.rolling_counter_signal.name)
            if gate is None and prot.frame_name:
                gate = by_name.get(prot.frame_name)
            if gate is None:
                gate = by_id.get(prot.frame_id)
            if gate is None:
                continue
            prot.rc_skip_when = gate
            applied += 1
    return applied
