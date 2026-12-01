"""Protect/recalc writers and the web E2E lab API."""

# pylint: disable=duplicate-code

from pathlib import Path

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from cli.main import cli

from crc_checker.config import load_config
from crc_checker.core.models import CanFrame, CRCRange
from crc_checker.crc.profiles import load_profiles
from crc_checker.dbc.models import MessageProtection, SignalInfo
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
    data, written = protect_payload(frame, protections)
    assert written == 1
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
    protected, written = protect_payload(frame, [protection])
    assert written == 1
    assert protected[8:12].hex() == "862b0556"


def test_recalc_blf_round_trip(tmp_path):
    """A recalculated BLF verifies 100% with the same config."""
    target = tmp_path / "recalc.blf"
    _, setup = _setup()
    stats = rewrite_trace(str(TRACE), str(target), setup.protection_map)
    assert stats.frames == 280
    assert stats.modified_frames == 280
    report = _verify_trace(target)
    assert report.verdicts
    assert all(verdict.is_pass for verdict in report.verdicts)


def test_recalc_asc_and_in_place(tmp_path):
    """ASC rewrite works, and an in-place rewrite replaces the source safely."""
    target = tmp_path / "recalc.asc"
    _, setup = _setup()
    rewrite_trace(str(EXAMPLE / "trace" / "example.asc"), str(target),
                  setup.protection_map)
    assert target.stat().st_size > 0

    in_place = tmp_path / "in_place.blf"
    in_place.write_bytes(TRACE.read_bytes())
    rewrite_trace(str(in_place), str(in_place), setup.protection_map)
    report = _verify_trace(in_place)
    assert report.verdicts
    assert all(verdict.is_pass for verdict in report.verdicts)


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
        "recalc", "-c", str(CONFIG), "-t", str(TRACE),
        "-o", str(target)])
    assert result.exit_code == 0, result.output
    assert "rewritten: 280" in result.output
    assert target.exists()
