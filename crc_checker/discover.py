"""DBC-aware discovery of the protection settings a trace actually uses.

``canvouch discover`` builds the same protection map ``canvouch run`` would
build, then tries the presets, E2E profiles and ranges that map enables and
ranks them by how many frames they reproduce. The scorer calls the real
``CRCVerifier``, so discovery can never disagree with verification about what
a candidate means.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields, replace
import json
from pathlib import Path

from crc_checker.config import RunConfig
from crc_checker.core.models import CRCRange
from crc_checker.crc.classify import parse_dataid_from_comment
from crc_checker.crc.presets import get_preset, list_presets
from crc_checker.crc.profiles import (BUILTIN_PROFILES, load_profiles,
                                      profile_key_from_hint)
from crc_checker.dbc.models import (
    ChannelProtectionMap, MessageProtection)
from crc_checker.dbc.profile_support import profile_counter_limit, profile_range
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
    profile_semantics: object = None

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
        """A high-scoring candidate must also be uniquely identifiable."""
        best = self.best
        return bool(best and best.frames >= self.min_frames
                    and best.pass_rate >= self.min_pass_rate
                    and not self.ambiguous)

    @property
    def ambiguous(self) -> bool:
        """Whether equally scoring candidates have different semantics."""
        best = self.best
        if not best or not best.frames:
            return False
        key = _candidate_semantics(best)
        return any(candidate.frames and
                   candidate.matched * best.frames == best.matched * candidate.frames
                   and _candidate_semantics(candidate) != key
                   for candidate in self.candidates[1:])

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
            "ambiguous": self.ambiguous,
            "warning": self.warning,
            "candidates": [candidate.to_dict()
                           for candidate in self.candidates[:TOP_CANDIDATES]],
        }


@dataclass
class DiscoveryReport:
    """What discovery found across every group."""

    groups: list[GroupDiscovery]
    dbc_paths: list[str]
    trace_paths: list[str]
    dbc_channels: dict[int, str] = field(default_factory=dict)

    @property
    def confident_groups(self) -> list[GroupDiscovery]:
        """Groups with a candidate above the confidence thresholds."""
        return [group for group in self.groups if group.confident]

    def to_dict(self) -> dict:
        """JSON shape for ``discover --json``."""
        conflicts = _conflicting_keys(self)
        return {
            "dbc": self.dbc_paths,
            "traces": self.trace_paths,
            "groups": [{**group.to_dict(),
                        "config_key_conflict": _detail_key(group) in conflicts}
                       for group in self.groups],
        }


def _range_key(crc_range: CRCRange | None) -> tuple:
    if crc_range is None:
        return ("auto",)
    return tuple(repr(getattr(crc_range, item.name)) for item in fields(crc_range))


def _candidate_semantics(candidate: DiscoverCandidate) -> tuple:
    """Conservatively collapse only known equivalent configuration meanings."""
    params = candidate.params
    params_key = tuple(getattr(params, item.name) for item in fields(params)
                       if item.name != "name")
    crc_range = candidate.crc_range
    if crc_range is None and candidate.dataid is None:
        crc_range = CRCRange(mode="exclude_crc")
    if crc_range is not None and crc_range.mode == "full_payload":
        crc_range = replace(crc_range, mode="exclude_crc")
    profile = candidate.profile_semantics
    if profile is None and candidate.profile:
        profile = candidate.profile
    return params_key, _range_key(crc_range), candidate.dataid, profile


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
    """Canonical preset name for ``CRCParams`` ("" for a custom algorithm).

    ``name`` may carry a note ("SUM8/XOR-FF (…)"); the preset is only reused
    when the preset's own parameters are identical. A custom XOR seed or
    polynomial must be written to ``crc.custom`` instead of being collapsed
    onto a preset with different values.
    """
    name = getattr(params, "name", "") or ""
    key = name.split(" (", 1)[0]
    try:
        preset = get_preset(key)
    except KeyError:
        return ""
    return key if preset == params else ""


def _candidate_specs(protection: MessageProtection, profiles=None) -> list[DiscoverCandidate]:
    """Presets, E2E profiles and ranges this checksum signal can use."""
    signal = protection.checksum_signal
    if signal is None:
        return []
    width = signal.length
    profiles = BUILTIN_PROFILES if profiles is None else profiles
    candidates: list[DiscoverCandidate] = []
    seen: set[tuple] = set()

    def add(preset, params, crc_range, dataid, profile="", priority=2):  # pylint: disable=too-many-arguments,too-many-positional-arguments
        key = (preset, params, dataid, _range_key(crc_range), profile)
        if key in seen:
            return
        seen.add(key)
        profile_def = profiles.get(profile)
        semantics = (("profile", profile_counter_limit(profile_def, protection),
                      profile_def.max_delta_counter)
                     if profile_def is not None else None)
        candidates.append(DiscoverCandidate(
            preset=preset, params=params, crc_range=crc_range,
            dataid=dataid, profile=profile, priority=priority,
            profile_semantics=semantics))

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
    for key, profile in profiles.items():
        if profile.crc_width != width:
            continue
        if key in ("p02", "p22") and protection.dataid_list is None:
            continue
        crc_range = profile_range(profile, protection) or profile.layout_range(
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


def _read_frames(trace_paths: list[str], targets: set[tuple[int | None, int]],
                 limit: int, excluded_channels: set[int] | None = None,
                 ) -> dict[tuple[int | None, int], list]:
    """Sample each channel/ID independently; None is the wildcard channel."""
    frames: dict[tuple[int | None, int], list] = {key: [] for key in targets}
    remaining = set(targets)
    if not remaining:
        return frames
    for trace_path in trace_paths:
        with TraceReader(trace_path) as reader:
            for frame in reader.frames():
                keys = [(frame.channel, frame.arbitration_id)]
                if excluded_channels is None or frame.channel not in excluded_channels:
                    keys.append((None, frame.arbitration_id))
                for key in keys:
                    if key not in remaining:
                        continue
                    bucket = frames[key]
                    bucket.append(frame)
                    if len(bucket) >= limit:
                        remaining.remove(key)
                if not remaining:
                    break
        if not remaining:
            break
    return frames


def discover_groups(  # pylint: disable=too-many-locals
                    cfg: RunConfig, trace_paths: list[str],
                    max_frames: int = DEFAULT_MAX_FRAMES,
                    min_frames: int = DEFAULT_MIN_FRAMES,
                    min_pass_rate: float = CONFIDENT_PASS_RATE,
                    ) -> DiscoveryReport:
    """Rank candidate settings for every checksum signal in ``cfg``."""
    setup = build_protection_map(cfg, trace_sample=trace_paths)
    # A single-DBC map applies to every channel; only a per-channel map gets a
    # channel filter (otherwise channel 0's frames would hide the rest).
    single_map = not isinstance(setup.protection_map, ChannelProtectionMap)
    targets = [(channel, protection)
               for channel, protection
               in iter_protection_groups(setup.protection_map)
               if protection.checksum_signal is not None]
    keys = {(None if single_map else channel, prot.frame_id)
            for channel, prot in targets}
    excluded = (None if single_map else
                set(setup.protection_map.channel_frame_ids()) - {None})
    frames_by_id = _read_frames(trace_paths, keys, max_frames, excluded)
    profiles = load_profiles(cfg.crc_profiles)
    groups: list[GroupDiscovery] = []
    for channel, protection in targets:
        signal = protection.checksum_signal
        frames = frames_by_id.get(
            (None if single_map else channel, protection.frame_id), [])
        candidates = _candidate_specs(protection, profiles)
        _score_candidates(candidates, protection, frames)
        group = GroupDiscovery(
            channel=None if single_map else channel,
            frame_id=protection.frame_id,
            frame_name=protection.frame_name,
            checksum_name=signal.name, signal_length=signal.length,
            frames_available=len(frames), candidates=candidates,
            min_frames=min_frames, min_pass_rate=min_pass_rate)
        if not candidates:
            group.warning = "no candidate could be built for this signal"
        elif len(frames) < min_frames:
            group.warning = (f"only {len(frames)} frame(s) found "
                             f"(need {min_frames})")
        elif group.best.frames < min_frames:
            group.warning = (f"only {group.best.frames} frame(s) were scorable "
                             f"(need {min_frames})")
        elif group.best.pass_rate < min_pass_rate:
            group.warning = ("no candidate reached "
                             f"{min_pass_rate:.0%}; a DataID, profile or range "
                             "may be missing from the inputs")
        elif group.ambiguous:
            group.warning = ("equally scoring candidates have different semantics; "
                             "the matching candidate cannot be uniquely identified")
        groups.append(group)
    return DiscoveryReport(groups=groups,
                           dbc_paths=cfg.get_dbc_paths(),
                           trace_paths=list(trace_paths),
                           dbc_channels=dict(cfg.dbc_channels))


def _params_dict(params) -> dict:
    """``crc.custom`` JSON for a non-preset CRCParams."""
    return {
        "width": params.width,
        "poly": f"0x{params.polynomial:X}",
        "init": f"0x{params.initial_value:X}",
        "xor": f"0x{params.final_xor:X}",
        "reflect_in": bool(params.reflect_in),
        "reflect_out": bool(params.reflect_out),
        "name": params.name or "custom",
        "type": params.checksum_type or "crc",
    }


def _detail_key(group: GroupDiscovery) -> str:
    return (group.checksum_name or group.frame_name
            or f"0x{group.frame_id:03X}")


def _conflicting_keys(report: DiscoveryReport) -> set[str]:
    """Config keys are global, even when groups belong to different channels."""
    meanings: dict[str, list] = {}
    for group in report.groups:
        key = _detail_key(group)
        meaning = (_candidate_semantics(group.best)
                   if group.confident and group.best else None)
        meanings.setdefault(key, []).append(meaning)
    return {key for key, values in meanings.items()
            if len(values) > 1 and
            (None in values or any(value != values[0] for value in values[1:]))}


def _dataid_entries(report: DiscoveryReport) -> list[tuple[int, str, int]]:
    entries = []
    conflicts = _conflicting_keys(report)
    for group in report.confident_groups:
        best = group.best
        if (best is not None and best.dataid is not None
                and _detail_key(group) not in conflicts):
            entries.append((group.frame_id, group.checksum_name, best.dataid))
    return entries


def build_discovered_config(report: DiscoveryReport,  # pylint: disable=too-many-branches
                            base_config: dict | None = None) -> dict:
    """Build a runnable config from the confident candidates."""
    base = dict(base_config or {})
    base_crc = dict(base.get("crc") or {})
    conflicts = _conflicting_keys(report)
    notes = ["Generated by canvouch discover.",
             "Review the skipped groups before relying on this configuration."]
    config: dict = {
        "_comment": " ".join(notes),
        "dbcs": list(report.dbc_paths),
        "traces": list(report.trace_paths),
    }
    for key in ("dbc_merge", "dbc_channels", "dataid", "filter", "rc",
                "signals", "output"):
        if key in base:
            config[key] = base[key]
    if report.dbc_channels:
        config["dbc_channels"] = dict(report.dbc_channels)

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

    # A custom algorithm can only be written once (crc.custom); distinct
    # custom parameter sets per message have no config representation.
    custom_params = {group.best.params for group in report.confident_groups
                     if group.best is not None and not group.best.profile
                     and not group.best.preset
                     and _detail_key(group) not in conflicts}
    if len(custom_params) == 1:
        crc["custom"] = _params_dict(next(iter(custom_params)))
    elif len(custom_params) > 1:
        notes.append("Several custom CRC parameter sets were discovered; "
                     "those groups are left in crc.skip.")
        config["_comment"] = " ".join(notes)

    for group in report.groups:
        # crc.overrides and crc.range_overrides both prefer the checksum
        # signal name, so two CRC instances on one frame stay independent.
        detail_key = _detail_key(group)
        best = group.best
        if not group.confident or best is None or detail_key in conflicts:
            if detail_key not in crc["skip"]:
                crc["skip"].append(detail_key)
            continue
        if best.profile:
            crc["message_profiles"][detail_key] = best.profile
            crc["range_overrides"][detail_key] = _range_dict(best.crc_range)
        elif not best.preset:
            # Custom params: inherit crc.custom (only when it is unambiguous).
            if len(custom_params) == 1:
                crc["range_overrides"][detail_key] = _range_dict(best.crc_range)
            else:
                crc["skip"].append(detail_key)
        else:
            crc["overrides"][detail_key] = best.preset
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
    skipped = set(config["crc"].get("skip", []))
    entries = [entry for entry in _dataid_entries(report) if entry[1] not in skipped]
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
