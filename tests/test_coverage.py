"""Per-channel coverage accounting and explicit channel→DBC mapping."""

from __future__ import annotations

import json
from pathlib import Path

from crc_checker.config import RunConfig, load_config
from crc_checker.core.models import CanFrame
from crc_checker.dbc.models import (
    ChannelProtectionMap, DBCProtectionMap, MessageProtection, SignalInfo)
from crc_checker.dbc.parser import parse_dbc
from crc_checker.report.html import write_html
from crc_checker.report.serializer import report_to_dict
from crc_checker.verify.engine import VerifyEngine
from crc_checker.verify.runner import _select_dbcs  # pylint: disable=protected-access
from webapp.service import report_to_dict as web_report_to_dict

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "example"


class _Reader:  # pylint: disable=too-few-public-methods
    """Minimal TraceReader stand-in for engine-level coverage tests."""

    def __init__(self, frames):
        self.file_path = "synthetic.blf"
        self._frames = frames

    def frames(self):
        """Yield the prepared frames."""
        yield from self._frames


def _frame(frame_id, channel, value=0):
    return CanFrame(timestamp=float(value), arbitration_id=frame_id, dlc=8,
                    data=bytes([value & 0xFF]), channel=channel)


def _protection(frame_id, name):
    return MessageProtection(
        frame_id=frame_id, frame_name=name, dlc=8,
        checksum_signal=SignalInfo("Checksum_" + name, 0, 8))


def _single_map(frame_ids):
    protection_map = DBCProtectionMap()
    protection_map.dbc_paths = ["network.dbc"]
    for frame_id in frame_ids:
        protection_map.messages[frame_id] = [
            _protection(frame_id, f"Msg{frame_id:X}")]
    return protection_map


def _run(protection_map):
    engine = VerifyEngine(protection_map, algorithms=[])
    return engine.run(_Reader([
        _frame(0x100, 0), _frame(0x100, 0), _frame(0x200, 0),
        _frame(0x100, 1), _frame(0x999, 1),
    ]))


def test_single_dbc_reports_coverage_per_channel():
    """A single DBC applies to every channel; matched IDs are counted."""
    report = _run(_single_map([0x100]))
    assert report.channel_frames == {0: 3, 1: 2}
    assert report.channel_verified_frames == {0: 2, 1: 1}
    assert report.channel_protected_ids == {0: 1, 1: 1}
    assert report.channel_matched_ids == {0: 1, 1: 1}
    assert not report.coverage_warnings

    coverage = report_to_dict(report)["coverage"]
    assert [row["channel"] for row in coverage["channels"]] == [0, 1]
    assert coverage["channels"][0]["unverified_ids"] == ["0x200"]

    # The web result serializer must expose the same coverage block.
    web_coverage = web_report_to_dict(report)["coverage"]
    assert web_coverage["channels"][0]["matched_ids"] == 1


def test_dlc_skipped_frame_does_not_hide_a_verified_id():
    """One wrong-length frame must not mark the whole ID unverified."""
    protection_map = _single_map([0x100])
    protection_map.messages[0x100][0].dlc = 8
    mismatched = CanFrame(timestamp=1.0, arbitration_id=0x100, dlc=64,
                          data=bytes(64), channel=0)
    report = VerifyEngine(protection_map, algorithms=[]).run(_Reader([
        _frame(0x100, 0), mismatched, _frame(0x200, 0)]))
    assert report.channel_matched_ids[0] == 1
    assert report.channel_unverified_ids[0] == {0x200}
    assert not report.coverage_warnings


def test_low_match_ratio_warns_but_does_not_claim_clean():
    """A channel that matches no protected ID must not look verified."""
    report = _run(_single_map([0x100, 0x101, 0x102]))
    assert report.channel_matched_ids[0] == 1
    assert any(warning["code"] == "low_match"
               for warning in report.coverage_warnings)


def test_channel_without_a_dbc_is_reported_unverified():
    """Explicit channel maps leave unmapped channels visibly unverified."""
    channel_map = ChannelProtectionMap()
    channel_map.set_channel(0, _single_map([0x100]))
    report = VerifyEngine(channel_map, algorithms=[]).run(_Reader([
        _frame(0x100, 0), _frame(0x777, 2)]))
    assert any(warning["code"] == "no_protection"
               for warning in report.coverage_warnings)
    assert report.channel_protected_ids[2] == 0


def test_mapped_channel_without_frames_is_reported():
    """A DBC mapped to a late-starting channel is named, not silently omitted."""
    channel_map = ChannelProtectionMap()
    channel_map.set_channel(0, _single_map([0x100]))
    channel_map.set_channel(1, _single_map([0x101]))
    report = VerifyEngine(channel_map, algorithms=[]).run(_Reader([
        _frame(0x100, 0)]))
    assert any(warning["code"] == "no_frames"
               and warning["channel"] == 1
               for warning in report.coverage_warnings)


def test_html_report_renders_the_coverage_table():
    """The HTML report carries the same per-channel coverage."""
    report = _run(_single_map([0x100]))
    out = Path(__file__).resolve().parent / "_coverage_report.html"
    try:
        write_html(report, str(out))
        text = out.read_text(encoding="utf-8")
    finally:
        out.unlink(missing_ok=True)
    assert "通道覆盖率" in text
    assert "CH0" in text and "CH1" in text


def _write_dbc(path: Path, frame_id: int, name: str) -> None:
    path.write_text(
        f'VERSION ""\n\nBO_ {frame_id} {name}: 8 ECU\n'
        f' SG_ Checksum_{name} : 7|8@0+ (1,0) [0|255] "" ECU\n'
        f' SG_ RollingCounter_{name} : 15|4@0+ (1,0) [0|15] "" ECU\n',
        encoding="utf-8")


def test_explicit_channel_mapping_selects_each_dbc(tmp_path):
    """dbc_channels pins a DBC per channel without trace sampling."""
    first = tmp_path / "vehicle.dbc"
    second = tmp_path / "radar.dbc"
    _write_dbc(first, 0x100, "Vehicle")
    _write_dbc(second, 0x200, "Radar")
    cfg = RunConfig()
    cfg.dbc_channels = {3: str(first), 5: str(second)}
    cfg.traces = [str(EXAMPLE / "trace" / "example.blf")]
    protection_map, ch_dbc = _select_dbcs(
        cfg, [parse_dbc(str(first)), parse_dbc(str(second))], None, [])
    assert isinstance(protection_map, ChannelProtectionMap)
    assert set(ch_dbc) == {3, 5}
    assert protection_map.get_protections(0x100, channel=3)
    assert not protection_map.get_protections(0x200, channel=3)
    assert protection_map.get_protections(0x200, channel=5)


def test_dbc_channels_parses_and_resolves_paths(tmp_path):
    """The config loader accepts channel keys as strings and resolves paths."""
    first = tmp_path / "a.dbc"
    second = tmp_path / "b.dbc"
    _write_dbc(first, 0x100, "A")
    _write_dbc(second, 0x200, "B")
    config = {
        "dbc_channels": {"0": "a.dbc", "1": "b.dbc"},
        "traces": ["trace.blf"],
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    cfg = load_config(str(path))
    assert cfg.dbc_channels[0] == str(first)
    assert cfg.dbc_channels[1] == str(second)
    assert len(cfg.get_dbc_paths()) == 2
