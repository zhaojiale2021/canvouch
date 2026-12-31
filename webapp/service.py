"""Run a project config against an uploaded trace and serialise the outcome.

The heavy lifting lives in :mod:`crc_checker.verify.runner` (the same code path
the CLI uses); this module only bridges it to the web: temp files, JSON shapes
and a small cache of finished runs so the HTML report stays downloadable.
"""

from __future__ import annotations

import json
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from crc_checker.config import DEFAULT_MAX_FRAMES, RunConfig, load_config
from crc_checker.core.language import normalize_report_language
from crc_checker.report.ci import CI_ARTIFACTS, failing_keys, write_ci_artifacts
from crc_checker.report.gates import exit_failures
from crc_checker.report.html import write_html
from crc_checker.report.serializer import coverage_to_dict
from crc_checker.report.trends import (count_rc_episodes, crc_sample_stats,
                                       rc_drawn_series, rc_sample_stats,
                                       rc_trend_geometry)
from crc_checker.verify.cancellation import CancellationToken
from crc_checker.verify.models import VerifyReport, VerifyVerdict
from crc_checker.verify.runner import RunnerError, run_config
from webapp.catalog import Project

MAX_RUNS = 20                  # finished runs kept on disk (LRU)
MAX_FAILURE_ROWS = 2000        # failure rows serialised per trace
MAX_FRAME_ROWS = 500           # frames serialised per trace
MAX_SIGNAL_ROWS = 50           # distinct signals serialised per frame
MAX_RC_TRENDS = 60             # RC trend signals serialised per trace


class RunError(RuntimeError):
    """User-facing verification failure (bad config, unreadable trace, ...)."""


JOB_STATUSES = frozenset({"queued", "running", "succeeded", "failed", "cancelled"})
MAX_JOBS = 100
JOB_RESULT_TTL_SECONDS = 3600
MAX_JOB_RESULT_BYTES = 8 * 1024 * 1024


@dataclass
class VerificationJob:  # pylint: disable=too-many-instance-attributes
    """Thread-safe-registry record for one asynchronous verification."""

    job_id: str
    token: CancellationToken = field(default_factory=CancellationToken)
    status: str = "queued"
    processed_frames: int = 0
    error: str | None = None
    result: dict | None = None
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None

    def to_dict(self) -> dict:
        """JSON state exposed by the jobs API."""
        return {
            "job_id": self.job_id,
            "status": self.status,
            "processed_frames": self.processed_frames,
            "error": self.error,
            "result": self.result,
        }


def _serialized_size(value) -> int:
    """Best-effort byte size of a JSON-serialisable value (0 if it is not)."""
    try:
        return len(json.dumps(value, ensure_ascii=False,
                              default=str).encode("utf-8"))
    except (TypeError, ValueError):
        return 0


def _bounded_result(result: dict) -> dict:
    """Keep one JSON result under MAX_JOB_RESULT_BYTES.

    Heavy lists are capped first and dropped entirely as a last resort.
    """
    if _serialized_size(result) <= MAX_JOB_RESULT_BYTES:
        return result

    trimmed = dict(result)
    reports = []
    for original in result.get("reports", []) or []:
        report = dict(original)
        for key, cap in (("failures", 200), ("frames", 100)):
            values = report.get(key)
            if isinstance(values, list) and len(values) > cap:
                report[key] = values[:cap]
                report[f"{key}_truncated"] = True
        # Per-frame failure copies can exceed the budget on their own — cap them.
        frames = report.get("frames")
        if isinstance(frames, list):
            report["frames"] = [
                {**frame, "failures": frame["failures"][:20]}
                if isinstance(frame, dict) and isinstance(frame.get("failures"), list)
                and len(frame["failures"]) > 20 else frame
                for frame in frames
            ]
        trends = report.get("rc_trends")
        if isinstance(trends, list) and len(trends) > 10:
            report["rc_trends"] = trends[:10]
            report["rc_trends_truncated"] = True
        reports.append(report)
    trimmed["reports"] = reports
    trimmed["result_truncated"] = True
    if _serialized_size(trimmed) <= MAX_JOB_RESULT_BYTES:
        return trimmed

    # Keep result-view keys as empty lists so clients never see missing keys.
    trimmed["reports"] = [
        {**{key: value for key, value in report.items()
            if key not in {"signals", "failures", "frames", "rc_trends"}},
         "failures": [], "frames": [], "rc_trends": [],
         "failures_truncated": True, "frames_truncated": True,
         "rc_trends_truncated": True}
        for report in reports
    ]
    return trimmed


class JobRegistry:
    """Bounded, per-app job state with atomic transitions and snapshots."""

    def __init__(self, max_jobs: int = MAX_JOBS):
        self.max_jobs = max_jobs
        self._jobs: dict[str, VerificationJob] = {}
        self._lock = threading.Lock()

    def _prune_locked(self, now: float) -> None:
        """Drop terminal jobs past their TTL; caller must hold ``self._lock``."""
        for job in list(self._jobs.values()):
            if (job.finished_at is not None
                    and job.status in {"succeeded", "failed", "cancelled"}
                    and now - job.finished_at > JOB_RESULT_TTL_SECONDS):
                self._jobs.pop(job.job_id, None)

    def create(self, job_id: str | None = None) -> VerificationJob | None:
        """Create a queued job, evicting old terminal entries when full."""
        with self._lock:
            now = time.monotonic()
            self._prune_locked(now)
            if len(self._jobs) >= self.max_jobs:
                terminal = sorted(
                    (job for job in self._jobs.values()
                     if job.status in {"succeeded", "failed", "cancelled"}),
                    key=lambda job: job.created_at)
                for job in terminal:
                    self._jobs.pop(job.job_id, None)
                    if len(self._jobs) < self.max_jobs:
                        break
            if len(self._jobs) >= self.max_jobs:
                return None
            identifier = job_id or secrets.token_urlsafe(9)
            if identifier in self._jobs:
                return None
            job = VerificationJob(identifier)
            self._jobs[identifier] = job
            return job

    def job_ids(self) -> list[str]:
        """Return a stable list of retained job identifiers."""
        with self._lock:
            return list(self._jobs)

    def get(self, job_id: str) -> dict | None:
        """Return a consistent state snapshot or ``None`` for an unknown job."""
        with self._lock:
            self._prune_locked(time.monotonic())
            job = self._jobs.get(job_id)
            return job.to_dict() if job is not None else None

    def start(self, job_id: str) -> bool:
        """Move a queued job to running exactly once."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != "queued":
                return False
            if job.token.is_cancelled:
                job.status = "cancelled"
                job.error = "任务已取消"
                job.finished_at = time.monotonic()
                return False
            job.status = "running"
            return True

    def progress(self, job_id: str, processed_frames: int) -> None:
        """Accept progress only while the matching job is running."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None and job.status == "running":
                job.processed_frames = max(job.processed_frames, processed_frames)

    # pylint: disable=too-many-arguments
    def finish(self, job_id: str, status: str, *, error: str | None = None,
                result: dict | None = None, processed_frames: int | None = None) -> None:
        """Set one terminal state; late callbacks cannot mutate it."""
        if status not in {"succeeded", "failed", "cancelled"}:
            raise ValueError(f"Not a terminal job status: {status}")
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status not in {"queued", "running"}:
                return
            if processed_frames is not None:
                job.processed_frames = max(job.processed_frames, processed_frames)
            job.status = status
            job.error = error
            job.result = _bounded_result(result) if result is not None else None
            job.finished_at = time.monotonic()

    def finish_success(self, job_id: str, result: dict, publish: Callable[[], None]) -> bool:
        """Publish the run and mark success atomically against cancellation."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status not in {"queued", "running"}:
                return False
            if job.token.is_cancelled:
                job.status = "cancelled"
                job.error = "任务已取消"
                job.result = None
                job.finished_at = time.monotonic()
                return False
            publish()
            job.status = "succeeded"
            job.error = None
            job.result = _bounded_result(result)
            job.finished_at = time.monotonic()
            return True

    def cancel(self, job_id: str) -> str | None:
        """Request cancellation for active jobs; return status or ``None``."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status not in {"queued", "running"}:
                return None
            if job.status == "queued":
                job.status = "cancelled"
                job.error = "任务已取消"
                job.finished_at = time.monotonic()
                return "queued"
            job.token.cancel()
            return job.status

    def cancel_all(self) -> list[str]:
        """Request cancellation for every active job and return their ids."""
        with self._lock:
            identifiers = []
            for job in self._jobs.values():
                if job.status in {"queued", "running"}:
                    identifiers.append(job.job_id)
                    if job.status == "queued":
                        job.status = "cancelled"
                        job.error = "任务已取消"
                        job.finished_at = time.monotonic()
                    else:
                        job.token.cancel()
            return identifiers


@dataclass
class RunOutcome:  # pylint: disable=too-many-instance-attributes
    """One finished verification run: JSON payload + report location."""

    run_id: str
    created_at: float
    project_id: str
    trace_name: str
    payload: dict
    html_path: Path | None = None
    last_access: float = 0.0  # LRU order, set by RunStore.add/get
    # Complete failure identities (before payload capping/truncation) so the
    # compare view never reports truncated rows as new/fixed failures.
    failure_keys: frozenset[tuple] | None = None

    def to_dict(self) -> dict:
        """JSON shape returned by ``POST /api/verify``."""
        return {
            "run_id": self.run_id,
            "project_id": self.project_id,
            "trace_name": self.trace_name,
            "report_url": f"/api/runs/{self.run_id}/report.html" if self.html_path else "",
            **self.payload,
        }


class ReportLease:  # pylint: disable=too-few-public-methods
    """Keep a report file alive through response streaming."""

    def __init__(self, store: RunStore, outcome: RunOutcome, path: Path,
                 download_name: str):
        self.path = path
        self.download_name = download_name
        self._store = store
        self._outcome = outcome
        self._released = False
        self._lock = threading.Lock()

    def release(self) -> None:
        """Release this lease once; safe for response and error cleanup paths."""
        with self._lock:
            if self._released:
                return
            self._released = True
            self._store.release_report(self._outcome)


# ---------------------------------------------------------------------------
# Report serialisation
# ---------------------------------------------------------------------------

def _decimate_trend_points(points: list) -> list:
    """Series points for the results view: pass points min/max-decimated
    (same caps as the HTML SVG), error points always kept, with failure
    transition endpoints and gap boundary frames pinned.

    Returns [[t, value, fail, category], ...] in time order.
    """
    return [
        [t, value, 0 if ok else 1, category]
        for t, value, ok, category in rc_drawn_series(points)
    ]


def _rc_trend_rows(report: VerifyReport) -> list[dict]:
    """Per-RC-signal trend data for the results-view charts (bounded)."""
    rows = []
    for (fid, ch, sig), points in report.rc_series.items():
        if not points:
            continue
        meta = report.rc_series_meta.get((fid, ch, sig), {})
        geometry = rc_trend_geometry(points)
        rows.append({
            "signal": sig,
            "frame_id": fid,
            "frame_id_hex": f"0x{fid:03X}",
            "frame_name": report.get_frame_name(fid, ch),
            "channel": ch,
            "bit_max": (1 << meta.get("length", 4)) - 1,
            "max_valid": meta.get("max_valid"),
            "samples": len(points),
            "errors": sum(1 for p in points if not p[2]),
            # Episode count: a stuck counter fails thousands of frames in a
            # row, which would read as thousands of independent errors (same
            # accounting as the HTML report, see count_rc_episodes).
            "episodes": count_rc_episodes(points),
            "t0": points[0][0],
            "tspan": points[-1][0] - points[0][0],
            "points": _decimate_trend_points(points),
            # Full-series geometry: the client must not reconstruct gaps or
            # failure episodes from the decimated plotting points.
            "gaps": [list(gap) for gap in geometry["gaps"]],
            "fail_steps": [list(step) for step in geometry["fail_steps"]],
            "error_bands": [list(band) for band in geometry["error_bands"]],
        })
    # Signals with errors first, then by frame id / signal name
    rows.sort(key=lambda r: (-r["errors"], r["frame_id"], r["signal"]))
    return rows[:MAX_RC_TRENDS]


def _verdict_row(verdict: VerifyVerdict, report: VerifyReport) -> dict:
    """One flat verdict row for the failure table."""
    return {
        "frame_id": verdict.frame_id,
        "frame_id_hex": f"0x{verdict.frame_id:03X}",
        "frame_name": report.get_frame_name(verdict.frame_id, verdict.channel),
        "timestamp": verdict.timestamp,
        "channel": verdict.channel,
        "dbc_source": report.get_frame_dbc_source(verdict.frame_id,
                                                  verdict.channel),
        "signal": verdict.signal_name,
        "algorithm": verdict.algorithm,
        "crc_algorithm": verdict.crc_algorithm,
        "expected": verdict.expected_value,
        "expected_hex": f"0x{verdict.expected_value:X}",
        "actual": verdict.actual_value,
        "actual_hex": f"0x{verdict.actual_value:X}",
        "dataid": verdict.dataid,
        "dataid_name": verdict.dataid_name,
        "profile": verdict.dataid_profile,
        "detail": verdict.detail,
        "repeat_count": verdict.repeat_count,
    }


# pylint: disable=too-many-locals,too-many-branches,too-many-statements
def _frame_rows(report: VerifyReport) -> tuple[list[dict], bool]:
    """Per-message summary counted in FRAMES, not verdicts.

    Frames are keyed by ``(frame_id, channel)``: a gateway trace can carry the
    same CAN ID on two buses, and merging them produces a wrong pass rate and
    a misleading channel tag.

    RC failures fold into one verdict (reports don't spam one line per
    frame), so counting verdicts would shrink repeated failures into one. Frame
    samples are identified by timestamp plus occurrence number so distinct frames
    with identical timestamps are still counted separately.
    """
    frames: dict[tuple[int, int], dict] = {}
    outcomes: dict[tuple[int, int], dict[tuple[float, int], bool]] = {}
    occurrences: dict[tuple[int, int, float, str], int] = {}

    def outcome_key(frame_id: int, channel: int, timestamp: float,
                    signal_name: str) -> tuple[float, int]:
        """Assign duplicate signal timestamps distinct occurrence indices."""
        base = (frame_id, channel, timestamp, signal_name)
        index = occurrences.get(base, 0)
        occurrences[base] = index + 1
        return timestamp, index

    def frame_entry(frame_id: int, _timestamp: float, channel: int = 0) -> dict:
        key = (frame_id, channel)
        frame = frames.get(key)
        if frame is None:
            frame = {
                "frame_id": frame_id,
                "frame_id_hex": f"0x{frame_id:03X}",
                "frame_name": report.get_frame_name(frame_id, channel),
                "dbc_source": report.get_frame_dbc_source(frame_id, channel),
                "channel": channel,
                "total": 0, "pass": 0, "fail": 0,
                "signals": {},
                "failures": [],
            }
            frames[key] = frame
        return frame

    def signal_entry(frame: dict, verdict: VerifyVerdict) -> dict | None:
        signals = frame["signals"]
        entry = signals.get(verdict.signal_name)
        if entry is None and len(signals) < MAX_SIGNAL_ROWS:
            entry = {
                "signal": verdict.signal_name,
                "algorithm": verdict.algorithm,
                "crc_algorithm": verdict.crc_algorithm,
                "profile": verdict.dataid_profile,
                "dataid": verdict.dataid,
                "dataid_name": verdict.dataid_name,
                "total": 0, "pass": 0, "fail": 0,
                "last_detail": "",
            }
            signals[verdict.signal_name] = entry
        return entry

    # Without the series fall back to verdict
    # counts rather than zeroing the RC rows.
    count_rc_verdicts = not report.rc_series
    for verdict in report.verdicts:
        frame = frame_entry(verdict.frame_id, verdict.timestamp, verdict.channel)
        # Folded RC verdicts describe failure episodes, not frame samples; the
        # series below is authoritative when available. Keep their detail rows
        # but do not add a second outcome for the same RC samples.
        is_rc_episode = verdict.algorithm != "crc" and not count_rc_verdicts
        if not is_rc_episode:
            results = outcomes.setdefault((verdict.frame_id, verdict.channel), {})
            key = outcome_key(verdict.frame_id, verdict.channel, verdict.timestamp,
                              verdict.signal_name)
            results[key] = results.get(key, True) and verdict.is_pass
        if not verdict.is_pass and len(frame["failures"]) < MAX_FAILURE_ROWS:
            frame["failures"].append(_verdict_row(verdict, report))

        entry = signal_entry(frame, verdict)
        if entry is not None:
            if verdict.algorithm == "crc" or count_rc_verdicts:
                entry["total"] += 1
                entry["pass" if verdict.is_pass else "fail"] += 1
            if not verdict.is_pass and verdict.detail:
                entry["last_detail"] = verdict.detail

    # Per-frame RC samples (folded failing frames exist only in the series)
    for (frame_id, _channel, signal_name), points in report.rc_series.items():
        for timestamp, _value, is_pass, _category in points:
            frame = frame_entry(frame_id, timestamp, _channel)
            results = outcomes.setdefault((frame_id, _channel), {})
            key = outcome_key(frame_id, _channel, timestamp, signal_name)
            results[key] = results.get(key, True) and is_pass
            entry = frame["signals"].get(signal_name)
            if entry is None:
                if len(frame["signals"]) >= MAX_SIGNAL_ROWS:
                    continue
                entry = {
                    "signal": signal_name, "algorithm": "rolling_counter",
                    "crc_algorithm": "", "profile": None, "dataid": None,
                    "dataid_name": None, "total": 0, "pass": 0, "fail": 0,
                    "last_detail": "",
                }
                frame["signals"][signal_name] = entry
            entry["total"] += 1
            entry["pass" if is_pass else "fail"] += 1

    for key, frame in frames.items():
        frame["total"] = len(outcomes[key])
        frame["fail"] = sum(1 for ok in outcomes[key].values() if not ok)
        frame["pass"] = frame["total"] - frame["fail"]

    ordered = sorted(frames.values(),
                     key=lambda f: (-f["fail"], f["frame_id"], f["channel"]))
    truncated = len(ordered) > MAX_FRAME_ROWS
    if truncated:
        ordered = ordered[:MAX_FRAME_ROWS]
    for frame in ordered:
        frame["signals"] = sorted(
            frame["signals"].values(), key=lambda s: (-s["fail"], s["signal"]))
        frame["rate"] = frame["pass"] / frame["total"] if frame["total"] else 1.0
    return ordered, truncated


def report_to_dict(report: VerifyReport) -> dict:
    """Serialise one trace's report for the results view."""
    frames, frames_truncated = _frame_rows(report)
    failures: list[dict] = []
    for verdict in report.failed:
        if len(failures) >= MAX_FAILURE_ROWS:
            break
        failures.append(_verdict_row(verdict, report))

    crc_pass, crc_total = crc_sample_stats(report)
    # RC is counted by sample (folded failing frames exist only in the
    # series); otherwise the card would disagree with the trend charts.
    rc_pass, rc_total = rc_sample_stats(report)
    rc_trends = _rc_trend_rows(report)
    rc_trends_total = sum(1 for points in report.rc_series.values() if points)

    return {
        "trace_path": report.trace_path,
        "total_frames": report.total_frames,
        "total_verdicts": report.total_verdicts,
        "trace_truncated": report.frames_truncated,
        "trace_frame_limit": report.frame_limit,
        # Check accounting: CRC per-frame verdicts + RC per-frame samples
        # (not the folded verdict counts).
        "check_total": crc_total + rc_total,
        "check_pass": crc_pass + rc_pass,
        "check_fail": (crc_total - crc_pass) + (rc_total - rc_pass),
        # Public aggregate counts follow per-frame/sample accounting; folded
        # verdict counts remain available in total_verdicts and failures.
        "pass_count": crc_pass + rc_pass,
        "fail_count": (crc_total - crc_pass) + (rc_total - rc_pass),
        "pass_rate": ((crc_pass + rc_pass) / (crc_total + rc_total)
                      if crc_total + rc_total else 1.0),
        "crc_total": crc_total,
        "crc_pass": crc_pass,
        "crc_rate": crc_pass / crc_total if crc_total else 1.0,
        "rc_total": rc_total,
        "rc_pass": rc_pass,
        "rc_rate": rc_pass / rc_total if rc_total else 1.0,
        "failures": failures,
        "failures_truncated": report.fail_count > len(failures),
        "frames": frames,
        "frames_truncated": frames_truncated,
        "rc_trends": rc_trends,
        "rc_trends_truncated": rc_trends_total > MAX_RC_TRENDS,
        # Same per-channel coverage the CLI JSON/HTML report shows.
        "coverage": coverage_to_dict(report),
        # File names only — the browser never receives server filesystem paths.
        # Normalize separators first: on POSIX ``Path(r"C:\x\y.dbc").name`` is
        # the whole string, so a Windows path would leak through.
        "dbc_paths": [Path(str(p).replace("\\", "/")).name
                      for p in report.dbc_paths],
    }


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def resolve_max_frames(requested: int | None, config_value: int | None) -> int | None:
    """Resolve the frame cap: ``None`` = config default (6000), ``0`` = no limit."""
    if requested is None:
        if config_value is not None:
            return config_value
        return DEFAULT_MAX_FRAMES
    return None if requested <= 0 else requested


# pylint: disable=too-many-arguments,too-many-positional-arguments
def _write_ci_artifacts(reports, html_path: Path | None,
                        run_id: str) -> dict[str, str]:
    """Write JUnit/SARIF beside the HTML report; returns kind -> download URL."""
    if html_path is None or not reports:
        return {}
    return {f"{kind}_url": f"/api/runs/{run_id}/ci/{kind}"
            for kind in write_ci_artifacts(reports, html_path.parent)}


def make_run_payload(setup: dict, project: dict, reports: list[dict],
                     elapsed_ms: int, report_note: str = "") -> dict:
    """Build the JSON payload returned by ``POST /api/verify``.

    ``report_note`` is the HTML report's downgrade/truncation notice
    (empty string = none).
    """
    payload = {
        "elapsed_ms": elapsed_ms,
        "setup": setup,
        "project": project,
        "reports": reports,
        "report_note": report_note,
    }
    return payload


def run_project(  # pylint: disable=too-many-locals,too-many-arguments,too-many-positional-arguments
    project: Project,
    trace_path: Path,
    trace_name: str = "",
    max_frames: int | None = None,
    only_failures: bool = False,
    run_id: str | None = None,
    report_dir: Path | None = None,
    frame_progress_callback: Callable[[int, int | None], None] | None = None,
    cancellation_token: CancellationToken | None = None,
    report_language: str | None = None,
) -> RunOutcome:
    """Verify one trace file against a project's config.

    Args:
        project: Project whose ``config.json`` drives the run.
        trace_path: Trace file on disk (an uploaded temp file).
        trace_name: Original upload name, shown in the report.
        max_frames: Override the config's ``filter.max_frames``
            (``None`` = config default, ``0`` = no limit).
        only_failures: Render the HTML report with failures only.
        run_id: Pre-allocated id (tests pass one; the API generates it).
        report_dir: Where to write ``<run_id>.html`` (skipped when ``None``).
        frame_progress_callback: Optional per-frame progress observer.
        cancellation_token: Optional cooperative cancellation signal.
        report_language: Optional HTML report language override (zh | en);
            defaults to the project config's ``output.language``.

    Raises:
        RunError: config or trace could not be used.
        VerificationCancelled: the run was cancelled cooperatively.
    """
    started = time.monotonic()
    try:
        cfg: RunConfig = load_config(str(project.config_path))
    except (OSError, ValueError) as exc:
        raise RunError(f"配置文件读取失败: {exc}") from exc

    cfg.traces = [str(trace_path)]
    cfg.max_frames = resolve_max_frames(max_frames, cfg.max_frames)
    cfg.only_failures = only_failures
    if report_language:
        cfg.output_language = normalize_report_language(report_language)

    try:
        setup, reports = run_config(
            cfg, [str(trace_path)],
            frame_progress_callback=frame_progress_callback,
            cancellation_token=cancellation_token)
    except RunnerError as exc:
        raise RunError(str(exc)) from exc
    except KeyError as exc:
        # Unknown preset / profile key: a user-facing config error, not a 500.
        detail = exc.args[0] if exc.args else exc
        raise RunError(f"配置错误: {detail}") from exc
    except (OSError, ValueError) as exc:
        raise RunError(f"校验执行失败: {exc}") from exc

    display_name = trace_name or trace_path.name
    for report in reports:
        report.trace_path = display_name
        # The web result view already receives basenames only; the HTML report
        # must not leak server filesystem paths either.
        report.dbc_paths = [
            Path(str(path).replace("\\", "/")).name for path in report.dbc_paths
        ]
        report.dbc_path = ", ".join(report.dbc_paths)

    run_id = run_id or secrets.token_urlsafe(9)
    html_path = None
    report_note = ""
    if report_dir is not None and reports:
        # One subdirectory per run keeps files isolated and cleanable together.
        run_dir = Path(report_dir) / run_id
        html_path = run_dir / f"{run_id}.html"
        try:
            run_dir.mkdir(parents=True, exist_ok=True)
            report_note = write_html(reports[0], str(html_path), only_failures,
                                     max_sections=cfg.max_report_sections,
                                     language=cfg.output_language)
        except OSError:
            html_path = None
            # Every file of this run lives in its own subdirectory — drop the
            # partially written main file instead of leaking it until the
            # next restart's purge.
            shutil.rmtree(run_dir, ignore_errors=True)
            report_note = "HTML 报告写入失败（磁盘空间或输出目录权限不足），结果仍然可用。"

    artifact_urls = _write_ci_artifacts(reports, html_path, run_id)

    payload = make_run_payload(
        setup={
            "dbc_names": setup.dbc_names,
            "channels": {str(ch): name for ch, name in setup.channels.items()},
            "channel_matches": {str(ch): list(v) for ch, v in setup.channel_matches.items()},
            "dataid_entries": setup.dataid_entries,
            "dataid_sheet": setup.dataid_sheet,
            "dataid_fallback": setup.dataid_fallback,
            "counts": setup.counts,
            "notes": setup.notes,
            "config_warnings": list(cfg.warnings),
            "max_frames": cfg.max_frames,
            "runs": len(reports),
        },
        project=project.to_dict(),
        reports=[report_to_dict(report) for report in reports],
        elapsed_ms=int((time.monotonic() - started) * 1000),
        report_note=report_note,
    )
    # Same gate as ``canvouch run --fail-on-failure``, via the shared module.
    gate_reasons = exit_failures(reports, True, None)
    payload["ci"] = {"passed": not gate_reasons, "reasons": gate_reasons,
                     **artifact_urls}
    if html_path is not None:
        payload["report_parts"] = 1
        payload["report_page_urls"] = [f"/api/runs/{run_id}/report.html"]
    return RunOutcome(run_id=run_id, created_at=time.time(), project_id=project.id,
                      trace_name=display_name, payload=payload,
                      html_path=html_path,
                      failure_keys=_report_failure_keys(reports, display_name))


# ---------------------------------------------------------------------------
# Run cache (finished runs, so the report stays downloadable)
# ---------------------------------------------------------------------------

def _report_failure_keys(reports, trace_name: str) -> frozenset[tuple]:
    """Failure identities from live reports, before JSON row caps apply."""
    keys = set()
    for report in reports:
        trace = Path(str(getattr(report, "trace_path", "") or trace_name)).name
        for verdict in report.failed:
            keys.add((trace, verdict.frame_id, verdict.channel,
                      verdict.signal_name, verdict.algorithm))
    return frozenset(keys)


def _outcome_summary(outcome: "RunOutcome") -> dict:
    """Compact run metadata for the history list / compare header."""
    reports = outcome.payload.get("reports", []) or []
    frames = checks = passed = 0
    for report in reports:
        summary = report.get("summary")
        if summary is None:
            # Web result shape: flat counters instead of the CLI summary block.
            frames += report.get("total_frames", 0) or 0
            checks += report.get("check_total", 0) or 0
            passed += report.get("check_pass", 0) or 0
            continue
        frames += summary.get("frames", 0) or 0
        checks += summary.get("checks", 0) or 0
        passed += summary.get("passed", 0) or 0
    return {
        "run_id": outcome.run_id,
        "project_id": outcome.project_id,
        "trace_name": outcome.trace_name,
        "created_at": datetime.fromtimestamp(
            outcome.created_at).astimezone().isoformat(timespec="seconds"),
        "frames": frames,
        "checks": checks,
        "passed": passed,
        "failed": checks - passed,
        "report_url": (f"/api/runs/{outcome.run_id}/report.html"
                       if outcome.html_path else ""),
    }


def _failing_row(key: tuple) -> dict:
    trace, frame_id, channel, signal, algorithm = key
    return {
        "trace": trace,
        "frame_id": f"0x{int(frame_id or 0):03X}",
        "channel": channel,
        "signal": signal,
        "algorithm": algorithm,
    }


@dataclass
class RunStore:
    """Keeps the last ``max_runs`` finished runs' reports, newest first.

    Eviction is LRU: ``get()`` touches ``last_access`` and ``sweep()`` evicts
    the least recently *used* run (a report that keeps being downloaded is
    not dropped just because it is old).

    All dict access is locked: runs execute in the threadpool
    (``run_in_threadpool``), so ``add``/``get``/``sweep`` can run concurrently.
    """

    runs_dir: Path
    max_runs: int = MAX_RUNS
    _runs: dict[str, RunOutcome] = field(default_factory=dict)
    _active_leases: dict[int, int] = field(default_factory=dict, repr=False)
    _pending_cleanup: dict[int, RunOutcome] = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    # Written into runs_dir on first use. Purging is only safe when this
    # directory is known to be ours — CANVOUCH_DATA_DIR may point at a
    # shared location, and deleting every HTML file there would be surprising.
    _MARKER = ".canvouch-run-store"

    def __post_init__(self) -> None:
        """Create the report directory (purging happens in :meth:`startup`)."""
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    def startup(self) -> None:
        """Purge stale reports, but only from a directory this store owns.

        Called from the app lifespan, never from ``__init__``: importing
        ``webapp.main`` in tests or a second process must not delete a live
        server's cached reports.

        After a restart the run index is memory-only, so old reports are
        unreachable anyway. Without the purge they accumulate forever
        (measured 2026-10-20: data/web/runs had grown to 11GB / 834 files).
        The marker guards against deleting files in a shared
        ``CANVOUCH_DATA_DIR`` that were not written by this store.
        """
        marker = self.runs_dir / self._MARKER
        if marker.exists():
            self.purge_disk()
        else:
            marker.write_text("CanVouch run store\n", encoding="utf-8")

    def purge_disk(self) -> None:
        """Delete report files under ``runs_dir`` (startup + tests)."""
        if not self.runs_dir.is_dir():
            return
        for path in self.runs_dir.iterdir():
            if path.name == self._MARKER:
                continue
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            elif path.suffix == ".html":
                try:
                    path.unlink()
                except OSError:
                    pass

    def add(self, outcome: RunOutcome) -> None:
        """Record a finished run and evict the least recently used beyond max.

        The payload is bounded here as well as in the job result: the run store
        keeps finished runs until they are evicted by the LRU cap, and an
        unbounded payload (thousands of failure rows plus trend points) would
        otherwise stay resident long after the job itself was trimmed. Failure
        keys are captured before trimming for the compare view.
        """
        if outcome.failure_keys is None:
            outcome.failure_keys = frozenset(failing_keys(outcome.payload))
        outcome.payload = _bounded_result(outcome.payload)
        outcome.last_access = outcome.created_at
        with self._lock:
            self._runs[outcome.run_id] = outcome
            self._sweep_locked()

    def get(self, run_id: str) -> RunOutcome | None:
        """Look up a run id (``None`` when unknown); refreshes LRU order."""
        with self._lock:
            outcome = self._runs.get(run_id)
            if outcome is not None:
                outcome.last_access = time.time()
            return outcome

    def summaries(self) -> list[dict]:
        """Finished runs, newest first, for the history/compare view."""
        with self._lock:
            outcomes = list(self._runs.values())
        outcomes.sort(key=lambda outcome: outcome.created_at, reverse=True)
        return [_outcome_summary(outcome) for outcome in outcomes]

    def compare(self, left_id: str, right_id: str) -> dict | None:
        """Failures new/fixed between two cached runs (``None`` if missing).

        ``left`` is the baseline, ``right`` the current run: ``new`` contains
        failures present in the right run only, ``fixed`` those that disappeared.
        """
        with self._lock:
            left = self._runs.get(left_id)
            right = self._runs.get(right_id)
        if left is None or right is None:
            return None
        left_keys = (left.failure_keys if left.failure_keys is not None
                     else failing_keys(left.payload))
        right_keys = (right.failure_keys if right.failure_keys is not None
                      else failing_keys(right.payload))
        return {
            "left": _outcome_summary(left),
            "right": _outcome_summary(right),
            "new": [_failing_row(key) for key in sorted(right_keys - left_keys)],
            "fixed": [_failing_row(key)
                      for key in sorted(left_keys - right_keys)],
            "unchanged": [_failing_row(key)
                          for key in sorted(left_keys & right_keys)],
        }

    def acquire_report(self, run_id: str, filename: str) -> ReportLease | None:
        """Lease a report file atomically; ``None`` if absent."""
        return self._acquire(run_id, lambda path: (
            path if filename in ("report", path.stem) else None))

    def acquire_artifact(self, run_id: str, kind: str) -> ReportLease | None:
        """Lease a JUnit/SARIF artifact of a run; ``None`` if absent."""
        name = CI_ARTIFACTS.get(kind)
        if name is None:
            return None
        return self._acquire(run_id, lambda path: path.parent / name)

    def _acquire(self, run_id: str, pick) -> ReportLease | None:
        """Lease ``pick(html_path)`` while protecting the run from eviction."""
        with self._lock:
            outcome = self._runs.get(run_id)
            if outcome is None or not outcome.html_path:
                return None

            # ``pick`` only ever returns the report or a whitelisted artifact;
            # never another file in the directory.
            path = pick(outcome.html_path)
            if path is None or not path.is_file():
                return None
            outcome.last_access = time.time()
            outcome_key = id(outcome)
            self._active_leases[outcome_key] = self._active_leases.get(outcome_key, 0) + 1
            return ReportLease(self, outcome, path, path.name)

    def release_report(self, outcome: RunOutcome) -> None:
        """Public report-lease release entry point."""
        self._release_report(outcome)

    def _release_report(self, outcome: RunOutcome) -> None:
        """Drop a lease and clean an evicted run after its last response."""
        cleanup = None
        outcome_key = id(outcome)
        with self._lock:
            count = self._active_leases.get(outcome_key, 0)
            if count <= 1:
                self._active_leases.pop(outcome_key, None)
                cleanup = self._pending_cleanup.pop(outcome_key, None)
            else:
                self._active_leases[outcome_key] = count - 1
        if cleanup is not None:
            self._delete_outcome_reports(cleanup)

    def _delete_outcome_reports(self, outcome: RunOutcome) -> None:
        """Delete the report file and the per-run directory, if any."""
        if not outcome.html_path:
            return
        try:
            outcome.html_path.unlink()
        except OSError:
            pass
        parent = outcome.html_path.parent
        if parent != self.runs_dir and parent.is_dir():
            shutil.rmtree(parent, ignore_errors=True)

    def discard(self, outcome: RunOutcome) -> None:
        """Remove an unpublished outcome's reports without touching leases."""
        self._delete_outcome_reports(outcome)

    def __len__(self) -> int:
        """Number of cached runs (diagnostics / tests)."""
        with self._lock:
            return len(self._runs)

    def sweep(self) -> None:
        """Drop reports of evicted runs (keeps the store and disk bounded)."""
        with self._lock:
            self._sweep_locked()

    def _sweep_locked(self) -> None:
        """Evict beyond ``max_runs``; caller must hold ``self._lock``."""
        if len(self._runs) <= self.max_runs:
            return
        ordered = sorted(self._runs.values(), key=lambda r: r.last_access)
        for stale in ordered[:len(self._runs) - self.max_runs]:
            self._runs.pop(stale.run_id, None)
            if not stale.html_path:
                continue
            outcome_key = id(stale)
            if self._active_leases.get(outcome_key, 0):
                # FileResponse may still be streaming the report/directory
                # file. Keep the whole run directory until its last response
                # releases the lease.
                self._pending_cleanup[outcome_key] = stale
            else:
                self._delete_outcome_reports(stale)
