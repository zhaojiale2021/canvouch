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

from crc_checker.report.i18n import report_text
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


def _select_fail_indices(points: list, max_points: int) -> list[int]:
    """Failing frame indices; keeps episode transition endpoints when thinned."""
    fail = [index for index, point in enumerate(points) if not point[2]]
    if len(fail) <= max_points:
        return fail
    runs: list[list[int]] = []
    for index in fail:
        if runs and runs[-1][1] == index - 1:
            runs[-1][1] = index
        else:
            runs.append([index, index])
    pinned = {run[0] for run in runs} | {run[1] for run in runs}
    if len(pinned) >= max_points:
        ordered = sorted(pinned)
        step = len(ordered) / max_points
        return [ordered[int(i * step)] for i in range(max_points)]
    interior = [index for index in fail if index not in pinned]
    budget = max_points - len(pinned)
    if interior and budget > 0:
        step = len(interior) / budget
        pinned.update(interior[int(i * step)] for i in range(budget))
    return sorted(pinned)


def split_trend_points(points: list) -> tuple[list, list]:
    """Pass/fail split of RC series points + thinning of enormous error sets.

    Pass points are min/max-decimated by the caller (keeps the sawtooth
    envelope); error points are always drawn, thinned only when enormous while
    keeping each failure episode's first and last frame. Shared by the HTML
    SVG chart and the results-view serialiser.
    """
    pass_pts = [(t, v) for t, v, ok, _ in points if ok]
    fail_idx = _select_fail_indices(points, RC_MAX_ERROR_DOTS)
    fail_pts = [(points[i][0], points[i][1], points[i][3]) for i in fail_idx]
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


def _rc_error_stats(errors: int, episodes: int,
                    language: str = "zh") -> str:
    """Chart-header error accounting (HTML): frames + episodes, coloured.

    A stuck counter fails thousands of frames in a row; frames alone would
    read as thousands of independent errors, so the episode count sits
    alongside.
    """
    text = report_text(language)
    if not errors:
        return text["rc_error_zero_html"]
    return text["rc_error_some_html"].format(
        errors=errors, episodes=episodes)


def _channel_number(value) -> int:
    """Coerce a trace channel to a display integer (None/str -> best effort)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _rc_gap_limit(points: list) -> float:
    """Sample interval above which a hold is a missing-frame gap.

    Must run on the complete series: measuring deltas between decimated plot
    points turns ordinary spacing into hundreds of false gaps.
    """
    deltas = sorted(
        points[i + 1][0] - points[i][0]
        for i in range(len(points) - 1)
        if points[i + 1][0] > points[i][0])
    if len(deltas) < 2:
        return math.inf
    # Lower median: a single huge gap must not raise the threshold itself.
    median = deltas[(len(deltas) - 1) // 2]
    return max(median * RC_GAP_FACTOR, 1e-9)


def rc_gap_indices(points: list) -> set[int]:
    """Indices ``i`` where frame ``i + 1`` follows a missing-frame gap."""
    limit = _rc_gap_limit(points)
    return {
        i for i in range(len(points) - 1)
        if points[i + 1][0] - points[i][0] > limit
    }


def rc_trend_geometry(points: list) -> dict:
    """Full-series gap and failure geometry shared by HTML and web charts.

    * ``gaps``: ``(start_t, end_t, hold_value)`` missing-frame intervals.
    * ``fail_steps``: ``(start_t, value, end_t)`` per failing frame, clipped
      at gaps so a red hold never paints over an empty interval.
    * ``error_bands``: merged ``(start_t, end_t)`` failure episodes, computed
      from the complete series before any pass-point decimation.
    """
    gap_limit = _rc_gap_limit(points)
    gaps = [
        (prev[0], cur[0], prev[1])
        for prev, cur in zip(points, points[1:])
        if cur[0] - prev[0] > gap_limit
    ]
    fail_spans: list[tuple[float, float, float]] = []
    error_bands: list[tuple[float, float]] = []
    band_start = band_end = None
    prev_fail = None
    for index, point in enumerate(points):
        t, value = point[0], point[1]
        if point[2]:
            prev_fail = None
            continue
        end_t = t
        if index + 1 < len(points):
            next_t = points[index + 1][0]
            if next_t - t <= gap_limit:
                end_t = next_t
        if end_t > t:
            fail_spans.append((t, value, end_t))
        if prev_fail == index - 1 and band_end == t:
            band_end = end_t
        else:
            if band_start is not None:
                error_bands.append((band_start, band_end))
            band_start, band_end = t, end_t
        prev_fail = index
    if band_start is not None:
        error_bands.append((band_start, band_end))
    return {"gaps": gaps, "fail_steps": fail_spans,
            "error_bands": error_bands}


def _pass_blocks(points: list, gap_indices: set[int]) -> list[tuple[int, int]]:
    """Inclusive ``(start, end)`` ranges of passing runs split at events."""
    blocks: list[tuple[int, int]] = []
    start = None
    last = len(points) - 1
    for index, point in enumerate(points):
        if not point[2]:
            start = None
            continue
        if start is None:
            start = index
        if (index == last or not points[index + 1][2]
                or index in gap_indices):
            blocks.append((start, index))
            start = None
    return blocks


def _decimate_block(points: list, block: tuple[int, int], budget: int) -> list[int]:
    """Indices of one pass block; endpoints stay, the interior is decimated."""
    start, end = block
    count = end - start + 1
    if count <= budget:
        return list(range(start, end + 1))
    if budget <= 2:
        return [start, end] if end != start else [start]
    inner = [(points[i][0], points[i][1], i) for i in range(start + 1, end)]
    picked = minmax_decimate(inner, budget - 2)
    return [start] + [point[2] for point in picked] + [end]


def _pass_budget(blocks: list[tuple[int, int]], pass_total: int,
                 fail_count: int, max_points: int) -> int:
    """Point budget for pass blocks, never below pinning two endpoints each."""
    pass_budget = min(max(max_points - fail_count, 2 * len(blocks)), pass_total)
    min_budget = sum(min(end - start + 1, 2) for start, end in blocks)
    return max(pass_budget, min_budget)


def rc_drawn_indices(points: list, max_points: int = RC_MAX_POINTS,
                     max_fail_points: int = RC_MAX_ERROR_DOTS) -> list[int]:
    """Original indices kept as the drawn step line and hover envelope.

    Pass points are min/max-decimated per block, but block endpoints (failure
    transitions and gap edges) and gap boundary frames are pinned so thinning
    can never invent or erase an event.
    """
    if not points:
        return []
    gap_indices = rc_gap_indices(points)
    fail_indices = _select_fail_indices(points, max_fail_points)
    blocks = _pass_blocks(points, gap_indices)
    pass_total = sum(end - start + 1 for start, end in blocks)
    selected = set(fail_indices)
    for index in gap_indices:
        selected.add(index)
        selected.add(index + 1)
    if blocks and pass_total:
        budget = _pass_budget(blocks, pass_total, len(fail_indices), max_points)
        for start, end in blocks:
            count = end - start + 1
            share = min(count, max(round(budget * count / pass_total), min(count, 2)))
            selected.update(_decimate_block(points, (start, end), share))
    return sorted(selected, key=lambda i: (points[i][0], i))


def rc_drawn_series(points: list) -> list[tuple]:
    """Decimated plotting series ``(t, v, ok, category)`` in time order."""
    return [
        (points[i][0], points[i][1], points[i][2],
         points[i][3] if len(points[i]) > 3 else "")
        for i in rc_drawn_indices(points)
    ]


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


def _rc_step_paths(drawn: list, gap_pairs: set[tuple[int, int]],
                   x_of, y_of) -> list[str]:
    """Step subpaths, split at the full-series gap boundaries."""
    if not drawn:
        return []
    segments = [[drawn[0]]]
    for prev, cur in zip(drawn, drawn[1:]):
        if (prev[3], cur[3]) in gap_pairs:
            segments.append([cur])
        else:
            segments[-1].append(cur)
    return [_step_path_d(segment, x_of, y_of) for segment in segments]


def _format_time_tick(value: float, step: float) -> str:
    """X tick label as the actual timestamp (epoch values keep sub-second digits)."""
    decimals = _tick_decimals(step)
    if abs(value) >= 1e5:
        decimals = max(decimals, 3 if step < 1 else 0)
    return f"{value:.{decimals}f}"


def _rc_x_ticks_html(t0: float, span: float, x_of) -> str:
    """X gridlines and tick labels at the actual trace timestamps."""
    x_ticks = []
    x_step = _nice_step(span, 6)
    end_t = t0 + span
    first = math.ceil((t0 - 1e-9) / x_step) * x_step
    values = []
    for index in range(64):
        tick_t = first + index * x_step
        if tick_t > end_t + 1e-9:
            break
        values.append(tick_t)
    if not values:
        values = [t0]
    last = len(values) - 1
    for index, tick_t in enumerate(values):
        tick_x = x_of(tick_t)
        anchor = "start" if index == 0 else ("end" if index == last else "middle")
        label = _format_time_tick(tick_t, x_step)
        x_ticks.append(
            f'<line class="rc-grid" x1="{tick_x:.1f}" y1="{RC_Y1}" '
            f'x2="{tick_x:.1f}" y2="{RC_Y0}"/>'
            f'<text class="rc-tick" x="{tick_x:.1f}" y="{RC_Y0 + 14}" '
            f'text-anchor="{anchor}">{label}</text>')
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
                        signal_name: str, language: str = "zh") -> str:
    """Red dots for failing samples (uniformly thinned above the cap)."""
    sig = escape(signal_name) if signal_name else ""
    fallback = escape(report_text(language)["rc_error_category_fallback"])
    return "".join(
        f'<circle class="rc-err-dot" cx="{x_of(t):.1f}" cy="{y_of(v):.1f}" r="4" '
        f'data-cat="{escape(cat) if cat else fallback}">'
        f'<title>{sig} · t={t:.6f}s · value={v} · '
        f'{escape(cat) if cat else fallback}</title>'
        f'</circle>'
        for t, v, cat in fail_pts
    )


# pylint: disable=too-many-locals
def _render_rc_chart(points: list, max_valid: int | None, bit_max: int,
                     signal_name: str = "", language: str = "zh") -> str:
    """One RC signal's step chart: held values, samples, errors, gap breaks."""
    if not points:
        return ""
    text = report_text(language)

    t0 = points[0][0]
    span = max(points[-1][0] - t0, 1e-9)
    v_seen = max(p[1] for p in points)
    y_top = max(bit_max, v_seen, max_valid or 0)

    def x_of(t: float) -> float:
        return RC_X0 + (t - t0) / span * (RC_X1 - RC_X0)

    def y_of(v: float) -> float:
        return RC_Y0 - (v / y_top) * (RC_Y0 - RC_Y1)

    gap_indices = rc_gap_indices(points)
    geometry = rc_trend_geometry(points)
    gaps = geometry["gaps"]
    fail_spans = geometry["fail_steps"]
    error_bands = geometry["error_bands"]
    drawn = [
        (points[i][0], points[i][1], points[i][2], i)
        for i in rc_drawn_indices(points)
    ]
    gap_pairs = {(i, i + 1) for i in gap_indices}
    step_paths = _rc_step_paths(drawn, gap_pairs, x_of, y_of)
    _, fail_pts = split_trend_points(points)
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
            f'<title>{text["rc_gap_title"].format(delta=end_t - start_t)}'
            f'</title></line>')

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
            for t, v, ok, _ in drawn if ok)
    dots = _rc_error_dots_html(
        fail_pts, x_of, y_of, signal_name, language=language)
    # Hidden polyline of the drawn samples: the hover script binary-searches it
    # without parsing the step path's H/V commands.
    data_pts = " ".join(
        f"{x_of(t):.2f},{y_of(v):.2f}" for t, v, _, _ in drawn)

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


def _build_rc_charts(report: VerifyReport, only_failures: bool = False,
                     language: str = "zh") -> str:
    """Rolling Counter trends section: one collapsible SVG chart per RC signal.

    ``only_failures`` drops clean signals — the failures-only report should not
    still pay for (or display) every passing trend chart.
    """
    if not report.rc_series:
        return ""
    text = report_text(language)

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
    clean_count = 0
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
            svg = _render_rc_chart(
                points, max_valid, bit_max, signal_name=sig,
                language=language)
            if not svg:
                continue
            episodes = count_rc_episodes(points)
            samples = len(points)
            if not errors:
                clean_count += 1
            # Charts with errors start expanded; clean ones stay collapsed and
            # are hidden by default (toggle in the section header).
            collapsed = "" if errors else " collapsed"
            clean_class = "" if errors else " clean-signal"
            cards.append(f"""
    <div class="rc-chart-card{collapsed}{clean_class}">
      <div class="rc-chart-header" role="button" tabindex="0"
           aria-expanded="{'false' if collapsed else 'true'}"
           onclick="toggleFrame(this)" onkeydown="activateOnKey(event)">
        <span class="arrow">&#9660;</span>
        <span class="id">0x{fid:03X}</span>
        <span class="name">{escape(sig)}</span>
        {name_html}
        <span class="channel-tag channel-{ch_num % 4}">CH{ch_num}</span>
        <span class="stats">{_rc_error_stats(errors, episodes, language)}
          {text["rc_samples"].format(samples=samples)}</span>
      </div>
      <div class="rc-chart-body">
        {svg}
        <div class="rc-readout"></div>
        <div class="rc-chart-note">{text["rc_chart_note"].format(
            start=points[0][0], end=points[-1][0], span=span)}</div>
      </div>
    </div>""")

    if not cards:
        return ""
    head_actions = []
    if clean_count:
        head_actions.append(
            f'<button id="rcCleanToggle" class="rc-toggle" type="button" '
            f'aria-pressed="false" data-clean-count="{clean_count}" '
            f'onclick="toggleCleanRcCharts()">'
            f'{text["rc_clean_toggle_show"].format(count=clean_count)}</button>')
    head_actions.append(
        '<button id="rcChartsToggle" class="rc-toggle" type="button" '
        'aria-pressed="false" onclick="toggleRcCharts()">'
        f'{text["rc_chart_toggle_show"]}</button>')
    body_class = "rc-charts-body hide-clean" if clean_count else "rc-charts-body"
    return (f'<div class="rc-charts">'
            f'<div class="rc-charts-head">'
            f'<h2>{text["rc_chart_title"]}</h2>'
            f'<span class="rc-charts-hint">{text["rc_chart_hint"]}</span>'
            f'<span class="rc-head-actions">{"".join(head_actions)}</span>'
            f'</div>'
            f'<div class="{body_class}" id="rcChartsBody" '
            f'style="display:none">{"".join(cards)}</div>'
            f'</div>')
