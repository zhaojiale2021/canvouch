"""Supported report-output languages shared by config, CLI and report."""

from __future__ import annotations

SUPPORTED_REPORT_LANGUAGES = ("zh", "en")
DEFAULT_REPORT_LANGUAGE = "zh"


def normalize_report_language(value: str | None) -> str:
    """Return a supported report language code (default ``zh``).

    ``None`` and an empty string mean the default.  Case is ignored so
    ``EN`` works from the CLI and config.
    """
    if value is None:
        return DEFAULT_REPORT_LANGUAGE
    if not isinstance(value, str):
        raise ValueError(
            "report language must be one of: "
            + ", ".join(SUPPORTED_REPORT_LANGUAGES))
    cleaned = value.strip().lower()
    if not cleaned:
        return DEFAULT_REPORT_LANGUAGE
    if cleaned not in SUPPORTED_REPORT_LANGUAGES:
        raise ValueError(
            f"unsupported report language {value!r}; expected one of: "
            + ", ".join(SUPPORTED_REPORT_LANGUAGES))
    return cleaned
