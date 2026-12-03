"""Regression tests for the full-repository master bug scan.

Each test pins one confirmed defect fixed on ``fix/bug-scan-master``:
reflected CRC init, generic comments vs width profiles, DataID parsing and
matching precedence, trace channel/DLC normalization, report frame keys,
multiplexed signals, CLI output handling and config validation.
"""

# Tests exercise module-private helpers on purpose.
# pylint: disable=protected-access,too-many-lines

from __future__ import annotations

import codecs
import json
import os
from pathlib import Path

import can
import openpyxl
import pytest
from click.testing import CliRunner

from cli.common import guard_output_path, write_text_output
from cli.main import cli
from crc_checker.config import RunConfig, apply_crc_config, load_config
from crc_checker.config_check import _check_named_mapping
from crc_checker.core.models import CanFrame, CRCParams, CRCRange
from crc_checker.crc.classify import classify_crc_algo, parse_sum_byte_range
from crc_checker.crc.custom import parse_custom_crc
from crc_checker.crc.engine import CRCEngine
from crc_checker.crc.presets import get_preset
from crc_checker.crc.profiles import has_dataid_mode, load_profiles
from crc_checker.dataid.mappings import BUILTIN_MAPPINGS, ColumnMapping
from crc_checker.dataid.matching import match_sheet_to_dbc
from crc_checker.dataid.models import DataIDMap
from crc_checker.dataid.parser import parse_dataid_xlsx
from crc_checker.dataid.rows import (
    _add_dataid_row, _auto_detect_columns,
)
from crc_checker.dbc.models import (
    DBCProtectionMap, MessageProtection, SignalInfo,
)
from crc_checker.dbc.parser import DBCParser
from crc_checker.dbc.resolver import SignalResolver
from crc_checker.protect.base import filter_by_mux
from crc_checker.protect.checksum import CRCVerifier
from crc_checker.protect.rolling_counter import RollingCounterVerifier
from crc_checker.protect.writer import (
    expected_checksum, protect_payload, rewrite_trace,
)
from crc_checker.regex_safety import RegexTimeout, compile_pattern
from crc_checker.report.html import write_html
from crc_checker.trace.reader import TraceReader
from crc_checker.verify.engine import VerifyEngine
from crc_checker.verify.models import VerifyReport, VerifyVerdict
from tests.config_helpers import EXAMPLE, run_cli
from webapp.catalog import scan_projects
from webapp.service import JobRegistry

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# CRC engine / comment classification
# ---------------------------------------------------------------------------

def test_reflected_crc_starts_from_reflected_init():
    """The LSB-first path must start from reflect(init), not init itself."""
    iso = CRCParams(width=16, polynomial=0x1021, initial_value=0xC6C6,
                    final_xor=0, reflect_in=True, reflect_out=True,
                    checksum_type="crc")
    assert CRCEngine(iso).compute(b"123456789") == 0xBF05
    tms = CRCParams(width=16, polynomial=0x1021, initial_value=0x89EC,
                    final_xor=0, reflect_in=True, reflect_out=True,
                    checksum_type="crc")
    assert CRCEngine(tms).compute(b"123456789") == 0x26B1


def test_generic_crc_comment_keeps_width_selected_profile():
    """A bare "CRC"/"Checksum" mention must not downgrade P05 to CRC8."""
    protection_map = DBCProtectionMap()
    protection_map.messages[0x100] = [MessageProtection(
        frame_id=0x100, frame_name="M", dlc=64,
        checksum_signal=SignalInfo("Checksum_X", 0, 16),
        rolling_counter_signal=SignalInfo("AliveCounter_X", 16, 4),
        checksum_comment="Checksum over payload")]
    apply_crc_config(
        RunConfig(crc_profile_by_width=True, crc_auto_classify=True),
        protection_map)
    group = protection_map.messages[0x100][0]
    assert group.crc_params.width == 16
    assert group.e2e_profile == "Profile 5"
    assert group.crc_range.end_byte == 56


@pytest.mark.parametrize("comment,expected", [
    ("E2E Profile 1A CRC. Counter in low nibble of byte 1.", "p01"),
    ("E2E Profile 11 CRC, counter in low nibble of byte 1", "p11"),
    ("E2E Profile 1A NIBBLE CRC", "p01n"),
    ("Profile 1A CRC, low byte of DataID then high byte", "p01l"),
])
def test_dataid_mode_words_are_not_counter_descriptions(comment, expected):
    """LOW/NIBBLE describing the counter is not a DataID mode."""
    assert classify_crc_algo(comment) == expected


def test_has_dataid_mode_requires_dataid_context_for_counter_words():
    """Standalone mode words still count; counter descriptions do not."""
    assert has_dataid_mode("Profile 1A NIBBLE", "NIBBLE") is True
    assert has_dataid_mode("DATAID_LOW", "LOW") is True
    assert has_dataid_mode("Counter in low nibble of byte 1", "LOW") is False


def test_sum_classification_accepts_parenthesised_mask():
    """'and (0xFF)' is a plain additive sum, not an unknown CRC."""
    assert classify_crc_algo(
        "Checksum = (byte0+byte1+byte2) and (0xFF)") == "sum"


def test_xor_seed_with_ff_is_not_sum_xor():
    """A pure byte-wise XOR with a 0xFF seed stays XOR8/SEED."""
    assert classify_crc_algo(
        "DataID XOR Byte0 XOR Byte1 XOR Byte2 XOR 0xFF") == "xor_seed"


@pytest.mark.parametrize("comment,expected", [
    ("Checksum = (byte1...7) and 0xFF", (1, 7)),
    ("Checksum = (bytes 1-7) and 0xFF", (1, 7)),
    ("Checksum = (byte1..7) and 0xFF", (1, 7)),
])
def test_sum_range_parses_ellipsis_and_dash(comment, expected):
    """Ellipsis and dash range spellings both yield the covered byte range."""
    assert parse_sum_byte_range(comment) == expected


# ---------------------------------------------------------------------------
# Custom CRC / config validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("payload", [
    {"width": None, "poly": "0x2F"},
    {"width": 8, "poly": None},
    {"width": 8, "poly": "0x2F", "reflect_in": "false"},
    {"width": 8, "poly": "0x2F", "reflect_out": 0},
])
def test_custom_crc_rejects_null_and_string_booleans(payload):
    """Null required fields and string truthiness must not become a CRC."""
    with pytest.raises(ValueError):
        parse_custom_crc(payload)


def _load_config(tmp_path: Path, data: dict) -> RunConfig:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return load_config(str(path))


def test_config_rejects_inverted_range_override(tmp_path):
    """An inverted custom range would slice empty bytes and CRC everything as 0."""
    with pytest.raises(ValueError, match="end_byte"):
        _load_config(tmp_path, {
            "dbc": "x.dbc", "traces": ["t.blf"],
            "crc": {"range_overrides": {
                "M": {"mode": "custom_range", "start_byte": 10,
                      "end_byte": 5}}},
        })


def test_profile_override_rejects_inverted_range_and_unknown_preset():
    """Profile ranges and preset names are validated at config load time."""
    with pytest.raises(ValueError, match="end_byte"):
        load_profiles({"p05": {"range": {
            "mode": "custom_range", "start_byte": 10, "end_byte": 5}}})
    with pytest.raises(ValueError, match="unknown preset"):
        load_profiles({"p05": {"preset": "NOT-A-PRESET"}})


@pytest.mark.parametrize("key", ["traces", "dbcs"])
def test_config_rejects_empty_path_entries(tmp_path, key):
    """Path('') is the process CWD; empty trace/DBC entries must be rejected."""
    data = {"dbc": "x.dbc", "traces": ["t.blf"]}
    data[key] = [""]
    with pytest.raises(ValueError, match="non-empty"):
        _load_config(tmp_path, data)


# ---------------------------------------------------------------------------
# DataID workbook parsing / matching
# ---------------------------------------------------------------------------

def _save_workbook(path: Path, rows: list[list]) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "S"
    for row in rows:
        sheet.append(row)
    workbook.save(path)


def test_single_dataid_column_without_padding_parses(tmp_path):
    """A 3-column generic_abc sheet must not require a fabricated low column."""
    path = tmp_path / "ids.xlsx"
    _save_workbook(path, [
        ["Signal Name", "Message ID", "DataID"],
        ["Sig_CRC", "0x100", "0x1234"],
    ])
    dataid_map = parse_dataid_xlsx(str(path), "S", mapping="generic_abc")
    assert dataid_map._map == {(0x100, "Sig_CRC"): 0x1234}


def test_optional_remark_column_is_not_required(tmp_path):
    """single_16bit declares remark column 5; a 5-column sheet must still parse."""
    path = tmp_path / "ids.xlsx"
    _save_workbook(path, [
        ["title"],
        [None, None, "Signal Name", "Message ID", "Data ID"],
        [None, None, "Sig_CRC", "0x100", "0x1234"],
    ])
    dataid_map = parse_dataid_xlsx(str(path), "S", mapping="single_16bit")
    assert dataid_map._map == {(0x100, "Sig_CRC"): 0x1234}


def test_deceleration_header_does_not_switch_dataid_to_decimal():
    """Only a DataID header with '(dec)' changes the DataID text base."""
    mapping = _auto_detect_columns(
        ColumnMapping(), ["Signal", "Message ID", "DataID", "Deceleration"])
    assert mapping.dataid_base == 16


def test_default_filter_accepts_chks_suffix():
    """The resolver recognises _chks/Chks; the DataID row filter must too."""
    dataid_map = DataIDMap()
    assert _add_dataid_row(
        ["ADC_ADAS1Chks", "0x202", "0x1234"],
        BUILTIN_MAPPINGS["generic_abc"], dataid_map)
    assert dataid_map._map == {(0x202, "ADC_ADAS1Chks"): 0x1234}


def test_sheet_matching_prefers_config_over_history():
    """A token tie between Config and History resolves to the live sheet."""
    assert match_sheet_to_dbc(
        "CCU.dbc", ["CCU_History", "CCU_Config"]) == "CCU_Config"


def _protection(**overrides) -> MessageProtection:
    defaults = {
        "frame_id": 0x100,
        "frame_name": "M",
        "dlc": 8,
        "checksum_signal": SignalInfo("Unmatched_CRC", 0, 8),
    }
    defaults.update(overrides)
    return MessageProtection(**defaults)


def test_exact_dataid_signal_match_wins_over_normalized_collision():
    """Exact beats the lossy underscore/case-normalized index."""
    dataid_map = DataIDMap()
    dataid_map.add(0x100, "CCU_1_CRC_1", 0x1111)
    dataid_map.add(0x100, "CCU_1_CRC1", 0x2222)
    protection_map = DBCProtectionMap()
    group = _protection(checksum_signal=SignalInfo("CCU_1_CRC_1", 0, 8))
    protection_map.messages[0x100] = [group]
    protection_map.apply_dataid_map(dataid_map)
    assert group.dataid == 0x1111


def test_pair_suffix_dataid_match_wins_over_frame_name():
    """The instance suffix is more specific than the message-level entry."""
    dataid_map = DataIDMap()
    dataid_map.add(0x100, "CCU_ZCUR_8", 0x0100)
    dataid_map.add(0x100, "ZCUR_8", 0x011D)
    protection_map = DBCProtectionMap()
    group = _protection(frame_name="CCU_ZCUR_8", pair_suffix="ZCUR_8")
    protection_map.messages[0x100] = [group]
    protection_map.apply_dataid_map(dataid_map)
    assert group.dataid == 0x011D


def test_fuzzy_match_does_not_leak_between_multi_crc_instances():
    """One CRC instance's workbook name must not feed its sibling group."""
    dataid_map = DataIDMap()
    dataid_map.add(0x100, "CCU_1_CRC2", 0x0414)
    protection_map = DBCProtectionMap()
    group = _protection(frame_name="CCU_1", frame_protection_count=2)
    protection_map.messages[0x100] = [group]
    protection_map.apply_dataid_map(dataid_map)
    assert group.dataid is None


# ---------------------------------------------------------------------------
# DBC parsing
# ---------------------------------------------------------------------------

def test_directory_scan_is_case_insensitive_and_rejects_non_dbc(tmp_path):
    """Upper-case .DBC files are found; a non-DBC file is a usage error."""
    (tmp_path / "NETWORK.DBC").write_text("VERSION \"\"\n", encoding="utf-8")
    assert DBCParser._collect_dbc_files([str(tmp_path)]) == [
        str(tmp_path / "NETWORK.DBC")]
    notes = tmp_path / "notes.txt"
    notes.write_text("not a dbc", encoding="utf-8")
    with pytest.raises(ValueError, match="Not a .dbc file"):
        DBCParser._collect_dbc_files([str(notes)])


def test_utf8_bom_does_not_swallow_the_first_frame(tmp_path):
    """A BOM before a leading BO_ line used to hide that frame."""
    dbc = (
        "BO_ 256 MSG: 8 ECU\n"
        " SG_ Checksum_Msg : 8|8@1+ (1,0) [0|255] \"\" ECU\n"
        " SG_ AliveCounter_Msg : 0|4@1+ (1,0) [0|15] \"\" ECU\n"
    )
    path = tmp_path / "bom.dbc"
    path.write_bytes(codecs.BOM_UTF8 + dbc.encode("utf-8"))
    protection_map = DBCParser().parse(str(path))
    assert 0x100 in protection_map.messages


def test_bus_marker_is_case_insensitive():
    """Upper-case _CAN03 bus markers are stripped like _Can03."""
    resolver = SignalResolver()
    assert resolver.is_checksum_signal("SGU1_Msg_CheckSum_CAN03")
    assert resolver.is_rolling_counter_signal("SGU1_Msg_AliveCounter_CAN03")


def test_user_regex_has_an_execution_timeout():
    """A catastrophic user pattern aborts instead of stalling verification."""
    pattern = compile_pattern(r"^(a|aa)+$")
    with pytest.raises(RegexTimeout):
        pattern.match("a" * 40 + "b")


# ---------------------------------------------------------------------------
# Trace reader / report
# ---------------------------------------------------------------------------

class _FakeReader:
    """Minimal python-can reader iterating over pre-built messages."""

    def __init__(self, messages):
        self._messages = messages

    def __iter__(self):
        return iter(self._messages)

    def stop(self):
        """python-can reader protocol."""


def test_reader_normalizes_channel_and_uses_payload_length():
    """None/string channels and a TRC DLC code must not leak into CanFrame."""
    message = can.Message(timestamp=0.0, arbitration_id=0x100,
                          is_extended_id=False, channel=None,
                          dlc=15, data=bytes(64))
    reader = TraceReader("trace.csv")
    reader._reader = _FakeReader([message])
    frame = next(reader.frames())
    assert frame.channel == 0
    assert frame.dlc == 64


def test_trc_channel_is_converted_to_zero_based():
    """TRC's 1-based CANoe bus number becomes a 0-based CanFrame channel."""
    message = can.Message(timestamp=0.0, arbitration_id=0x100,
                          is_extended_id=False, channel=1,
                          dlc=8, data=bytes(8))
    reader = TraceReader("trace.trc")
    reader._reader = _FakeReader([message])
    assert next(reader.frames()).channel == 0


def test_html_report_tolerates_a_none_channel(tmp_path):
    """A None/string channel must not crash the report's channel tag."""
    report = VerifyReport(trace_path="t.csv", total_frames=1)
    verdict = VerifyVerdict(
        frame_id=0x100, timestamp=0.0, algorithm="crc", signal_name="CRC",
        expected_value=0, actual_value=0, is_pass=True, channel=None)
    report.verdicts.append(verdict)
    report.add_frame_data(0.0, 0x100, bytes(8), channel=None)
    path = tmp_path / "report.html"
    write_html(report, str(path))
    assert "CH0" in path.read_text(encoding="utf-8")


def test_duplicate_timestamps_produce_separate_sections(tmp_path):
    """Two distinct frames sharing a timestamp keep separate hex dumps."""
    report = VerifyReport(trace_path="t.blf", total_frames=2)
    for index, data in ((1, b"\x01" * 8), (2, b"\x02" * 8)):
        verdict = VerifyVerdict(
            frame_id=0x100, timestamp=1.0, algorithm="crc",
            signal_name="CRC", expected_value=0, actual_value=0,
            is_pass=True, frame_index=index)
        report.verdicts.append(verdict)
        report.add_frame_data(1.0, 0x100, data, frame_index=index)
    path = tmp_path / "report.html"
    write_html(report, str(path))
    text = path.read_text(encoding="utf-8")
    assert text.count('class="frame-section') == 2


def test_header_field_error_highlights_the_header_byte(tmp_path):
    """DataIdError must mark the header byte, not the matching CRC byte."""
    report = VerifyReport(trace_path="t.blf", total_frames=1)
    verdict = VerifyVerdict(
        frame_id=0x100, timestamp=0.0, algorithm="crc", signal_name="CRC",
        expected_value=0, actual_value=0, is_pass=False, start_bit=0,
        length=8, e2e_status="DataIdError", failure_field=(2, 1))
    report.verdicts.append(verdict)
    report.add_frame_data(0.0, 0x100, bytes(8))
    path = tmp_path / "report.html"
    write_html(report, str(path))
    text = path.read_text(encoding="utf-8")
    # The legend uses the same classes, so match the actual data-byte markup.
    assert text.count('class="hex-byte crc-fail">00') == 1
    assert 'class="hex-byte crc-pass">00' in text


def test_frame_names_are_channel_aware():
    """The same frame id can carry different names on different buses."""
    report = VerifyReport()
    report.set_frame_name(0x100, "VehicleMsg", channel=0)
    report.set_frame_name(0x100, "RadarMsg", channel=1)
    assert report.get_frame_name(0x100, 0) == "VehicleMsg"
    assert report.get_frame_name(0x100, 1) == "RadarMsg"
    report.set_frame_name(0x200, "Fallback")
    assert report.get_frame_name(0x200, 3) == "Fallback"


# ---------------------------------------------------------------------------
# Protection filtering / writer
# ---------------------------------------------------------------------------

def _mux_protection() -> MessageProtection:
    mux = SignalInfo("Mux", 0, 8)
    return MessageProtection(
        frame_id=0x100, frame_name="M", dlc=8,
        checksum_signal=SignalInfo("CRC_1", 8, 8, mux_value=1,
                                   mux_signal=mux),
        rolling_counter_signal=SignalInfo("Counter_1", 16, 4, mux_value=1,
                                          mux_signal=mux))


def test_multiplexed_groups_only_match_their_branch():
    """A mux-branch CRC must not be verified on frames from another branch."""
    protection = _mux_protection()
    assert not filter_by_mux([protection], bytes(8))
    assert filter_by_mux([protection], bytes([1, 0, 0, 0, 0, 0, 0, 0])) == [
        protection]


def test_verifier_skips_a_checksum_field_outside_the_payload():
    """A truncated frame must not produce a phantom CRC verdict."""
    params = get_preset("CRC8/SAE-J1850")
    protection = MessageProtection(
        frame_id=0x100, frame_name="M", dlc=4,
        checksum_signal=SignalInfo("Checksum", 56, 8),
        crc_params=params, crc_range=CRCRange(mode="exclude_crc"))
    frame = CanFrame(timestamp=0.0, arbitration_id=0x100, dlc=4,
                     data=bytes(4), is_fd=False, is_extended=False, channel=0)
    assert CRCVerifier().verify(frame, protection) is None


def test_payload_writer_does_not_count_unwritable_checksums():
    """A checksum outside the payload must not be reported as written."""
    params = get_preset("CRC8/SAE-J1850")
    protection = MessageProtection(
        frame_id=0x100, frame_name="M", dlc=4,
        checksum_signal=SignalInfo("Checksum", 56, 8),
        crc_params=params, crc_range=CRCRange(mode="exclude_crc"))
    frame = CanFrame(timestamp=0.0, arbitration_id=0x100, dlc=4,
                     data=bytes(4), is_fd=False, is_extended=False, channel=0)
    _data, written, converged = protect_payload(frame, [protection])
    assert written == 0
    assert converged is True


def test_writer_accepts_a_run_wide_default_crc_params():
    """Direct API callers without per-group params still get a written CRC."""
    params = get_preset("CRC8/SAE-J1850")
    protection = MessageProtection(
        frame_id=0x100, frame_name="M", dlc=8,
        checksum_signal=SignalInfo("Checksum", 0, 8),
        crc_range=CRCRange(mode="exclude_crc"))
    frame = CanFrame(timestamp=0.0, arbitration_id=0x100, dlc=8,
                     data=bytes(8), is_fd=False, is_extended=False, channel=0)
    assert expected_checksum(frame, protection, params) is not None


def test_rc_wrap_after_one_lost_frame_is_skip_not_reset():
    """13 -> 0 with max 14 lost the 14; that is a sequence gap, not a reset."""
    protection = MessageProtection(
        frame_id=0x100, frame_name="M", dlc=8,
        rolling_counter_signal=SignalInfo("AliveCounter", 0, 4),
        rc_max_valid=14, rc_max_delta=1)
    verifier = RollingCounterVerifier()
    frames = [
        CanFrame(timestamp=0.0, arbitration_id=0x100, dlc=8,
                 data=bytes([13]), is_fd=False, is_extended=False, channel=0),
        CanFrame(timestamp=1.0, arbitration_id=0x100, dlc=8,
                 data=bytes([0]), is_fd=False, is_extended=False, channel=0),
    ]
    assert verifier.verify(frames[0], protection).is_pass
    assert verifier.verify(frames[1], protection) is None  # held for folding
    pending = verifier.flush()
    assert len(pending) == 1
    assert not pending[0].is_pass
    assert pending[0].detail.startswith("SKIP")


# ---------------------------------------------------------------------------
# Rewrite / memory
# ---------------------------------------------------------------------------

class _FrameReader:  # pylint: disable=too-few-public-methods
    """Minimal TraceReader stand-in for engine tests."""

    def __init__(self, frames):
        self._frames = frames
        self.file_path = "memory"

    def frames(self):
        """Iterate the pre-built frames."""
        return iter(self._frames)


def test_folded_rc_payloads_are_pruned():
    """Repeat frames of a stuck counter must not keep their payloads."""
    protection_map = DBCProtectionMap()
    protection_map.messages[0x123] = [MessageProtection(
        frame_id=0x123, frame_name="M", dlc=8,
        rolling_counter_signal=SignalInfo("AliveCounter", 0, 4))]
    engine = VerifyEngine(protection_map, algorithms=[RollingCounterVerifier()])
    frames = [
        CanFrame(timestamp=float(i), arbitration_id=0x123, dlc=8,
                 data=bytes([value]), is_fd=False, is_extended=False,
                 channel=0)
        for i, value in enumerate([0, 1, 2, 2, 2, 2])
    ]
    report = engine.run(_FrameReader(frames))
    # Three passing frames + the first failing frame; the three folded
    # repeats are dropped.
    assert len(report._frame_data) == 4


def test_asc_rewrite_keeps_the_absolute_start_date(tmp_path):
    """The ASC date header must come from the trace, not the rewrite time."""
    source = tmp_path / "in.blf"
    first_ts = 1_700_000_000.1
    with can.BLFWriter(str(source)) as writer:
        for offset in (0.0, 0.1):
            writer.on_message_received(can.Message(
                timestamp=first_ts + offset, arbitration_id=0x100,
                is_extended_id=False, channel=0, dlc=8, data=bytes(8)))
    target = tmp_path / "out.asc"
    stats = rewrite_trace(str(source), str(target), DBCProtectionMap())
    assert stats.frames == 2
    date_line = target.read_text(encoding="utf-8").splitlines()[0]
    assert date_line.startswith("date ") and "2023" in date_line
    absolute = [msg.timestamp for msg in can.ASCReader(
        str(target), relative_timestamp=False)]
    assert abs(absolute[0] - first_ts) < 0.01
    assert abs(absolute[1] - (first_ts + 0.1)) < 0.01


# ---------------------------------------------------------------------------
# CLI / catalog
# ---------------------------------------------------------------------------

def test_cli_output_helper_creates_parent_directories(tmp_path):
    """Writing a report into a missing directory creates it instead of crashing."""
    target = tmp_path / "missing" / "report.html"
    write_text_output(str(target), "ok")
    assert target.read_text(encoding="utf-8") == "ok"


def test_cli_refuses_to_overwrite_an_input_file(tmp_path):
    """--output-file equal to a trace/DBC is a usage error, not data loss."""
    source = tmp_path / "trace.blf"
    source.write_bytes(b"x")
    with pytest.raises(Exception, match="Refusing to overwrite"):
        guard_output_path(str(source), [str(source)])


def test_cli_rejects_negative_max_frames():
    """A negative cap used to verify zero frames and exit 0."""
    result = CliRunner().invoke(cli, [
        "verify", str(EXAMPLE / "dbc"),
        "-t", str(EXAMPLE / "trace" / "example.blf"),
        "--max-frames", "-1",
    ])
    assert result.exit_code == 2


def test_infer_reports_a_corrupt_trace_without_a_traceback(tmp_path):
    """Corrupt trace bytes become a CLI error instead of a struct traceback."""
    corrupt = tmp_path / "garbage.blf"
    corrupt.write_bytes(b"\x00\x01\x02")
    result = run_cli("infer", "-t", str(corrupt))
    assert result.exit_code == 1
    assert "Traceback" not in result.output
    assert "Cannot read trace" in result.output


def test_validate_config_accepts_an_inline_json_mapping():
    """Runtime accepts a JSON-object mapping; the validator must too."""
    issues: list = []
    cfg = RunConfig(dataid_mapping='{"col_signal_name": 0}')
    _check_named_mapping(cfg, issues)
    assert issues and issues[0].level == "ok"


def test_validate_config_accepts_a_builtin_mapping_with_a_custom_file(tmp_path):
    """A custom mapping_file must not hide the built-in names at runtime."""
    custom = tmp_path / "mappings.yaml"
    custom.write_text(
        "mappings:\n  custom_layout:\n    col_signal_name: 0\n",
        encoding="utf-8")
    issues: list = []
    cfg = RunConfig(dataid_mapping="generic_abc",
                    dataid_mapping_file=str(custom))
    _check_named_mapping(cfg, issues)
    assert issues and issues[0].level == "ok"


def _write_project(path: Path, dataid_mapping=None, crc=None) -> None:
    path.mkdir(parents=True, exist_ok=True)
    config = {"dbc": "x.dbc", "traces": ["t.blf"]}
    if dataid_mapping is not None:
        config["dataid"] = {"mapping": dataid_mapping}
    if crc is not None:
        config["crc"] = crc
    (path / "config.json").write_text(json.dumps(config), encoding="utf-8")


def test_catalog_survives_inline_mapping_and_wrong_section_types(tmp_path):
    """One editable project config must not 500 the whole project list."""
    _write_project(tmp_path / "grp" / "proj",
                   dataid_mapping={"col_signal_name": 0}, crc=[])
    projects = scan_projects(tmp_path)
    assert len(projects) == 1
    assert projects[0].summary["dataid"] == "custom mapping"


def test_catalog_disambiguates_flat_and_grouped_project_ids(tmp_path):
    """Flat and grouped layouts with the same name stay individually reachable."""
    root = tmp_path / "projects"
    _write_project(root / "proj")
    _write_project(root / "projects" / "proj")
    projects = scan_projects(root)
    assert len(projects) == 2
    assert len({project.id for project in projects}) == 2


def test_catalog_cache_sees_a_same_size_same_mtime_config_edit(tmp_path):
    """Content hash catches edits that mtime+size cannot distinguish."""
    root = tmp_path / "projects"
    project = root / "proj"
    project.mkdir(parents=True)
    config = project / "config.json"
    first = ('{"dbc": "x.dbc", "traces": ["t.blf"], '
             '"crc": {"preset": "CRC8/SAE-J1850"}}')
    second = first.replace("J1850", "J1851")
    assert len(first) == len(second)
    fixed = 1_700_000_000_000_000_000
    config.write_text(first, encoding="utf-8")
    os.utime(config, ns=(fixed, fixed))
    preset_one = scan_projects(root)[0].summary["crc_preset"]
    config.write_text(second, encoding="utf-8")
    os.utime(config, ns=(fixed, fixed))
    preset_two = scan_projects(root)[0].summary["crc_preset"]
    assert preset_one == "CRC8/SAE-J1850"
    assert preset_two == "CRC8/SAE-J1851"


def test_cancelled_after_render_job_gets_a_finished_at(tmp_path):  # pylint: disable=unused-argument
    """A cancellation during publish must still be TTL-collectable."""
    registry = JobRegistry()
    assert registry.create("j1") is not None
    assert registry.start("j1") is True
    assert registry.cancel("j1") == "running"
    assert registry.finish_success("j1", {}, lambda: None) is False
    job = registry._jobs["j1"]
    assert job.status == "cancelled"
    assert job.finished_at is not None
