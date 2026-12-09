"""Tests for ``canvouch discover`` (DBC-aware configuration recovery)."""

# pylint: disable=redefined-outer-name  # pytest fixtures are injected by name

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from jsonschema import Draft202012Validator

from cli.main import cli
from crc_checker.config import RunConfig, load_config
from crc_checker.crc.custom import parse_custom_crc
from crc_checker.crc.presets import get_preset
from crc_checker.dbc.models import (
    DBCProtectionMap, MessageProtection, SignalInfo)
from crc_checker.discover import (DiscoverCandidate, DiscoveryReport,
                                  GroupDiscovery, _preset_key,
                                  build_discovered_config, discover_groups,
                                  write_discovered_config)
from crc_checker.verify.runner import run_config

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "example"
CONFIG = EXAMPLE / "config.json"
TRACE = EXAMPLE / "trace" / "example.blf"
SCHEMA = ROOT / "config.schema.json"


@pytest.fixture(scope="module")
def discovered():
    """Discover the bundled example once (the trace is small but fixed)."""
    return discover_groups(load_config(str(CONFIG)), [str(TRACE)])


def test_every_example_group_is_confident(discovered):
    """The synthetic trace reproduces all seven shipped protection groups."""
    assert len(discovered.groups) == 7
    assert len(discovered.confident_groups) == 7
    assert not any(group.warning for group in discovered.groups)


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
    assert len(verdicts) == 560
    assert all(verdict.is_pass for verdict in verdicts)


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
    assert "Discovered 7/7 group(s) confidently." in result.output
    assert json.loads(table.read_text(encoding="utf-8"))["groups"]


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
