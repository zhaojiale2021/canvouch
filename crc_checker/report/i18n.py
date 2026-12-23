"""Localized copy for the self-contained HTML report.

The default report language is Chinese; English is available through
``output.language`` / ``--report-language``.  Everything the report renders —
server-side templates, trend-chart SVG labels and the client-side page script
— comes from this module so the two languages cannot drift apart.
"""

from __future__ import annotations

import json

from crc_checker.core.language import (
    DEFAULT_REPORT_LANGUAGE,
    SUPPORTED_REPORT_LANGUAGES,
    normalize_report_language,
)

__all__ = [
    "DEFAULT_REPORT_LANGUAGE",
    "SUPPORTED_REPORT_LANGUAGES",
    "json_for_script",
    "normalize_report_language",
    "report_js_strings",
    "report_text",
]

_STRINGS: dict[str, dict[str, str]] = {
    "zh": {
        # Shell / masthead
        "html_lang": "zh-CN",
        "report_title": "CanVouch 校验报告",
        "report_subtitle": "CAN 保护校验 · CRC / Rolling Counter / E2E",
        "theme_switch_to_light": "切换到亮色主题",
        "theme_light_label": "亮色",
        "channels_count": "通道数: {count}",
        "generated_at": "生成时间: {time}",
        "banner_fail_label": "检测到失败",
        "banner_fail_detail": "{fail} 项失败 / 共 {total} 项 · 通过率 {rate}",
        "banner_pass_label": "全部校验通过",
        "banner_empty_label": "未执行校验",
        "banner_pass_detail": "{passed}/{total} 项 · {rate}",
        "card_frames": "帧数",
        "card_checks_passed": "校验通过",
        "card_pass_rate": "通过率",
        "card_crc_passed": "CRC 通过",
        "card_crc_rate": "CRC 通过率",
        "card_rc_passed": "RC 通过",
        "card_rc_rate": "RC 通过率",
        "filter_bar_aria": "报告筛选",
        "filter_all": "全部帧",
        "filter_failures": "仅失败",
        "search_label": "搜索 ID / 信号 / 报文名",
        "search_placeholder": "搜索 ID / 信号 / 报文名（跨页）",
        "expand_all": "展开全部",
        "collapse_all": "折叠全部",
        "legend_aria": "十六进制高亮图例",
        "legend_title": "十六进制高亮：",
        "legend_example": "示例",
        "legend_crc_pass_title": "示例：CRC 校验一致的字节",
        "legend_crc_pass_label": "CRC 一致",
        "legend_crc_fail_title": "示例：CRC 校验不一致的字节",
        "legend_crc_fail_label": "CRC 不一致",
        "legend_rc_pass_title": "示例：Rolling Counter 一致的字节",
        "legend_rc_pass_label": "RC 一致",
        "legend_rc_fail_title": "示例：Rolling Counter 异常的字节",
        "legend_rc_fail_label": "RC 异常",
        "loading_page": "正在加载第 {page} 页…",
        # Frame section
        "verdict_pass": "通过",
        "verdict_fail": "失败",
        "table_signal": "信号",
        "table_type": "类型",
        "table_expected": "期望",
        "table_actual": "实际",
        "table_result": "结论",
        "table_detail": "说明",
        # Page navigation
        "nav_detail": ",共 {sections} 段,每页 {size} 段",
        "nav_page": ('第 <span id="pageCurrent">{current}</span>/'
                     '<span id="pageTotal">{total}</span> 页'),
        "nav_first": "首页",
        "nav_prev": "上一页",
        "nav_next": "下一页",
        "nav_last": "末页",
        "nav_jump_label": "跳转",
        "nav_jump_button": "跳转",
        "nav_notice": ("报告共 {total} 页{detail} — "
                       "全部内嵌在这一个 HTML 文件中,翻页只渲染当前页;搜索可跨页"),
        # Coverage table
        "coverage_title": "通道覆盖率",
        "cov_channel": "通道",
        "cov_dbc": "DBC",
        "cov_frames": "帧数",
        "cov_verified_frames": "已校验帧",
        "cov_protected_ids": "受保护 ID",
        "cov_matched_ids": "匹配 ID",
        "cov_match_rate": "匹配率",
        "cov_unverified_ids": "未校验 ID",
        "cov_warn_low_match": ("CH{channel} 仅匹配 {matched}/{protected} "
                               "个受保护 CAN ID {suffix}"),
        "cov_warn_no_protection": ("CH{channel} 有 {frames} 帧但没有受保护信号 "
                                   "{suffix}"),
        "cov_warn_no_frames": ("CH{channel} 的 DBC 定义了 {protected} 个受保护 ID,"
                               "但 trace 中没有该通道的帧 {suffix}"),
        # Report notes
        "note_frame_cap": ("只校验了前 {limit} 帧(帧上限),其余帧未校验 — "
                           "通过率仅代表这部分帧"),
        "note_join": ";",
        "dlc_note": "DLC 不匹配跳过: {count} 帧",
        # Rolling-counter trend charts
        "rc_chart_title": "Rolling Counter 趋势",
        "rc_chart_hint": ("阶梯线：按帧跳变 · 异常按帧标红 · "
                          "横轴为实际时间戳"),
        "rc_chart_toggle_show": "查看趋势图",
        "rc_chart_toggle_hide": "隐藏趋势图",
        "rc_clean_toggle_show": "显示无异常信号 ({count})",
        "rc_clean_toggle_hide": "隐藏无异常信号 ({count})",
        "rc_error_zero_html": '<span class="ok">错误: 0</span>',
        "rc_error_some_html": ('错误: <span class="err">{errors}</span> 帧 · '
                               '<span class="err">{episodes}</span> 段'),
        "rc_samples": "· 采样: {samples}",
        "rc_chart_note": ("t = {start:.6f}s ~ {end:.6f}s · 跨度 {span:.6f}s · "
                          "横轴为实际时间戳 · 阶梯线保持至下一帧 · "
                          "圆点 = 每帧采样 · 红色 = 异常帧 · 虚线 = 无帧间隔"),
        "rc_gap_title": "无帧间隔 {delta:.3f}s",
        "rc_error_category_fallback": "异常",
        # Client-side page script (embedded as REPORT_I18N)
        "js_decompress_unsupported": (
            "当前浏览器不支持 DecompressionStream，请使用新版 Chrome / Edge 打开"),
        "js_loading_page": "正在加载第 {page} 页…",
        "js_decompress_failed": "本页数据解压失败: ",
        "js_search_head_match": ("跨页搜索“{query}”：当前页 {shown} 帧，"
                                 "全部 {pages} 页共匹配 {messages} 种报文 / "
                                 "{frames} 帧"),
        "js_search_head_none": "跨页搜索“{query}”：当前页 {shown} 帧，全部页无匹配",
        "js_search_hit_count": " · {count} 帧",
        "js_page_link_title": "第 {page} 页",
        "js_more_pages": "… 共 {pages} 页",
        "js_more_hits": "还有 {count} 种报文未列出，请缩小关键词",
        "js_show_trends": "查看趋势图",
        "js_hide_trends": "隐藏趋势图",
        "js_show_clean": "显示无异常信号",
        "js_hide_clean": "隐藏无异常信号",
        "js_theme_to_light": "切换到亮色主题",
        "js_theme_to_dark": "切换到暗色主题",
        "js_theme_light": "亮色",
        "js_theme_dark": "暗色",
    },
    "en": {
        # Shell / masthead
        "html_lang": "en",
        "report_title": "CanVouch Verification Report",
        "report_subtitle": "CAN protection checks · CRC / Rolling Counter / E2E",
        "theme_switch_to_light": "Switch to light theme",
        "theme_light_label": "Light",
        "channels_count": "Channels: {count}",
        "generated_at": "Generated: {time}",
        "banner_fail_label": "Failures detected",
        "banner_fail_detail": "{fail} failed / {total} checks · pass rate {rate}",
        "banner_pass_label": "All checks passed",
        "banner_empty_label": "No checks executed",
        "banner_pass_detail": "{passed}/{total} checks · {rate}",
        "card_frames": "Frames",
        "card_checks_passed": "Checks passed",
        "card_pass_rate": "Pass rate",
        "card_crc_passed": "CRC passed",
        "card_crc_rate": "CRC pass rate",
        "card_rc_passed": "RC passed",
        "card_rc_rate": "RC pass rate",
        "filter_bar_aria": "Report filters",
        "filter_all": "All frames",
        "filter_failures": "Failures only",
        "search_label": "Search ID / signal / message",
        "search_placeholder": "Search ID / signal / message (all pages)",
        "expand_all": "Expand all",
        "collapse_all": "Collapse all",
        "legend_aria": "Hex highlight legend",
        "legend_title": "Hex highlights:",
        "legend_example": "Example",
        "legend_crc_pass_title": "Example: byte matching the CRC",
        "legend_crc_pass_label": "CRC match",
        "legend_crc_fail_title": "Example: byte failing the CRC",
        "legend_crc_fail_label": "CRC mismatch",
        "legend_rc_pass_title": "Example: byte matching the rolling counter",
        "legend_rc_pass_label": "RC match",
        "legend_rc_fail_title": "Example: byte with a rolling counter error",
        "legend_rc_fail_label": "RC error",
        "loading_page": "Loading page {page}…",
        # Frame section
        "verdict_pass": "PASS",
        "verdict_fail": "FAIL",
        "table_signal": "Signal",
        "table_type": "Type",
        "table_expected": "Expected",
        "table_actual": "Actual",
        "table_result": "Result",
        "table_detail": "Detail",
        # Page navigation
        "nav_detail": ", {sections} sections, {size} per page",
        "nav_page": ('Page <span id="pageCurrent">{current}</span> / '
                     '<span id="pageTotal">{total}</span>'),
        "nav_first": "First",
        "nav_prev": "Previous",
        "nav_next": "Next",
        "nav_last": "Last",
        "nav_jump_label": "Go to",
        "nav_jump_button": "Go",
        "nav_notice": ("Report has {total} pages{detail} — "
                       "all embedded in this single HTML file; only the current "
                       "page is rendered and search spans all pages"),
        # Coverage table
        "coverage_title": "Channel coverage",
        "cov_channel": "Channel",
        "cov_dbc": "DBC",
        "cov_frames": "Frames",
        "cov_verified_frames": "Verified frames",
        "cov_protected_ids": "Protected IDs",
        "cov_matched_ids": "Matched IDs",
        "cov_match_rate": "Match rate",
        "cov_unverified_ids": "Unverified IDs",
        "cov_warn_low_match": ("CH{channel} matched only {matched}/{protected} "
                               "protected CAN IDs {suffix}"),
        "cov_warn_no_protection": ("CH{channel} has {frames} frames but no "
                                   "protected signals {suffix}"),
        "cov_warn_no_frames": ("CH{channel} DBC defines {protected} protected IDs "
                               "but the trace has no frames on this channel "
                               "{suffix}"),
        # Report notes
        "note_frame_cap": ("Only the first {limit} frames were verified (frame "
                           "limit); the pass rate covers these frames only"),
        "note_join": "; ",
        "dlc_note": "Skipped for DLC mismatch: {count} frames",
        # Rolling-counter trend charts
        "rc_chart_title": "Rolling Counter trends",
        "rc_chart_hint": ("Step lines: one step per frame · failed frames marked "
                          "red · x-axis uses actual timestamps"),
        "rc_chart_toggle_show": "Show trends",
        "rc_chart_toggle_hide": "Hide trends",
        "rc_clean_toggle_show": "Show clean signals ({count})",
        "rc_clean_toggle_hide": "Hide clean signals ({count})",
        "rc_error_zero_html": '<span class="ok">Errors: 0</span>',
        "rc_error_some_html": ('Errors: <span class="err">{errors}</span> frames · '
                               '<span class="err">{episodes}</span> episodes'),
        "rc_samples": "· Samples: {samples}",
        "rc_chart_note": ("t = {start:.6f}s ~ {end:.6f}s · span {span:.6f}s · "
                          "x-axis uses actual timestamps · step line holds until "
                          "the next frame · dots = per-frame samples · "
                          "red = failed frames · dashed = missing-frame gap"),
        "rc_gap_title": "No frames for {delta:.3f}s",
        "rc_error_category_fallback": "Error",
        # Client-side page script (embedded as REPORT_I18N)
        "js_decompress_unsupported": (
            "This browser does not support DecompressionStream; open the report "
            "in a newer Chrome / Edge."),
        "js_loading_page": "Loading page {page}…",
        "js_decompress_failed": "Failed to decompress this page: ",
        "js_search_head_match": ("Cross-page search “{query}”: {shown} frames on "
                                 "this page, {messages} messages / {frames} "
                                 "frames matched across {pages} pages"),
        "js_search_head_none": ("Cross-page search “{query}”: {shown} frames on "
                                "this page, no matches across all pages"),
        "js_search_hit_count": " · {count} frames",
        "js_page_link_title": "Page {page}",
        "js_more_pages": "… {pages} pages",
        "js_more_hits": "{count} more messages not listed; refine the search",
        "js_show_trends": "Show trends",
        "js_hide_trends": "Hide trends",
        "js_show_clean": "Show clean signals",
        "js_hide_clean": "Hide clean signals",
        "js_theme_to_light": "Switch to light theme",
        "js_theme_to_dark": "Switch to dark theme",
        "js_theme_light": "Light",
        "js_theme_dark": "Dark",
    },
}


def report_text(language: str | None = "zh") -> dict[str, str]:
    """Return the copy dictionary for a supported report language."""
    return _STRINGS[normalize_report_language(language)]


def report_js_strings(language: str | None = "zh") -> dict[str, str]:
    """Subset embedded in the page script (``window.REPORT_I18N``).

    Only strings referenced by client-side JS are embedded, which also keeps
    page-navigation wording (not used by JS) out of single-page reports.
    """
    return {key: value for key, value in report_text(language).items()
            if key.startswith("js_")}


def json_for_script(value) -> str:
    """Serialize data embedded in a <script> tag without breaking markup."""
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026"))
