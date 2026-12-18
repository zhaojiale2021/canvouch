"""Rolling Counter error folding (one verdict per episode) + trend chart series.

* Consecutive failing frames fold into ONE verdict (``×N (until t=...)``) — a
  counter stuck at 14 or constant 15 (max_valid=14) is recorded once, not once
  per frame.
* Every frame's value still lands in the per-signal series (``rc_series``),
  the source for the HTML trend charts.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import pathlib
import re
import tempfile

from crc_checker.dbc.models import DBCProtectionMap, MessageProtection, SignalInfo
from crc_checker.protect.checksum import CRCVerifier
from crc_checker.protect.rolling_counter import RollingCounterVerifier
from crc_checker.report.html import write_html
from crc_checker.report.trends import (RC_X0, RC_X1, _render_rc_chart,
                                       count_rc_episodes, format_rate,
                                       rc_drawn_indices, rc_trend_geometry)
from crc_checker.trace.models import CanFrame
from crc_checker.verify.engine import VerifyEngine
from crc_checker.verify.models import VerifyReport


def _all_pages(file_path: str) -> str:
    """Report shell + every embedded internal page (for cross-page assertions)."""
    text = pathlib.Path(file_path).read_text(encoding="utf-8")
    match = re.search(r"window\.REPORT_PAGES = (\[.*?\]);\n", text, re.S)
    if match:
        for chunk in json.loads(match.group(1)):
            text += gzip.decompress(base64.b64decode(chunk)).decode("utf-8")
    return text


def _frame(ts: float, rc_value: int, frame_id: int = 0x123,
           channel: int = 0, byte0: int = 0) -> CanFrame:
    """A frame whose RC signal (start_bit 56, 4-bit, LE) carries rc_value."""
    data = bytearray(8)
    data[0] = byte0
    data[7] = rc_value & 0x0F          # start_bit 56 = byte 7, low nibble (LE)
    return CanFrame(timestamp=ts, arbitration_id=frame_id, dlc=8, data=bytes(data),
                    channel=channel)


def _prot(rc_max_valid: int | None = 14) -> MessageProtection:
    """One protection group: 4-bit RC at start_bit 56, max_valid 14."""
    prot = MessageProtection(frame_id=0x123, frame_name="ACC_1", dlc=8)
    prot.rolling_counter_signal = SignalInfo(name="ACC_1_Counter", start_bit=56, length=4)
    prot.rc_max_valid = rc_max_valid
    return prot


class _Reader:  # pylint: disable=too-few-public-methods
    """Minimal TraceReader stand-in: iterates pre-built frames."""

    file_path = "memory.blf"

    def __init__(self, frames):
        self._frames = frames

    def frames(self):
        """Iterate the pre-built frames (TraceReader interface)."""
        return iter(self._frames)


def _run(verifier, values, prot=None):
    """Run the verifier over frames 0..N-1 (1s apart); return emitted verdicts."""
    rc_values = []
    for i, value in enumerate(values):
        result = verifier.verify(_frame(float(i), value), prot or _prot())
        if result is not None:
            rc_values.extend(result if isinstance(result, list) else [result])
    rc_values.extend(verifier.flush())
    return rc_values


class TestErrorFolding:
    """Consecutive failing frames fold into ONE verdict per episode."""

    def test_episode_is_held_until_it_closes(self):
        """Folded verdicts are not emitted (or mutated) until the episode ends."""
        verifier = RollingCounterVerifier()
        emitted = []
        for i, value in enumerate([0, 1, 2, 2, 2, 3]):
            result = verifier.verify(_frame(float(i), value), _prot())
            emitted.extend(result if isinstance(result, list)
                           else ([result] if result else []))
        fails = [v for v in emitted if not v.is_pass]
        assert len(fails) == 1
        assert fails[0].repeat_count == 2
        assert "×2" in fails[0].detail

    def test_stuck_at_max_14_recorded_once(self):
        """Counter frozen at max_valid=14 → one STALE record for the whole episode."""
        values = list(range(15)) + [14, 14, 14]
        verdicts = _run(RollingCounterVerifier(), values)
        fails = [v for v in verdicts if not v.is_pass]
        assert len(fails) == 1
        assert fails[0].detail.startswith("STALE")
        assert fails[0].repeat_count == 3
        assert "×3" in fails[0].detail
        assert "until" in fails[0].detail
        # until = the last failing frame's timestamp (index 17)
        assert f"{17:.6f}" in fails[0].detail

    def test_invalid_15_recorded_once(self):
        """Constant 15 (max_valid=14): INVALID first, repeats fold into ONE record."""
        verdicts = _run(RollingCounterVerifier(), [0, 1, 15, 15, 15])
        fails = [v for v in verdicts if not v.is_pass]
        assert len(fails) == 1
        assert fails[0].detail.startswith("INVALID")
        assert fails[0].repeat_count == 3
        assert "×3" in fails[0].detail

    def test_recovery_starts_new_episode(self):
        """A PASS closes the episode; a later failure is a separate record."""
        verdicts = _run(RollingCounterVerifier(), [0, 1, 2, 2, 2, 3, 3, 3])
        fails = [v for v in verdicts if not v.is_pass]
        assert len(fails) == 2
        assert all(f.repeat_count == 2 for f in fails)
        # The first record kept the first failure's timestamp
        assert fails[0].timestamp == 3.0
        assert fails[1].timestamp == 6.0

    def test_isolated_skip_not_folded(self):
        """A one-off SKIP has repeat_count 1 and no ×N suffix."""
        verdicts = _run(RollingCounterVerifier(), [0, 1, 3, 4])
        fails = [v for v in verdicts if not v.is_pass]
        assert len(fails) == 1
        assert fails[0].detail.startswith("SKIP")
        assert fails[0].repeat_count == 1
        assert "×" not in fails[0].detail

    def test_normal_wrap_is_pass(self):
        """14 → 0 wrap stays a normal PASS (no folding of passes)."""
        verdicts = _run(RollingCounterVerifier(), [13, 14, 0, 1])
        fails = [v for v in verdicts if not v.is_pass]
        assert fails == []
        assert len(verdicts) == 4


class TestSkipGate:
    """``rc_skip_when`` drops protocol frames that repeat the counter (CanTSyn FUP)."""

    def test_fup_frames_do_not_break_continuity(self):
        """SYNC/FUP pairs share a counter; only SYNC frames feed the check."""
        rc = RollingCounterVerifier()
        prot = _prot(rc_max_valid=15)
        prot.rc_skip_when = (0, 0x08, 0x08)   # byte0 0x28 = FUP
        emitted = []
        for i, value in enumerate([0, 1, 2]):
            for byte0 in (0x20, 0x28):        # SYNC then FUP with the same counter
                result = rc.verify(
                    _frame(i + (0.1 if byte0 == 0x28 else 0), value, byte0=byte0),
                    prot)
                emitted.extend(result if isinstance(result, list)
                               else ([result] if result else []))
        emitted.extend(rc.flush())
        assert [v for v in emitted if not v.is_pass] == []
        series = rc.get_series()[(0x123, 0, "ACC_1_Counter")]
        assert [p[1] for p in series] == [0, 1, 2]   # FUP frames are not recorded

    def test_gate_with_out_of_range_offset_skips(self):
        """A gate whose byte is outside the payload cannot match — skip it."""
        rc = RollingCounterVerifier()
        prot = _prot(rc_max_valid=15)
        prot.rc_skip_when = (8, 0x01, 0x01)   # 8-byte frame has no byte 8
        assert rc.verify(_frame(0.0, 3), prot) is None
        assert not rc.get_series()

    def test_p02_counter_wraps_at_15(self):
        """P02 4-bit counter: 15 is valid and wraps normally to 0."""
        verdicts = _run(RollingCounterVerifier(), [13, 14, 15, 0, 1],
                        prot=_prot(rc_max_valid=15))
        assert [v for v in verdicts if not v.is_pass] == []


class TestSeries:
    """Every frame's value lands in the per-signal series."""

    def test_series_records_every_frame(self):
        """The series keeps every frame — including folded repeats."""
        rc = RollingCounterVerifier()
        _run(rc, [0, 1, 15, 15, 15])
        series = rc.get_series()[(0x123, 0, "ACC_1_Counter")]
        assert len(series) == 5
        assert [p[1] for p in series] == [0, 1, 15, 15, 15]
        assert [p[2] for p in series] == [True, True, False, False, False]
        assert series[2][3] == "INVALID"   # first 15
        # Out-of-range repeats stay INVALID (they are not merely stale).
        assert series[3][3] == "INVALID"
        assert series[4][3] == "INVALID"

    def test_series_meta_carries_chart_config(self):
        """Bit length + max valid recorded at first occurrence."""
        rc = RollingCounterVerifier()
        _run(rc, [0, 1])
        assert rc.get_series_meta()[(0x123, 0, "ACC_1_Counter")] == \
            {"length": 4, "max_valid": 14}

    def test_channels_get_separate_series(self):
        """The same frame id on two channels has its own series each."""
        rc = RollingCounterVerifier()
        prot = _prot()
        for i, v in enumerate([0, 1, 2]):
            rc.verify(_frame(float(i), v, channel=0), prot)
            rc.verify(_frame(float(i) + 0.5, v, channel=1), prot)
        series = rc.get_series()
        assert len(series[(0x123, 0, "ACC_1_Counter")]) == 3
        assert len(series[(0x123, 1, "ACC_1_Counter")]) == 3


class TestEngineSeries:
    """VerifyEngine populates report.rc_series; series are per-run."""

    def _engine(self) -> VerifyEngine:
        """Engine with one 4-bit RC group (max_valid 14), no CRC."""
        pm = DBCProtectionMap()
        pm.messages[0x123] = [_prot()]
        return VerifyEngine(pm, algorithms=[CRCVerifier(None, None),
                                            RollingCounterVerifier()])

    def test_engine_populates_report_series(self):
        """engine.run fills report.rc_series/rc_series_meta; folding cuts fails."""
        report = self._engine().run(
            _Reader([_frame(float(i), v) for i, v in enumerate([0, 1, 2, 2, 2])]))
        key = (0x123, 0, "ACC_1_Counter")
        assert len(report.rc_series[key]) == 5
        assert report.rc_series_meta[key] == {"length": 4, "max_valid": 14}
        assert report.fail_count == 1  # folded episode

    def test_series_is_per_run(self):
        """Re-running the same engine (shared verifier) must not mix series."""
        engine = self._engine()
        frames = [_frame(float(i), v) for i, v in enumerate([0, 1, 2, 2, 2])]
        engine.run(_Reader(frames))
        report2 = engine.run(_Reader(frames))
        key = (0x123, 0, "ACC_1_Counter")
        assert len(report2.rc_series[key]) == 5  # only its own run, not 10


class TestHtmlTrendCharts:
    """The report renders one collapsible SVG chart per RC signal."""

    def _report(self, values):
        pm = DBCProtectionMap()
        pm.messages[0x123] = [_prot()]
        engine = VerifyEngine(pm, algorithms=[CRCVerifier(None, None),
                                              RollingCounterVerifier()])
        return engine.run(
            _Reader([_frame(float(i), v) for i, v in enumerate(values)]))

    @staticmethod
    def _render(report) -> str:
        """Render the report to HTML; return the file content."""
        path = os.path.join(tempfile.mkdtemp(), "report.html")
        write_html(report, path)
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_trends_section_rendered(self):
        """Trends section + chart svg + threshold + folded detail all present."""
        html = self._render(self._report([0, 1, 2, 2, 2]))
        assert "Rolling Counter 趋势" in html
        assert 'id="rcChartsToggle"' in html
        assert 'id="rcChartsBody"' in html
        assert "toggleRcCharts" in html
        assert "查看趋势图" in html
        # Trend charts start collapsed so a 60-signal report is readable.
        assert 'id="rcChartsBody" style="display:none"' in html
        assert "rc-chart-card" in html
        assert "<polyline" in html
        assert "rc-err-dot" in html
        assert 'data-t0="0.000000"' in html
        # max_valid 14 < bit_max 15 → threshold line drawn
        assert "max_valid 14" in html
        # folded detail visible in the verdict table (2 failing frames)
        assert "×2" in html
        assert "until" in html
        # crosshair + readout wiring present
        assert "rcChartHover" in html
        assert 'class="rc-readout"' in html

    def test_signal_name_in_chart_and_tooltips(self):
        """Signal name on the svg (readout) and in error-dot titles."""
        html = self._render(self._report([0, 1, 2, 2, 2]))
        assert 'data-sig="ACC_1_Counter"' in html
        assert "ACC_1_Counter · t=" in html   # error dot <title>

    def test_valid_sample_points_rendered_as_dots(self):
        """Sparse charts draw one dot per passing sample (no shared marker)."""
        html = self._render(self._report([0, 1, 2, 3, 4, 5]))
        assert 'class="rc-sample-dot"' in html
        assert html.count('class="rc-sample-dot"') == 6
        assert "marker-mid" not in html

    def test_step_chart_uses_hv_transitions(self):
        """The counter holds its value and jumps at the next frame (H/V)."""
        points = [(float(i), v, True, "") for i, v in enumerate([0, 2, 2, 5])]
        svg = _render_rc_chart(points, 14, 15)
        match = re.search(r'<path class="rc-line" d="([^"]+)"', svg)
        assert match
        assert " H " in f" {match.group(1)} "
        assert " V " in f" {match.group(1)} "
        assert " L " not in f" {match.group(1)} "

    def test_discrete_y_ticks_for_4bit_counter(self):
        """4-bit counter labels every integer value 0..15 on the Y axis."""
        points = [(float(i), i % 16, True, "") for i in range(16)]
        svg = _render_rc_chart(points, 14, 15)
        labels = re.findall(
            r'<text class="rc-tick rc-tick-dense"[^>]*>([^<]+)</text>', svg)
        assert labels == [str(v) for v in range(16)]

    def test_wide_counter_uses_nice_y_ticks(self):
        """An 8-bit counter keeps sparse nice-step Y ticks."""
        points = [(float(i), i * 20, True, "") for i in range(10)]
        svg = _render_rc_chart(points, 250, 255)
        assert "rc-tick-dense" not in svg
        assert ">200</text>" in svg

    def test_missing_frame_gap_is_dashed(self):
        """A long sample gap breaks the step line and draws a dashed hold."""
        times = [0.0, 1.0, 2.0, 3.0, 40.0, 41.0, 42.0]
        points = [(t, i % 15, True, "") for i, t in enumerate(times)]
        svg = _render_rc_chart(points, 14, 15)
        assert 'class="rc-gap"' in svg
        assert "无帧间隔 37.000s" in svg
        paths = re.findall(r'<path class="rc-line" d="([^"]+)"', svg)
        assert len(paths) == 2

    def test_error_episode_gets_band_and_red_step(self):
        """Consecutive failures merge into one band + red held segments."""
        points = [
            (0.0, 0, True, ""), (1.0, 1, True, ""),
            (2.0, 1, False, "STALE"), (3.0, 1, False, "STALE"),
            (4.0, 1, False, "STALE"), (5.0, 2, True, ""),
        ]
        svg = _render_rc_chart(points, 14, 15)
        assert svg.count('class="rc-err-band"') == 1
        assert svg.count('class="rc-step-fail"') == 3
        assert svg.count('class="rc-err-dot"') == 3

    def test_dense_chart_skips_pass_dots(self):
        """Dense charts keep the step path and error dots without dot flood."""
        values = [i % 15 for i in range(500)]
        points = [(float(i), v, True, "") for i, v in enumerate(values)]
        svg = _render_rc_chart(points, 14, 15)
        assert 'class="rc-line"' in svg
        assert "rc-sample-dot" not in svg

    def test_error_chart_expanded_clean_collapsed(self):
        """Charts with errors start expanded; clean ones stay collapsed."""
        failing = self._render(self._report([0, 1, 2, 2, 2]))
        assert 'rc-chart-card">' in failing          # expanded (has errors)
        clean = self._render(self._report([0, 1, 2, 3, 4]))
        assert 'rc-chart-card collapsed' in clean    # collapsed (no errors)

    def test_decimation_keeps_envelope(self):
        """5000 pass points → drawn samples capped near RC_MAX_POINTS."""
        html = self._render(self._report([i % 15 for i in range(5000)]))
        match = re.search(r'<polyline class="rc-data" points="([^"]+)"', html)
        assert match
        n = len(match.group(1).split())
        assert 100 <= n <= 1010

    def test_ticks_span_the_actual_time_range(self):
        """x ticks sit inside the plot rect even when t0 ≫ 0 (epoch traces).

        Regression: ticks used to be positioned from t=0 instead of t0,
        pushing every x tick far off the chart for real (epoch) timestamps.
        """
        points = [(1000.0 + i * 0.02, i % 15, True, "") for i in range(120)]
        svg = _render_rc_chart(points, 14, 15)
        # x tick texts sit on the y = RC_Y0 + 14 row
        xs = [float(m) for m in
              re.findall(r'<text class="rc-tick" x="([-\d.]+)" y="224"', svg)]
        assert xs
        assert all(RC_X0 <= x <= RC_X1 for x in xs), xs

    def test_x_tick_labels_are_actual_timestamps(self):
        """X axis labels are absolute timestamps aligned to the tick step."""
        points = [(100.25, 0, True, ""), (101.75, 1, True, "")]
        svg = _render_rc_chart(points, 14, 15)
        labels = re.findall(
            r'<text class="rc-tick" x="[-\d.]+" y="224"[^>]*>([^<]+)</text>',
            svg)
        assert labels == ["100.5", "101.0", "101.5"]

    def test_epoch_x_tick_labels_keep_subsecond_digits(self):
        """Epoch timestamps stay readable on sub-second steps (3 decimals)."""
        points = [(1780499422.0369 + i * 0.02, i % 15, True, "")
                  for i in range(60)]
        svg = _render_rc_chart(points, 14, 15)
        labels = re.findall(
            r'<text class="rc-tick" x="[-\d.]+" y="224"[^>]*>([^<]+)</text>',
            svg)
        assert labels
        assert all(label.startswith("178049942") for label in labels), labels
        assert re.fullmatch(r"\d+\.\d{3}", labels[0]), labels[0]

    def test_clean_trend_chart_hidden_by_default(self):
        """Clean RC signals are marked and hidden behind a toggle."""
        html = self._render(self._report([0, 1, 2, 3, 4]))
        assert 'class="rc-charts-body hide-clean"' in html
        assert "rc-chart-card collapsed clean-signal" in html
        assert 'id="rcCleanToggle"' in html
        assert 'data-clean-count="1"' in html
        assert "显示无异常信号 (1)" in html
        assert "toggleCleanRcCharts()" in html

    def test_failing_report_has_no_clean_toggle(self):
        """When every RC signal has errors the clean toggle is omitted."""
        html = self._render(self._report([0, 1, 2, 2, 2]))
        assert 'class="rc-charts-body" id="rcChartsBody"' in html
        assert 'class="rc-charts-body hide-clean"' not in html
        assert "rc-chart-card collapsed clean-signal" not in html
        assert 'id="rcCleanToggle"' not in html

    def test_report_dark_theme_and_toggle(self):
        """The report defaults to dark, persists the theme and has a toggle."""
        html = self._render(self._report([0, 1, 2, 2, 2]))
        assert '<html lang="zh-CN" data-theme="dark">' in html
        assert '<meta name="color-scheme" content="dark light">' in html
        assert 'id="reportThemeToggle"' in html
        assert 'onclick="toggleReportTheme()"' in html
        assert "syncReportThemeButton()" in html
        assert "localStorage.setItem('canvouch-theme'" in html
        assert ":root[data-theme='dark']" in html
        assert ".rc-charts-body.hide-clean .rc-chart-card.clean-signal" in html

    def test_error_points_survive_decimation(self):
        """Sparse errors inside a dense series still get their dot."""
        values = [i % 15 for i in range(5000)]
        values[2500] = 14            # STALE (repeat) at index 2500
        html = self._render(self._report(values))
        assert "rc-err-dot" in html


class TestFullSeriesChartGeometry:
    """Gaps and failure intervals come from the full series, not the thinned
    plotting points (PR #65 review: decimation must not merge episodes, invent
    gaps, or paint failure overlays across missing-frame intervals)."""

    @staticmethod
    def _series(times, fail_indices):
        fail = set(fail_indices)
        return [
            (t, i % 15, i not in fail, "" if i not in fail else "STALE")
            for i, t in enumerate(times)
        ]

    def test_separate_failure_episodes_survive_decimation(self):
        """Two one-frame failures split by a passing frame stay two episodes."""
        times = [float(i) for i in range(6000)]
        points = self._series(times, {1234, 1236})
        geometry = rc_trend_geometry(points)
        assert geometry["gaps"] == []
        assert geometry["error_bands"] == [(1234.0, 1235.0), (1236.0, 1237.0)]
        assert geometry["fail_steps"] == [
            (1234.0, 4.0, 1235.0), (1236.0, 6.0, 1237.0)]
        # The passing recovery frame at t=1235 survives decimation so the
        # drawn step line shows the recovery jump.
        assert 1235 in rc_drawn_indices(points)
        svg = _render_rc_chart(points, 14, 15)
        assert svg.count('class="rc-err-band"') == 2
        assert svg.count('class="rc-step-fail"') == 2

    def test_continuous_failures_do_not_invent_gaps_when_decimated(self):
        """A 1900-frame failure episode in 6000 uniform frames has zero gaps."""
        times = [float(i) for i in range(6000)]
        points = self._series(times, range(2000, 3900))
        geometry = rc_trend_geometry(points)
        assert geometry["gaps"] == []
        assert len(geometry["error_bands"]) == 1
        assert geometry["error_bands"][0] == (2000.0, 3900.0)
        svg = _render_rc_chart(points, 14, 15)
        assert 'class="rc-gap"' not in svg

    def test_failure_steps_and_bands_clip_at_gaps(self):
        """A failure before a missing-frame interval never paints over it."""
        times = [0.0, 1.0, 2.0, 3.0, 40.0, 41.0, 42.0]
        points = self._series(times, {2, 3})
        geometry = rc_trend_geometry(points)
        assert geometry["gaps"] == [(3.0, 40.0, 3.0)]
        assert geometry["fail_steps"] == [(2.0, 2.0, 3.0)]
        assert geometry["error_bands"] == [(2.0, 3.0)]
        svg = _render_rc_chart(points, 14, 15)
        assert svg.count('class="rc-gap"') == 1
        assert svg.count('class="rc-step-fail"') == 1
        assert svg.count('class="rc-err-band"') == 1
        # Single failing frame immediately before the gap: no red step and a
        # minimal band marker at the failing frame only.
        lone = self._series(times, {3})
        lone_geometry = rc_trend_geometry(lone)
        assert not lone_geometry["fail_steps"]
        assert lone_geometry["error_bands"] == [(3.0, 3.0)]
        lone_svg = _render_rc_chart(lone, 14, 15)
        assert 'class="rc-step-fail"' not in lone_svg
        assert 'class="rc-err-band" x=' in lone_svg
        assert 'width="2.0"' in lone_svg

    def test_web_trend_row_carries_full_series_geometry(self):
        """The web API sends gaps/failure intervals computed server-side."""
        from webapp.service import _rc_trend_rows  # pylint: disable=import-outside-toplevel

        times = [float(i) for i in range(6000)]
        points = self._series(times, {1234, 1236})
        report = VerifyReport(trace_path="t.blf")
        report.rc_series[(0x123, 0, "Counter")] = points
        report.rc_series_meta[(0x123, 0, "Counter")] = {
            "length": 4, "max_valid": 14}
        row = _rc_trend_rows(report)[0]
        assert row["gaps"] == []
        assert row["fail_steps"] == [[1234.0, 4.0, 1235.0],
                                     [1236.0, 6.0, 1237.0]]
        assert row["error_bands"] == [[1234.0, 1235.0], [1236.0, 1237.0]]
        point_times = [p[0] for p in row["points"]]
        for t in (1234.0, 1235.0, 1236.0, 1237.0):
            assert t in point_times

        gap_report = VerifyReport(trace_path="t.blf")
        gap_report.rc_series[(0x123, 0, "Counter")] = self._series(
            [0.0, 1.0, 2.0, 3.0, 40.0, 41.0, 42.0], {3})
        gap_row = _rc_trend_rows(gap_report)[0]
        assert gap_row["gaps"] == [[3.0, 40.0, 3.0]]
        assert gap_row["fail_steps"] == []
        assert gap_row["error_bands"] == [[3.0, 3.0]]


class TestReportPagination:
    """Over one page the report paginates; every section is preserved."""

    def _report(self, values):
        pm = DBCProtectionMap()
        pm.messages[0x123] = [_prot()]
        engine = VerifyEngine(pm, algorithms=[CRCVerifier(None, None),
                                              RollingCounterVerifier()])
        return engine.run(
            _Reader([_frame(float(i), v) for i, v in enumerate(values)]))

    @staticmethod
    def _write(report, **kwargs) -> tuple[str, list]:
        path = os.path.join(tempfile.mkdtemp(), "report.html")
        note = write_html(report, path, **kwargs)
        return note, _all_pages(path)

    def test_full_report_below_limit_is_untouched(self):
        """Below the page size the full report is one page, with no notice."""
        note, pages = self._write(self._report([0, 1, 2, 3, 4]), max_sections=100)
        assert note == ""
        assert 'class="report-note"' not in pages
        assert pages.count('class="frame-section') == 5
        assert 'class="page-nav"' not in pages

    def test_huge_report_splits_instead_of_dropping_clean_frames(self):
        """A full report over the page size keeps every frame across pages."""
        # 32 clean frames -> 32 frame sections split over 4 pages (10/page).
        values = [i % 15 for i in range(32)]
        note, pages = self._write(self._report(values), max_sections=10)
        assert note == ""
        assert "已自动改为只保留失败帧" not in pages
        assert 'class="report-note"' not in pages
        assert pages.count('class="frame-section') == 32
        assert "报告共 4 页" in pages

    def test_failing_only_report_also_paginates_without_truncation(self):
        """Only-failures reports paginate too; failing frames are not cut off."""
        values = [0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6]   # 6 failing frames
        note, pages = self._write(self._report(values), only_failures=True,
                                  max_sections=2)
        assert note == ""
        assert "已截断" not in pages
        assert pages.count('class="frame-section') == 6
        assert "报告共 3 页" in pages

    def test_zero_limit_keeps_everything_in_one_page(self):
        """max_sections=0 -> single page (escape hatch for one-file reporting)."""
        note, pages = self._write(self._report([0, 1, 2, 3, 4, 5, 6, 7, 8]),
                                  max_sections=0)
        assert note == ""
        assert pages.count('class="frame-section') == 9
        assert 'class="page-nav"' not in pages

    def test_only_failures_omits_clean_trend_charts(self):
        """A failures-only report should not pay for clean trend charts."""
        _note, pages = self._write(self._report([0, 1, 2, 3, 4]),
                                   only_failures=True, max_sections=100)
        assert 'class="rc-charts"' not in pages

    def test_only_failures_keeps_failing_trend_charts(self):
        """Signals with errors still get their chart in a failures-only report."""
        _note, pages = self._write(self._report([0, 1, 2, 2, 2]),
                                   only_failures=True, max_sections=100)
        assert 'class="rc-charts"' in pages


class TestRcErrorAccounting:
    """Error accounting for the report/result view: frame counts and
    consecutive-failure episode counts side by side, pass rate never a fake 100%.
    """

    def _report(self, values):
        pm = DBCProtectionMap()
        pm.messages[0x123] = [_prot()]
        engine = VerifyEngine(pm, algorithms=[CRCVerifier(None, None),
                                              RollingCounterVerifier()])
        return engine.run(
            _Reader([_frame(float(i), v) for i, v in enumerate(values)]))

    @staticmethod
    def _render(report) -> str:
        """Render through the trend-chart helper (same temp-file flow)."""
        return TestHtmlTrendCharts._render(report)  # pylint: disable=protected-access

    def test_count_rc_episodes(self):
        """Consecutive failures are one episode; failing again after recovery starts a new one."""
        def pts(flags):
            return [(float(i), 0, ok, "" if ok else "STALE")
                    for i, ok in enumerate(flags)]

        assert count_rc_episodes(pts([True, True, True])) == 0
        assert count_rc_episodes(pts([True, False, False, False])) == 1
        assert count_rc_episodes(pts([False, False, True, False])) == 2
        assert count_rc_episodes(pts([False, True, False])) == 2
        assert count_rc_episodes([]) == 0

    def test_chart_header_shows_frames_and_episodes(self):
        """Stuck counter: the header shows "N frames · 1 episode" instead of
        a bare frame count that reads as N separate errors.
        """
        html = self._render(self._report([0, 1, 2, 2, 2, 2, 2, 2, 2, 2]))
        assert ('错误: <span class="err">7</span> 帧 · '
                '<span class="err">1</span> 段') in html
        assert "采样: 10" in html

    def test_clean_chart_header_shows_zero(self):
        """A clean chart shows only a green 0, with no episode count."""
        html = self._render(self._report([0, 1, 2, 3, 4]))
        assert '<span class="ok">错误: 0</span>' in html
        assert "段" not in html

    def test_isolated_failures_count_as_separate_episodes(self):
        """Sporadic (non-consecutive) failures are counted per episode."""
        html = self._render(self._report([0, 1, 1, 2, 3, 3, 4]))
        assert '<span class="err">2</span> 段' in html

    def test_format_rate_never_rounds_away_a_failure(self):
        """Even 1 failure in 400k frames must show as non-100% (a naive .1%
        format would round it up to 100.0%).
        """
        assert format_rate(3, 3) == "100.0%"
        assert format_rate(0, 0) == "-"
        assert format_rate(4217, 4218) == "99.98%"
        assert format_rate(187556, 187890) == "99.8%"
        assert format_rate(244587, 244588) == "99.9996%"

    def test_summary_card_not_green_when_failures_exist(self):
        """With RC failures the card is no longer a green pass (a green
        100% must not sit next to listed failure items).
        """
        html = self._render(self._report([0, 1, 2, 2, 2]))
        assert '<div class="card fail"><div class="label">RC 通过</div>' in html
        assert '<div class="card pass"><div class="label">RC 通过</div>' not in html

    def test_rc_card_counts_samples_not_folded_verdicts(self):
        """The RC card counts samples: folded failing frames must not shrink into 1 check item."""
        report = self._report([0, 1, 2, 2, 2])
        assert report.fail_count == 1          # folded into one episode
        html = self._render(report)
        assert "<div class=\"value\">3/5</div>" in html   # 5 samples / 3 pass

    def test_summary_cards_stay_green_when_clean(self):
        """With everything passing the card stays a green pass."""
        html = self._render(self._report([0, 1, 2, 3, 4]))
        assert '<div class="card pass"><div class="label">RC 通过</div>' in html
