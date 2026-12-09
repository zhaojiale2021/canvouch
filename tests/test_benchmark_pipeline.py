"""Focused tests for the synthetic performance benchmark."""

import pytest

from crc_checker.config import RunConfig
from crc_checker.trace.models import CanFrame
from crc_checker.verify.engine import VerifyEngine
from crc_checker.verify.runner import build_algorithms, build_protection_map
from scripts import benchmark_pipeline as bench


@pytest.mark.parametrize("rate,expected", [(0.0, 0), (0.25, 10), (1.0, 40)])
def test_synthetic_trace_is_verifiable_and_failure_density_is_exact(monkeypatch, rate, expected):
    """Each channel's counter stays valid as exactly the requested CRCs fail."""
    messages = []

    class Writer:
        """Capture generated CAN messages without writing files."""
        def __init__(self, _path):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def on_message_received(self, message):
            """Record a generated frame."""
            messages.append(message)

    monkeypatch.setattr(bench.can, "BLFWriter", Writer)
    assert bench.write_synthetic_trace("unused.blf", 40, 2, rate) == expected
    frames = [CanFrame(timestamp=msg.timestamp, arbitration_id=msg.arbitration_id,
                       dlc=len(msg.data), data=bytes(msg.data), channel=msg.channel)
              for msg in messages]
    cfg = RunConfig(dbc=str(bench.ROOT / "examples" / "example" / "dbc" / "network.dbc"),
                    crc_preset="CRC8/SAE-J1850")
    engine = VerifyEngine(build_protection_map(cfg).protection_map,
                          build_algorithms(cfg.build_crc_params()))
    report = engine.run(bench.ListReader("unused.blf", frames))
    assert report.total_frames == 40
    assert report.channel_frames == {0: 20, 1: 20}
    assert sum(v.algorithm == "crc" and not v.is_pass for v in report.verdicts) == expected
    assert not [v for v in report.verdicts if v.algorithm != "crc" and not v.is_pass]


@pytest.mark.parametrize("args", [(0, 1, 0), (2, 3, 0), (1, 0, 0),
                                  (300, 256, 0), (1, 1, -0.1), (1, 1, 1.1),
                                  (1, 1, float("nan"))])
def test_invalid_parameters_rejected_before_creating_files(args):
    """Invalid scales and densities fail without generating artifacts."""
    with pytest.raises(ValueError):
        bench.benchmark(*args)


def test_measure_reports_phase_allocations():
    """Phase measurements include allocations retained by the result."""
    result, metrics = bench.measure_phase(lambda: bytearray(4096))
    assert len(result) == 4096
    assert metrics["seconds"] >= 0
    assert metrics["peak_python_bytes"] >= 4096
