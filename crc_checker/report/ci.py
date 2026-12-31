"""CI-facing report formats and baseline comparison.

JUnit XML (Jenkins/GitLab/Azure), SARIF 2.1.0 (GitHub code scanning) and the
baseline diff all consume verification reports directly, so they cannot drift
from the HTML/JSON renderers about what failed.
"""

# SignalResult and the CLI summary share only folded-sample accounting.
# Their grouping keys and first-failure rules are consumer-specific.
# pylint: disable=duplicate-code

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
import xml.etree.ElementTree as ET

from crc_checker.report.summary import verdict_sample_counts

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
TOOL_NAME = "CanVouch"


@dataclass
class SignalResult:  # pylint: disable=too-many-instance-attributes
    """Aggregated verdicts for one protection algorithm on one signal."""

    trace: str
    frame_id: int
    frame_name: str
    channel: int
    signal_name: str
    algorithm: str
    total: int = 0
    failed: int = 0
    first_failure: str = ""
    first_timestamp: float = 0.0
    e2e_status: str = ""

    @property
    def passed(self) -> bool:
        """True when every observed sample passed."""
        return self.failed == 0

    @property
    def label(self) -> str:
        """Stable display/CI identifier."""
        return f"{self.signal_name} [{self.algorithm}]"

    @property
    def classname(self) -> str:
        """JUnit classname: trace + frame identity."""
        return (f"{self.trace} 0x{self.frame_id:03X} {self.frame_name} "
                f"ch{self.channel}").strip()

    @property
    def key(self) -> tuple:
        """Baseline identity (timestamps and counts are intentionally absent)."""
        return (Path(self.trace).name, self.frame_id, self.channel,
                self.signal_name, self.algorithm)


def signal_results(reports) -> list[SignalResult]:
    """Aggregate every verdict into one row per trace/frame/signal/algorithm."""
    results: dict[tuple, SignalResult] = {}
    for report in reports:
        trace = getattr(report, "trace_path", "") or ""
        for verdict in report.verdicts:
            key = (trace, verdict.frame_id, verdict.channel,
                   verdict.signal_name, verdict.algorithm)
            row = results.get(key)
            if row is None:
                row = SignalResult(
                    trace=trace, frame_id=verdict.frame_id,
                    frame_name=report.get_frame_name(verdict.frame_id,
                                                     verdict.channel),
                    channel=verdict.channel, signal_name=verdict.signal_name,
                    algorithm=verdict.algorithm)
                results[key] = row
            samples, failed_samples = verdict_sample_counts(verdict)
            row.total += samples
            if not failed_samples:
                continue
            row.failed += failed_samples
            if not row.first_failure:
                row.first_failure = verdict.detail or "check failed"
                row.first_timestamp = verdict.timestamp
                row.e2e_status = getattr(verdict, "e2e_status", "")
    return list(results.values())


def build_junit(reports) -> str:
    """Render one JUnit ``testsuites`` document (one suite per trace)."""
    suites = ET.Element("testsuites")
    by_trace: dict[str, list[SignalResult]] = {}
    for row in signal_results(reports):
        by_trace.setdefault(row.trace, []).append(row)
    for trace, rows in by_trace.items():
        failed = sum(1 for row in rows if not row.passed)
        suite = ET.SubElement(suites, "testsuite", {
            "name": Path(trace).name or "trace",
            "tests": str(len(rows)),
            "failures": str(failed),
            "errors": "0",
            "skipped": "0",
        })
        for row in rows:
            case = ET.SubElement(suite, "testcase", {
                "classname": row.classname,
                "name": row.label,
            })
            if row.passed:
                continue
            message = (f"{row.failed}/{row.total} sample(s) failed"
                       + (f"; first at t={row.first_timestamp:.6f}: "
                          f"{row.first_failure}" if row.first_failure else ""))
            failure = ET.SubElement(case, "failure", {
                "message": message, "type": row.e2e_status or "VerificationError"})
            failure.text = row.first_failure
    return ET.tostring(suites, encoding="unicode") + "\n"


def build_sarif(reports) -> dict:
    """Render a SARIF 2.1.0 document for GitHub code scanning."""
    rows = [row for row in signal_results(reports) if not row.passed]
    rules: dict[str, dict] = {}
    results = []
    for row in rows:
        rule_id = f"canvouch/{row.algorithm}"
        rules.setdefault(rule_id, {
            "id": rule_id,
            "name": row.algorithm,
            "shortDescription": {"text": f"{row.algorithm} verification"},
            "helpUri": "https://github.com/zhaojiale2021/canvouch",
        })
        message = (f"{row.failed}/{row.total} checks failed for "
                   f"{row.signal_name} on 0x{row.frame_id:03X} "
                   f"({row.frame_name or 'unknown'}, channel {row.channel})")
        if row.first_failure:
            message += f": {row.first_failure}"
        results.append({
            "ruleId": rule_id,
            "level": "error",
            "message": {"text": message},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": Path(row.trace).name or "trace"},
                    "region": {"startLine": 1},
                }
            }],
            "properties": {
                "frame_id": f"0x{row.frame_id:03X}",
                "frame_name": row.frame_name,
                "channel": row.channel,
                "signal": row.signal_name,
                "e2e_status": row.e2e_status,
            },
        })
    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": TOOL_NAME,
                "informationUri": "https://github.com/zhaojiale2021/canvouch",
                "rules": list(rules.values()),
            }},
            "results": results,
        }],
    }


@dataclass
class BaselineDiff:
    """New, fixed, unchanged and unobservable baseline failures."""

    new: set[tuple] = field(default_factory=set)
    fixed: set[tuple] = field(default_factory=set)
    unchanged: set[tuple] = field(default_factory=set)
    unobserved: set[tuple] = field(default_factory=set)

    @property
    def has_new(self) -> bool:
        """True when the current run introduced at least one failure."""
        return bool(self.new)

    def describe(self) -> str:
        """One-line human summary for the CLI."""
        return (f"Baseline: {len(self.new)} new failure(s), "
                f"{len(self.fixed)} fixed, {len(self.unchanged)} unchanged, "
                f"{len(self.unobserved)} unobserved")


def failing_keys(document: dict) -> set[tuple]:
    """Stable identities of every failing signal in a JSON run document.

    Accepts both run-document shapes: the CLI serializer's ``verdicts`` list
    and the web result's ``failures`` rows.
    """
    keys = set()
    for report in document.get("reports", []):
        trace = Path(str(report.get("trace")
                         or report.get("trace_path") or "")).name
        verdicts = report.get("verdicts")
        if verdicts is None:
            for row in report.get("failures", []):
                keys.add((trace, row.get("frame_id"), row.get("channel"),
                          row.get("signal"), row.get("algorithm")))
            continue
        for verdict in verdicts:
            if verdict.get("passed"):
                continue
            keys.add((trace, verdict.get("frame_id"), verdict.get("channel"),
                      verdict.get("signal_name"), verdict.get("algorithm")))
    return keys


def compare_baseline(current: dict, baseline: dict) -> BaselineDiff:
    """Only call a failure fixed when a complete current run observed it passing."""
    current_keys = failing_keys(current)
    baseline_keys = failing_keys(baseline)
    passed = set()
    incomplete_traces = set()
    for report in current.get("reports", []):
        trace = Path(str(report.get("trace") or report.get("trace_path") or "")).name
        summary = report.get("summary", {})
        if (summary.get("frames_truncated", False)
                or summary.get("dlc_mismatch_skipped", 0)):
            incomplete_traces.add(trace)
        for verdict in report.get("verdicts", []):
            if verdict.get("passed") is True:
                passed.add((trace, verdict.get("frame_id"), verdict.get("channel"),
                            verdict.get("signal_name"), verdict.get("algorithm")))
    candidates = baseline_keys - current_keys
    fixed = {key for key in candidates
             if key in passed and key[0] not in incomplete_traces}
    return BaselineDiff(new=current_keys - baseline_keys,
                        fixed=fixed, unchanged=current_keys & baseline_keys,
                        unobserved=candidates - fixed)


CI_ARTIFACTS = {"junit": "junit.xml", "sarif": "results.sarif"}


def write_ci_artifacts(reports, directory: Path) -> list[str]:
    """Write JUnit/SARIF into ``directory``; returns the kinds written.

    Best effort: a failed write only omits that artifact.
    """
    contents = {"junit": lambda: build_junit(reports),
                "sarif": lambda: json.dumps(build_sarif(reports),
                                            ensure_ascii=False, indent=2)}
    written = []
    for kind, name in CI_ARTIFACTS.items():
        target = directory / name
        try:
            target.write_text(contents[kind](), encoding="utf-8")
        except OSError:
            target.unlink(missing_ok=True)
            continue
        written.append(kind)
    return written
