"""Pydantic response models — the web API's OpenAPI contract.

The routes previously returned bare ``dict`` values, so the generated schema
was empty and the frontend had to be kept in sync by hand. These models pin
the shapes without changing the JSON the Vue app already consumes.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class LimitsResponse(BaseModel):
    """Upload caps and defaults the page renders (single source of truth)."""

    max_upload_mb: int
    max_request_mb: int = 0
    max_dbc_files: int
    manual_default_frames: int


class ProjectOut(BaseModel):
    """One scanned project (never exposes a server path)."""

    id: str
    oem: str
    model: str
    name: str
    dbc_files: list[str] = Field(default_factory=list)
    sample_traces: list[str] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)


class ProjectsResponse(BaseModel):
    """Project list payload for the project picker."""

    projects: list[ProjectOut]
    count: int


class PresetOut(BaseModel):
    """One built-in CRC/checksum preset and its real-data validation status."""

    name: str
    width: int
    checksum_type: str
    validated: bool
    note: Optional[str] = None


class PresetsResponse(BaseModel):
    """Preset list payload for the algorithm picker."""

    presets: list[PresetOut]


class JobAccepted(BaseModel):
    """A staged verification job (``202`` on the verify endpoints)."""

    job_id: str
    status: str


class JobState(BaseModel):
    """Current state of an asynchronous verification job."""

    job_id: str
    status: str
    processed_frames: int = 0
    error: Optional[str] = None
    result: Optional[dict[str, Any]] = None


class CancelResponse(BaseModel):
    """Result of a cancellation request."""

    job_id: str
    status: str
    cancel_requested: bool


class RunSummary(BaseModel):
    """One finished run in the history list."""

    run_id: str
    project_id: str
    trace_name: str
    created_at: str
    frames: int = 0
    checks: int = 0
    passed: int = 0
    failed: int = 0
    report_url: str = ""


class RunsResponse(BaseModel):
    """Finished runs, newest first (server memory, not persisted)."""

    runs: list[RunSummary]


class FailingSignal(BaseModel):
    """One failing signal identity in a run comparison."""

    trace: str
    frame_id: str
    channel: int
    signal: str
    algorithm: str


class RunCompareResponse(BaseModel):
    """New/fixed/unchanged failures between two finished runs."""

    left: RunSummary
    right: RunSummary
    new: list[FailingSignal]
    fixed: list[FailingSignal]
    unchanged: list[FailingSignal]


class VersionInfo(BaseModel):
    """One revision snapshot; fields are ``None`` when git is unavailable."""

    commit: Optional[str] = None
    branch: Optional[str] = None
    subject: Optional[str] = None
    committed_at: Optional[str] = None
    dirty: Optional[bool] = None


class VersionResponse(BaseModel):
    """Running vs. deploy-directory revision payload."""

    running: VersionInfo
    checkout: VersionInfo
    checkout_changed: Optional[bool] = None
    started_at: str


class E2EProfileOut(BaseModel):
    """One built-in E2E profile as shown in the web E2E lab."""
    key: str
    name: str
    crc_width: int
    preset: str
    dataid_position: str
    dataid_mode: str
    byte_swap: bool
    range_mode: str
    range_start: int
    range_end: int
    header_crc_offset: int
    length_field: Optional[list[int]] = None
    dataid_field: Optional[list[int]] = None
    dataid_nibble_offset: int
    counter_max_valid: Optional[int] = None


class E2EProfilesResponse(BaseModel):
    """Profile list for the E2E lab picker."""
    profiles: list[E2EProfileOut]


class E2ELabRequest(BaseModel):
    """Protect/verify one frame in the web E2E lab."""
    profile: str
    data: str = Field(max_length=512)
    action: str = "protect"
    dataid: Optional[int] = Field(default=None, ge=0, le=0xFFFFFFFF)
    dataid_list: Optional[list[int]] = Field(default=None, max_length=16)
    crc_offset: Optional[int] = Field(default=None, ge=0, le=63)


class E2ELabGroup(BaseModel):
    """One checksum written/expected by the E2E lab."""
    signal: str
    algorithm: str
    value: int
    hex: str
    dataid: Optional[int] = None


class E2ELabStep(BaseModel):
    """One CRC register step for the E2E lab visualization."""
    phase: str
    label: str
    crc: int
    index: Optional[int] = None
    byte: Optional[int] = None


class E2ELabResult(BaseModel):
    """Protect/verify result returned to the E2E lab page."""
    profile: str
    action: str
    input_hex: str
    output_hex: str
    crc_offset: int
    byte_order: str
    crc_width: int
    groups: list[E2ELabGroup]
    steps: list[E2ELabStep]
    passed: Optional[bool] = None
    e2e_status: str = ""
    detail: str = ""
    expected: Optional[int] = None
    actual: Optional[int] = None
    layout: dict[str, Any] = Field(default_factory=dict)
