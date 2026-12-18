"""Rolling-counter trend charts and report accounting helpers.

Separated from the report HTML skeleton (``report/html.py``).

* One chart per RC signal: inline SVG line + error dots + max_valid
  threshold line. Both the HTML report and the web results view share the
  geometry / decimation logic here.
* Accounting helpers: ``count_rc_episodes()`` (consecutive error runs),
  ``rc_sample_stats()`` / ``crc_sample_stats()`` / ``check_sample_stats()``
  (sample-based pass/total) and ``format_rate()`` (never rounds a failing
  run up to 100%) — folded verdicts must never be summed (see CLAUDE.md).
"""

from __future__ import annotations

import math
from collections import defaultdict
from html import escape

from crc_checker.verify.models import VerifyReport


RC_X0, RC_X1 = 44, 984
RC_Y0, RC_Y1 = 210, 14
RC_MAX_POINTS = 1000          # drawn pass points (min/max-decimated beyond this)
RC_MAX_ERROR_DOTS = 2000      # drawn error dots (uniformly thinned beyond this)
# Sample dots only for sparse series: a dot per frame on a dense trace turns
# into a solid stripe (and floods the DOM). Dense charts keep the step line and
# error dots; the crosshair hover carries the per-sample readout.
RC_SAMPLE_DOT_LIMIT = 120
RC_DISCRETE_Y_MAX = 15        # 4-bit counters: label every integer value
RC_GAP_FACTOR = 4.0           # a sample gap above 4x median = missing frames


def _nice_step(span: float, target: int) -> float:
    """Clean tick step (1/2/5 × 10^k) covering ~target ticks over span."""
    if span <= 0:
        return 1.0
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _tick_decimals(step: float) -> int:
    """Decimal places for tick labels of the given step."""
    if step >= 1:
        return 0
    if step >= 0.1:
        return 1
    if step >= 0.01:
        return 2
    return 3


def minmax_decimate(points: list, max_points: int) -> list:
    """Min/max decimation — keeps the sawtooth envelope when thinning."""
    if len(points) <= max_points:
        return list(points)
    n_buckets = max_points // 2
    out: list = []
    step = len(points) / n_buckets
    for i in range(n_buckets):
        lo = int(i * step)
        hi = max(lo + 1, int((i + 1) * step))
        bucket = points[lo:hi]
        if not bucket:
            continue
        vmin = min(bucket, key=lambda p: p[1])
        vmax = max(bucket, key=lambda p: p[1])
        if vmin[0] == vmax[0]:
            out.append(vmin)
        elif vmin[0] < vmax[0]:
            out.extend((vmin, vmax))
        else:
            out.extend((vmax, vmin))
    return out


def split_trend_points(points: list) -> tuple[list, list]:
    """Pass/fail split of RC series points + thinning of enormous error sets.

    Pass points are min/max-decimated by the caller (keeps the sawtooth
    envelope); error points are always drawn, uniformly thinned only when
    enormous. Shared by the HTML SVG chart and the results-view serialiser.
    """
    pass_pts = [(t, v) for t, v, ok, _ in points if ok]
    fail_pts = [(t, v, cat) for t, v, ok, cat in points if not ok]
    if len(fail_pts) > RC_MAX_ERROR_DOTS:
        thin = len(fail_pts) / RC_MAX_ERROR_DOTS
        fail_pts = [fail_pts[int(i * thin)] for i in range(RC_MAX_ERROR_DOTS)]
    return pass_pts, fail_pts


def crc_sample_stats(report) -> tuple[int, int]:
    """CRC accounting ``(passed, total)`` — one verdict per frame."""
    total = sum(1 for v in report.verdicts if v.algorithm == "crc")
    passed = sum(1 for v in report.verdicts if v.algorithm == "crc" and v.is_pass)
    return passed, total


def rc_sample_stats(report) -> tuple[int, int]:
    """RC accounting ``(passed, total)`` counted by sample, not by verdict.

    Consecutive failing frames fold into ONE verdict (so reports don't spam
    one line per frame), so the per-frame pass rate can only be counted from
    ``rc_series`` — otherwise 1800 failing frames shrink to "1 check" in the
    summary and the card shows 242788/242789 = 99.9996%, a number that cannot
    be reconciled with the trend chart. Falls back to verdict counts when the
    series is missing (e.g. a report built without RC samples).
    """
    if not report.rc_series:
        # No series to count: fall back to verdicts, but restore the frames a
        # folded failure episode represents so the count matches the CLI
        # aggregation (which also uses ``repeat_count``).
        rc_verdicts = [v for v in report.verdicts if v.algorithm != "crc"]

        def _samples(verdict):
            return max(1, int(getattr(verdict, "repeat_count", 1) or 1))

        total = sum(_samples(v) for v in rc_verdicts)
        passed = sum(_samples(v) for v in rc_verdicts if v.is_pass)
        return passed, total
    total = sum(len(points) for points in report.rc_series.values())
    passed = sum(1 for points in report.rc_series.values()
                 for point in points if point[2])
    return passed, total


def check_sample_stats(report) -> tuple[int, int]:
    """All checks ``(passed, total)``: CRC verdicts + RC samples.

    The one accounting both the CLI summary and the web results view use, so
    the two cannot drift apart.
    """
    crc_pass, crc_total = crc_sample_stats(report)
    rc_pass, rc_total = rc_sample_stats(report)
    return crc_pass + rc_pass, crc_total + rc_total


def count_rc_episodes(points: list) -> int:
    """RC series → number of consecutive error runs ("episodes").

    Both the report and the results view show episodes AND frames: a stuck
    counter fails thousands of frames in a row, and frames alone read as
    thousands of independent errors.
    """
    episodes = 0
    prev_failed = False
    for _, _, ok, _ in points:
        if not ok and not prev_failed:
            episodes += 1
        prev_failed = not ok
    return episodes


def format_rate(passed: int, total: int) -> str:
    """Pass-rate text that never rounds a failing run up to 100%.

    A green "100%" card next to listed failures is a lie, so the rate gains
    decimals until it visibly drops below 100. ``0/0`` means no checks ran
    and yields ``-`` instead of 100% — otherwise an RC-only run or one with
    no recognized protection signals would show a perfect score.
    """
    if total <= 0:
        return "-"
    if passed >= total:
        return "100.0%"
    rate = passed / total * 100
    for digits in (1, 2, 3, 4, 5):
        text = f"{rate:.{digits}f}"
        if float(text) < 100:
            return f"{text}%"
    text = f"{rate:.6f}"
    return f"{text}%" if float(text) < 100 else "99.999999%"


def _rc_error_stats(errors: int, episodes: int) -> str:
    """Chart-header error accounting (HTML): frames + episodes, coloured.

    A stuck counter fails thousands of frames in a row; frames alone would
    read as thousands of independent errors, so the episode count sits
    alongside.
    """
    if not errors:
        return '<span class="ok">错误: 0</span>'
    unit = "段"
    return (f'错误: <span class="err">{errors}</span> 帧 · '
            f'<span class="err">{episodes}</span> {unit}')


def _channel_number(value) -> int:
    """Coerce a trace channel to a display integer (None/str -> best effort)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _rc_gap_limit(points: list) -> float:
    """Sample interval above which a hold is a missing-frame gap."""
    deltas = sorted(
        points[i + 1][0] - points[i][0]
        for i in range(len(points) - 1)
        if points[i + 1][0] > points[i][0])
    if len(deltas) < 2:
        return math.inf
    # Lower median: a single huge gap must not raise the threshold itself.
    median = deltas[(len(deltas) - 1) // 2]
    return max(median * RC_GAP_FACTOR, 1e-9)


def _step_path_d(segment: list, x_of, y_of) -> str:
    """Step-after path: hold each value until the next frame, then jump."""
    parts = [f"M {x_of(segment[0][0]):.1f} {y_of(segment[0][1]):.1f}"]
    prev_v = segment[0][1]
    for point in segment[1:]:
        t, v = point[0], point[1]
        parts.append(f"H {x_of(t):.1f}")
        if v != prev_v:
            parts.append(f"V {y_of(v):.1f}")
            prev_v = v
    return " ".join(parts)


def _rc_step_geometry(drawn: list, x_of, y_of) -> tuple:
    """Step subpaths, gap holds, failing steps and error bands."""
    gap_limit = _rc_gap_limit(drawn)
    segments = [[drawn[0]]]
    gaps = []
    for prev, cur in zip(drawn, drawn[1:]):
        if cur[0] - prev[0] > gap_limit:
            gaps.append((prev[0], cur[0], prev[1]))
            segments.append([cur])
        else:
            segments[-1].append(cur)
    step_paths = [_step_path_d(seg, x_of, y_of) for seg in segments]

    fail_spans = []
    for index, point in enumerate(drawn):
        if point[2]:
            continue
        end_t = drawn[index + 1][0] if index + 1 < len(drawn) else point[0]
        if end_t > point[0]:
            fail_spans.append((point[0], point[1], end_t))

    error_bands = []
    index = 0
    while index < len(drawn):
        if drawn[index][2]:
            index += 1
            continue
        start = index
        while index + 1 < len(drawn) and not drawn[index + 1][2]:
            index += 1
        end_t = (drawn[index + 1][0] if index + 1 < len(drawn)
                 else drawn[index][0])
        error_bands.append((drawn[start][0], end_t))
        index += 1
    return step_paths, gaps, fail_spans, error_bands


def _rc_x_ticks_html(t0: float, span: float, x_of) -> str:
    """X gridlines and relative-time tick labels."""
    x_ticks = []
    x_step = _nice_step(span, 6)
    x_dec = _tick_decimals(x_step)
    count = int(span / x_step)
    for i in range(count + 1):
        t_rel = i * x_step
        tick_x = x_of(t0 + t_rel)
        anchor = "start" if i == 0 else ("end" if i == count else "middle")
        x_ticks.append(
            f'<line class="rc-grid" x1="{tick_x:.1f}" y1="{RC_Y1}" '
            f'x2="{tick_x:.1f}" y2="{RC_Y0}"/>'
            f'<text class="rc-tick" x="{tick_x:.1f}" y="{RC_Y0 + 14}" '
            f'text-anchor="{anchor}">{t_rel:.{x_dec}f}</text>')
    return "".join(x_ticks)


def _rc_y_values(y_top: float) -> tuple[list, bool]:
    """Y tick values: every integer for 4-bit counters, nice steps otherwise."""
    if y_top <= RC_DISCRETE_Y_MAX:
        return [(float(v), str(v)) for v in range(int(y_top) + 1)], True
    y_step = _nice_step(y_top, 5)
    y_dec = _tick_decimals(y_step)
    values = []
    value = 0.0
    while value <= y_top + 1e-9:
        shown = int(value) if float(value).is_integer() else value
        values.append((value, f"{shown:.{y_dec}f}"))
        value += y_step
    return values, False


def _rc_y_ticks_html(y_top: float, y_of) -> str:
    """Y gridlines and value tick labels."""
    values, dense = _rc_y_values(y_top)
    cls = "rc-tick rc-tick-dense" if dense else "rc-tick"
    y_ticks = []
    for value, label in values:
        ty = y_of(value)
        y_ticks.append(
            f'<line class="rc-grid" x1="{RC_X0}" y1="{ty:.1f}" '
            f'x2="{RC_X1}" y2="{ty:.1f}"/>'
            f'<text class="{cls}" x="{RC_X0 - 6}" y="{ty + 3:.1f}" '
            f'text-anchor="end">{label}</text>')
    return "".join(y_ticks)


def _rc_error_dots_html(fail_pts: list, x_of, y_of,
                        signal_name: str) -> str:
    """Red dots for failing samples (uniformly thinned above the cap)."""
    sig = escape(signal_name) if signal_name else ""
    return "".join(
        f'<circle class="rc-err-dot" cx="{x_of(t):.1f}" cy="{y_of(v):.1f}" r="4" '
        f'data-cat="{escape(cat) if cat else "异常"}">'
        f'<title>{sig} · t={t:.6f}s · value={v} · '
        f'{escape(cat) if cat else "异常"}</title>'
        f'</circle>'
        for t, v, cat in fail_pts
    )


# pylint: disable=too-many-locals
def _render_rc_chart(points: list, max_valid: int | None, bit_max: int,
                     signal_name: str = "") -> str:
    """One RC signal's step chart: held values, samples, errors, gap breaks."""
    if not points:
        return ""

    t0 = points[0][0]
    span = max(points[-1][0] - t0, 1e-9)
    v_seen = max(p[1] for p in points)
    y_top = max(bit_max, v_seen, max_valid or 0)

    def x_of(t: float) -> float:
        return RC_X0 + (t - t0) / span * (RC_X1 - RC_X0)

    def y_of(v: float) -> float:
        return RC_Y0 - (v / y_top) * (RC_Y0 - RC_Y1)

    pass_pts, fail_pts = split_trend_points(points)
    drawn = sorted(
        [(t, v, True) for t, v in minmax_decimate(pass_pts, RC_MAX_POINTS)]
        + [(t, v, False) for t, v, _ in fail_pts], key=lambda p: p[0])
    step_paths, gaps, fail_spans, error_bands = _rc_step_geometry(
        drawn, x_of, y_of)
    x_ticks = _rc_x_ticks_html(t0, span, x_of)
    y_ticks = _rc_y_ticks_html(y_top, y_of)

    threshold = ""
    if max_valid and 0 < max_valid < y_top:
        ty = y_of(max_valid)
        threshold = (
            f'<line class="rc-threshold" x1="{RC_X0}" y1="{ty:.1f}" '
            f'x2="{RC_X1}" y2="{ty:.1f}"/>'
            f'<text class="rc-thr-label" x="{RC_X1}" y="{ty - 3:.1f}" '
            f'text-anchor="end">max_valid {max_valid}</text>')

    bands = ""
    for start_t, end_t in error_bands:
        bx = min(x_of(start_t), RC_X1 - 2.0)
        width = max(2.0, min(RC_X1 - bx, x_of(end_t) - bx))
        bands += (f'<rect class="rc-err-band" x="{bx:.1f}" y="{RC_Y1}" '
                  f'width="{width:.1f}" height="{RC_Y0 - RC_Y1}"/>')

    gap_html = ""
    for start_t, end_t, hold_v in gaps:
        gap_html += (
            f'<line class="rc-gap" x1="{x_of(start_t):.1f}" '
            f'y1="{y_of(hold_v):.1f}" x2="{x_of(end_t):.1f}" '
            f'y2="{y_of(hold_v):.1f}">'
            f'<title>无帧间隔 {end_t - start_t:.3f}s</title></line>')

    if len(drawn) == 1:
        line = ""
        if drawn[0][2]:
            line = (f'<circle class="rc-sample-dot rc-sample-single" '
                    f'cx="{x_of(drawn[0][0]):.1f}" '
                    f'cy="{y_of(drawn[0][1]):.1f}" r="4"/>')
    else:
        line = "".join(
            f'<path class="rc-line" d="{path_d}"/>' for path_d in step_paths)

    fail_html = "".join(
        f'<line class="rc-step-fail" x1="{x_of(start_t):.1f}" '
        f'y1="{y_of(v):.1f}" x2="{x_of(end_t):.1f}" '
        f'y2="{y_of(v):.1f}"/>'
        for start_t, v, end_t in fail_spans)

    sample_html = ""
    if 1 < len(drawn) <= RC_SAMPLE_DOT_LIMIT:
        sample_html = "".join(
            f'<circle class="rc-sample-dot" cx="{x_of(t):.1f}" '
            f'cy="{y_of(v):.1f}" r="2.6"/>'
            for t, v, ok in drawn if ok)
    dots = _rc_error_dots_html(fail_pts, x_of, y_of, signal_name)
    # Hidden polyline of the drawn samples: the hover script binary-searches it
    # without parsing the step path's H/V commands.
    data_pts = " ".join(
        f"{x_of(t):.2f},{y_of(v):.2f}" for t, v, _ in drawn)

    sig = escape(signal_name) if signal_name else ""
    sig_attr = f' data-sig="{sig}"' if sig else ""
    # Hover handlers are bound by the page script after load — inline
    # attributes would fire during the (long) parse of a big report, before
    # the script defines them, spamming the console with ReferenceErrors.
    return (f'<svg class="rc-svg" viewBox="0 0 1000 250" '
            f'data-t0="{t0:.6f}" data-tspan="{span:.6f}" data-vmax="{y_top}"'
            f'{sig_attr}>'
            f'<text class="rc-tick" x="{RC_X1}" y="{RC_Y0 + 26}" '
            f'text-anchor="end">t/s</text>'
            f'{y_ticks}{x_ticks}{bands}{threshold}'
            f'<line class="rc-axis" x1="{RC_X0}" y1="{RC_Y0}" '
            f'x2="{RC_X1}" y2="{RC_Y0}"/>'
            f'<line class="rc-axis" x1="{RC_X0}" y1="{RC_Y1}" '
            f'x2="{RC_X0}" y2="{RC_Y0}"/>'
            f'{gap_html}{line}{fail_html}{sample_html}{dots}'
            f'<polyline class="rc-data" points="{data_pts}"/>'
            f'<line class="rc-crosshair" x1="0" y1="{RC_Y1}" x2="0" y2="{RC_Y0}"/>'
            f'</svg>')


def _build_rc_charts(report: VerifyReport, only_failures: bool = False) -> str:
    """Rolling Counter trends section: one collapsible SVG chart per RC signal.

    ``only_failures`` drops clean signals — the failures-only report should not
    still pay for (or display) every passing trend chart.
    """
    if not report.rc_series:
        return ""

    grouped: dict[tuple[int, str], list] = defaultdict(list)
    for (fid, ch, sig), points in report.rc_series.items():
        grouped[(fid, sig)].append((ch, points))

    entries = []
    for (fid, sig), ch_lists in grouped.items():
        # Aggregate only for ordering the signal groups; each card below shows
        # its own channel's numbers (a clean channel must not inherit another
        # channel's errors, and its card must stay collapsed).
        total_errors = sum(1 for _, pts in ch_lists for p in pts if not p[2])
        entries.append((fid, sig, ch_lists, total_errors))
    # Signals with errors first, then by frame id / signal name
    entries.sort(key=lambda e: (-e[3], e[0], e[1]))

    cards = []
    for fid, sig, ch_lists, _total_errors in entries:
        for ch, points in sorted(ch_lists):
            fname = report.get_frame_name(fid, ch)
            name_html = (f'<span class="frame-name">({escape(fname)})</span>'
                         if fname else "")
            meta = report.rc_series_meta.get((fid, ch, sig), {})
            ch_num = _channel_number(ch)
            length = meta.get("length", 4)
            max_valid = meta.get("max_valid")
            bit_max = (1 << length) - 1
            span = max(points[-1][0] - points[0][0], 0.0)
            errors = sum(1 for p in points if not p[2])
            if only_failures and not errors:
                continue
            svg = _render_rc_chart(points, max_valid, bit_max, signal_name=sig)
            if not svg:
                continue
            episodes = count_rc_episodes(points)
            samples = len(points)
            # Charts with errors start expanded; clean ones stay collapsed
            collapsed = "" if errors else " collapsed"
            cards.append(f"""
    <div class="rc-chart-card{collapsed}">
      <div class="rc-chart-header" role="button" tabindex="0"
           aria-expanded="{'false' if collapsed else 'true'}"
           onclick="toggleFrame(this)" onkeydown="activateOnKey(event)">
        <span class="arrow">&#9660;</span>
        <span class="id">0x{fid:03X}</span>
        <span class="name">{escape(sig)}</span>
        {name_html}
        <span class="channel-tag channel-{ch_num % 4}">CH{ch_num}</span>
        <span class="stats">{_rc_error_stats(errors, episodes)}
          · 采样: {samples}</span>
      </div>
      <div class="rc-chart-body">
        {svg}
        <div class="rc-readout"></div>
        <div class="rc-chart-note">t0 = {points[0][0]:.6f}s · span {span:.6f}s
          · 阶梯线保持至下一帧 · 圆点 = 每帧采样 · 红色 = 异常帧 · 虚线 = 无帧间隔</div>
      </div>
    </div>""")

    if not cards:
        return ""
    return (f'<div class="rc-charts">'
            f'<div class="rc-charts-head">'
            f'<h2>Rolling Counter 趋势</h2>'
            f'<span class="rc-charts-hint">阶梯线：按帧跳变 · '
            f'异常按帧标红</span>'
            f'<button id="rcChartsToggle" class="rc-toggle" type="button" '
            f'aria-pressed="false" onclick="toggleRcCharts()">查看趋势图</button>'
            f'</div>'
            f'<div class="rc-charts-body" id="rcChartsBody" '
            f'style="display:none">{"".join(cards)}</div>'
            f'</div>')
