"""Protect/recalc writers and the web E2E lab API."""

# pylint: disable=duplicate-code

from pathlib import Path

import can
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from cli.main import cli

from crc_checker.config import load_config
from crc_checker.core.models import CanFrame, CRCRange
from crc_checker.crc.presets import get_preset
from crc_checker.crc.profiles import load_profiles
from crc_checker.dbc.models import DBCProtectionMap, MessageProtection, SignalInfo
from crc_checker.protect.checksum import CRCVerifier
from crc_checker.protect.rolling_counter import RollingCounterVerifier
from crc_checker.protect.writer import protect_payload, rewrite_trace
from crc_checker.trace.reader import TraceReader
from crc_checker.verify.engine import VerifyEngine
from crc_checker.verify.runner import build_protection_map
from webapp.main import create_app

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "example"
CONFIG = EXAMPLE / "config.json"
TRACE = EXAMPLE / "trace" / "example.blf"


def _setup():
    cfg = load_config(str(CONFIG))
    return cfg, build_protection_map(cfg, trace_sample=[str(TRACE)])


def _verify_trace(path):
    _, setup = _setup()
    engine = VerifyEngine(
        setup.protection_map,
        [CRCVerifier(), RollingCounterVerifier()])
    with TraceReader(str(path)) as reader:
        report = engine.run(reader)
    return report


# ---------------------------------------------------------------------------
# protect / recalc
# ---------------------------------------------------------------------------

def test_protect_payload_writes_checksum():
    """A P01/1A group computes the CRC into the payload."""
    _, setup = _setup()
    protections = setup.protection_map.get_protections(0x100, 0)
    assert protections
    frame = CanFrame(timestamp=0.0, arbitration_id=0x100, dlc=8,
                     data=bytes(8), channel=0)
    data, written, converged = protect_payload(frame, protections)
    assert written == 1
    assert converged
    assert data[0] == 0x8C
    verdict = CRCVerifier().verify(
        CanFrame(timestamp=0.0, arbitration_id=0x100, dlc=8, data=data),
        protections[0])
    assert verdict.is_pass


def test_protect_p04_reference_frame():
    """Profile 4 writes the expected big-endian CRC over the header."""
    profile = load_profiles({})["p04"]
    data = bytearray(16)
    data[0:2] = (16).to_bytes(2, "big")
    data[4:8] = (0x0A0B0C0D).to_bytes(4, "big")
    protection = MessageProtection(
        frame_id=0x400, frame_name="F", dlc=16,
        checksum_signal=SignalInfo(name="F_CRC", start_bit=64, length=32,
                                   byte_order="big_endian"),
        crc_params=profile.to_params(),
        crc_range=profile.layout_range(
            CRCRange(mode="custom_range", start_byte=0, end_byte=16)),
        dataid=0x0A0B0C0D,
    )
    frame = CanFrame(timestamp=0.0, arbitration_id=0x400, dlc=16,
                     data=bytes(data))
    protected, written, converged = protect_payload(frame, [protection])
    assert written == 1
    assert converged
    assert protected[8:12].hex() == "862b0556"


def test_recalc_blf_round_trip(tmp_path):
    """A recalculated BLF verifies 100% with the same config."""
    target = tmp_path / "recalc.blf"
    _, setup = _setup()
    bad = EXAMPLE / "trace" / "example_bad.blf"
    stats = rewrite_trace(str(bad), str(target), setup.protection_map)
    assert stats.frames == 280
    assert stats.modified_frames > 0
    report = _verify_trace(target)
    crc_verdicts = [v for v in report.verdicts if v.algorithm == "crc"]
    assert crc_verdicts
    assert all(verdict.is_pass for verdict in crc_verdicts)


def test_recalc_asc_and_in_place(tmp_path):
    """ASC rewrite works, and an in-place rewrite replaces the source safely."""
    target = tmp_path / "recalc.asc"
    _, setup = _setup()
    rewrite_trace(str(EXAMPLE / "trace" / "example_bad.asc"), str(target),
                  setup.protection_map)
    assert target.stat().st_size > 0

    in_place = tmp_path / "in_place.blf"
    in_place.write_bytes(
        (EXAMPLE / "trace" / "example_bad.blf").read_bytes())
    rewrite_trace(str(in_place), str(in_place), setup.protection_map)
    report = _verify_trace(in_place)
    crc_verdicts = [v for v in report.verdicts if v.algorithm == "crc"]
    assert crc_verdicts
    assert all(verdict.is_pass for verdict in crc_verdicts)


# ---------------------------------------------------------------------------
# web E2E lab
# ---------------------------------------------------------------------------

@pytest.fixture(name="client")
def _client():
    return TestClient(create_app())


def test_lab_profiles(client):
    """The lab lists the built-in E2E profiles."""
    response = client.get("/api/e2e-profiles")
    assert response.status_code == 200
    keys = {profile["key"] for profile in response.json()["profiles"]}
    assert {"p01", "p04", "p07", "p22"} <= keys


def test_lab_protect_and_verify_p04(client):
    """P04 protect writes the CRC; the protected frame verifies."""
    payload = {
        "profile": "p04",
        "data": "00 10 00 00 0A 0B 0C 0D 00 00 00 00 00 00 00 00",
        "action": "protect",
        "dataid": 0x0A0B0C0D,
    }
    protected = client.post("/api/e2e-lab", json=payload)
    assert protected.status_code == 200, protected.text
    body = protected.json()
    assert body["output_hex"].endswith("86 2B 05 56 00 00 00 00")
    assert body["steps"]

    verified = client.post("/api/e2e-lab", json={
        **payload, "data": body["output_hex"], "action": "verify"})
    assert verified.status_code == 200
    assert verified.json()["passed"] is True
    assert verified.json()["e2e_status"] == "Ok"


def test_lab_p05_verify_uses_big_endian_crc(client):
    """P05's swapped CRC is still a big-endian field on the wire."""
    body = client.post("/api/e2e-lab", json={
        "profile": "p05", "data": "1C CA 00 00 00 00 00 00",
        "dataid": 0x1234, "action": "verify"}).json()
    assert body["passed"] is True, body
    assert body["expected"] == 0x1CCA
    assert body["actual"] == 0x1CCA

    protected = client.post("/api/e2e-lab", json={
        "profile": "p05", "data": "00 00 00 00 00 00 00 00",
        "dataid": 0x1234, "action": "protect"}).json()
    verified = client.post("/api/e2e-lab", json={
        "profile": "p05", "data": protected["output_hex"],
        "dataid": 0x1234, "action": "verify"}).json()
    assert verified["passed"] is True, verified


def test_lab_p05r_verify_uses_big_endian_crc(client):
    """P05R writes its 16-bit CRC big-endian in bytes 0..1."""
    data = bytes.fromhex(
        "a2b0450000000000000000000000000000000000000000000000000000000000"
        "0000000000000000000000080000000000080400200000004000800800800800")
    body = client.post("/api/e2e-lab", json={
        "profile": "p05r", "data": data.hex(" "),
        "dataid": 0x9240, "action": "verify"}).json()
    assert body["passed"] is True, body
    assert body["expected"] == 0xA2B0
    assert body["actual"] == 0xA2B0


def test_lab_p22_dataid_list(client):
    """P22 protect uses the supplied DataIDList."""
    response = client.post("/api/e2e-lab", json={
        "profile": "p22",
        "data": "00 00 00 00 00 00 00 00",
        "action": "protect",
        "dataid_list": list(range(1, 17)),
    })
    assert response.status_code == 200, response.text
    assert response.json()["output_hex"].startswith("0E")


def test_lab_p22_offset_leaves_leading_byte_unprotected(client):
    """P22 with CRC at byte 1 ignores byte 0 (CanTSyn type byte)."""
    protected = client.post("/api/e2e-lab", json={
        "profile": "p22",
        "data": "20 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00",
        "action": "protect",
        "crc_offset": 1,
        "dataid_list": list(range(1, 17)),
    })
    assert protected.status_code == 200, protected.text
    out = protected.json()["output_hex"]

    # Flipping the leading type byte must not invalidate the CRC.
    changed = out.split()
    changed[0] = "28"
    verified = client.post("/api/e2e-lab", json={
        "profile": "p22",
        "data": " ".join(changed),
        "action": "verify",
        "crc_offset": 1,
        "dataid_list": list(range(1, 17)),
    })
    assert verified.status_code == 200, verified.text
    assert verified.json()["passed"] is True


def test_lab_requires_p22_list(client):
    """P02/P22 without a DataIDList is a 400."""
    response = client.post("/api/e2e-lab", json={
        "profile": "p22", "data": "00 00 00 00 00 00 00 00",
        "action": "protect"})
    assert response.status_code == 400
    assert "DataIDList" in response.json()["detail"]


def test_lab_rejects_bad_hex(client):
    """Invalid hex is a 400, not a traceback."""
    response = client.post("/api/e2e-lab", json={
        "profile": "p01", "data": "zz", "action": "protect"})
    assert response.status_code == 400


def test_protect_cli(tmp_path):
    """``canvouch protect`` prints the protected payload and JSON."""
    out = tmp_path / "protected.json"
    result = CliRunner().invoke(cli, [
        "protect", "-c", str(CONFIG), "--id", "0x100",
        "--data", "00 00 00 00 00 00 00 00", "--json", str(out)])
    assert result.exit_code == 0, result.output
    assert "8C 00 00" in result.output
    assert out.exists()


def test_recalc_cli(tmp_path):
    """``canvouch recalc`` rewrites a trace via the CLI."""
    target = tmp_path / "cli_recalc.blf"
    result = CliRunner().invoke(cli, [
        "recalc", "-c", str(CONFIG),
        "-t", str(EXAMPLE / "trace" / "example_bad.blf"),
        "-o", str(target)])
    assert result.exit_code == 0, result.output
    assert "frames: 280" in result.output
    assert "checksums: 280" in result.output
    assert target.exists()


# ---------------------------------------------------------------------------
# Review regressions
# ---------------------------------------------------------------------------

def test_recalc_skips_dlc_mismatch(tmp_path):
    """A same-ID frame of another length is not rewritten."""
    source = tmp_path / "mixed.asc"
    with can.ASCWriter(str(source)) as writer:
        writer.on_message_received(can.Message(
            timestamp=0.0, arbitration_id=0x100, data=bytes(8), channel=1))
        writer.on_message_received(can.Message(
            timestamp=0.1, arbitration_id=0x100,
            data=bytes.fromhex("11223344"), channel=1))

    profile = load_profiles({})["p01"]
    protection = MessageProtection(
        frame_id=0x100, frame_name="M", dlc=8,
        checksum_signal=SignalInfo(name="M_CRC", start_bit=0, length=8),
        crc_params=profile.to_params(),
        crc_range=profile.layout_range(
            CRCRange(mode="exclude_crc")),
        dataid=0x1234)
    pm = DBCProtectionMap()
    pm.messages = {0x100: [protection]}
    target = tmp_path / "mixed_out.asc"
    stats = rewrite_trace(str(source), str(target), pm)
    assert stats.modified_frames == 1

    with TraceReader(str(target)) as reader:
        frames = list(reader.frames())
    by_len = {len(frame.data): frame.data for frame in frames}
    assert by_len[4] == bytes.fromhex("11223344")
    assert by_len[8][0] != 0


def test_protect_non_aligned_wide_sum():
    """A 16-bit SUM/XOR field at start_bit=4 still verifies after protect."""
    params = get_preset("SUM8/XOR-FF")
    protection = MessageProtection(frame_id=0x100, frame_name="S", dlc=3)
    protection.checksum_signal = SignalInfo(
        name="S_CRC", start_bit=4, length=16)
    protection.crc_params = params
    protection.crc_range = CRCRange(mode="exclude_crc")
    frame = CanFrame(timestamp=0.0, arbitration_id=0x100, dlc=3,
                     data=bytes.fromhex("000000"))
    data, written, converged = protect_payload(frame, [protection])
    assert written == 1 and converged
    verdict = CRCVerifier().verify(
        CanFrame(timestamp=0.0, arbitration_id=0x100, dlc=3, data=data),
        protection)
    assert verdict.is_pass, verdict.detail


def test_overlapping_groups_are_not_written(tmp_path):
    """Overlapping ranges without a fixed point leave the frame untouched."""
    params = get_preset("CRC8/SAE-J1850-ZERO")
    groups = []
    for index in range(2):
        group = MessageProtection(frame_id=0x100, frame_name="X", dlc=3)
        group.checksum_signal = SignalInfo(
            name=f"X_CRC_{index}", start_bit=index * 8, length=8)
        group.crc_params = params
        group.crc_range = CRCRange(mode="exclude_crc")
        groups.append(group)
    frame = CanFrame(timestamp=0.0, arbitration_id=0x100, dlc=3,
                     data=bytes.fromhex("9e9e99"))
    _data, written, converged = protect_payload(frame, groups)
    assert written == 2
    assert not converged

    source = tmp_path / "overlap.asc"
    with can.ASCWriter(str(source)) as writer:
        writer.on_message_received(can.Message(
            timestamp=0.0, arbitration_id=0x100,
            data=bytes.fromhex("9e9e99"), channel=1))
    target = tmp_path / "overlap_out.asc"
    pm = DBCProtectionMap()
    pm.messages = {0x100: groups}
    stats = rewrite_trace(str(source), str(target), pm)
    assert stats.unconverged_frames == 1
    assert stats.modified_frames == 0
    with TraceReader(str(target)) as reader:
        assert list(reader.frames())[0].data == bytes.fromhex("9e9e99")


def test_recalc_rejects_output_collision(tmp_path):
    """Two traces with the same basename must not overwrite one output."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "a" / "same.asc").write_bytes((TRACE).read_bytes())
    (tmp_path / "b" / "same.asc").write_bytes((TRACE).read_bytes())
    (tmp_path / "out").mkdir()
    result = CliRunner().invoke(cli, [
        "recalc", "-c", str(CONFIG),
        "-t", str(tmp_path / "a" / "same.asc"),
        "-t", str(tmp_path / "b" / "same.asc"),
        "-o", str(tmp_path / "out")])
    assert result.exit_code != 0
    assert "collision" in result.output.lower()


def test_lab_rejects_oversized_payload(client):
    """Huge payload strings are rejected by the request schema."""
    response = client.post("/api/e2e-lab", json={
        "profile": "p01", "data": "00" * 1000, "action": "protect"})
    assert response.status_code == 422
