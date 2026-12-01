"""Tests for the experimental no-DBC ``canvouch infer`` command."""

# pylint: disable=duplicate-code

import json
from pathlib import Path

import pytest

from click.testing import CliRunner

from cli.main import cli
from crc_checker.infer import load_payloads
from crc_checker.infer.engine import _byte_stats, _infer_crc, _range_ends
from crc_checker.trace.reader import TraceReader

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "example"
TRACE = EXAMPLE / "trace" / "example.blf"


def _infer(frame_id):
    results = load_payloads(
        [str(TRACE)], ids={frame_id}, min_frames=10, max_frames=200)
    assert len(results) == 1
    return results[0]


def test_infer_crc8_with_ambiguous_dataid():
    """P01/1A: 8-bit CRC + implicit DataID (DataID bits are underdetermined)."""
    result = _infer(0x100)
    assert result.crc is not None
    assert (result.crc.offset, result.crc.width) == (0, 8)
    assert result.crc.preset == "CRC8/SAE-J1850-ZERO"
    assert result.crc.dataid is not None
    assert result.crc.dataid_ambiguous
    assert result.crc.matched == result.frames


def test_infer_crc16_with_range_and_dataid():
    """P05: 16-bit CRC, protected range 0..56, DataID 0x0456 appended."""
    result = _infer(0x200)
    assert result.crc is not None
    assert result.crc.width == 16
    assert result.crc.preset == "CRC16/CCITT"
    assert result.crc.range_end == 56
    assert result.crc.dataid == 0x0456
    assert not result.crc.dataid_ambiguous
    assert result.crc.dataid_position == "append"


def test_infer_crc64_without_dataid():
    """P07: 64-bit CRC over the explicit header, no implicit DataID."""
    result = _infer(0x500)
    assert result.crc is not None
    assert result.crc.width == 64
    assert result.crc.preset == "CRC64/AUTOSAR"
    assert result.crc.dataid is None
    assert result.crc.matched == result.frames


def test_infer_does_not_claim_plain_sum():
    """SUM8/XOR-FF is not a CRC and must not produce a CRC hypothesis."""
    result = _infer(0x300)
    assert result.crc is None


def test_infer_cli_and_json(tmp_path):
    """The CLI prints a summary and writes the structured JSON."""
    out = tmp_path / "inferred.json"
    runner = CliRunner()
    result = runner.invoke(cli, [
        "infer", "-t", str(TRACE), "--id", "0x200", "--min-frames", "10",
        "--json", str(out)])
    assert result.exit_code == 0, result.output
    assert "CRC16/CCITT" in result.output
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["results"][0]["frame_id"] == "0x200"
    assert payload["results"][0]["crc"]["dataid"] == "0x0456"
    assert payload["results"][0]["crc"]["range_end"] == 56


def test_infer_tolerates_one_corrupt_frame():
    """One bad CRC byte must not hide the algorithm."""
    payloads = []
    with TraceReader(str(TRACE)) as reader:
        for frame in reader.frames():
            if frame.arbitration_id == 0x100:
                payloads.append(bytes(frame.data))
    bad = bytearray(payloads[5])
    bad[0] ^= 0xFF
    payloads[5] = bytes(bad)

    crc, _tried = _infer_crc(payloads, _byte_stats(payloads))
    assert crc is not None
    assert crc.preset == "CRC8/SAE-J1850-ZERO"
    assert crc.matched == len(payloads) - 1


def test_infer_rejects_zero_frame_limits():
    """max_frames/min_frames must be positive (no empty-bucket IndexError)."""
    with pytest.raises(ValueError, match="max_frames"):
        load_payloads([str(TRACE)], max_frames=0)
    with pytest.raises(ValueError, match="min_frames"):
        load_payloads([str(TRACE)], min_frames=0)


def test_range_ends_include_non_multiple_segments():
    """Common OEM segment ends (e.g. 30 bytes) are candidates."""
    ends = _range_ends(64)
    assert ends[0] == 64
    assert 30 in ends


def test_max_ids_bounds_the_result_set():
    """--max-ids limits the analysis before the sweep runs."""
    results = load_payloads([str(TRACE)], max_ids=2, min_frames=10)
    assert len(results) == 2
