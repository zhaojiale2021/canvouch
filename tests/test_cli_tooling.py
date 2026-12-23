"""CLI tooling tests: ``canvouch extract`` and ``canvouch codegen``."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from crc_checker.core.models import CRCParams
from crc_checker.crc.codegen import c_identifier, generate_c_header
from crc_checker.crc.engine import CRCEngine
from crc_checker.crc.presets import get_preset, list_presets
from crc_checker.protect.writer import extract_trace
from crc_checker.trace.reader import TraceReader
from tests.config_helpers import run_cli as _run

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "example"
TRACE = EXAMPLE / "trace" / "example.blf"


def _trace_ids(path: Path) -> list[int]:
    with TraceReader(str(path)) as reader:
        return [frame.arbitration_id for frame in reader.frames()]


# ---------------------------------------------------------------------------
# extract
# ---------------------------------------------------------------------------

def test_extract_trace_keeps_only_selected_ids(tmp_path):
    """``extract_trace`` copies matching frames and drops the rest."""
    target = tmp_path / "extracted.blf"
    stats = extract_trace(str(TRACE), str(target), {0x100, 0x300})
    assert stats.frames == 280
    assert stats.kept == 80
    ids = _trace_ids(target)
    assert len(ids) == 80
    assert set(ids) == {0x100, 0x300}


def test_extract_trace_writes_asc(tmp_path):
    """ASC is a supported extraction output format."""
    target = tmp_path / "extracted.asc"
    stats = extract_trace(str(TRACE), str(target), {0x400})
    assert stats.kept == 40
    assert _trace_ids(target) == [0x400] * 40


def test_extract_trace_empty_result_is_valid(tmp_path):
    """An id with no frames still produces an openable trace and zero kept."""
    target = tmp_path / "empty.blf"
    stats = extract_trace(str(TRACE), str(target), {0x7FF})
    assert stats.kept == 0
    assert _trace_ids(target) == []


def test_extract_trace_validation(tmp_path):
    """Empty ids, the input path and non-ASC/BLF outputs are rejected."""
    with pytest.raises(ValueError, match="at least one CAN id"):
        extract_trace(str(TRACE), str(tmp_path / "out.blf"), set())
    with pytest.raises(ValueError, match="input trace"):
        extract_trace(str(TRACE), str(TRACE), {0x100})
    with pytest.raises(ValueError, match="\\.asc or \\.blf"):
        extract_trace(str(TRACE), str(tmp_path / "out.txt"), {0x100})


def test_extract_cli(tmp_path):
    """``canvouch extract`` keeps selected ids and reports counts."""
    target = tmp_path / "cli.blf"
    result = _run("extract", "-t", str(TRACE),
                  "--id", "0x100", "--id", "0x200", "-o", str(target))
    assert result.exit_code == 0, result.output
    assert "frames: 280, kept: 80" in result.output
    assert set(_trace_ids(target)) == {0x100, 0x200}


def test_extract_cli_refuses_input_overwrite():
    """The CLI will not replace its input trace."""
    result = _run("extract", "-t", str(TRACE), "--id", "0x100",
                  "-o", str(TRACE))
    assert result.exit_code != 0
    assert "Refusing to overwrite input file" in result.output


def test_extract_cli_rejects_bad_output_suffix(tmp_path):
    """An unsupported output extension is a clean CLI error."""
    result = _run("extract", "-t", str(TRACE), "--id", "0x100",
                  "-o", str(tmp_path / "out.csv"))
    assert result.exit_code != 0
    assert ".asc or .blf" in result.output


def test_extract_cli_warns_when_nothing_matches(tmp_path):
    """Zero matching frames is reported as a warning."""
    target = tmp_path / "none.blf"
    result = _run("extract", "-t", str(TRACE), "--id", "0x7FF",
                  "-o", str(target))
    assert result.exit_code == 0, result.output
    assert "WARNING: no frames matched" in result.output
    assert target.exists()


def test_extract_cli_multiple_traces(tmp_path):
    """Several traces go to an output directory with a collision check."""
    other = tmp_path / "other.blf"
    other.write_bytes(TRACE.read_bytes())
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    result = _run("extract", "-t", str(TRACE), "-t", str(other),
                  "--id", "0x100", "-o", str(out_dir))
    assert result.exit_code == 0, result.output
    assert (out_dir / "example.blf").exists()
    assert (out_dir / "other.blf").exists()

    collision = _run("extract", "-t", str(TRACE), "-t", str(other),
                     "--id", "0x100", "-o", str(tmp_path / "missing"))
    assert collision.exit_code != 0
    assert "must be a directory" in collision.output


def test_extract_cli_reports_bad_id(tmp_path):
    """An invalid CAN id is rejected before reading the trace."""
    result = _run("extract", "-t", str(TRACE), "--id", "nope",
                  "-o", str(tmp_path / "out.blf"))
    assert result.exit_code != 0
    assert "is not a CAN id" in result.output


# ---------------------------------------------------------------------------
# codegen
# ---------------------------------------------------------------------------

def test_c_identifier():
    """Preset names become valid lower-case C identifiers."""
    assert c_identifier("CRC16/CCITT") == "crc16_ccitt"
    assert c_identifier("  1st-crc  ") == "crc_1st_crc"
    assert c_identifier("") == "crc"


def test_codegen_table_matches_engine():
    """The emitted lookup table is the engine's table."""
    params = get_preset("CRC16/CCITT")
    header = generate_c_header(params, symbol="crc16_ccitt")
    assert "#ifndef CANVOUCH_CRC16_CCITT_H" in header
    assert "#define CRC16_CCITT_POLY 0x1021u" in header
    assert "#define CRC16_CCITT_INIT 0xFFFFu" in header
    assert "typedef uint16_t crc16_ccitt_t;" in header
    assert "static const crc16_ccitt_t crc16_ccitt_table[256] = {" in header
    assert "static crc16_ccitt_t crc16_ccitt(const uint8_t *data" in header
    for value in CRCEngine(params).lookup_table:
        assert f"0x{value:04X}u" in header


def test_codegen_reflected_and_swapped_reflect():
    """Reflected CRCs emit the reflect helper where the engine uses it."""
    arc = generate_c_header(get_preset("CRC16/ARC"), symbol="crc16_arc")
    assert "static crc16_arc_t crc16_arc_reflect" in arc
    assert arc.count("crc = crc16_arc_reflect(crc);") == 1
    assert "crc >>= 1;" not in arc  # table mode uses the prebuilt table
    assert "crc ^= (crc16_arc_t)(*data++);" not in arc

    custom = CRCParams(width=8, polynomial=0x07, initial_value=0x00,
                       final_xor=0x00, reflect_in=False, reflect_out=True)
    header = generate_c_header(custom, symbol="crc8_custom")
    assert header.count("crc = crc8_custom_reflect(crc);") == 1
    assert "crc = crc8_custom_reflect(crc);\n    return" in header


def test_codegen_no_reflect_helper_when_not_needed():
    """A non-reflected CRC has no reflect helper."""
    header = generate_c_header(get_preset("CRC8/SAE-J1850-ZERO"))
    assert "_reflect(" not in header


def test_codegen_no_table_uses_bitwise_loop():
    """``use_table=False`` emits the equivalent bitwise implementation."""
    arc = generate_c_header(get_preset("CRC16/ARC"), symbol="crc16_arc",
                            use_table=False)
    assert "_table[" not in arc
    assert "0xA001u" in arc
    assert "crc ^= (crc16_arc_t)(*data++);" in arc

    ccitt = generate_c_header(get_preset("CRC16/CCITT"), symbol="crc16_ccitt",
                              use_table=False)
    assert "_table[" not in ccitt
    assert "crc <<= 1;" in ccitt
    assert "0x1021u" in ccitt


def test_codegen_64_bit_type():
    """64-bit CRC parameters use uint64_t and ULL literals."""
    header = generate_c_header(get_preset("CRC64/AUTOSAR"),
                               symbol="crc64_autosar")
    assert "typedef uint64_t crc64_autosar_t;" in header
    assert "0xFFFFFFFFFFFFFFFFULL" in header


def test_codegen_non_crc_variants():
    """Non-CRC checksum families generate matching C operations."""
    sum_xor = generate_c_header(get_preset("SUM8/XOR-FF"), symbol="sum8")
    assert "_table[" not in sum_xor
    assert "(crc + *data++) & 0xFFu" in sum_xor
    assert "crc ^ SUM8_XOROUT" in sum_xor

    xor_seed = generate_c_header(get_preset("XOR8/SEED"), symbol="xor8_seed")
    assert "(crc ^ *data++) & 0xFFu" in xor_seed
    assert "crc ^ XOR8_SEED_XOROUT" not in xor_seed
    assert "return (xor8_seed_t)(crc & 0xFFu);" in xor_seed

    xor8 = generate_c_header(get_preset("XOR8"), symbol="xor8")
    assert "_table[" not in xor8
    assert "crc ^ XOR8_XOROUT" in xor8


def test_codegen_xor_nibble_variant():
    """XOR8/NIBBLE folds the nibbles and applies the final XOR."""
    header = generate_c_header(get_preset("XOR8/NIBBLE"), symbol="xor_nibble")
    assert "(((crc >> 4) ^ (crc & 0x0Fu)) & 0x0Fu)" in header
    assert "folded ^ XOR_NIBBLE_XOROUT" in header


def test_codegen_headers_match_engine_when_compiled(tmp_path):
    """Generated C matches the Python engine when a C compiler is available."""
    compiler = shutil.which("gcc") or shutil.which("cc")
    if compiler is None:
        pytest.skip("no C compiler available")
    presets = list_presets()
    includes = []
    calls = []
    for preset in presets:
        sym = c_identifier(preset)
        header = generate_c_header(get_preset(preset), symbol=sym)
        (tmp_path / f"{sym}.h").write_text(header, encoding="utf-8")
        includes.append(f'#include "{sym}.h"')
        calls.append(
            f'    printf("%llX\\n", (unsigned long long){sym}(data, 9));')
    source = "\n".join([
        "#include <stdio.h>",
        "#include <stdint.h>",
        *includes,
        "",
        "int main(void) {",
        '    const uint8_t data[] = "123456789";',
        *calls,
        "    return 0;",
        "}",
    ])
    source_path = tmp_path / "main.c"
    source_path.write_text(source, encoding="utf-8")
    binary = tmp_path / ("main.exe" if os.name == "nt" else "main")
    compiled = subprocess.run(
        [compiler, "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
         str(source_path), "-o", str(binary)],
        cwd=tmp_path, capture_output=True, text=True, check=False)
    assert compiled.returncode == 0, compiled.stderr
    ran = subprocess.run(
        [str(binary)], cwd=tmp_path, capture_output=True, text=True, check=False)
    assert ran.returncode == 0, ran.stderr
    expected = [
        f"{CRCEngine(get_preset(preset)).compute(b'123456789'):X}"
        for preset in presets
    ]
    assert ran.stdout.splitlines() == expected


def test_codegen_cli_stdout_and_file(tmp_path):
    """``canvouch codegen`` prints to stdout or writes a header file."""
    result = _run("codegen", "--preset", "CRC8/SAE-J1850-ZERO")
    assert result.exit_code == 0, result.output
    assert "#define CRC8_SAE_J1850_ZERO_WIDTH 8u" in result.output
    assert "crc8_sae_j1850_zero_table[256]" in result.output

    target = tmp_path / "my_crc.h"
    result = _run("codegen", "--preset", "CRC8/SAE-J1850-ZERO",
                  "--symbol", "my crc", "--no-table", "-o", str(target))
    assert result.exit_code == 0, result.output
    assert "symbol my_crc" in result.output
    text = target.read_text(encoding="utf-8")
    assert "static my_crc_t my_crc(" in text
    assert "#define MY_CRC_WIDTH 8u" in text
    assert "_table[" not in text


def test_codegen_cli_custom_crc():
    """Custom CRC parameters generate a header without a preset."""
    custom = {
        "width": 8, "poly": "0x07", "init": "0x00", "xor": "0x00",
        "reflect_in": False, "reflect_out": False, "name": "CRC8/SMBUS",
    }
    result = _run("codegen", "--custom-crc", json.dumps(custom))
    assert result.exit_code == 0, result.output
    assert "#define CRC8_SMBUS_POLY 0x07u" in result.output
    assert "static const crc8_smbus_t crc8_smbus_table[256]" in result.output


def test_codegen_cli_errors():
    """Missing/both algorithm options, bad JSON and unknown presets fail."""
    neither = _run("codegen")
    assert neither.exit_code != 0
    assert "exactly one of --preset or --custom-crc" in neither.output

    both = _run("codegen", "--preset", "XOR8",
                "--custom-crc", '{"width": 8, "poly": 7}')
    assert both.exit_code != 0

    bad_json = _run("codegen", "--custom-crc", "{oops")
    assert bad_json.exit_code != 0
    assert "Invalid --custom-crc JSON" in bad_json.output

    not_object = _run("codegen", "--custom-crc", "[1, 2]")
    assert not_object.exit_code != 0
    assert "JSON object" in not_object.output

    missing = _run("codegen", "--custom-crc", '{"width": 8}')
    assert missing.exit_code != 0
    assert "poly" in missing.output

    unknown = _run("codegen", "--preset", "CRC9/NOPE")
    assert unknown.exit_code != 0
    assert "Unknown CRC preset" in unknown.output
