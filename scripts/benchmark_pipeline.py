"""Reproducible synthetic pipeline benchmark (not a CI performance gate).

Run from the repository root, for example:
    python scripts/benchmark_pipeline.py --frames 10000 --channels 2 --failure-rate 0.1

The generated BLF contains only the example DBC's 8-byte MsgDelta, with
deterministically corrupted CRCs and independent counters per channel. Setup
and data generation are not timed. Parsing includes DBC resolution and BLF
decoding into a list; verification consumes that list, so it excludes parsing.
Report generation uses the default embedded page size and includes disk writes.
Temporary traces and the report file are deleted on exit.

Each phase reports wall time and peak Python allocations made during that
phase (tracemalloc), not process RSS or total live memory; earlier phases'
retained objects and native allocations are excluded. Tracing itself adds
overhead. Compare results on the same machine and Python version, not against
a fixed threshold. The JSON also includes input/report bytes, verdict counts,
and report downgrade notices so different workloads are not confused.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import tempfile
import time
import tracemalloc
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import can  # pylint: disable=wrong-import-position

from crc_checker.config import RunConfig  # pylint: disable=wrong-import-position
from crc_checker.core.models import CRCRange  # pylint: disable=wrong-import-position
from crc_checker.crc.engine import CRCEngine  # pylint: disable=wrong-import-position
from crc_checker.crc.presets import get_preset  # pylint: disable=wrong-import-position
from crc_checker.report.html import write_html  # pylint: disable=wrong-import-position
from crc_checker.trace.reader import TraceReader  # pylint: disable=wrong-import-position
from crc_checker.verify.engine import VerifyEngine  # pylint: disable=wrong-import-position
from crc_checker.verify.runner import build_algorithms, build_protection_map  # pylint: disable=wrong-import-position
from examples.generate_example import _set_crc  # pylint: disable=wrong-import-position


class ListReader:  # pylint: disable=too-few-public-methods
    """Provide pre-decoded frames to the verification engine."""

    def __init__(self, path, frames):
        self.file_path = str(path)
        self._frames = frames

    def frames(self):
        """Return the already-decoded frames."""
        return iter(self._frames)


def measure_phase(operation):
    """Return a result and per-phase wall time and peak traced allocations."""
    tracemalloc.start()
    start = time.perf_counter()
    try:
        result = operation()
        elapsed = time.perf_counter() - start
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return result, {"seconds": elapsed, "peak_python_bytes": peak}


def write_synthetic_trace(path, frame_count, channels, failure_rate):
    """Write deterministic MsgDelta frames and return the injected error count."""
    engine = CRCEngine(get_preset("CRC8/SAE-J1850"))
    crc_range = CRCRange(mode="exclude_crc")
    rate = Fraction(str(failure_rate))
    failures = 0
    with can.BLFWriter(str(path)) as writer:
        for index in range(frame_count):
            channel = index % channels
            data = bytearray(8)
            data[1] = ((index // channels) % 16) << 4
            data[2] = index % 256
            data[5] = 0xA5
            _set_crc(data, 0x400, 0, 8, crc_range, engine)
            should_fail = ((index + 1) * rate.numerator // rate.denominator
                           > index * rate.numerator // rate.denominator)
            if should_fail:
                data[0] ^= 0xFF
                failures += 1
            writer.on_message_received(can.Message(
                timestamp=(index + 1) * 0.01, arbitration_id=0x400,
                is_extended_id=False, data=data, channel=channel))
    return failures


def parse_input(cfg, trace):
    """Build the DBC map and decode the entire BLF."""
    setup = build_protection_map(cfg)
    with TraceReader(str(trace)) as reader:
        frames = list(reader.frames())
    return setup, frames


def render_report(report, report_path):
    """Measure HTML output for the single self-contained report file."""
    written = []
    notice, metrics = measure_phase(
        lambda: write_html(report, str(report_path), written_paths=written))
    metrics["output_bytes"] = sum(Path(path).stat().st_size for path in written)
    metrics["output_files"] = len(written)
    metrics["notice"] = notice
    return metrics


def benchmark(frame_count=1000, channels=1, failure_rate=0.0):
    """Run one benchmark and return JSON-serializable phase measurements."""
    if frame_count < 1 or channels < 1 or channels > 255 or channels > frame_count:
        raise ValueError("frames must be positive and channels must be 1..min(frames, 255)")
    if not 0 <= failure_rate <= 1:
        raise ValueError("failure rate must be between 0 and 1")
    with tempfile.TemporaryDirectory(prefix="canvouch-benchmark-") as directory:
        trace = Path(directory) / "synthetic.blf"
        report_path = Path(directory) / "benchmark.html"
        injected = write_synthetic_trace(trace, frame_count, channels, failure_rate)
        cfg = RunConfig(dbc=str(ROOT / "examples" / "example" / "dbc" / "network.dbc"),
                        crc_preset="CRC8/SAE-J1850")

        (setup, frames), parse_metrics = measure_phase(lambda: parse_input(cfg, trace))
        engine = VerifyEngine(setup.protection_map, build_algorithms(cfg.build_crc_params()))
        report, verify_metrics = measure_phase(lambda: engine.run(ListReader(trace, frames)))
        report_metrics = render_report(report, report_path)
        return {
            "parameters": {"frames": frame_count, "channels": channels,
                           "failure_rate": failure_rate, "injected_crc_failures": injected},
            "environment": {"python": platform.python_version(), "platform": platform.platform()},
            "input_bytes": trace.stat().st_size,
            "parsed_frames": len(frames),
            "verified_frames": report.total_frames,
            "channel_frames": report.channel_frames,
            "crc_failures": sum(1 for verdict in report.verdicts
                                if verdict.algorithm == "crc" and not verdict.is_pass),
            "verdicts": len(report.verdicts),
            "phases": {"parse": parse_metrics, "verify": verify_metrics,
                       "report": report_metrics},
        }


def main(argv=None):
    """Run the benchmark and print its measurements as JSON."""
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--frames", type=int, default=1000)
    parser.add_argument("--channels", type=int, default=1)
    parser.add_argument("--failure-rate", type=float, default=0.0)
    args = parser.parse_args(argv)
    try:
        result = benchmark(args.frames, args.channels, args.failure_rate)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
