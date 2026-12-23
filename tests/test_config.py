"""Tests for RunConfig JSON loading (crc.overrides, dbc_merge)."""

import json
from pathlib import Path

import pytest

from crc_checker.config import load_config


def _write_config(tmp_path, data: dict) -> str:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


class TestLoadConfigCrcOverrides:
    """crc.overrides: per-message algorithm overrides."""

    def test_overrides_parsed(self, tmp_path):
        """overrides map is parsed verbatim."""
        path = _write_config(tmp_path, {
            "dbc": "x.dbc",
            "traces": ["t.blf"],
            "crc": {
                "preset": "CRC8/SAE-J1850",
                "auto_classify": True,
                "overrides": {"0x287": "SUM8/XOR-FF", "Msg_9": "SUM8"},
            },
        })
        cfg = load_config(path)
        assert cfg.crc_overrides == {"0x287": "SUM8/XOR-FF", "Msg_9": "SUM8"}
        assert cfg.crc_auto_classify is True

    def test_overrides_default_empty(self, tmp_path):
        """Missing overrides key yields an empty dict (not None)."""
        path = _write_config(tmp_path, {
            "dbc": "x.dbc", "traces": ["t.blf"],
            "crc": {"preset": "CRC8/SAE-J1850"},
        })
        cfg = load_config(path)
        assert not cfg.crc_overrides

    def test_overrides_without_crc_section(self, tmp_path):
        """No crc section at all still yields an empty overrides dict."""
        path = _write_config(tmp_path, {"dbc": "x.dbc", "traces": ["t.blf"]})
        cfg = load_config(path)
        assert not cfg.crc_overrides


class TestLoadConfigTypeValidation:
    """Wrongly typed nested options fail at load time, not mid-run."""

    @pytest.mark.parametrize("crc, needle", [
        ({"profiles": [1]}, "crc.profiles"),
        ({"profiles": {"p01": {"counter_max_valid": "bad"}}},
         "counter_max_valid"),
        ({"profiles": {"p01": {"max_delta_counter": 0}}}, "max_delta_counter"),
        ({"profiles": {"p04": {"length_field": [0, 0]}}}, "length_field"),
        ({"profiles": {"p99": {"crc_width": 8}}}, "preset"),
        ({"range_overrides": {"X": {"mode": []}}}, "mode"),
        ({"range_overrides": {"X": {"start_byte": "0"}}}, "start_byte"),
        ({"custom": {"width": 8, "poly": 0x2F, "type": []}}, "crc.custom.type"),
        ({"custom": {"width": 8, "poly": "471"}}, "0x"),
        ({"skip": 5}, "crc.skip"),
        ({"overrides": ["SUM8"]}, "crc.overrides"),
        ({"range_overrides": ["x"]}, "crc.range_overrides"),
        ({"range_overrides": {"X": None}}, "crc.range_overrides"),
        ({"message_profiles": {"0x400": None}}, "crc.message_profiles"),
        ({"dataid_lists": [1]}, "crc.dataid_lists"),
        ({"dataid_lists": {"Msg": [1, 2]}}, "16 bytes"),
        ({"dataid_lists": {"Msg": [0] * 15 + [999]}}, "0..255"),
        ({"profile_by_width": "yes"}, "crc.profile_by_width"),
    ])
    def test_crc_section_types(self, tmp_path, crc, needle):
        """CRC sub-sections reject wrong types with the offending key named."""
        path = _write_config(tmp_path, {
            "dbc": "x.dbc", "traces": ["t.blf"], "crc": crc,
        })
        with pytest.raises(ValueError, match=needle):
            load_config(path)

    @pytest.mark.parametrize("section, needle", [
        ({"filter": {"frame_ids": "0x143"}}, "filter.frame_ids"),
        ({"filter": {"frame_ids": ["nope"]}}, "filter.frame_ids"),
        ({"signals": {"patterns_file": 3}}, "signals.patterns_file"),
        ({"output": {"only_failures": "true"}}, "output.only_failures"),
        ({"output": {"language": 1}}, "output.language"),
        ({"dataid": {"mapping": [1]}}, "dataid.mapping"),
        ({"dataid": {"default": 0x10000}}, "dataid.default"),
        ({"range": {"mode": []}}, "range.mode"),
        ({"rc": {"max_delta": 0}}, "rc.max_delta"),
    ])
    def test_other_section_types(self, tmp_path, section, needle):
        """Filter/signals/output/dataid option types are checked at load time."""
        data = {"dbc": "x.dbc", "traces": ["t.blf"]}
        data.update(section)
        with pytest.raises(ValueError, match=needle):
            load_config(_write_config(tmp_path, data))


class TestOutputLanguage:
    """output.language selects the HTML report language."""

    @pytest.mark.parametrize("raw,expected", [
        ("en", "en"),
        ("EN", "en"),
        (" zh ", "zh"),
        ("", "zh"),
    ])
    def test_language_is_normalized(self, tmp_path, raw, expected):
        """Supported codes are case-insensitive; blank means the default."""
        path = _write_config(tmp_path, {
            "dbc": "x.dbc", "traces": ["t.blf"],
            "output": {"language": raw},
        })
        assert load_config(path).output_language == expected

    def test_missing_language_defaults_to_zh(self, tmp_path):
        """Configs without output.language keep Chinese reports."""
        path = _write_config(tmp_path, {
            "dbc": "x.dbc", "traces": ["t.blf"],
            "output": {"format": "html"},
        })
        assert load_config(path).output_language == "zh"

    def test_invalid_language_names_the_config_key(self, tmp_path):
        """Unknown languages are rejected at load time."""
        path = _write_config(tmp_path, {
            "dbc": "x.dbc", "traces": ["t.blf"],
            "output": {"language": "fr"},
        })
        with pytest.raises(ValueError, match="output.language must be one of: zh, en"):
            load_config(path)


def test_validate_config_reports_null_mapping_values(tmp_path):
    """validate-config returns a config error for null override values."""
    from crc_checker.config_check import has_errors, validate_config_file  # pylint: disable=import-outside-toplevel

    path = _write_config(tmp_path, {
        "dbc": "x.dbc", "traces": ["t.blf"],
        "crc": {"message_profiles": {"0x400": None},
                "range_overrides": {"X": None}},
    })
    issues = validate_config_file(path)
    assert has_errors(issues)
    assert "message_profiles" in issues[0].message


class TestCrcWidthWarning:  # pylint: disable=too-few-public-methods
    """A preset width that cannot match the DBC signal is reported up front."""

    def test_width_mismatch_warns(self):
        """An 8-bit preset against a 16-bit CRC signal produces a warning."""
        # pylint: disable=import-outside-toplevel
        from crc_checker.config import RunConfig, apply_crc_config
        from crc_checker.dbc.parser import parse_dbc

        dbc = str(Path(__file__).resolve().parent.parent
                  / "examples" / "example" / "dbc" / "network.dbc")
        map_ = parse_dbc(dbc)
        cfg = RunConfig(dbc=dbc, traces=["trace.blf"], crc_preset="CRC8/AUTOSAR")
        apply_crc_config(cfg, map_)
        # Beta_CRC is a 16-bit signal; the 8-bit preset can never match it.
        assert any("Beta_CRC" in warning and "16 bits" in warning
                   for warning in cfg.warnings)


class TestLoadConfigDbcMerge:
    """dbc_merge: merge all DBCs into one map instead of per-channel selection."""

    def test_dbc_merge_true(self, tmp_path):
        """Top-level dbc_merge is parsed."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "dbc_merge": True, "traces": ["t.blf"],
        })
        assert load_config(path).dbc_merge is True

    def test_dbc_merge_default_false(self, tmp_path):
        """Omitted dbc_merge defaults to False (per-channel selection)."""
        path = _write_config(tmp_path, {"dbc": "dbc", "traces": ["t.blf"]})
        assert load_config(path).dbc_merge is False


class TestConfigValidation:
    """Misspelled keys warn; crash-prone values fail at load time."""

    def test_unknown_keys_are_reported(self, tmp_path):
        """A typo is surfaced instead of silently doing nothing."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "crc": {"presett": "CRC8/SAE-J1850"},
            "filtre": {},
        })
        warnings = load_config(path).warnings
        assert any("crc.presett" in w for w in warnings)
        assert any("filtre" in w for w in warnings)

    def test_comment_keys_do_not_warn(self, tmp_path):
        """``_comment``-style documentation keys are allowed."""
        path = _write_config(tmp_path, {
            "_comment": "doc", "dbc": "dbc", "traces": ["t.blf"],
            "crc": {"_comment": "doc", "preset": "CRC8/SAE-J1850"},
        })
        assert not load_config(path).warnings

    def test_max_frames_must_be_int(self, tmp_path):
        """A string would crash mid-run on ``frame_count >= max_frames``."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "filter": {"max_frames": "6000"},
        })
        with pytest.raises(ValueError, match="filter.max_frames"):
            load_config(path)

    def test_bad_dataid_position_is_rejected(self, tmp_path):
        """Anything but prepend/append used to silently mean prepend."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "dataid": {"position": "middle"},
        })
        with pytest.raises(ValueError, match="dataid.position"):
            load_config(path)

    def test_custom_crc_requires_width_and_poly(self, tmp_path):
        """Missing keys must not surface as a bare KeyError later."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "crc": {"custom": {"width": 8}},
        })
        with pytest.raises(ValueError, match="poly"):
            load_config(path)


class TestMessageProfiles:
    """crc.message_profiles: explicit per-message E2E profile."""

    def test_hint_and_profile_key_are_resolved(self, tmp_path):
        """A profile hint ("Profile 2") and a key ("p22") both normalize."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "crc": {"message_profiles": {
                "0x400": "Profile 2",
                "SYNC_FC_CRC": "p22",
            }},
        })
        assert load_config(path).crc_message_profiles == {
            "0x400": "p02",
            "SYNC_FC_CRC": "p22",
        }

    def test_custom_profile_key_is_accepted(self, tmp_path):
        """A profile defined under crc.profiles can be assigned per message."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "crc": {
                "profiles": {"mysync": {"preset": "CRC8/H2F", "crc_width": 8}},
                "message_profiles": {"0x400": "mysync"},
            },
        })
        assert load_config(path).crc_message_profiles == {"0x400": "mysync"}

    def test_unknown_profile_is_rejected(self, tmp_path):
        """A typo must fail at load time, before any trace is parsed."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "crc": {"message_profiles": {"0x400": "Profile 99"}},
        })
        with pytest.raises(ValueError, match="unknown profile"):
            load_config(path)


class TestRcSkipWhen:
    """rc.skip_when: per-message gates for companion frames (CanTSyn FUP)."""

    def test_gates_are_parsed_as_tuples(self, tmp_path):
        """Both list and object forms become (byte, mask, value) tuples."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "rc": {"skip_when": {
                "0x400": [0, 8, 8],
                "CCU_TimeSync": {"byte": 0, "mask": 8, "value": 8},
            }},
        })
        cfg = load_config(path)
        assert cfg.rc_skip_when == {
            "0x400": (0, 8, 8),
            "CCU_TimeSync": (0, 8, 8),
        }

    def test_default_is_empty(self, tmp_path):
        """No gates configured means no filtering."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "rc": {"max_valid": 15},
        })
        assert not load_config(path).rc_skip_when

    @pytest.mark.parametrize("gate, needle", [
        ([0, 8], "must be \\[byte, mask, value\\]"),
        ([0, 0, 0], "mask must be 1..255"),
        ([0, 8, 1], "bits outside the mask"),
        ({"byte": 0, "mask": 8}, "missing field"),
        ({"byte": 0, "mask": 8, "value": 8, "extra": 1}, "unknown field"),
    ])
    def test_invalid_gate_is_rejected(self, tmp_path, gate, needle):
        """A malformed gate fails at load time, not on the first frame."""
        path = _write_config(tmp_path, {
            "dbc": "dbc", "traces": ["t.blf"],
            "rc": {"skip_when": {"0x400": gate}},
        })
        with pytest.raises(ValueError, match=needle):
            load_config(path)
