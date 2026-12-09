"""Tests for ``canvouch discover`` (DBC-aware configuration recovery)."""

# pylint: disable=redefined-outer-name  # pytest fixtures are injected by name

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner
from jsonschema import Draft202012Validator

from cli.main import cli
from crc_checker.config import RunConfig, load_config
from crc_checker.crc.custom import parse_custom_crc
from crc_checker.core.models import CanFrame, CRCRange
from crc_checker.crc.presets import get_preset
from crc_checker.crc.profiles import load_profiles
from crc_checker.dbc.models import (
    ChannelProtectionMap, DBCProtectionMap, MessageProtection, SignalInfo)
from crc_checker.dbc.profile_support import assign_profile
from crc_checker.discover import (DiscoverCandidate, DiscoveryReport,
                                  GroupDiscovery, _candidate_specs, _preset_key,
                                  _read_frames, _score_candidates,
                                  build_discovered_config, discover_groups,
                                  write_discovered_config)
from crc_checker.protect.writer import protect_payload
from crc_checker.verify.runner import build_protection_map, run_config

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "example"
CONFIG = EXAMPLE / "config.json"
TRACE = EXAMPLE / "trace" / "example.blf"
SCHEMA = ROOT / "config.schema.json"


@pytest.fixture(scope="module")
def discovered():
    """Discover the bundled example once (the trace is small but fixed)."""
    return discover_groups(load_config(str(CONFIG)), [str(TRACE)])


def test_example_groups_report_ambiguous_matches(discovered):
    """Perfect matches need not identify a unique profile."""
    assert len(discovered.groups) == 7
    assert len(discovered.confident_groups) == 5
    assert {group.frame_id for group in discovered.groups if group.ambiguous} == {
        0x500, 0x600}


def test_top_candidates_match_the_shipped_config(discovered):
    """Discovery recovers each message's shipped algorithm/profile/DataID."""
    by_id = {group.frame_id: group.best for group in discovered.groups}
    assert (by_id[0x100].preset, by_id[0x100].profile,
            by_id[0x100].dataid) == ("CRC8/SAE-J1850-ZERO", "p01", 0x1234)
    assert (by_id[0x200].preset, by_id[0x200].profile,
            by_id[0x200].dataid) == ("CRC16/CCITT", "p05", 0x0456)
    assert by_id[0x300].preset.startswith("SUM8/XOR-FF")
    assert by_id[0x400].preset == "CRC8/SAE-J1850"
    assert by_id[0x500].profile == "p07"
    assert by_id[0x600].profile == "p08"
    assert by_id[0x700].profile == "p22"


def test_generated_config_reproduces_the_shipped_result(discovered, tmp_path):
    """The generated config + DataID sidecar pass exactly like the original."""
    base = json.loads(CONFIG.read_text(encoding="utf-8"))
    output = tmp_path / "discovered.json"
    write_discovered_config(discovered, str(output), base)
    generated = json.loads(output.read_text(encoding="utf-8"))
    assert generated["crc"]["overrides"]["Gamma_Checksum"].startswith(
        "SUM8/XOR-FF")
    assert generated["crc"]["message_profiles"]["Checksum_Alpha"] == "p01"
    assert generated["dataid"]["json"] == "discovered_dataid.json"

    _, reports = run_config(load_config(str(output)))
    verdicts = [verdict for item in reports for verdict in item.verdicts]
    assert verdicts
    assert all(verdict.is_pass for verdict in verdicts)
    assert set(generated["crc"]["skip"]) == {"P07_CRC", "P08_CRC"}


def test_generated_config_validates_against_the_schema(discovered, tmp_path):
    """The generated config is a first-class config, not a private shape."""
    base = json.loads(CONFIG.read_text(encoding="utf-8"))
    output = tmp_path / "discovered.json"
    write_discovered_config(discovered, str(output), base)
    generated = json.loads(output.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(generated)


def test_groups_without_dataid_are_reported_not_guessed():
    """Without a workbook the P01/P05 groups cannot be confirmed."""
    cfg = RunConfig()
    cfg.dbcs = [str(EXAMPLE / "dbc")]
    cfg.traces = [str(TRACE)]
    cfg.crc_auto_classify = True
    cfg.crc_profile_by_width = True
    cfg.resolve_paths()
    report = discover_groups(cfg, [str(TRACE)])
    assert report.groups
    assert not all(group.confident for group in report.groups)
    assert any("DataID" in (group.warning or "") for group in report.groups)


def test_discover_cli_writes_config_and_table(tmp_path):
    """The CLI writes both the config and the candidate table."""
    output = tmp_path / "cfg.json"
    table = tmp_path / "table.json"
    result = CliRunner().invoke(cli, [
        "discover", "-c", str(CONFIG), "-t", str(TRACE),
        "-o", str(output), "--json", str(table),
    ])
    assert result.exit_code == 0, result.output
    assert "Discovered 5/7 group(s) confidently." in result.output
    assert "[AMBIGUOUS]" in result.output
    groups = json.loads(table.read_text(encoding="utf-8"))["groups"]
    assert next(group for group in groups if group["frame_id"] == "0x500")[
        "ambiguous"]


def test_generated_config_preserves_explicit_channel_selection(tmp_path):
    """Relative mappings still select the right DBC from a different output directory."""
    for filename, name in (("vehicle.dbc", "Vehicle"), ("radar.dbc", "Radar")):
        (tmp_path / filename).write_text(
            f'VERSION ""\n\nBO_ 256 {name}: 8 ECU\n'
            f' SG_ Checksum_{name} : 7|8@0+ (1,0) [0|255] "" ECU\n'
            f' SG_ RollingCounter_{name} : 15|4@0+ (1,0) [0|15] "" ECU\n',
            encoding="utf-8")
    source = tmp_path / "source.json"
    source.write_text(json.dumps({
        "dbc_channels": {"3": "vehicle.dbc", "5": "radar.dbc"},
        "traces": [str(TRACE)],
    }), encoding="utf-8")
    output = tmp_path / "generated" / "config.json"
    result = CliRunner().invoke(cli, [
        "discover", "-c", str(source), "-t", str(TRACE),
        "--max-frames", "2", "-o", str(output),
    ])
    assert result.exit_code == 0, result.output

    cfg = load_config(str(output))
    assert cfg.dbc_channels == {
        3: str(tmp_path / "vehicle.dbc"), 5: str(tmp_path / "radar.dbc")}
    protection_map = build_protection_map(cfg).protection_map
    assert isinstance(protection_map, ChannelProtectionMap)
    assert protection_map.channel_dbc_names() == {3: "vehicle.dbc", 5: "radar.dbc"}
    # Discovery skipped the unsampled CRCs; expose the selected frames to
    # check routing independently of that skip decision.
    cfg.crc_skip = []
    protection_map = build_protection_map(cfg).protection_map
    assert protection_map.get_protections(0x100, channel=3)[0].frame_name == "Vehicle"
    assert protection_map.get_protections(0x100, channel=5)[0].frame_name == "Radar"
    assert not protection_map.get_protections(0x100, channel=0)


def _candidate(preset, params, **overrides):
    values = {"preset": preset, "params": params, "crc_range": None,
              "dataid": None, "frames": 10, "matched": 10}
    values.update(overrides)
    return DiscoverCandidate(**values)


def _group(frame_id, checksum, candidate, **overrides):
    values = {"channel": None, "frame_id": frame_id, "frame_name": "Multi",
              "checksum_name": checksum, "signal_length": 8,
              "frames_available": 10, "candidates": [candidate]}
    values.update(overrides)
    return GroupDiscovery(**values)


def test_generated_config_keeps_two_crc_instances_apart():
    """Two checksum groups on one frame must get independent presets."""
    first = _candidate("CRC8/SAE-J1850", get_preset("CRC8/SAE-J1850"))
    second = _candidate("SUM8", get_preset("SUM8"))
    report = DiscoveryReport(
        groups=[_group(0x100, "CRC_A", first),
                _group(0x100, "CRC_B", second)],
        dbc_paths=[], trace_paths=[])
    config = build_discovered_config(report)
    assert config["crc"]["overrides"] == {
        "CRC_A": "CRC8/SAE-J1850", "CRC_B": "SUM8"}
    assert "0x100" not in config["crc"]["overrides"]


def test_preset_key_detects_custom_parameters():
    """A discovered custom algorithm must not be reported as a preset name."""
    assert _preset_key(get_preset("CRC8/SAE-J1850")) == "CRC8/SAE-J1850"
    custom = parse_custom_crc({"width": 8, "poly": "0x1D", "name": "my-crc"})
    assert _preset_key(custom) == ""


def test_generated_config_writes_a_custom_algorithm():
    """A discovered non-preset algorithm goes to crc.custom, not overrides."""
    params = parse_custom_crc(
        {"width": 8, "poly": "0x1D", "init": "0x00", "name": "my-crc"})
    report = DiscoveryReport(
        groups=[_group(0x100, "CRC_A", _candidate("", params))],
        dbc_paths=[], trace_paths=[])
    config = build_discovered_config(report)
    assert config["crc"]["custom"]["name"] == "my-crc"
    assert config["crc"]["custom"]["poly"] == "0x1D"
    assert "overrides" not in config["crc"]


def test_conflicting_custom_algorithms_are_skipped():
    """Two distinct custom parameter sets cannot share crc.custom."""
    first = parse_custom_crc({"width": 8, "poly": "0x1D", "name": "one"})
    second = parse_custom_crc({"width": 8, "poly": "0x2F", "name": "two"})
    report = DiscoveryReport(
        groups=[_group(0x100, "CRC_A", _candidate("", first)),
                _group(0x200, "CRC_B", _candidate("", second))],
        dbc_paths=[], trace_paths=[])
    config = build_discovered_config(report)
    assert "custom" not in config["crc"]
    assert config["crc"]["skip"] == ["CRC_A", "CRC_B"]


def test_crc_overrides_match_the_checksum_signal_name():
    """Overrides can target one CRC instance by its signal name."""
    protection_map = DBCProtectionMap()
    protection_map.messages[0x100] = [
        MessageProtection(frame_id=0x100, frame_name="Multi", dlc=8,
                          checksum_signal=SignalInfo("CRC_A", 0, 8)),
        MessageProtection(frame_id=0x100, frame_name="Multi", dlc=8,
                          checksum_signal=SignalInfo("CRC_B", 8, 8)),
    ]
    assert protection_map.apply_crc_overrides({"CRC_A": "SUM8"}) == 1
    first, second = protection_map.messages[0x100]
    assert first.crc_params.name.startswith("SUM8")
    assert second.crc_params is None


def test_equal_score_after_display_limit_is_ambiguous():
    """All candidates, not only the displayed eight, determine confidence."""
    params = get_preset("CRC8/SAE-J1850")
    aliases = [_candidate("CRC8/SAE-J1850", params,
                          crc_range=CRCRange(mode="exclude_crc"))
               for _ in range(8)]
    different = _candidate("SUM8", get_preset("SUM8"))
    group = _group(0x100, "CRC", aliases[0], candidates=[*aliases, different])
    assert group.ambiguous and not group.confident
    assert len(group.to_dict()["candidates"]) == 8
    config = build_discovered_config(DiscoveryReport([group], [], []))
    assert config["crc"]["skip"] == ["CRC"]
    assert "overrides" not in config["crc"]


def test_range_aliases_are_equivalent_but_different_dataid_is_not():
    """Alias spellings do not hide a materially different DataID."""
    params = get_preset("CRC8/SAE-J1850")
    first = _candidate("CRC8/SAE-J1850", params)
    alias = _candidate("CRC8/SAE-J1850", params,
                       crc_range=CRCRange(mode="full_payload"))
    group = _group(0x100, "CRC", first, candidates=[first, alias])
    assert group.confident and not group.ambiguous
    group.candidates.append(_candidate("CRC8/SAE-J1850", params, dataid=1))
    assert not group.confident and group.ambiguous


def test_known_profile_aliases_and_overrides():
    """Profile aliases agree only when counter semantics also agree."""
    protection = MessageProtection(
        frame_id=0x100, frame_name="Msg", dlc=8,
        checksum_signal=SignalInfo("CRC", 0, 8), dataid=0x1234)
    candidates = _candidate_specs(protection)
    profiles = {candidate.profile: candidate for candidate in candidates
                if candidate.profile}
    for candidate in profiles.values():
        candidate.frames = candidate.matched = 10
    group = _group(0x100, "CRC", profiles["p01"],
                   candidates=[profiles["p01"], profiles["p11"]])
    assert group.confident

    candidates = _candidate_specs(protection, load_profiles(
        {"p11": {"counter_max_valid": 13}}))
    profiles = {candidate.profile: candidate for candidate in candidates
                if candidate.profile}
    for candidate in profiles.values():
        candidate.frames = candidate.matched = 10
    group.candidates = [profiles["p01"], profiles["p11"]]
    assert group.ambiguous and not group.confident


def test_profile_two_range_is_anchored_at_checksum():
    """Candidate scoring must use the same offset as profile application."""
    protection = MessageProtection(
        frame_id=0x400, frame_name="Msg", dlc=8,
        checksum_signal=SignalInfo("CRC", 8, 8), dataid_list=[0xFF] * 16)
    assign_profile(protection, load_profiles()["p02"])
    frames = []
    for token in range(1, 11):
        frame = CanFrame(token, 0x400, 8, bytes([token, 0, 1, 2, 3, 4, 5, 6]))
        data, _, _ = protect_payload(frame, [protection])
        frames.append(CanFrame(token, 0x400, 8, data))
    candidates = _candidate_specs(protection)
    _score_candidates(candidates, protection, frames)
    candidate = next(item for item in candidates if item.profile == "p02")
    assert candidate.matched == candidate.frames == 10


def test_sampling_is_per_channel_and_stops_immediately(monkeypatch):
    """Fill independent channel buckets and stop within the current trace."""
    seen = []
    frames = [CanFrame(i, 0x100, 8, bytes(8), channel=channel)
              for i, channel in enumerate([1, 1, 1, 2, 2, 2])]

    class Reader:
        """In-memory trace reader recording consumption."""

        def __init__(self, path):
            seen.append(("open", path))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def frames(self):
            """Record every frame consumed."""
            for frame in frames:
                seen.append(("frame", frame.timestamp))
                yield frame

    monkeypatch.setattr("crc_checker.discover.TraceReader", Reader)
    result = _read_frames(["first", "second"], {(1, 0x100), (2, 0x100)}, 2)
    assert [frame.channel for frame in result[(1, 0x100)]] == [1, 1]
    assert [frame.channel for frame in result[(2, 0x100)]] == [2, 2]
    assert seen[-1] == ("frame", 4)
    assert ("open", "second") not in seen
    seen.clear()
    result = _read_frames(["first"], {(None, 0x100)}, 2)
    assert [frame.channel for frame in result[(None, 0x100)]] == [1, 1]
    assert seen[-1] == ("frame", 1)
    seen.clear()
    result = _read_frames(["first"], {(None, 0x100)}, 2, {1})
    assert [frame.channel for frame in result[(None, 0x100)]] == [2, 2]
    seen.clear()
    assert not _read_frames(["first"], set(), 2)
    assert not seen


def test_discovery_uses_independent_channel_samples(monkeypatch):
    """Identical CAN IDs on two channels each get their own sample."""
    maps = ChannelProtectionMap()
    for channel in (1, 2):
        protection_map = DBCProtectionMap()
        protection_map.messages[0x100] = [MessageProtection(
            frame_id=0x100, frame_name=f"Msg{channel}", dlc=8,
            checksum_signal=SignalInfo(f"CRC{channel}", 0, 8))]
        maps.set_channel(channel, protection_map)

    frames = [CanFrame(i, 0x100, 8, bytes(8), channel=channel)
              for i, channel in enumerate([1, 1, 1, 2, 2])]

    class Reader:
        """Minimal in-memory trace reader."""

        def __init__(self, _path):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def frames(self):
            """Yield the synthetic trace."""
            return iter(frames)

    monkeypatch.setattr("crc_checker.discover.build_protection_map",
                        lambda *_args, **_kwargs: SimpleNamespace(protection_map=maps))
    monkeypatch.setattr("crc_checker.discover.TraceReader", Reader)
    report = discover_groups(RunConfig(), ["trace"], max_frames=2, min_frames=1)
    assert [(group.channel, group.frames_available) for group in report.groups] == [
        (1, 2), (2, 2)]
    for group in report.groups:
        assert group.best.pass_rate == 1
        assert group.ambiguous and not group.confident
        assert "cannot be uniquely identified" in group.warning
    assert set(build_discovered_config(report)["crc"]["skip"]) == {"CRC1", "CRC2"}


def test_same_signal_name_with_conflicting_channels_is_skipped(tmp_path):
    """Global config keys cannot encode different channel-specific winners."""
    first = _candidate("CRC8/SAE-J1850", get_preset("CRC8/SAE-J1850"),
                       dataid=0x1234)
    second = _candidate("SUM8", get_preset("SUM8"), dataid=0x5678)
    report = DiscoveryReport([
        _group(0x100, "CRC", first, channel=1),
        _group(0x100, "CRC", second, channel=2),
    ], [], [])
    output = tmp_path / "config.json"
    config = write_discovered_config(report, str(output))
    assert config["crc"]["skip"] == ["CRC"]
    assert "overrides" not in config["crc"]
    assert not (tmp_path / "config_dataid.json").exists()
    assert all(group["config_key_conflict"] for group in report.to_dict()["groups"])
