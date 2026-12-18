"""HTML report generator — segment hex view with inline CRC/RC highlighting."""

from __future__ import annotations

import base64
import gzip
import json
from collections import defaultdict
from datetime import datetime
from html import escape

from crc_checker.bit_utils import _canmatrix_to_physical_msb
from crc_checker.report.trends import (
    _build_rc_charts,
    _channel_number,
    format_rate,
    rc_sample_stats,
)
from crc_checker.verify.models import VerifyReport, VerifyVerdict

from crc_checker.report.html_css import CSS
from crc_checker.report.html_js import report_script



def _bit_to_byte_pos(start_bit: int, bit_index: int, byte_order: str) -> tuple[int, int]:
    """Convert signal start_bit + bit_index to (byte_offset, bit_in_byte).

    For Motorola (big-endian) signals the MSB sits at the converted physical
    position and bits run downward; after bit 0 of a byte the sequence
    continues at bit 7 of the next byte.
    """
    if byte_order == "big_endian":
        physical_msb = _canmatrix_to_physical_msb(start_bit)
        msb_byte = physical_msb // 8
        msb_bit = physical_msb % 8
        if bit_index <= msb_bit:
            return msb_byte, msb_bit - bit_index
        offset = bit_index - (msb_bit + 1)
        return msb_byte + 1 + offset // 8, 7 - (offset % 8)
    phys_bit = start_bit + bit_index
    return phys_bit // 8, phys_bit % 8


# pylint: disable=too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-positional-arguments
def _build_frame_html(verdicts: list[VerifyVerdict], frame_data: bytes,
                      frame_name: str = "", channel: int = 0,
                      dbc_source: str = "", lazy_body: bool = False) -> str:
    """Build HTML for one frame: hex dump with highlights + verdict table.

    ``lazy_body`` moves the body into an inert ``<script type="text/plain">``
    source and renders it only when the header is expanded. Large reports use
    this to keep the initial DOM small (the DOM, not the file size, is what
    made a 10 000-section report use gigabytes of browser memory).
    """
    if not verdicts:
        return ""
    channel = _channel_number(channel)

    frame_id = verdicts[0].frame_id
    ts = verdicts[0].timestamp
    dlc = len(frame_data)

    # Collect signal positions for highlighting
    byte_styles: dict[int, dict] = {}
    signals_info: list[dict] = []

    for v in verdicts:
        if v.start_bit is None or not v.length:
            continue
        failure_field = getattr(v, "failure_field", None)
        if not v.is_pass and failure_field:
            # DataID/length error: the CRC itself matched, so highlight the
            # offending header field instead of painting the CRC bytes red.
            field_start, field_size = failure_field
            for byte_idx in range(field_start, field_start + field_size):
                if 0 <= byte_idx < dlc:
                    byte_styles.setdefault(byte_idx, {})["crc"] = "fail"
        for bit_i in range(v.length):
            byte_idx, _ = _bit_to_byte_pos(v.start_bit, bit_i, v.byte_order)
            if 0 <= byte_idx < dlc:
                if byte_idx not in byte_styles:
                    byte_styles[byte_idx] = {}
                key = "crc" if v.algorithm == "crc" else "rc"
                status = ("pass" if v.is_pass or failure_field else "fail")
                existing = byte_styles[byte_idx].get(key)
                if existing is None or (existing == "pass" and status == "fail"):
                    byte_styles[byte_idx][key] = status

        signals_info.append({
            "name": v.signal_name,
            "algorithm": v.algorithm,
            "expected": v.expected_value,
            "actual": v.actual_value,
            "pass": v.is_pass,
            "detail": v.detail,
        })

    # A zero-length payload (DLC 0) still reaches this function when a verdict
    # exists; keep the segment size at least 1 so the grid loop does not divide
    # by zero (it simply renders no bytes).
    seg_size = 8 if dlc > 8 else max(dlc, 1)
    num_segments = (dlc + seg_size - 1) // seg_size

    seg_dataid: dict[int, tuple[int, str, str]] = {}  # seg_idx -> (dataid, name, profile)
    for v in verdicts:
        if v.dataid is not None and v.start_bit is not None:
            seg_idx = v.start_bit // (seg_size * 8)
            seg_dataid[seg_idx] = (v.dataid, v.dataid_name, v.dataid_profile)

    crc_ok = sum(1 for v in verdicts if v.algorithm == "crc" and v.is_pass)
    crc_err = sum(1 for v in verdicts if v.algorithm == "crc" and not v.is_pass)
    rc_ok = sum(1 for v in verdicts if v.algorithm != "crc" and v.is_pass)
    rc_err = sum(1 for v in verdicts if v.algorithm != "crc" and not v.is_pass)

    hex_rows = []
    for seg_idx in range(num_segments):
        seg_start = seg_idx * seg_size
        seg_end = min(seg_start + seg_size, dlc)
        seg_bytes = frame_data[seg_start:seg_end]

        bytes_html = ""
        for i, b in enumerate(seg_bytes):
            byte_idx = seg_start + i
            styles = byte_styles.get(byte_idx, {})
            css_class = ""

            crc_status = styles.get("crc")
            rc_status = styles.get("rc")
            if crc_status and rc_status:
                if crc_status == "pass":
                    css_class = f"has-crc rc-{rc_status}"
                else:
                    css_class = "has-crc crc-fail"
            elif crc_status:
                css_class = f"crc-{crc_status}"
            elif rc_status:
                css_class = f"rc-{rc_status}"

            tooltip = ""
            if crc_status or rc_status:
                parts = []
                for v in verdicts:
                    sig_start_byte, _ = _bit_to_byte_pos(v.start_bit, 0, v.byte_order)
                    sig_end_byte, _ = _bit_to_byte_pos(v.start_bit, v.length - 1, v.byte_order)
                    byte_min = min(sig_start_byte, sig_end_byte)
                    byte_max = max(sig_start_byte, sig_end_byte)
                    if byte_min <= byte_idx <= byte_max:
                        status = "OK" if v.is_pass else "ERR"
                        parts.append(
                            f"{escape(v.signal_name)}: exp=0x{v.expected_value:X} "
                            f"act=0x{v.actual_value:X} [{status}]"
                        )
                tooltip = " | ".join(parts)

            tooltip_html = (f'<span class="tooltip">{escape(tooltip)}</span>'
                            if tooltip else "")
            bytes_html += f'<span class="hex-byte {css_class}">{b:02X}{tooltip_html}</span>'

        offset = f"0x{seg_start:04X}"
        did_info = seg_dataid.get(seg_idx)
        if did_info is not None:
            did, did_name, did_profile = did_info
            tip = f"DataID 0x{did:04X}"
            if did_name:
                tip += f" · {did_name}"
            if did_profile:
                tip += f" · {did_profile}"
            label = (f'Seg{seg_idx} '
                     f'<span class="did">0x{did:04X}'
                     f'<span class="tooltip">{escape(tip)}</span></span>')
        else:
            label = f"Seg{seg_idx}"
        hex_rows.append(
            f'<div class="hex-row">'
            f'<span class="segment-label">{label}</span>'
            f'<span class="hex-offset">{offset}</span>'
            f'<span class="hex-bytes">{bytes_html}</span>'
            f'</div>'
        )

    verdict_rows = ""
    for s in signals_info:
        row_class = "pass" if s["pass"] else "fail"
        exp_w = max(2, (s["expected"].bit_length() + 7) // 8 * 2)
        act_w = max(2, (s["actual"].bit_length() + 7) // 8 * 2)
        detail_html = escape(s["detail"]) if s["detail"] else ""
        verdict_rows += (
            f'<tr class="{row_class}">'
            f'<td>{escape(s["name"])}</td>'
            f'<td>{s["algorithm"]}</td>'
            f'<td>0x{s["expected"]:0{exp_w}X}</td>'
            f'<td>0x{s["actual"]:0{act_w}X}</td>'
            f'<td>{"通过" if s["pass"] else "失败"}</td>'
            f'<td>{detail_html}</td>'
            f'</tr>'
        )

    stats_html = ""
    if crc_ok + crc_err > 0:
        stats_html += f'<span class="ok">CRC:{crc_ok}</span>' if crc_ok > 0 else ""
        stats_html += f'<span class="err">CRC:{crc_err}</span>' if crc_err > 0 else ""
    if rc_ok + rc_err > 0:
        stats_html += f'<span class="ok">RC:{rc_ok}</span>' if rc_ok > 0 else ""
        stats_html += f'<span class="err">RC:{rc_err}</span>' if rc_err > 0 else ""

    # Channel tag (always show, channel 0 is valid)
    ch_tag = f'<span class="channel-tag channel-{channel % 4}">CH{channel}</span>'

    # CRC algorithm tags (deduped, e.g. mixed Profile 5 + Profile 1A)
    algo_tags = "".join(
        f'<span class="algo-tag">{escape(a)}</span>'
        for a in sorted({v.crc_algorithm for v in verdicts if v.crc_algorithm})
    )

    # DBC source tag
    if dbc_source:
        dbc_tag = f'<span class="dbc-tag" title="{escape(dbc_source)}">{escape(dbc_source)}</span>'
    else:
        dbc_tag = ""

    collapsed = " collapsed" if lazy_body else ""
    aria_expanded = "false" if lazy_body else "true"
    has_fail = any(not v.is_pass for v in verdicts)
    signal_names = escape(" ".join(sorted(
        {v.signal_name for v in verdicts if v.signal_name})))
    search_text = escape(" ".join(
        part for part in (
            f"0x{frame_id:03X}", frame_name, dbc_source,
            " ".join(sorted({v.signal_name for v in verdicts if v.signal_name})),
        ) if part).lower())
    name_html = (f'<span class="name">({escape(frame_name)})</span>'
                 if frame_name else "")
    body_html = (
        f'<div class="hex-grid">{"".join(hex_rows)}</div>'
        f'<div class="verdict-table"><table>'
        f'<tr><th scope="col">信号</th><th scope="col">类型</th>'
        f'<th scope="col">期望</th><th scope="col">实际</th>'
        f'<th scope="col">结论</th><th scope="col">说明</th></tr>'
        f'{verdict_rows}</table></div>'
    )
    if lazy_body:
        body_html = (
            '<div class="frame-body"></div>'
            f'<script type="text/plain" class="frame-body-src">'
            f'{body_html}</script>'
        )
    else:
        body_html = f'<div class="frame-body">{body_html}</div>'

    return f"""
    <div class="frame-section{collapsed}" data-channel="{channel}"
         data-fail="{'1' if has_fail else '0'}"
         data-signals="{signal_names}" data-search="{search_text}">
      <div class="frame-header" role="button" tabindex="0"
           aria-expanded="{aria_expanded}"
           onclick="toggleFrame(this)" onkeydown="activateOnKey(event)">
        <span class="arrow">&#9660;</span>
        {ch_tag}
        <span class="id">0x{frame_id:03X}</span>
        {name_html}
        {algo_tags}
        {dbc_tag}
        <span class="ts">@{ts:.6f}s</span>
        <span class="stats">{stats_html}</span>
      </div>
      {body_html}
    </div>"""


# Frame sections per internal report page. The whole report is still ONE
# self-contained HTML file: pages beyond the first are gzip+base64 chunks
# mounted client-side on demand, so only the current page is in the DOM.
# 0 = every section on one page. Also config.output.max_report_sections.
SPLIT_MAX_SECTIONS = 1000

# Backwards-compatible name for the old "report cap" constant: it now serves
# as the default page size, never a data-dropping cap.
REPORT_FULL_MAX_SECTIONS = SPLIT_MAX_SECTIONS

# Above this many frame sections the body HTML goes into an inert text
# container and is mounted only when expanded. A page with every hex cell /
# verdict row in the live DOM is ~530k nodes per 10k sections and can make a
# browser tab use gigabytes; lazy bodies keep the initial DOM to the headers.
LAZY_SECTION_THRESHOLD = 200

def _json_for_script(value) -> str:
    """Serialize data embedded in a <script> tag without breaking markup."""
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026"))


def _page_nav(total: int, total_sections: int = 0, page_size: int = 0) -> str:
    """Internal pagination nav bar (first/prev/next/last + page jump)."""
    detail = (f",共 {total_sections} 段,每页 {page_size} 段"
              if total_sections else "")
    nav = (
        '<div class="page-nav" id="reportPageNav" data-page="1">'
        '<span class="cur">第 <span id="pageCurrent">1</span>/'
        f'<span id="pageTotal">{total}</span> 页</span>'
        ' · <button type="button" class="page-link" id="pageFirst" '
        'onclick="showReportPage(1)">首页</button>'
        ' · <button type="button" class="page-link" id="pagePrev" '
        'onclick="showReportPage(reportState.page - 1)">上一页</button>'
        ' · <button type="button" class="page-link" id="pageNext" '
        'onclick="showReportPage(reportState.page + 1)">下一页</button>'
        ' · <button type="button" class="page-link" id="pageLast" '
        f'onclick="showReportPage({total})">末页</button>'
        ' · <label class="page-jump">跳转 '
        f'<input id="pageJump" type="number" min="1" max="{total}" value="1" '
        "onkeydown=\"if(event.key==='Enter')jumpReportPage()\"> "
        '<button type="button" onclick="jumpReportPage()">跳转</button></label>'
        f'<span class="split-notice">报告共 {total} 页{detail} — '
        '全部内嵌在这一个 HTML 文件中,翻页只渲染当前页;搜索可跨页</span>'
        '</div>')
    return nav


# pylint: disable=too-many-locals,too-many-arguments,too-many-positional-arguments
def _coverage_html(report: VerifyReport) -> str:
    """Per-channel coverage table (empty when the report has no frames)."""
    if not report.channel_frames:
        return ""
    rows = []
    for channel in sorted(report.channel_frames):
        protected = report.channel_protected_ids.get(channel, 0)
        matched = report.channel_matched_ids.get(channel, 0)
        ratio = f"{matched / protected:.0%}" if protected else "-"
        unverified = sorted(report.channel_unverified_ids.get(channel, set()))
        ids = ", ".join(f"0x{frame_id:03X}" for frame_id in unverified[:12])
        if len(unverified) > 12:
            ids += " …"
        rows.append(
            "<tr>"
            f"<td>CH{channel}</td>"
            f"<td>{escape(report.channel_dbc.get(channel, ''))}</td>"
            f"<td>{report.channel_frames[channel]}</td>"
            f"<td>{report.channel_verified_frames.get(channel, 0)}</td>"
            f"<td>{protected}</td><td>{matched}</td><td>{ratio}</td>"
            f'<td class="col-unverified">{len(unverified)}'
            f"{(': ' + escape(ids)) if ids else ''}</td>"
            "</tr>")
    warnings = []
    for warning in report.coverage_warnings:
        channel = warning.get("channel")
        code = warning.get("code")
        dbc = report.channel_dbc.get(channel, "")
        suffix = f"(DBC: {escape(dbc)})" if dbc else ""
        if code == "low_match":
            text = (f"CH{channel} 仅匹配 {warning['matched']}/"
                    f"{warning['protected']} 个受保护 CAN ID {suffix}")
        elif code == "no_protection":
            text = f"CH{channel} 有 {warning['frames']} 帧但没有受保护信号 {suffix}"
        elif code == "no_frames":
            text = (f"CH{channel} 的 DBC 定义了 {warning['protected']} 个受保护 ID,"
                    f"但 trace 中没有该通道的帧 {suffix}")
        else:
            continue
        warnings.append(f"<div>⚠ {text}</div>")
    warning_html = (f'<div class="coverage-warnings">{"".join(warnings)}</div>'
                    if warnings else "")
    return f"""
<div class="coverage">
  <h2>通道覆盖率</h2>
  <div class="coverage-table-wrap">
  <table>
    <thead><tr><th>通道</th><th>DBC</th><th>帧数</th><th>已校验帧</th>
      <th>受保护 ID</th><th>匹配 ID</th><th>匹配率</th><th>未校验 ID</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
  </div>
  {warning_html}
</div>"""


def _page_html(report: VerifyReport, sections: list[str], stats: dict,
               channels: set[int], dbc_display: str, charts_html: str,
               ch_buttons: str, nav: str, note: str = "",
               page_meta: dict | None = None,
               search_index: list | None = None,
               embedded_pages: list[str] | None = None) -> str:
    """Build the single-file report shell with embedded page chunks."""
    note_html = (f'<div class="report-note">{escape(note)}</div>' if note else "")
    meta_json = _json_for_script(page_meta or {"page": 1, "total": 1})
    index_json = _json_for_script(search_index or [])
    pages_json = (_json_for_script(embedded_pages)
                  if embedded_pages is not None else "null")
    loading_style = "" if embedded_pages is not None else ' style="display:none"'
    coverage_html = _coverage_html(report)
    if stats['check_fail']:
        banner_class, banner_label = "fail", "检测到失败"
        # Count the failures, not the passes: "检测到失败 221910/222782 项
        # · 99.6%" read as "99.6% failed" on a run with 0.4% failures.
        banner_detail = (f"{stats['check_fail']} 项失败 / 共 {stats['check_total']} 项 "
                         f"· 通过率 {stats['check_rate']}")
    else:
        banner_class, banner_label = ("pass", "全部校验通过")
        if stats['check_total'] == 0:
            banner_class, banner_label = "empty", "未执行校验"
        banner_detail = (f"{stats['check_pass']}/{stats['check_total']} 项 "
                         f"· {stats['check_rate']}")
    html = f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="dark">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="color-scheme" content="dark light">
<title>CanVouch 校验报告</title>
<style>
{CSS}
</style>
<script>
try {{
  var storedTheme = localStorage.getItem('canvouch-theme');
  if (storedTheme === 'light' || storedTheme === 'dark') {{
    document.documentElement.dataset.theme = storedTheme;
  }}
}} catch (err) {{}}
</script>
</head>
<body>
<div class="container">
<div class="report-masthead">
  <svg class="report-mark" viewBox="0 0 64 64" width="36" height="36" aria-hidden="true">
    <rect x="2" y="2" width="60" height="60" rx="12" fill="#f5f8f6" stroke="#12211d" stroke-width="3"/>
    <path d="M10 43h10v-9h10v-9h10v-9h14" fill="none" stroke="#12211d" stroke-width="4.5"/>
    <circle cx="44" cy="16" r="5" fill="#c2470c"/>
  </svg>
  <div class="masthead-copy">
    <h1>CanVouch 校验报告</h1>
    <p class="report-sub">CAN 保护校验 · CRC / Rolling Counter / E2E</p>
  </div>
  <button id="reportThemeToggle" class="masthead-btn" type="button"
          aria-label="切换到亮色主题" title="切换到亮色主题"
          onclick="toggleReportTheme()">
    <span id="reportThemeIcon" aria-hidden="true">&#9728;</span>
    <span id="reportThemeLabel">亮色</span>
  </button>
</div>
<div class="info-bar">
  DBC: {escape(dbc_display)}<br>
  Trace: {escape(report.trace_path or '')}<br>
  通道数: {len(channels)}<br>
  生成时间: {datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")}{stats['dlc_note_html']}
</div>
{note_html}
<div class="verdict-banner {banner_class}">
  {banner_label}
  <span class="detail">{banner_detail}</span>
</div>
<div class="summary-cards">
  <div class="card"><div class="label">帧数</div>
    <div class="value">{report.total_frames}</div></div>
  <div class="card{' fail' if stats['check_fail'] else ' pass'}"><div class="label">校验通过</div>
    <div class="value">{stats['check_pass']}/{stats['check_total']}</div></div>
  <div class="card{' fail' if stats['check_fail'] else ' pass'}"><div class="label">通过率</div>
    <div class="value">{stats['check_rate']}</div></div>
  <div class="card{' fail' if stats['crc_fail'] else ' pass'}"><div class="label">CRC 通过</div>
    <div class="value">{stats['crc_pass']}/{stats['crc_total']}</div></div>
  <div class="card{' fail' if stats['crc_fail'] else ' pass'}"><div class="label">CRC 通过率</div>
    <div class="value">{stats['crc_rate']}</div></div>
  <div class="card{' fail' if stats['rc_fail'] else ' pass'}"><div class="label">RC 通过</div>
    <div class="value">{stats['rc_pass']}/{stats['rc_total']}</div></div>
  <div class="card{' fail' if stats['rc_fail'] else ' pass'}"><div class="label">RC 通过率</div>
    <div class="value">{stats['rc_rate']}</div></div>
</div>
{coverage_html}

{charts_html}
{nav}

<div class="filter-bar" role="group" aria-label="报告筛选">
  <button class="active" data-filter="all" aria-pressed="true" onclick="showAll()">全部帧</button>
  <button data-filter="errors" aria-pressed="false" onclick="showErrors()">仅失败</button>
  {ch_buttons}
  <span class="sep">|</span>
  <label class="sr-only" for="searchInput">搜索 ID / 信号 / 报文名</label>
  <input id="searchInput" type="search"
         placeholder="搜索 ID / 信号 / 报文名（跨页）"
         aria-label="搜索 ID / 信号 / 报文名（跨页）" oninput="searchFrames()">
  <span class="sep">|</span>
  <button onclick="expandAll()">展开全部</button>
  <button onclick="collapseAll()">折叠全部</button>
</div>
<div id="searchSummary" class="search-summary" style="display:none"></div>

<div class="hex-legend" aria-label="十六进制高亮图例">
  <span class="hex-legend-title">十六进制高亮：</span>
  <span class="hex-byte crc-pass" title="示例：CRC 校验一致的字节">示例</span> CRC 一致
  <span class="hex-byte crc-fail" title="示例：CRC 校验不一致的字节">示例</span> CRC 不一致
  <span class="hex-byte rc-pass" title="示例：Rolling Counter 一致的字节">示例</span> RC 一致
  <span class="hex-byte rc-fail" title="示例：Rolling Counter 异常的字节">示例</span> RC 异常
</div>

<div id="frameLoading" class="frame-loading"{loading_style}>正在加载第 1 页…</div>
<div id="framesStart"></div>
<div id="frameContainer">{''.join(sections)}</div>

</div>
<script>
window.REPORT_META = {meta_json};
window.REPORT_INDEX = {index_json};
window.REPORT_PAGES = {pages_json};
</script>
<script>
{report_script()}
</script>
</body>
</html>"""
    return html


def _group_verdicts(verdicts: list) -> dict[tuple, list]:
    """Group verdicts into frame sections.

    Keyed by ``(timestamp, frame_id, channel, frame_index)``: two distinct
    frames can share a timestamp on the same channel (merged traces), and a
    timestamp-only key merged their hex dumps/verdicts into one section.
    """
    grouped: dict[tuple, list] = defaultdict(list)
    for verdict in verdicts:
        grouped[(verdict.timestamp, verdict.frame_id,
                 getattr(verdict, "channel", 0),
                 getattr(verdict, "frame_index", 0))].append(verdict)
    return grouped

def _build_search_index(records: list[tuple], page_size: int,
                        report: VerifyReport) -> list[dict]:
    """Message-level search index shared by every page (cross-page search).

    Each entry carries the frame ID, name, DBC, signal names and the page
    numbers where the message appears. It stays tiny even for a huge trace,
    so embedding it in every page keeps each HTML self-contained.
    """
    messages: dict[tuple[int, int], dict] = {}
    names: dict[tuple[int, int], tuple[str, str]] = {}
    for idx, (key, verdicts, _fdata) in enumerate(records):
        page_no = idx // page_size + 1 if page_size > 0 else 1
        fid, ch = key[1], key[2]
        mkey = (ch, fid)
        entry = messages.get(mkey)
        if entry is None:
            if mkey not in names:
                names[mkey] = (report.get_frame_name(fid, ch) or "",
                               report.get_frame_dbc_source(fid, ch) or "")
            name, dbc = names[mkey]
            entry = {
                "channel": ch,
                "id": f"0x{fid:03X}",
                "name": name,
                "dbc": dbc,
                "signals": set(),
                "count": 0,
                "pages": [],
            }
            messages[mkey] = entry
        entry["signals"].update(
            v.signal_name for v in verdicts if getattr(v, "signal_name", ""))
        entry["count"] += 1
        if not entry["pages"] or entry["pages"][-1] != page_no:
            entry["pages"].append(page_no)
    result = []
    for mkey in sorted(messages):
        entry = messages[mkey]
        entry["signals"] = " ".join(sorted(entry["signals"]))
        result.append(entry)
    return result


def _render_sections(page_records: list[tuple], report: VerifyReport) -> list[str]:
    """Render one internal page's frame sections."""
    lazy_sections = len(page_records) > LAZY_SECTION_THRESHOLD
    sections = []
    for key, f_verdicts, fdata in page_records:
        fid, ch = key[1], key[2]
        fname = report.get_frame_name(fid, ch)
        dbc_src = report.get_frame_dbc_source(fid, ch)
        sections.append(_build_frame_html(
            f_verdicts, fdata, fname, channel=ch, dbc_source=dbc_src,
            lazy_body=lazy_sections))
    return sections


def write_html(report: VerifyReport, file_path: str, only_failures: bool = False,
               max_sections: int | None = None,
               written_paths: list[str] | None = None) -> str:
    """Write verification results to ONE self-contained HTML file with hex view.

    Features:
    - Channel display and per-channel filtering
    - DBC source tag for each frame
    - Full payload hex dump with CRC/RC highlighting
    - Hover tooltips, collapsible sections, filter buttons, cross-page search

    Frame sections are paginated inside that one file, never truncated:
    pages beyond the first are gzip+base64 chunks inflated on demand by the
    page script, so only the current page enters the DOM while every frame
    stays embedded. A smaller report (one page) is written as static HTML.

    ``max_sections`` is the number of frame sections per internal page
    (``None`` → ``SPLIT_MAX_SECTIONS``); 0 puts every section on one page.
    ``only_failures`` filters FRAMES, not verdicts inside a frame: a failing
    frame keeps its passing CRC/RC verdicts too, otherwise the reader cannot
    tell a wrong CRC with a healthy counter from missing protection data.

    Args:
        written_paths: Optional list; receives the single written report path.

    Returns:
        Notice for the caller (empty string). The frame-cap notice is written
        into the HTML only: callers already surface ``report.frames_truncated``
        themselves, so returning it too produced duplicate warning boxes.
    """
    page_size = SPLIT_MAX_SECTIONS if max_sections is None else max_sections
    notes: list[str] = []
    if report.frames_truncated:
        notes.append(
            f"只校验了前 {report.frame_limit} 帧(帧上限),"
            "其余帧未校验 — 通过率仅代表这部分帧")
    note = ";".join(notes)

    # "Only failures" filters FRAMES, not verdicts inside a frame: a failing
    # frame keeps its passing CRC/RC verdicts too, otherwise the reader cannot
    # tell a wrong CRC with a healthy counter from missing protection data.
    all_grouped = _group_verdicts(report.verdicts)
    if only_failures:
        failed_keys = {(v.timestamp, v.frame_id, getattr(v, "channel", 0),
                        getattr(v, "frame_index", 0))
                       for v in report.failed}
        grouped = {key: verdicts for key, verdicts in all_grouped.items()
                   if key in failed_keys}
    else:
        grouped = all_grouped

    records: list[tuple] = []
    channels: set[int] = set()
    for key, f_verdicts in sorted(
            grouped.items(), key=lambda x: (x[0][1], x[0][0], x[0][2],
                                            x[0][3] if len(x[0]) > 3 else 0)):
        ts, fid, ch = key[0], key[1], key[2]
        frame_index = key[3] if len(key) > 3 else 0
        fdata = report.get_frame_data(ts, fid, ch, frame_index)
        if fdata is None:
            continue
        records.append((key, f_verdicts, fdata))
        channels.add(ch)

    effective_size = page_size if page_size > 0 else len(records)
    if page_size > 0:
        pages = [records[i:i + page_size]
                 for i in range(0, len(records), page_size)] or [[]]
    else:
        pages = [records]
    search_index = _build_search_index(records, effective_size, report)

    # Compute separate CRC and RC stats. RC is counted by sample: failing
    # frames fold into one verdict, so counting verdicts makes 1800 failing
    # frames one check item.
    crc_total = sum(1 for v in report.verdicts if v.algorithm == "crc")
    crc_pass = sum(1 for v in report.verdicts if v.algorithm == "crc" and v.is_pass)
    rc_pass, rc_total = rc_sample_stats(report)
    check_total = crc_total + rc_total
    check_pass = crc_pass + rc_pass

    dbc_display = ", ".join(report.dbc_paths) if report.dbc_paths else report.dbc_path

    # RC trend charts live once in the shared shell (not per embedded page).
    rc_charts_html = _build_rc_charts(
        report, only_failures=only_failures)
    # DLC gate diagnostics — only shown when the gate actually skipped frames
    dlc_note = (f"DLC 不匹配跳过: {report.dlc_mismatch_skipped} 帧"
                if report.dlc_mismatch_skipped else "")
    stats = {
        "crc_total": crc_total, "crc_pass": crc_pass,
        "crc_rate": format_rate(crc_pass, crc_total),
        "rc_total": rc_total, "rc_pass": rc_pass,
        "rc_rate": format_rate(rc_pass, rc_total),
        "crc_fail": crc_total - crc_pass,
        "rc_fail": rc_total - rc_pass,
        # Same sample-based contract as the web result view and CLI summary.
        "check_total": check_total, "check_pass": check_pass,
        "check_fail": check_total - check_pass,
        "check_rate": format_rate(check_pass, check_total),
        "dlc_note": dlc_note,
        "dlc_note_html": f"<br>{dlc_note}" if dlc_note else "",
    }

    # Build channel filter buttons
    ch_buttons = ""
    if len(channels) > 1:
        ch_buttons = '<span class="sep">|</span>'
        for ch in sorted(channels):
            ch_buttons += (f'<button data-filter="ch{ch}" '
                           f'onclick="showChannel({ch})">CH{ch}</button>')

    embedded_pages = None
    static_sections: list[str] = []
    if len(pages) > 1:
        embedded_pages = []
        for page_records in pages:
            chunk_html = "".join(_render_sections(page_records, report))
            gz = gzip.compress(chunk_html.encode("utf-8"), compresslevel=9)
            embedded_pages.append(base64.b64encode(gz).decode("ascii"))
    else:
        static_sections = _render_sections(pages[0], report)
    nav = (_page_nav(len(pages), len(records), effective_size)
           if len(pages) > 1 else "")
    html = _page_html(report, static_sections, stats, channels, dbc_display,
                      rc_charts_html, ch_buttons, nav, note,
                      page_meta={"page": 1, "total": len(pages)},
                      search_index=search_index,
                      embedded_pages=embedded_pages)
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(html)
    if written_paths is not None:
        written_paths.append(file_path)
    return ""
