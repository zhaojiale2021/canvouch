"""English report copy, language normalization and streaming guardrails."""

from __future__ import annotations

import base64
import gzip
import io
import json
import re
import string
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from crc_checker.core.language import (
    DEFAULT_REPORT_LANGUAGE,
    SUPPORTED_REPORT_LANGUAGES,
    normalize_report_language,
)
from crc_checker.report import html as html_mod
from crc_checker.report.html import (
    _iter_base64_chunks,
    _iter_page_base64,
    _write_html_stream,
    write_html,
)
from crc_checker.report.html_js import report_script
from crc_checker.report.i18n import (
    json_for_script,
    report_js_strings,
    report_text,
)
from crc_checker.verify.models import VerifyReport, VerifyVerdict

CJK_RE = re.compile(r"[　-〿㐀-䶿一-鿿＀-￯]")


_FIXED_NOW = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
_FIXED_DATETIME = SimpleNamespace(now=lambda: _FIXED_NOW)


class _RecordingStream:
    """Text sink that records each write call for streaming assertions."""

    def __init__(self):
        self.parts: list[str] = []

    def write(self, chunk: str):
        """Record one write call."""
        self.parts.append(chunk)

    def getvalue(self) -> str:
        """Return everything written so far."""
        return "".join(self.parts)


def _sample_report() -> VerifyReport:
    """Report exercising coverage, trends, notes and pass/fail verdicts."""
    report = VerifyReport(
        trace_path="sample.blf",
        dbc_path="network.dbc",
        total_frames=3,
        frames_truncated=True,
        frame_limit=3,
        dlc_mismatch_skipped=2,
    )
    report.channel_frames[0] = 3
    report.channel_verified_frames[0] = 3
    report.channel_protected_ids[0] = 2
    report.channel_matched_ids[0] = 1
    report.channel_unverified_ids[0] = {0x321}
    report.channel_dbc[0] = "network.dbc"
    report.coverage_warnings.append({
        "channel": 0, "code": "low_match", "matched": 1, "protected": 2,
    })
    for index in range(3):
        timestamp = float(index + 1)
        passed = index != 1
        report.add_frame_data(timestamp, 0x160, bytes(8))
        report.verdicts.append(VerifyVerdict(
            frame_id=0x160, timestamp=timestamp, algorithm="crc",
            signal_name="Msg_CRC", expected_value=0x12,
            actual_value=0x12 if passed else 0x13, is_pass=passed,
            start_bit=0, length=8, byte_order="big_endian",
            detail="" if passed else "CRC mismatch",
        ))
    report.rc_series[(0x160, 0, "Msg_Counter")] = [
        (1.0, 0, True, ""),
        (2.0, 1, True, ""),
        (3.0, 3, False, "STALE"),
    ]
    report.rc_series_meta[(0x160, 0, "Msg_Counter")] = {
        "length": 4, "max_valid": 14,
    }
    return report


def _embedded_pages(text: str) -> list[str]:
    """Decode every embedded gzip+base64 report page."""
    match = re.search(r"window\.REPORT_PAGES = (\[.*?\]);\n", text, re.S)
    assert match
    return [gzip.decompress(base64.b64decode(chunk)).decode("utf-8")
            for chunk in json.loads(match.group(1))]


class TestLanguageCopy:
    """Chinese and English dictionaries stay structurally in sync."""

    def test_languages_define_the_same_keys(self):
        """Every copy key exists in both languages."""
        assert set(report_text("zh")) == set(report_text("en"))

    def test_placeholders_match_for_every_key(self):
        """Format placeholders must match so templates cannot lose values."""
        formatter = string.Formatter()

        def fields(template):
            return {name for _, name, _, _ in formatter.parse(template) if name}

        zh, en = report_text("zh"), report_text("en")
        for key in zh:
            assert fields(zh[key]) == fields(en[key]), key

    def test_english_copy_has_no_cjk(self):
        """The English report must not leak Chinese UI copy."""
        for key, value in report_text("en").items():
            assert not CJK_RE.search(value), key

    def test_js_strings_are_a_js_only_subset(self):
        """Only js_* strings are embedded (keeps clean reports free of 段)."""
        for language in SUPPORTED_REPORT_LANGUAGES:
            js_keys = set(report_js_strings(language))
            assert js_keys and all(key.startswith("js_") for key in js_keys)
        zh_js = report_js_strings("zh")
        assert all("段" not in value for value in zh_js.values())

    def test_json_for_script_escapes_markup(self):
        """Embedded JSON cannot close a script tag but decodes unchanged."""
        encoded = json_for_script({"html": "</script>&"})
        assert "<" not in encoded and ">" not in encoded and "&" not in encoded
        assert json.loads(encoded) == {"html": "</script>&"}

    def test_report_script_localizes_client_strings(self):
        """The page script embeds the selected language dictionary."""
        english = report_script("en")
        assert "var REPORT_I18N = {" in english
        assert "Cross-page search" in english
        assert not CJK_RE.search(english)
        assert "跨页搜索" in report_script("zh")


class TestNormalizeReportLanguage:
    """Supported codes, defaults and errors are shared by every entry point."""

    @pytest.mark.parametrize("value,expected", [
        (None, DEFAULT_REPORT_LANGUAGE),
        ("", "zh"),
        ("   ", "zh"),
        ("zh", "zh"),
        ("EN", "en"),
        (" En ", "en"),
    ])
    def test_supported_values(self, value, expected):
        """Case, surrounding whitespace and blanks are normalized."""
        assert normalize_report_language(value) == expected

    @pytest.mark.parametrize("value", ["fr", "english", 1, ["en"]])
    def test_rejects_unknown_or_wrong_typed_values(self, value):
        """Unsupported values fail instead of silently falling back."""
        with pytest.raises(ValueError):
            normalize_report_language(value)


class TestEnglishReport:
    """The full HTML report, including client script, renders in English."""

    def test_single_page_report_is_english_and_cjk_free(self, tmp_path):
        """Shell, coverage, trends, notes, frames and JS are localized."""
        path = tmp_path / "report.html"
        write_html(_sample_report(), str(path), max_sections=0,
                   language="en")
        text = path.read_text(encoding="utf-8")
        assert '<html lang="en" data-theme="dark">' in text
        assert "CanVouch Verification Report" in text
        assert "Failures detected" in text
        assert "2 failed / 6 checks" in text
        assert "Channel coverage" in text
        assert "CH0 matched only 1/2 protected CAN IDs" in text
        assert "Rolling Counter trends" in text
        assert "Only the first 3 frames were verified" in text
        assert "Skipped for DLC mismatch: 2 frames" in text
        assert ">PASS<" in text and ">FAIL<" in text
        assert ">Expected<" in text
        assert "var REPORT_I18N = {" in text
        assert "Cross-page search" in text
        assert not CJK_RE.search(text)

    def test_multipage_report_navigation_is_english(self, tmp_path):
        """Internal pagination copy and pages follow the requested language."""
        path = tmp_path / "report.html"
        write_html(_sample_report(), str(path), max_sections=1,
                   language="en")
        text = path.read_text(encoding="utf-8")
        assert "Report has 3 pages, 3 sections, 1 per page" in text
        assert ">First<" in text and ">Previous<" in text
        assert ">Next<" in text and ">Last<" in text
        assert "Page <span id=\"pageCurrent\">1</span>" in text
        pages = _embedded_pages(text)
        assert len(pages) == 3
        assert all("class=\"frame-section" in page for page in pages)
        assert not CJK_RE.search(text)
        assert not CJK_RE.search("".join(pages))

    def test_default_chinese_report_is_unchanged(self, tmp_path):
        """Without a language option the report keeps the Chinese copy."""
        path = tmp_path / "report.html"
        write_html(_sample_report(), str(path), max_sections=0)
        text = path.read_text(encoding="utf-8")
        assert '<html lang="zh-CN" data-theme="dark">' in text
        assert "CanVouch 校验报告" in text
        assert "检测到失败" in text
        assert "通道覆盖率" in text
        assert ">通过<" in text and ">失败<" in text
        assert "Rolling Counter 趋势" in text

    def test_invalid_language_fails_before_creating_the_file(self, tmp_path):
        """A bad language is rejected without leaving an empty report."""
        path = tmp_path / "report.html"
        with pytest.raises(ValueError):
            write_html(_sample_report(), str(path), language="fr")
        assert not path.exists()


class TestStreamingGuardrails:
    """Reports stream section-by-section instead of buffering the document."""

    @pytest.mark.parametrize("max_sections,language", [
        (0, "zh"),
        (2, "en"),
    ])
    def test_stream_output_matches_write_html(self, monkeypatch, tmp_path,
                                              max_sections, language):
        """The streamed writer and the file entry point produce one document."""
        monkeypatch.setattr(html_mod, "datetime", _FIXED_DATETIME)
        report = _sample_report()
        stream = _RecordingStream()
        _write_html_stream(report, stream, max_sections=max_sections,
                           language=language)
        path = tmp_path / "report.html"
        written: list[str] = []
        write_html(report, str(path), max_sections=max_sections,
                   written_paths=written, language=language)
        assert written == [str(path)]
        assert stream.getvalue() == path.read_text(encoding="utf-8")

    def test_sections_are_written_one_at_a_time(self):
        """Each frame section is its own write, not part of one giant string."""
        report = VerifyReport(trace_path="t.blf", total_frames=120)
        for index in range(120):
            timestamp = float(index)
            report.add_frame_data(timestamp, 0x160, bytes(8))
            report.verdicts.append(VerifyVerdict(
                frame_id=0x160, timestamp=timestamp, algorithm="crc",
                signal_name="Msg_CRC", expected_value=0,
                actual_value=0, is_pass=True,
            ))
        stream = _RecordingStream()
        _write_html_stream(report, stream, max_sections=0)
        section_writes = [part for part in stream.parts
                          if 'class="frame-section' in part]
        assert len(section_writes) == 120
        assert len(stream.parts) > 120

    def test_multipage_pages_are_written_as_base64_fragments(self):
        """Embedded pages are emitted in pieces yet still decode as gzip."""
        report = _sample_report()
        stream = _RecordingStream()
        _write_html_stream(report, stream, max_sections=1, language="en")
        text = stream.getvalue()
        pages = _embedded_pages(text)
        assert len(pages) == 3
        marker = next(index for index, part in enumerate(stream.parts)
                      if part.startswith("window.REPORT_PAGES = ["))
        end = next(index for index, part in enumerate(stream.parts)
                   if part.startswith("\n];"))
        fragments = [part for part in stream.parts[marker + 1:end]
                     if part not in ('"', ",\n")]
        assert len(fragments) > len(pages)

    @pytest.mark.parametrize("chunks", [
        [b"abc", b"defg", b"h"],
        [b"", b"x" * 1000, b"y" * 7, b"z"],
        [bytes(range(256))] * 3,
    ])
    def test_iter_base64_chunks_matches_one_shot_encoding(self, chunks):
        """Chunk boundaries never change the concatenated base64 output."""
        expected = base64.b64encode(b"".join(chunks)).decode("ascii")
        assert "".join(_iter_base64_chunks(iter(chunks))) == expected

    def test_iter_page_base64_produces_valid_gzip(self):
        """Incremental gzip + base64 output inflates to the section HTML."""
        sections = [
            '<div class="frame-section">first</div>',
            '<div class="frame-section">second — ünïcode</div>',
            '<div class="frame-section">third</div>',
        ]
        encoded = "".join(_iter_page_base64(iter(sections)))
        assert gzip.decompress(base64.b64decode(encoded)).decode("utf-8") == (
            "".join(sections))

    def test_write_html_stream_supports_text_streams(self):
        """The public streaming helper works on plain in-memory streams."""
        stream = io.StringIO()
        _write_html_stream(_sample_report(), stream, max_sections=0)
        text = stream.getvalue()
        assert "CanVouch 校验报告" in text
        assert text.endswith("</body>\n</html>")
