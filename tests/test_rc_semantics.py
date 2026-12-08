"""Capture-condition semantics: gap tolerance and counter resync."""

# The RC frame/protection helpers mirror test_e2e_status.py; the duplication is
# a few lines of test fixture setup, not shared production logic.
# pylint: disable=duplicate-code

from __future__ import annotations

import json

import pytest

from crc_checker.config import RunConfig, apply_crc_config, load_config
from crc_checker.core.models import CanFrame
from crc_checker.dbc.models import DBCProtectionMap, MessageProtection, SignalInfo
from crc_checker.protect.rolling_counter import RollingCounterVerifier


def _protection(**overrides):
    protection = MessageProtection(frame_id=0x300, frame_name="RC", dlc=16)
    protection.rolling_counter_signal = SignalInfo(
        name="RC_Counter", start_bit=8, length=4, byte_order="big_endian")
    for key, value in overrides.items():
        setattr(protection, key, value)
    return protection


def _frame(value, timestamp=0.0):
    data = bytearray(16)
    data[1] = (value & 0x0F) << 4
    return CanFrame(timestamp=timestamp, arbitration_id=0x300, dlc=16,
                    data=bytes(data))


def _run(values, protection, step=0.1):
    verifier = RollingCounterVerifier()
    verdicts = []
    for index, value in enumerate(values):
        result = verifier.verify(_frame(value, index * step), protection)
        if result is None:
            continue
        verdicts.extend(result if isinstance(result, list) else [result])
    verdicts.extend(verifier.flush())
    return verdicts


def test_one_missing_frame_is_ok_some_lost():
    """A single dropped frame within max_gap passes as OkSomeLost."""
    verdicts = _run([0, 1, 3], _protection(rc_max_delta=2))
    assert all(verdict.is_pass for verdict in verdicts)
    assert verdicts[-1].e2e_status == "OkSomeLost"


def test_gap_beyond_tolerance_still_fails():
    """A two-frame gap with max_gap=1 remains a sequence failure."""
    verdicts = _run([0, 1, 4], _protection(rc_max_delta=2))
    assert not all(verdict.is_pass for verdict in verdicts)
    assert any(verdict.e2e_status == "WrongSequence" for verdict in verdicts)


def test_wrap_with_one_lost_frame_passes():
    """13 -> 0 with max 14 (the 14 was dropped) is OkSomeLost, not RESET."""
    verdicts = _run([12, 13, 0], _protection(rc_max_valid=14, rc_max_delta=2))
    assert all(verdict.is_pass for verdict in verdicts)
    assert verdicts[-1].e2e_status == "OkSomeLost"


def test_wrap_with_too_many_lost_frames_fails():
    """12 -> 0 with max 14 lost two frames: beyond the tolerance."""
    verdicts = _run([11, 12, 0], _protection(rc_max_valid=14, rc_max_delta=2))
    assert not all(verdict.is_pass for verdict in verdicts)


def test_resync_after_silence_starts_a_new_baseline():
    """A late join after resync_after_s passes; a stuck counter still fails."""
    protection = _protection(rc_resync_after_s=0.5)
    verifier = RollingCounterVerifier()
    first = verifier.verify(_frame(0, 0.0), protection)
    joined = verifier.verify(_frame(5, 2.0), protection)
    assert verifier.verify(_frame(5, 2.1), protection) is None  # folded
    stuck = verifier.flush()[0]
    assert first.is_pass
    assert "RESYNC" in joined.detail
    assert joined.e2e_status == "Ok"
    assert not stuck.is_pass
    assert stuck.e2e_status == "Repeated"


def test_cycle_gap_factor_resyncs_only_after_a_long_gap():
    """A silence longer than N observed periods is a new baseline."""
    protection = _protection(rc_cycle_gap_factor=10)
    verdicts = _run([0, 1, 3], protection, step=0.1)
    assert not all(verdict.is_pass for verdict in verdicts)

    verdicts = _run([0, 1, 3], protection, step=0.1)
    # Re-run with a long pause before the last frame.
    verifier = RollingCounterVerifier()
    first = verifier.verify(_frame(0, 0.0), protection)
    second = verifier.verify(_frame(1, 0.1), protection)
    third = verifier.verify(_frame(6, 1.5), protection)
    assert first.is_pass and second.is_pass
    assert "RESYNC" in third.detail
    assert third.is_pass


def test_resync_gap_does_not_inflate_the_period_estimate():
    """A huge outage must not raise the threshold for the next silence."""
    protection = _protection(rc_cycle_gap_factor=10)
    verifier = RollingCounterVerifier()
    assert verifier.verify(_frame(0, 0.0), protection).is_pass
    assert verifier.verify(_frame(1, 0.1), protection).is_pass
    assert verifier.verify(_frame(2, 0.2), protection).is_pass
    first_outage = verifier.verify(_frame(5, 1.7), protection)
    assert "RESYNC" in first_outage.detail
    # 1.5s later: still > 10 x 0.1s, so it must resync again. If the outage
    # above had been folded into the period estimate (~0.44s), it would not.
    second_outage = verifier.verify(_frame(9, 3.2), protection)
    assert "RESYNC" in second_outage.detail
    assert second_outage.is_pass


def test_default_config_tolerates_one_missing_frame():
    """The documented default (max_gap=1) is one dropped frame."""
    protection_map = DBCProtectionMap()
    protection_map.messages[0x300] = [_protection()]
    apply_crc_config(RunConfig(), protection_map)
    assert protection_map.messages[0x300][0].rc_max_delta == 2


def test_explicit_max_delta_wins_over_max_gap():
    """rc.max_delta stays available and takes precedence over rc.max_gap."""
    protection_map = DBCProtectionMap()
    protection_map.messages[0x300] = [_protection()]
    apply_crc_config(RunConfig(rc_max_gap=1, rc_max_delta=5), protection_map)
    assert protection_map.messages[0x300][0].rc_max_delta == 5


def test_config_parses_resync_thresholds(tmp_path):
    """rc.max_gap / resync_after_s / cycle_gap_factor reach the group."""
    config = {
        "dbc": "network.dbc",
        "traces": ["trace.blf"],
        "rc": {"max_gap": 2, "resync_after_s": 1.5, "cycle_gap_factor": 8},
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    cfg = load_config(str(path))
    assert (cfg.rc_max_gap, cfg.rc_resync_after_s,
            cfg.rc_cycle_gap_factor) == (2, 1.5, 8.0)

    protection_map = DBCProtectionMap()
    protection_map.messages[0x300] = [_protection()]
    apply_crc_config(cfg, protection_map)
    group = protection_map.messages[0x300][0]
    assert group.rc_max_delta == 3
    assert group.rc_resync_after_s == 1.5
    assert group.rc_cycle_gap_factor == 8.0


def test_max_gap_and_max_delta_are_mutually_exclusive(tmp_path):
    """Two spellings of the same limit must not silently disagree."""
    config = {"dbc": "network.dbc", "traces": ["trace.blf"],
              "rc": {"max_gap": 1, "max_delta": 2}}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match="mutually exclusive"):
        load_config(str(path))
