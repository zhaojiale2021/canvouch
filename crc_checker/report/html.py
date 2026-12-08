"""HTML report generator — segment hex view with inline CRC/RC highlighting."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from html import escape
from pathlib import Path

from crc_checker.bit_utils import _canmatrix_to_physical_msb
from crc_checker.report.trends import (
    RC_X0,
    RC_X1,
    RC_Y0,
    RC_Y1,
    _build_rc_charts,
    _channel_number,
    format_rate,
    rc_sample_stats,
)
from crc_checker.verify.models import VerifyReport, VerifyVerdict

CSS = """
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
         margin: 20px; background: #1a1a2e; color: #e0e0e0; }
  .container { max-width: 1600px; margin: 0 auto; }
  h1 { color: #e0e0e0; margin-bottom: 16px; font-size: 22px; }
  .info-bar { background: #16213e; border-radius: 8px; padding: 10px 20px;
              margin-bottom: 16px; font-size: 12px; color: #8899aa; }
  .summary-cards { display: flex; gap: 12px; margin-bottom: 20px; flex-wrap: wrap; }
  .coverage { background: #16213e; border-radius: 8px; padding: 14px 18px;
              margin-bottom: 20px; }
  .coverage h2 { font-size: 15px; margin: 0 0 10px; }
  .coverage table { border-collapse: collapse; width: 100%; font-size: 12px; }
  .coverage th, .coverage td { text-align: left; padding: 5px 8px;
                               border-bottom: 1px solid rgba(255,255,255,0.08);
                               overflow-wrap: anywhere; }
  .coverage-warnings { margin-top: 10px; color: #f1c40f; font-size: 12px;
                       display: flex; flex-direction: column; gap: 4px; }
  .card { background: #16213e; border-radius: 8px; padding: 12px 20px;
          min-width: 130px; text-align: center; }
  .card .label { font-size: 11px; color: #8899aa; text-transform: uppercase;
                 letter-spacing: 0.5px; }
  .card .value { font-size: 26px; font-weight: bold; margin-top: 2px; }
  .card.fail .value { color: #e74c3c; }
  .card.pass .value { color: #2ecc71; }
  .verdict-banner { display: flex; align-items: baseline; gap: 14px;
                    padding: 10px 16px; border-radius: 8px; margin-bottom: 16px;
                    font-weight: bold; letter-spacing: .04em; }
  .verdict-banner.pass { background: rgba(46,204,113,0.14); color: #2ecc71;
                         border-left: 4px solid #2ecc71; }
  .verdict-banner.fail { background: rgba(231,76,60,0.16); color: #e74c3c;
                         border-left: 4px solid #e74c3c; }
  .verdict-banner.empty { background: rgba(250,178,25,0.16); color: #fab219;
                          border-left: 4px solid #fab219; }
  .verdict-banner .detail { font-weight: normal; letter-spacing: 0;
                            color: #b8c4d0; font-size: 13px; }

  .frame-section { background: #16213e; border-radius: 8px; margin-bottom: 12px;
                   overflow: hidden; }
  .frame-header { display: flex; align-items: center; padding: 10px 16px;
                  background: #0f3460; cursor: pointer; user-select: none;
                  gap: 16px; }
  .frame-header .id { font-weight: bold; font-size: 15px; font-family: 'SF Mono',
                      'Consolas', monospace; min-width: 80px; }
  .frame-header .name { font-weight: bold; font-size: 15px; color: #e0e0e0;
                     font-family: 'SF Mono', 'Consolas', monospace; margin-left: 2px; }
  .frame-header .ts { color: #8899aa; font-size: 12px; font-family: 'SF Mono',
                      'Consolas', monospace; }
  .frame-header .stats { margin-left: auto; font-size: 12px; display: flex; gap: 8px; }
  .frame-header .stats .ok { color: #2ecc71; }
  .frame-header .stats .err { color: #e74c3c; }
  .frame-header .arrow { transition: transform .2s; font-size: 12px; color: #8899aa; }
  .frame-section.collapsed .frame-body { display: none; }
  .frame-section.collapsed .arrow { transform: rotate(-90deg); }
  .frame-body { padding: 12px 16px; }

  .channel-tag { display: inline-block; padding: 1px 8px; border-radius: 3px;
                 font-size: 11px; font-weight: bold; font-family: 'SF Mono', 'Consolas', monospace; }
  .channel-0 { background: #1a3a5c; color: #4a8ac9; }
  .channel-1 { background: #1a4a3a; color: #4ac98a; }
  .channel-2 { background: #4a3a1a; color: #c99a4a; }
  .channel-3 { background: #3a1a4a; color: #9a4ac9; }
  .dbc-tag { display: inline-block; padding: 1px 6px; border-radius: 3px;
             font-size: 10px; color: #667788; background: #1a1a2e;
             font-family: 'SF Mono', 'Consolas', monospace;
             max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .algo-tag { display: inline-block; padding: 1px 6px; border-radius: 3px;
              font-size: 10px; color: #9a8ad8; background: #241a3a;
              font-family: 'SF Mono', 'Consolas', monospace; }

  .hex-grid { display: flex; flex-direction: column; gap: 2px;
              font-family: 'SF Mono', 'Consolas', 'Courier New', monospace;
              overflow-x: auto; }
  .hex-row { display: flex; align-items: center; gap: 4px; font-size: 13px; }
  .hex-offset { color: #556677; min-width: 45px; text-align: right;
                font-size: 11px; }
  .hex-bytes { display: flex; gap: 2px; }
  .hex-byte { display: inline-block; width: 28px; text-align: center;
              padding: 2px 4px; border-radius: 3px; border: 1px solid transparent;
              position: relative; cursor: default; }
  .hex-byte.crc-pass { border-color: #2ecc71; background: rgba(46,204,113,0.12); }
  .hex-byte.crc-fail { border-color: #e74c3c; background: rgba(231,76,60,0.18);
                       color: #e74c3c; font-weight: bold; }
  .hex-byte.rc-pass { border-bottom: 2px solid #2ecc71; }
  .hex-byte.rc-fail { border-bottom: 2px solid #e74c3c; background: rgba(231,76,60,0.12); }
  .hex-byte.has-crc.rc-pass { border: 1px solid #2ecc71; background: rgba(46,204,113,0.15); }
  .hex-byte.has-crc.rc-fail { border: 1px solid #e74c3c; background: rgba(231,76,60,0.2); }
  .hex-byte .tooltip { visibility: hidden; position: absolute; bottom: 110%;
                       left: 50%; transform: translateX(-50%); background: #333;
                       color: #fff; font-size: 11px; padding: 3px 8px;
                       border-radius: 4px; white-space: nowrap; z-index: 10; }
  .hex-byte:hover .tooltip { visibility: visible; }
  .hex-legend { display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
                margin: 6px 0 14px; color: #8899aa; font-size: 11px; }
  .hex-legend .hex-byte { width: auto; padding: 0 5px; }
  .hex-legend-title { color: #e0e0e0; }

  .segment-label { color: #556677; font-size: 10px; min-width: 85px;
                   text-align: right; margin-right: 4px; }
  .segment-label .did { color: #ffd700; font-weight: bold;
                        background: rgba(255, 215, 0, 0.16);
                        padding: 1px 5px; border-radius: 3px;
                        cursor: default; position: relative;
                        border: 1px solid rgba(255, 215, 0, 0.4); }
  .segment-label .did .tooltip { visibility: hidden; position: absolute;
                                 bottom: 110%; left: 50%;
                                 transform: translateX(-50%);
                                 background: #333; color: #fff; font-size: 11px;
                                 padding: 3px 8px; border-radius: 4px;
                                 white-space: nowrap; z-index: 10; }
  .segment-label .did:hover .tooltip { visibility: visible; }

  .verdict-table { margin-top: 12px; border-top: 1px solid #1a1a2e; padding-top: 8px;
                   overflow-x: auto; }
  .verdict-table table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .verdict-table th { color: #8899aa; text-align: left; padding: 4px 8px;
                      font-weight: normal; border-bottom: 1px solid #1a1a2e; }
  .verdict-table td { padding: 3px 8px; font-family: 'SF Mono', 'Consolas', monospace; }
  .verdict-table .pass td { color: #2ecc71; }
  .verdict-table .fail td { color: #e74c3c; }

  .filter-bar { margin-bottom: 12px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .filter-bar button { padding: 6px 14px; border: 1px solid #0f3460;
                       background: #16213e; color: #e0e0e0; border-radius: 4px;
                       cursor: pointer; font-size: 12px; }
  .filter-bar button.active { background: #0f3460; border-color: #e94560; }
  .filter-bar button:hover { background: #0f3460; }
  .filter-bar input { padding: 6px 12px; border: 1px solid #0f3460;
                      background: #16213e; color: #e0e0e0; border-radius: 4px;
                      font-size: 12px; width: 240px; outline: none; }
  .filter-bar input:focus { border-color: #e94560; }
  .filter-bar input::placeholder { color: #556677; }
  .filter-bar .sep { color: #334455; margin: 0 4px; font-size: 12px; }

  /* RC trend charts */
  .rc-charts { margin-bottom: 20px; }
  .rc-charts-head { display: flex; align-items: center; gap: 14px;
                    margin-bottom: 10px; }
  .rc-charts h2 { font-size: 15px; margin: 0; }
  .rc-toggle { margin-left: auto; padding: 6px 14px; border: 1px solid #0f3460;
               background: #16213e; color: #e0e0e0; border-radius: 4px;
               cursor: pointer; font-size: 12px; }
  .rc-toggle:hover { background: #0f3460; }
  .rc-toggle:focus-visible { outline: 2px solid #3987e5; outline-offset: 1px; }
  .rc-chart-card { background: #16213e; border-radius: 8px; margin-bottom: 10px;
                   overflow: hidden; }
  .rc-chart-header { display: flex; align-items: center; padding: 8px 16px;
                     background: #0f3460; cursor: pointer; user-select: none; gap: 12px; }
  .rc-chart-header .id { font-weight: bold; font-size: 14px; font-family: 'SF Mono',
                         'Consolas', monospace; min-width: 70px; }
  .rc-chart-header .name { font-weight: bold; font-size: 14px; color: #e0e0e0;
                           font-family: 'SF Mono', 'Consolas', monospace; }
  .rc-chart-header .frame-name { font-size: 12px; color: #8899aa;
                                 font-family: 'SF Mono', 'Consolas', monospace; }
  .rc-chart-header .stats { margin-left: auto; font-size: 12px; color: #8899aa; }
  .rc-chart-header .stats .err { color: #e74c3c; font-weight: bold; }
  .rc-chart-header .stats .ok { color: #2ecc71; }
  .rc-chart-header .arrow { transition: transform .2s; font-size: 12px; color: #8899aa; }
  .rc-chart-card.collapsed .rc-chart-body { display: none; }
  .rc-chart-card.collapsed .arrow { transform: rotate(-90deg); }
  .rc-chart-body { position: relative; padding: 10px 12px 4px; }
  .rc-svg { width: 100%; height: auto; display: block; }
  .rc-line { fill: none; stroke: #3987e5; stroke-width: 2;
             stroke-linejoin: round; stroke-linecap: round; }
  .rc-grid { stroke: #22355c; stroke-width: 1; }
  .rc-axis { stroke: #2c3e63; stroke-width: 1; }
  .rc-tick { fill: #8899aa; font-size: 10px; font-family: 'SF Mono', 'Consolas', monospace;
             font-variant-numeric: tabular-nums; }
  .rc-threshold { stroke: #fab219; stroke-width: 1; }
  .rc-thr-label { fill: #8899aa; font-size: 9px;
                  font-family: 'SF Mono', 'Consolas', monospace; }
  .rc-err-dot { fill: #e74c3c; stroke: #16213e; stroke-width: 2; cursor: default; }
  .rc-crosshair { stroke: #8899aa; stroke-width: 1; visibility: hidden; }
  .rc-readout { position: absolute; top: 16px; right: 20px; visibility: hidden;
                font-size: 11px; color: #e0e0e0; background: rgba(15, 52, 96, 0.9);
                padding: 3px 8px; border-radius: 4px; white-space: nowrap;
                max-width: 80%; overflow: hidden; text-overflow: ellipsis;
                font-family: 'SF Mono', 'Consolas', monospace; pointer-events: none; }
  .rc-chart-note { font-size: 10px; color: #667788; padding: 2px 4px 6px;
                   font-family: 'SF Mono', 'Consolas', monospace; }

  /* Split pages */
  .report-note { background: #4a3a1a; border-left: 4px solid #fab219; color: #f0c674;
                 border-radius: 6px; padding: 10px 16px; margin-bottom: 16px; font-size: 13px; }
  .page-nav { background: #16213e; border-radius: 8px; padding: 10px 16px;
              margin-bottom: 20px; font-size: 13px; color: #8899aa; }
  .page-nav a { color: #3987e5; text-decoration: none; margin: 0 2px; }
  .page-nav a:hover { text-decoration: underline; }
  .page-nav .cur { color: #e0e0e0; font-weight: bold; margin: 0 2px; }
  .split-notice { margin-left: 14px; color: #fab219; font-size: 12px; }

  /* Screen-reader-only label for the search box (placeholder is not a label). */
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0;
             margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0);
             white-space: nowrap; border: 0; }
  .filter-bar button:focus-visible, .filter-bar input:focus-visible,
  .frame-header:focus-visible, .rc-chart-header:focus-visible {
    outline: 2px solid #3987e5; outline-offset: 1px;
  }

  /* The report is also a share/print artifact: dark-only wastes ink and
     hides the byte-highlight borders. */
  @media print {
    body { background: #fff; color: #111; margin: 8mm; }
    .container { max-width: none; }
    .info-bar, .card, .frame-section, .rc-chart-card, .page-nav {
      background: #fff; color: #111; border: 1px solid #ccc;
    }
    .frame-header, .rc-chart-header { background: #eee; color: #111; }
    .filter-bar, .rc-readout, .rc-crosshair { display: none !important; }
    .rc-charts-body { display: block !important; }
    .rc-toggle { display: none !important; }
    .frame-section.collapsed .frame-body,
    .rc-chart-card.collapsed .rc-chart-body { display: block; }
    .frame-section { break-inside: avoid; }
    .hex-byte.crc-pass { border-color: #1b7f3b; }
    .hex-byte.crc-fail { border-color: #b3261e; }
  }
"""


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


# pylint: disable=too-many-locals,too-many-branches,too-many-statements
def _build_frame_html(verdicts: list[VerifyVerdict], frame_data: bytes,
                      frame_name: str = "", channel: int = 0,
                      dbc_source: str = "") -> str:
    """Build HTML for one frame: hex dump with highlights + verdict table."""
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

    collapsed = ""
    name_html = (f'<span class="name">({escape(frame_name)})</span>'
                 if frame_name else "")

    return f"""
    <div class="frame-section{collapsed}" data-channel="{channel}">
      <div class="frame-header" role="button" tabindex="0" aria-expanded="true"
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
      <div class="frame-body">
        <div class="hex-grid">{''.join(hex_rows)}</div>
        <div class="verdict-table">
          <table>
            <tr><th scope="col">信号</th><th scope="col">类型</th><th scope="col">期望</th><th scope="col">实际</th><th scope="col">结论</th><th scope="col">说明</th></tr>
            {verdict_rows}
          </table>
        </div>
      </div>
    </div>"""


# Frame-section cap per single file — beyond it the report splits into
# several complete pages (report.html + report_p2.html…), each with at most
# SPLIT_MAX_SECTIONS sections so a browser can load it; pages cross-link.
SPLIT_MAX_SECTIONS = 20000

# Frame-section cap for one report (all split parts combined) — a per-frame
# hex dump is ~1KB/section, so an unlimited big trace (hundreds of thousands
# of frames) would write a report of several hundred MB: beyond the limit the
# report first downgrades to failures-only, then truncates, saying so at the
# top. 0 = unlimited (also see config.output.max_report_sections).
REPORT_FULL_MAX_SECTIONS = 30000

def _split_part_path(file_path: str, page_no: int) -> str:
    """report.html → report_p2.html (same directory; pages cross-link)."""
    path = Path(file_path)
    return str(path.with_name(f"{path.stem}_p{page_no}{path.suffix}"))


def _split_nav(page_no: int, total: int, file_path: str) -> str:
    """Split-page nav bar (first page: notice + next; others: prev/next)."""
    path = Path(file_path)
    stem = path.stem

    def part_name(n: int) -> str:
        # Part files keep the configured suffix (``report.htm`` → ``report_p2.htm``);
        # linking to ``.html`` regardless produced dead prev/next links.
        return path.name if n == 1 else f"{stem}_p{n}{path.suffix}"

    links = [f"第 {page_no}/{total} 页"]
    if page_no > 1:
        links.append(f'<a class="page-link" href="{escape(part_name(page_no - 1))}">上一页</a>')
    if page_no < total:
        links.append(f'<a class="page-link" href="{escape(part_name(page_no + 1))}">下一页</a>')
    notice = ('<span class="split-notice">报告帧数超过单文件上限,'
              '已按帧段拆分 — 使用顶部链接在分页间跳转</span>'
              if page_no == 1 else "")
    return f'<div class="page-nav">{" · ".join(links)}{notice}</div>'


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
            f"<td>{len(unverified)}{(': ' + escape(ids)) if ids else ''}</td>"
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
  <table>
    <thead><tr><th>通道</th><th>DBC</th><th>帧数</th><th>已校验帧</th>
      <th>受保护 ID</th><th>匹配 ID</th><th>匹配率</th><th>未校验 ID</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
  {warning_html}
</div>"""


def _page_html(report: VerifyReport, sections: list[str], stats: dict,
               channels: set[int], dbc_display: str, charts_html: str,
               ch_buttons: str, nav: str, note: str = "") -> str:
    """One report page: shared chrome (summary/filter/JS) + its slice of frames."""
    note_html = (f'<div class="report-note">{escape(note)}</div>' if note else "")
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
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>CanVouch 校验报告</title>
<style>
{CSS}
</style>
</head>
<body>
<div class="container">
<h1>CanVouch 校验报告</h1>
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
  <input id="searchInput" type="search" placeholder="搜索 ID / 信号 / 报文名"
         aria-label="搜索 ID / 信号 / 报文名" oninput="searchFrames()">
  <span class="sep">|</span>
  <button onclick="expandAll()">展开全部</button>
  <button onclick="collapseAll()">折叠全部</button>
</div>

<div class="hex-legend" aria-label="十六进制高亮图例">
  <span class="hex-legend-title">十六进制高亮：</span>
  <span class="hex-byte crc-pass" title="示例：CRC 校验一致的字节">示例</span> CRC 一致
  <span class="hex-byte crc-fail" title="示例：CRC 校验不一致的字节">示例</span> CRC 不一致
  <span class="hex-byte rc-pass" title="示例：Rolling Counter 一致的字节">示例</span> RC 一致
  <span class="hex-byte rc-fail" title="示例：Rolling Counter 异常的字节">示例</span> RC 异常
</div>

{''.join(sections)}

</div>
<script>
function showAll() {{
  document.querySelectorAll('.frame-section').forEach(el => el.style.display = '');
  updateBtns('all');
}}
function showErrors() {{
  document.querySelectorAll('.frame-section').forEach(el => {{
    el.style.display = el.querySelector('.fail') ? '' : 'none';
  }});
  updateBtns('errors');
}}
function showChannel(ch) {{
  document.querySelectorAll('.frame-section').forEach(el => {{
    el.style.display = el.dataset.channel == ch ? '' : 'none';
  }});
  updateBtns('ch'+ch);
}}
function searchFrames() {{
  const q = document.getElementById('searchInput').value.trim().toLowerCase();
  document.querySelectorAll('.frame-section').forEach(el => {{
    if (!q) {{ el.style.display = ''; return; }}
    const id = (el.querySelector('.id')?.textContent || '').toLowerCase();
    const name = (el.querySelector('.name')?.textContent || '').toLowerCase();
    const dbc = (el.querySelector('.dbc-tag')?.textContent || '').toLowerCase();
    const sigs = Array.from(el.querySelectorAll('.verdict-table td:first-child'))
                      .map(td => td.textContent.toLowerCase()).join(' ');
    const hit = id.includes(q) || name.includes(q) || dbc.includes(q) || sigs.includes(q);
    el.style.display = hit ? '' : 'none';
  }});
  updateBtns('search');
}}
function expandAll() {{
  document.querySelectorAll('.frame-section').forEach(el => el.classList.remove('collapsed'));
}}
function collapseAll() {{
  document.querySelectorAll('.frame-section').forEach(el => el.classList.add('collapsed'));
}}
function toggleFrame(header) {{
  const section = header.parentElement;
  section.classList.toggle('collapsed');
  header.setAttribute('aria-expanded', String(!section.classList.contains('collapsed')));
}}
function activateOnKey(evt) {{
  if (evt.key === 'Enter' || evt.key === ' ') {{
    evt.preventDefault();
    evt.currentTarget.click();
  }}
}}
function toggleRcCharts() {{
  const body = document.getElementById('rcChartsBody');
  const btn = document.getElementById('rcChartsToggle');
  if (!body || !btn) return;
  const hidden = body.style.display === 'none';
  body.style.display = hidden ? '' : 'none';
  btn.textContent = hidden ? '隐藏趋势图' : '查看趋势图';
  btn.setAttribute('aria-pressed', String(!hidden));
}}
function updateBtns(activeId) {{
  document.querySelectorAll('.filter-bar button').forEach(b => {{
    if (!b.dataset.filter) return;
    const active = b.dataset.filter === activeId;
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
  }});
}}
const RC_X0 = {RC_X0}, RC_X1 = {RC_X1}, RC_Y0 = {RC_Y0}, RC_Y1 = {RC_Y1};
function rcData(svg) {{
  // Build once per chart on first hover — iterating SVGPointList and
  // querying dots on every pointermove is what makes hovering janky.
  if (svg._rcData) return svg._rcData;
  const poly = svg.querySelector('.rc-line');
  const pts = [];
  if (poly) {{
    for (let i = 0; i < poly.points.length; i++) {{
      pts.push(poly.points[i].x, poly.points[i].y);
    }}
  }}
  const dots = [];
  svg.querySelectorAll('.rc-err-dot').forEach(c => {{
    dots.push({{ x: +c.getAttribute('cx'), y: +c.getAttribute('cy'),
                cat: c.dataset.cat || '' }});
  }});
  svg._rcData = {{ pts, dots, out: svg.parentElement.querySelector('.rc-readout'),
                  cross: svg.querySelector('.rc-crosshair'),
                  t0: +svg.dataset.t0, span: +svg.dataset.tspan,
                  vmax: +svg.dataset.vmax, sig: svg.dataset.sig || '' }};
  return svg._rcData;
}}
function rcNearestIdx(pts, x) {{
  // Points are x-sorted: binary search over the flat [x0,y0,x1,y1,...] array
  let lo = 0, hi = pts.length / 2 - 1;
  while (lo < hi) {{
    const mid = (lo + hi) >> 1;
    if (pts[mid * 2] < x) lo = mid + 1; else hi = mid;
  }}
  if (lo > 0 && Math.abs(pts[(lo - 1) * 2] - x) < Math.abs(pts[lo * 2] - x)) lo -= 1;
  return lo;
}}
function rcChartHover(svg, evt) {{
  const d = rcData(svg);
  if (!d.pts.length) return;
  const rect = svg.getBoundingClientRect();
  if (!rect.width) return;
  const vx = (evt.clientX - rect.left) * (1000 / rect.width);
  const p = rcNearestIdx(d.pts, vx);
  const px = d.pts[p * 2], py = d.pts[p * 2 + 1];
  const t = d.t0 + (px - RC_X0) / (RC_X1 - RC_X0) * d.span;
  const v = Math.round(d.vmax * (RC_Y0 - py) / (RC_Y0 - RC_Y1));
  let cat = '', ed = 8;
  for (const c of d.dots) {{
    const dist = Math.hypot(c.x - px, c.y - py);
    if (dist < ed) {{ ed = dist; cat = c.cat; }}
  }}
  if (d.out) {{
    d.out.textContent = d.sig + ' · t=' + t.toFixed(4) + 's · value=' + v +
                        (cat ? ' · ' + cat : '');
    d.out.style.visibility = 'visible';
  }}
  if (d.cross) {{
    d.cross.setAttribute('x1', px);
    d.cross.setAttribute('x2', px);
    d.cross.style.visibility = 'visible';
  }}
}}
function rcChartLeave(svg) {{
  const d = svg._rcData;
  if (d) {{
    if (d.out) d.out.style.visibility = 'hidden';
    if (d.cross) d.cross.style.visibility = 'hidden';
  }}
}}
document.querySelectorAll('.rc-svg').forEach(svg => {{
  let raf = 0;
  svg.addEventListener('pointermove', evt => {{
    if (raf) return;
    raf = requestAnimationFrame(() => {{ raf = 0; rcChartHover(svg, evt); }});
  }});
  svg.addEventListener('pointerleave', () => {{
    if (raf) {{ cancelAnimationFrame(raf); raf = 0; }}
    rcChartLeave(svg);
  }});
}});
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


def write_html(report: VerifyReport, file_path: str, only_failures: bool = False,
               max_sections: int | None = None,
               written_paths: list[str] | None = None) -> str:
    """Write verification results to self-contained HTML file(s) with hex-dump view.

    Features:
    - Channel display and per-channel filtering
    - DBC source tag for each frame
    - Full payload hex dump with CRC/RC highlighting
    - Hover tooltips, collapsible sections, filter buttons

    Beyond ``SPLIT_MAX_SECTIONS`` frame sections the report splits into
    several complete pages: the main file (with RC trend charts and the split
    notice) plus ``<stem>_p2.html``…, cross-linked relatively (CLI writes them
    side by side; the web maps /api/runs/<id>/<filename> onto the cached
    parts).

    ``max_sections`` caps the frame sections of ONE report (``None`` →
    ``REPORT_FULL_MAX_SECTIONS``, 0 = unlimited). A per-frame hex dump is
    ~1KB/section, so an unlimited big trace yields several hundred MB: beyond
    the limit the report first downgrades to failures-only, and only beyond
    that truncates to the first N sections — both are announced at the top of
    the report, never silently dropped.

    ``only_failures`` / the failures-only downgrade keep the whole frame: its
    passing CRC/RC verdicts and byte highlights stay visible, so a wrong CRC
    next to a healthy counter is distinguishable from missing protection data.

    Args:
        written_paths: Optional list; every written page path is appended (the
            split parts included) so the CLI can announce them.

    Returns:
        Notice for the caller (empty string = no report-section downgrade or
        truncation). The frame-cap notice is written into the HTML only:
        callers already surface ``report.frames_truncated`` themselves, so
        returning it too produced two identical warning boxes in the web UI.
    """

    limit = REPORT_FULL_MAX_SECTIONS if max_sections is None else max_sections
    notes: list[str] = []
    caller_notes: list[str] = []
    if report.frames_truncated:
        notes.append(
            f"只校验了前 {report.frame_limit} 帧(帧上限),"
            "其余帧未校验 — 通过率仅代表这部分帧")

    # "Only failures" filters FRAMES, not verdicts inside a frame: a failing
    # frame keeps its passing CRC/RC verdicts too, otherwise the reader cannot
    # tell a wrong CRC with a healthy counter from missing protection data.
    all_grouped = _group_verdicts(report.verdicts)
    failed_keys = {(v.timestamp, v.frame_id, getattr(v, "channel", 0),
                    getattr(v, "frame_index", 0))
                   for v in report.failed}

    def _failing_frames() -> dict[tuple[float, int, int], list]:
        return {key: verdicts for key, verdicts in all_grouped.items()
                if key in failed_keys}

    grouped = _failing_frames() if only_failures else all_grouped
    effective_only_failures = only_failures
    if limit and not only_failures and len(grouped) > limit and report.failed:
        # A full per-frame report of a big trace would be hundreds of MB;
        # the failures-only view is what there is to see.
        message = (f"帧段 {len(grouped)} 超过单份报告上限 {limit},"
                   "已自动改为只保留失败帧(完整逐帧视图请分段校验或调大 "
                   "output.max_report_sections)")
        notes.append(message)
        caller_notes.append(message)
        grouped = _failing_frames()
        effective_only_failures = True

    truncated = bool(limit) and len(grouped) > limit
    if truncated:
        kept = sorted(grouped.items(), key=lambda x: (x[0][1], x[0][0]))[:limit]
        grouped = dict(kept)
        message = (f"帧段仍超过上限,已截断为前 {limit} 段"
                   "(完整数据请减小帧上限或分批校验)")
        notes.append(message)
        caller_notes.append(message)
    note = ";".join(notes)

    # Collect unique channels
    channels: set[int] = set()

    # Build frame HTML sections
    frame_sections = []
    for key, f_verdicts in sorted(
            grouped.items(), key=lambda x: (x[0][1], x[0][0], x[0][2],
                                            x[0][3] if len(x[0]) > 3 else 0)):
        ts, fid, ch = key[0], key[1], key[2]
        frame_index = key[3] if len(key) > 3 else 0
        fdata = report.get_frame_data(ts, fid, ch, frame_index)
        if fdata is None:
            continue
        channels.add(ch)

        fname = report.get_frame_name(fid, ch)
        dbc_src = report.get_frame_dbc_source(fid, ch)
        section_html = _build_frame_html(
            f_verdicts, fdata, fname, channel=ch, dbc_source=dbc_src
        )
        frame_sections.append(section_html)

    # Compute separate CRC and RC stats. RC is counted by sample: failing
    # frames fold into one verdict, so counting verdicts makes 1800 failing
    # frames one check item.
    crc_total = sum(1 for v in report.verdicts if v.algorithm == "crc")
    crc_pass = sum(1 for v in report.verdicts if v.algorithm == "crc" and v.is_pass)
    rc_pass, rc_total = rc_sample_stats(report)
    check_total = crc_total + rc_total
    check_pass = crc_pass + rc_pass

    dbc_display = ", ".join(report.dbc_paths) if report.dbc_paths else report.dbc_path

    # RC trends only live on the main file (part 1) — parts stay lean.
    rc_charts_html = _build_rc_charts(
        report, only_failures=effective_only_failures)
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

    pages = [frame_sections[i:i + SPLIT_MAX_SECTIONS]
             for i in range(0, len(frame_sections), SPLIT_MAX_SECTIONS)] or [[]]
    for page_no, page in enumerate(pages, start=1):
        path = file_path if page_no == 1 else _split_part_path(file_path, page_no)
        nav = _split_nav(page_no, len(pages), file_path) if len(pages) > 1 else ""
        html = _page_html(report, page, stats, channels, dbc_display,
                          rc_charts_html if page_no == 1 else "", ch_buttons,
                          nav, note)
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        if written_paths is not None:
            written_paths.append(path)
    return ";".join(caller_notes)
