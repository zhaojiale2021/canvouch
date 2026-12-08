"""DBC-aware discovery of the protection settings a trace actually uses.

``canvouch discover`` builds the same protection map ``canvouch run`` would
build, then tries the presets, E2E profiles and ranges that map enables and
ranks them by how many frames they reproduce. The scorer calls the real
``CRCVerifier``, so discovery can never disagree with verification about what
a candidate means.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import json
from pathlib import Path

from crc_checker.config import RunConfig
from crc_checker.core.models import CRCRange
from crc_checker.crc.classify import parse_dataid_from_comment
from crc_checker.crc.presets import get_preset, list_presets
from crc_checker.crc.profiles import BUILTIN_PROFILES, profile_key_from_hint
from crc_checker.dbc.models import (
    ChannelProtectionMap, MessageProtection)
from crc_checker.protect.base import filter_by_dlc, filter_by_mux
from crc_checker.protect.checksum import CRCVerifier
from crc_checker.trace.reader import TraceReader
from crc_checker.verify.runner import build_protection_map, iter_protection_groups

DEFAULT_MAX_FRAMES = 500       # frames inspected per protection group
DEFAULT_MIN_FRAMES = 10        # below this a candidate is not trusted
CONFIDENT_PASS_RATE = 0.98     # minimum share of frames a candidate must match
TOP_CANDIDATES = 8


@dataclass
class DiscoverCandidate:  # pylint: disable=too-many-instance-attributes
    """One algorithm/layout/range combination tried on a group's frames."""

    preset: str
    params: object
    crc_range: CRCRange | None
    dataid: int | None
    profile: str = ""
    priority: int = 2
    frames: int = 0
    matched: int = 0

    @property
    def pass_rate(self) -> float:
        """Share of inspected frames this candidate reproduced."""
        return self.matched / self.frames if self.frames else 0.0

    def to_dict(self) -> dict:
        """JSON shape for ``discover --json``."""
        data = {
            "preset": self.preset,
            "profile": self.profile,
            "dataid": None if self.dataid is None else f"0x{self.dataid:04X}",
            "range": _range_dict(self.crc_range),
            "frames": self.frames,
            "matched": self.matched,
            "pass_rate": round(self.pass_rate, 4),
        }
        return data


@dataclass
class GroupDiscovery:  # pylint: disable=too-many-instance-attributes
    """Ranked candidates for one checksum signal."""

    channel: int | None
    frame_id: int
    frame_name: str
    checksum_name: str
    signal_length: int
    frames_available: int
    candidates: list[DiscoverCandidate]
    min_frames: int = DEFAULT_MIN_FRAMES
    min_pass_rate: float = CONFIDENT_PASS_RATE
    warning: str = ""

    @property
    def best(self) -> DiscoverCandidate | None:
        """Highest-ranked candidate, or ``None`` when nothing was tried."""
        return self.candidates[0] if self.candidates else None

    @property
    def confident(self) -> bool:
        """True when the best candidate covers enough frames at a high rate."""
        best = self.best
        return bool(best and best.frames >= self.min_frames
                    and best.pass_rate >= self.min_pass_rate)

    def to_dict(self) -> dict:
        """JSON shape for ``discover --json``."""
        return {
            "channel": self.channel,
            "frame_id": f"0x{self.frame_id:03X}",
            "frame_name": self.frame_name,
            "checksum": self.checksum_name,
            "width": self.signal_length,
            "frames": self.frames_available,
            "confident": self.confident,
            "warning": self.warning,
            "candidates": [candidate.to_dict()
                           for candidate in self.candidates],
        }


@dataclass
class DiscoveryReport:
    """What discovery found across every group."""

    groups: list[GroupDiscovery]
    dbc_paths: list[str]
    trace_paths: list[str]

    @property
    def confident_groups(self) -> list[GroupDiscovery]:
        """Groups with a candidate above the confidence thresholds."""
        return [group for group in self.groups if group.confident]

    def to_dict(self) -> dict:
        """JSON shape for ``discover --json``."""
        return {
            "dbc": self.dbc_paths,
            "traces": self.trace_paths,
            "groups": [group.to_dict() for group in self.groups],
        }


def _range_key(crc_range: CRCRange | None) -> tuple:
    if crc_range is None:
        return ("auto",)
    return (crc_range.mode, crc_range.start_byte, crc_range.end_byte,
            crc_range.dataid_position, crc_range.dataid_byte_order,
            crc_range.dataid_mode, crc_range.dataid_in_crc,
            crc_range.dataid_list_index_byte, crc_range.crc_byte_swap,
            crc_range.header_crc_offset, crc_range.length_field,
            crc_range.dataid_field)


def _range_dict(crc_range: CRCRange | None) -> dict:
    """Config-JSON range for a candidate (layout fields are profile-owned)."""
    if crc_range is None:
        return {"mode": "exclude_crc"}
    if crc_range.mode == "custom_range":
        return {"mode": "custom_range", "start_byte": crc_range.start_byte,
                "end_byte": crc_range.end_byte}
    return {"mode": crc_range.mode}


def _dataid_values(protection: MessageProtection) -> list[int | None]:
    values: list[int | None] = []
    if protection.dataid is not None:
        values.append(protection.dataid)
    from_comment = parse_dataid_from_comment(protection.checksum_comment)
    if from_comment is not None and from_comment not in values:
        values.append(from_comment)
    return values or [None]


def _preset_key(params) -> str:
    """Canonical preset name for ``CRCParams`` (``name`` may carry a note)."""
    name = getattr(params, "name", "") or ""
    key = name.split(" (", 1)[0]
    try:
        get_preset(key)
    except KeyError:
        return name
    return key


def _candidate_specs(protection: MessageProtection) -> list[DiscoverCandidate]:
    """Presets, E2E profiles and ranges this checksum signal can use."""
    signal = protection.checksum_signal
    if signal is None:
        return []
    width = signal.length
    candidates: list[DiscoverCandidate] = []
    seen: set[tuple] = set()

    def add(preset, params, crc_range, dataid, profile="", priority=2):  # pylint: disable=too-many-arguments,too-many-positional-arguments
        key = (preset, dataid, _range_key(crc_range), profile)
        if key in seen:
            return
        seen.add(key)
        candidates.append(DiscoverCandidate(
            preset=preset, params=params, crc_range=crc_range,
            dataid=dataid, profile=profile, priority=priority))

    # The configuration currently in force is always a candidate: discovery
    # then confirms it and offers the alternatives next to it.
    if protection.crc_params is not None:
        add(_preset_key(protection.crc_params), protection.crc_params,
            protection.crc_range, protection.dataid,
            profile_key_from_hint(protection.e2e_profile) or "", priority=0)

    # Plain CRC/sum presets over the common range spellings, without DataID.
    for preset_name in list_presets():
        params = get_preset(preset_name)
        if params.width != width:
            continue
        for crc_range in (None, CRCRange(mode="exclude_crc"),
                          CRCRange(mode="full_payload")):
            add(preset_name, params, crc_range, None)

    # Built-in E2E profiles own the DataID layout, byte swap and header
    # fields; only profiles with the checksum's width can apply.
    dataids = _dataid_values(protection)
    for key, profile in BUILTIN_PROFILES.items():
        if profile.crc_width != width:
            continue
        if key in ("p02", "p22") and protection.dataid_list is None:
            continue
        crc_range = profile.to_range() or profile.layout_range(
            CRCRange(mode="exclude_crc"))
        for dataid in dataids:
            add(profile.preset, profile.to_params(), crc_range, dataid,
                profile=key, priority=1)
    return candidates


def _score_candidates(candidates: list[DiscoverCandidate],
                      protection: MessageProtection,
                      frames: list) -> None:
    verifiers: dict = {}
    for candidate in candidates:
        verifier = verifiers.get(candidate.params)
        if verifier is None:
            verifier = CRCVerifier(candidate.params)
            verifiers[candidate.params] = verifier
        candidate_protection = replace(
            protection, crc_params=candidate.params,
            crc_range=candidate.crc_range, dataid=candidate.dataid,
            dataid_source="discover" if candidate.dataid is not None else "",
            e2e_profile="")
        matched = total = 0
        for frame in frames:
            if not filter_by_dlc([candidate_protection], len(frame.data)):
                continue
            if not filter_by_mux([candidate_protection], frame.data):
                continue
            verdict = verifier.verify(frame, candidate_protection)
            if verdict is None:
                continue
            total += 1
            matched += int(verdict.is_pass)
        candidate.frames = total
        candidate.matched = matched
    candidates.sort(key=lambda item: (
        -item.pass_rate, -item.matched, item.priority, item.preset))


def _read_frames(trace_paths: list[str], frame_id: int,
                 channel: int | None, limit: int) -> list:
    frames = []
    for trace_path in trace_paths:
        with TraceReader(trace_path) as reader:
            for frame in reader.frames():
                if frame.arbitration_id != frame_id:
                    continue
                if channel is not None and frame.channel != channel:
                    continue
                frames.append(frame)
                if len(frames) >= limit:
                    return frames
    return frames


def discover_groups(cfg: RunConfig, trace_paths: list[str],
                    max_frames: int = DEFAULT_MAX_FRAMES,
                    min_frames: int = DEFAULT_MIN_FRAMES,
                    min_pass_rate: float = CONFIDENT_PASS_RATE,
                    ) -> DiscoveryReport:
    """Rank candidate settings for every checksum signal in ``cfg``."""
    setup = build_protection_map(cfg, trace_sample=trace_paths)
    # A single-DBC map applies to every channel; only a per-channel map gets a
    # channel filter (otherwise channel 0's frames would hide the rest).
    single_map = not isinstance(setup.protection_map, ChannelProtectionMap)
    groups: list[GroupDiscovery] = []
    for channel, protection in iter_protection_groups(setup.protection_map):
        signal = protection.checksum_signal
        if signal is None:
            continue
        frames = _read_frames(trace_paths, protection.frame_id,
                              None if single_map else channel, max_frames)
        candidates = _candidate_specs(protection)
        _score_candidates(candidates, protection, frames)
        group = GroupDiscovery(
            channel=None if single_map else channel,
            frame_id=protection.frame_id,
            frame_name=protection.frame_name,
            checksum_name=signal.name, signal_length=signal.length,
            frames_available=len(frames), candidates=candidates[:TOP_CANDIDATES],
            min_frames=min_frames, min_pass_rate=min_pass_rate)
        if not candidates:
            group.warning = "no candidate could be built for this signal"
        elif len(frames) < min_frames:
            group.warning = (f"only {len(frames)} frame(s) found "
                             f"(need {min_frames})")
        elif not group.confident:
            group.warning = ("no candidate reached "
                             f"{min_pass_rate:.0%}; a DataID, profile or range "
                             "may be missing from the inputs")
        groups.append(group)
    return DiscoveryReport(groups=groups,
                           dbc_paths=cfg.get_dbc_paths(),
                           trace_paths=list(trace_paths))


def _dataid_entries(report: DiscoveryReport) -> list[tuple[int, str, int]]:
    entries = []
    for group in report.confident_groups:
        best = group.best
        if best is not None and best.dataid is not None:
            entries.append((group.frame_id, group.checksum_name, best.dataid))
    return entries


def build_discovered_config(report: DiscoveryReport,
                            base_config: dict | None = None) -> dict:
    """Build a runnable config from the confident candidates."""
    base = dict(base_config or {})
    base_crc = dict(base.get("crc") or {})
    config: dict = {
        "_comment": ("Generated by canvouch discover. Review the skipped "
                     "groups before relying on this configuration."),
        "dbcs": list(report.dbc_paths),
        "traces": list(report.trace_paths),
    }
    for key in ("dbc_merge", "dataid", "filter", "rc", "signals", "output"):
        if key in base:
            config[key] = base[key]

    crc: dict = {
        "auto_classify": False,
        "overrides": {},
        "range_overrides": {},
        "message_profiles": {},
        "skip": [],
        "profiles": base_crc.get("profiles") or {},
        "dataid_lists": base_crc.get("dataid_lists") or {},
    }
    for key in ("dataid_position", "dataid_byte_order"):
        if key in base_crc:
            crc[key] = base_crc[key]

    for group in report.groups:
        # crc.overrides matches frame ids/names only; range/message-profile and
        # skip entries match the (more specific) checksum signal name.
        override_key = (group.frame_name
                        or f"0x{group.frame_id:03X}")
        detail_key = (group.checksum_name or group.frame_name
                      or f"0x{group.frame_id:03X}")
        best = group.best
        if not group.confident or best is None:
            crc["skip"].append(detail_key)
            continue
        if best.profile:
            crc["message_profiles"][detail_key] = best.profile
        else:
            crc["overrides"][override_key] = best.preset
            crc["range_overrides"][detail_key] = _range_dict(best.crc_range)
    for section in ("profiles", "dataid_lists"):
        if not crc[section]:
            crc.pop(section)
    for section in ("overrides", "range_overrides", "message_profiles", "skip"):
        if not crc[section]:
            crc.pop(section)
    config["crc"] = crc
    config.setdefault("output", {"format": "html", "file": "report.html"})
    return config


def write_discovered_config(report: DiscoveryReport, output_path: str,
                            base_config: dict | None = None) -> dict:
    """Write the config (and a DataID sidecar when one is needed).

    Returns the config that was written.
    """
    config = build_discovered_config(report, base_config)
    entries = _dataid_entries(report)
    output = Path(output_path)
    if entries:
        dataid_path = output.with_name(f"{output.stem}_dataid.json")
        dataid = config.setdefault("dataid", {})
        dataid.pop("xlsx", None)
        dataid.pop("mapping_file", None)
        dataid["json"] = dataid_path.name
        payload = {
            "format": "dataid_map_v2",
            "source": "canvouch discover",
            "mapping": "",
            "sheets": [],
            "entries": [
                {"frame_id": f"0x{frame_id:03X}", "signal_name": signal,
                 "dataid": f"0x{dataid_value:04X}"}
                for frame_id, signal, dataid_value in entries
            ],
        }
        dataid_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    output.write_text(json.dumps(config, indent=2, ensure_ascii=False),
                      encoding="utf-8")
    return config
