"""Per-channel coverage accounting and explicit channel→DBC mapping."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from cli.ci import coverage_gate, protected_id_coverage_gate, signal_coverage_gate
from cli.main import cli
from crc_checker.config import RunConfig, load_config
from crc_checker.core.models import CanFrame
from crc_checker.crc.diagnostics import drop_list_profiles_without_list
from crc_checker.dbc.models import (
    ChannelProtectionMap, DBCProtectionMap, MessageProtection, SignalInfo)
from crc_checker.dbc.parser import parse_dbc
from crc_checker.protect.rolling_counter import RollingCounterVerifier
from crc_checker.report.html import write_html
from crc_checker.report.serializer import report_to_dict
from crc_checker.verify.engine import VerifyEngine
from crc_checker.verify.models import VerifyVerdict
from crc_checker.verify.runner import _select_dbcs  # pylint: disable=protected-access
from tests.config_helpers import example_config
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


def _checked(report, *channels):
    for channel in channels:
        report.verdicts.append(VerifyVerdict(
            frame_id=0x100, timestamp=0, algorithm="crc", signal_name="CRC",
            expected_value=0, actual_value=0, is_pass=True, channel=channel))
    return report


def test_coverage_gate_is_per_trace_and_channel():
    """Unverified traffic lowers each channel's frame ratio independently."""
    report = _checked(_run(_single_map([0x100])), 0, 1)
    assert not coverage_gate([report], 50)
    assert coverage_gate([report], 51)
    assert coverage_gate([report, _run(_single_map([]))], 0)
    report.verdicts = [v for v in report.verdicts if v.channel == 0]
    assert coverage_gate([report], 0)


def test_coverage_gate_counts_dlc_skips_and_missing_mapped_channel():
    """Skipped frames lower coverage even when the CAN ID is otherwise matched."""
    protection_map = _single_map([0x100])
    bad_dlc = CanFrame(timestamp=1.0, arbitration_id=0x100, dlc=64,
                       data=bytes(64), channel=0)
    report = _checked(VerifyEngine(protection_map, algorithms=[]).run(
        _Reader([_frame(0x100, 0), bad_dlc])), 0)
    assert report.dlc_mismatch_skipped == 1
    assert not coverage_gate([report], 50)
    assert coverage_gate([report], 100)
    channel_map = ChannelProtectionMap()
    channel_map.set_channel(0, protection_map)
    channel_map.set_channel(1, _single_map([0x101]))
    report = _checked(VerifyEngine(channel_map, algorithms=[]).run(
        _Reader([_frame(0x100, 0)])), 0)
    assert coverage_gate([report], 0)


def test_coverage_option_on_both_cli_commands(tmp_path):
    """Both commands expose an opt-in gate and reject invalid thresholds."""
    config = example_config(tmp_path, "example.blf")
    commands = [
        ["run", "-c", config],
        ["verify", "--dbc", str(EXAMPLE / "dbc"),
         "--trace", str(EXAMPLE / "trace" / "example.blf")],
    ]
    for command in commands:
        assert CliRunner().invoke(cli, [*command, "--min-coverage", "0"]).exit_code == 0
        assert CliRunner().invoke(cli, [*command, "--min-coverage", "100"]).exit_code == 0
        assert CliRunner().invoke(cli, [*command, "--min-coverage", "101"]).exit_code == 2
        assert CliRunner().invoke(cli, [*command, "--min-coverage", "nan"]).exit_code == 2

    empty = tmp_path / "empty.dbc"
    empty.write_text('VERSION ""\nNS_ :\nBS_ :\nBU_: ECU\n', encoding="utf-8")
    result = CliRunner().invoke(cli, [
        "verify", "--dbc", str(empty), "--trace",
        str(EXAMPLE / "trace" / "example.blf"), "--min-coverage", "0",
        "--allow-empty"])
    assert result.exit_code == 1
    assert "Coverage gate:" in result.output


def test_protected_id_gate_is_per_channel_and_does_not_claim_checks(capsys):
    """Matched IDs count group reachability, not verified algorithms."""
    report = _run(_single_map([0x100, 0x101, 0x102]))
    assert not protected_id_coverage_gate([report], 33)
    assert protected_id_coverage_gate([report], 34)
    assert "not that any algorithm was checked" in capsys.readouterr().out
    assert protected_id_coverage_gate([report, _run(_single_map([]))], 0)
    channel_map = ChannelProtectionMap()
    channel_map.set_channel(0, _single_map([0x100]))
    channel_map.set_channel(1, _single_map([0x101]))
    missing = VerifyEngine(channel_map, algorithms=[]).run(
        _Reader([_frame(0x100, 0)]))
    assert protected_id_coverage_gate([missing], 0)
    assert protected_id_coverage_gate([], 0)
    empty = VerifyEngine(_single_map([]), algorithms=[]).run(_Reader([]))
    assert protected_id_coverage_gate([empty], 0)


def test_protected_id_option_on_both_commands_and_json_stdout(tmp_path):
    """The opt-in threshold gates each trace's protected-ID match ratio."""
    config = example_config(tmp_path, filter={"frame_ids": ["0x100"]})
    commands = [
        ["run", "-c", config],
        ["verify", "--dbc", str(EXAMPLE / "dbc"),
         "--trace", str(EXAMPLE / "trace" / "example.blf"),
         "--frame-ids", "0x100"],
    ]
    for command in commands:
        assert CliRunner().invoke(cli, command).exit_code == 0
        passing = CliRunner().invoke(
            cli, [*command, "--min-protected-id-coverage", "10"])
        assert passing.exit_code == 0, passing.output
        assert "1/7 matched protected IDs" in passing.output
        failing = CliRunner().invoke(
            cli, [*command, "--min-protected-id-coverage", "100"])
        assert failing.exit_code == 1
        for value in ("nan", "101", "-1"):
            assert CliRunner().invoke(
                cli, [*command, "--min-protected-id-coverage", value]).exit_code == 2
    result = CliRunner().invoke(cli, [
        *commands[1], "--output", "json", "--min-protected-id-coverage", "10"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["schema_version"] == 1
    assert "Protected ID coverage:" in result.stderr


def test_protected_id_gate_respects_baseline_truncation(tmp_path):
    """A baseline and ID gate cannot silently pass a truncated trace."""
    baseline = tmp_path / "baseline.json"
    base = ["verify", "--dbc", str(EXAMPLE / "dbc"), "--trace",
            str(EXAMPLE / "trace" / "example.blf")]
    assert CliRunner().invoke(cli, [*base, "--output", "json", "--json-file",
                                   str(baseline)]).exit_code == 0
    command = [*base, "--baseline", str(baseline), "--max-frames", "10",
               "--min-protected-id-coverage", "0"]
    assert CliRunner().invoke(cli, command).exit_code == 1
    assert CliRunner().invoke(cli, [*command, "--allow-truncated"]).exit_code == 0


def test_signal_gate_counts_missing_algorithm_and_folded_rc(capsys):
    """Unconfigured CRC stays in the denominator; flushed RC verdict counts."""
    protection_map = _single_map([0x100])
    group = protection_map.messages[0x100][0]
    group.rolling_counter_signal = SignalInfo("Counter", 0, 4)
    group.rc_max_valid = 0
    report = VerifyEngine(protection_map, [RollingCounterVerifier()]).run(
        _Reader([_frame(0x100, 0, 1), _frame(0x100, 0, 1)]))
    assert len(report.verdicts) == 1
    assert report.verdicts[0].repeat_count == 2
    assert signal_coverage_gate([report], protection_map, 100)
    output = capsys.readouterr().out
    assert "crc: 0/1" in output
    assert "rolling_counter: 1/1" in output
    assert "UNOBSERVED: 0x100/Checksum_Msg100/group1" in output


def test_signal_gate_counts_checksum_dropped_as_unverifiable(capsys):
    """A missing mandatory DataIDList cannot disappear from the denominator."""
    protection_map = _single_map([0x100])
    group = protection_map.messages[0x100][0]
    group.e2e_profile = "Profile 2"
    group.rolling_counter_signal = SignalInfo("Counter", 0, 4)
    assert drop_list_profiles_without_list([], protection_map) == 1
    assert group.checksum_signal is None
    report = VerifyEngine(protection_map, [RollingCounterVerifier()]).run(
        _Reader([_frame(0x100, 0)]))
    assert signal_coverage_gate([report], protection_map, 100)
    assert "crc: 0/1" in capsys.readouterr().out


def test_signal_gate_distinguishes_groups_mux_and_skip(capsys):
    """Same-ID groups cannot borrow another group's verdict, even for one name."""
    mux = SignalInfo("Mux", 4, 1)
    first = MessageProtection(
        0x100, "One", 8, rolling_counter_signal=SignalInfo(
            "Counter", 0, 4, mux_value=0, mux_signal=mux))
    second = MessageProtection(
        0x100, "Two", 8, rolling_counter_signal=SignalInfo(
            "Counter", 0, 4, mux_value=1, mux_signal=mux))
    protection_map = DBCProtectionMap()
    protection_map.messages[0x100] = [first, second]
    report = VerifyEngine(protection_map, [RollingCounterVerifier()]).run(
        _Reader([_frame(0x100, 0, 0)]))
    assert not signal_coverage_gate([report], protection_map, 50)
    assert signal_coverage_gate([report], protection_map, 51)
    assert "UNOBSERVED: 0x100/Counter/group2" in capsys.readouterr().out
    first.rc_skip_when = (0, 0xFF, 0)
    skipped = VerifyEngine(protection_map, [RollingCounterVerifier()]).run(
        _Reader([_frame(0x100, 0, 0)]))
    assert signal_coverage_gate([skipped], protection_map, 1)
    assert "rolling_counter: 0/2" in capsys.readouterr().out


def test_signal_gate_fails_for_missing_channel_and_protection():
    """Mapped empty channels and unmapped traffic fail even at zero percent."""
    channel_map = ChannelProtectionMap()
    channel_map.set_channel(0, _single_map([0x100]))
    channel_map.set_channel(1, _single_map([0x101]))
    missing = VerifyEngine(channel_map, []).run(_Reader([_frame(0x100, 0)]))
    assert signal_coverage_gate([missing], channel_map, 0)
    unmapped = VerifyEngine(channel_map, []).run(_Reader([_frame(0x100, 2)]))
    assert signal_coverage_gate([unmapped], channel_map, 0)
    assert signal_coverage_gate([], channel_map, 0)


def test_signal_coverage_cli_both_commands_and_json(tmp_path):
    """The signal gate is opt-in and reports CRC and RC separately."""
    config = example_config(tmp_path)
    run = ["run", "-c", config]
    verify = ["verify", "--dbc", str(EXAMPLE / "dbc"),
              "--trace", str(EXAMPLE / "trace" / "example.blf")]
    assert CliRunner().invoke(cli, run).exit_code == 0
    result = CliRunner().invoke(cli, [*run, "--min-signal-coverage", "100"])
    assert result.exit_code == 0, result.output
    result = CliRunner().invoke(
        cli, [*verify, "--output", "json", "--min-signal-coverage", "100"])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["schema_version"] == 1
    assert "crc: 0/7" in result.stderr
    assert "rolling_counter: 7/7" in result.stderr
    for command in (run, verify):
        assert CliRunner().invoke(
            cli, [*command, "--min-signal-coverage", "nan"]).exit_code == 2
