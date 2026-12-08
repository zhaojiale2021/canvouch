"""Reusable verification runner — the single code path behind the CLI and the web app.

``canvouch run`` and the web ``/api/verify`` endpoint must build the protection
map in exactly the same order (DBC selection → DataID → CRC profile config),
otherwise the two front ends would disagree on the same input. This module owns
that order; the CLI keeps only argument parsing and printing, and the web layer
keeps only transport concerns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from crc_checker.config import RunConfig, apply_crc_config
from crc_checker.core.models import CRCParams
from crc_checker.crc.profiles import (load_profiles, profile_hint_supported,
                                      profile_key_from_hint)
from crc_checker.dbc.models import ChannelProtectionMap, DBCProtectionMap
from crc_checker.dbc.parser import (
    parse_all_dbc,
    sample_trace_channels,
    select_best_dbc,
    select_best_dbc_per_channel,
)
from crc_checker.protect.checksum import CRCVerifier
from crc_checker.protect.rolling_counter import RollingCounterVerifier
from crc_checker.trace.reader import TraceReader
from crc_checker.verify.cancellation import CancellationToken, VerificationCancelled
from crc_checker.verify.engine import VerifyEngine
from crc_checker.verify.models import VerifyReport


class RunnerError(ValueError):
    """User-facing setup failure (no DBC, no channel match, missing trace)."""


@dataclass
class ResolvedGroup:  # pylint: disable=too-many-instance-attributes
    """One protection group as it will actually be verified.

    Produced only for the resolved-config view (``canvouch explain`` /
    ``inspect --config``): the values are the final ones after DBC parsing,
    DataID injection, profile selection and per-message overrides.
    """

    channel: int | None
    frame_id: int
    frame_name: str
    pair_suffix: str
    checksum_signal: str
    checksum_bits: int
    algorithm: str
    profile: str
    range_text: str
    dataid: int | None
    dataid_source: str
    rc_signal: str
    rc_limit: int | None
    skip_reason: str = ""

    @property
    def skipped(self) -> bool:
        """True when ``crc.skip`` removed the group from verification entirely."""
        return self.skip_reason == "skip list"

    @property
    def checksum_dropped(self) -> bool:
        """True when only the checksum was dropped; the counter still runs."""
        return self.skip_reason.startswith("checksum dropped")

    @property
    def status(self) -> str:
        """Human-readable outcome of the resolution (what the run will do)."""
        if self.checksum_dropped:
            if self.rc_signal:
                return f"{self.skip_reason}; RC still verified"
            return f"{self.skip_reason}; no counter to verify"
        if self.skipped:
            return "skipped - skip list"
        if not self.checksum_signal:
            return "RC only (no checksum signal)"
        if not self.algorithm:
            return "CRC not configured (RC only)"
        return "verify"


def _range_text(crc_range) -> str:
    """Compact description of a resolved CRC data range."""
    if crc_range is None:
        return "-"
    if crc_range.mode == "custom_range":
        end = "end" if crc_range.end_byte < 0 else str(crc_range.end_byte)
        return f"custom {crc_range.start_byte}..{end}"
    return crc_range.mode


def iter_protection_groups(protection_map):
    """Yield ``(channel, MessageProtection)`` for single and per-channel maps."""
    if isinstance(protection_map, ChannelProtectionMap):
        for channel, pm in protection_map.channel_entries():
            for protections in pm.messages.values():
                for protection in protections:
                    yield channel, protection
        return
    for protections in protection_map.messages.values():
        for protection in protections:
            yield 0, protection


@dataclass
class ProtectionSetup:  # pylint: disable=too-many-instance-attributes
    """Protection map plus what was loaded on the way (for logs, UI and reports)."""

    protection_map: DBCProtectionMap | ChannelProtectionMap
    dbc_names: list[str] = field(default_factory=list)
    channels: dict[int, str] = field(default_factory=dict)  # channel -> DBC file name
    channel_matches: dict[int, tuple[int, int, int]] = field(default_factory=dict)
    dataid_entries: int = 0
    dataid_sheet: str = ""
    dataid_fallback: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)  # human-readable run diagnostics
    resolved_groups: list[ResolvedGroup] = field(default_factory=list)


def build_patterns(cfg: RunConfig) -> dict[str, str] | None:
    """Build the signal-name regex overrides from ``signals.*`` (None = auto-detect)."""
    if not cfg.checksum_pattern and not cfg.rc_pattern:
        return None
    patterns: dict[str, str] = {}
    if cfg.checksum_pattern:
        patterns["checksum"] = cfg.checksum_pattern
    if cfg.rc_pattern:
        patterns["rolling_counter"] = cfg.rc_pattern
    return patterns


def build_algorithms(crc_params: CRCParams | None) -> list:
    """Build the protection algorithm list (CRC + RC).

    The CRC verifier is always present: it resolves the algorithm per message
    (``MessageProtection.crc_params`` overrides the default), so a run whose CRC
    is configured only through ``crc.profiles``/``crc.overrides`` — with no
    global ``crc.preset``/``crc.custom`` — still verifies CRC instead of
    silently dropping it. It returns no verdict for groups without a checksum
    signal or without any CRC parameters.
    """
    algorithms: list = [RollingCounterVerifier()]
    algorithms.insert(0, CRCVerifier(crc_params, None))
    return algorithms


def _basename(path) -> str:
    """Basename that also handles Windows separators when running on POSIX."""
    return Path(str(path).replace("\\", "/")).name


def _sample_channels(trace_samples) -> dict[int, set[int]]:
    """Union the per-channel CAN IDs observed across every trace file.

    Sampling only the first trace left channels (or whole traces) with no map,
    and those frames were then silently unverified while still counted in the
    report. Accepts a single path or a list for compatibility.
    """
    paths = ([trace_samples] if isinstance(trace_samples, str)
             else list(trace_samples or []))
    ch_ids: dict[int, set[int]] = {}
    for path in paths:
        for ch, ids in sample_trace_channels(path, max_frames=1000).items():
            ch_ids.setdefault(ch, set()).update(ids)
    return ch_ids


def _select_dbcs(  # pylint: disable=too-many-locals,too-many-branches
    cfg: RunConfig, dbc_maps: list[DBCProtectionMap],
    trace_samples: str | list[str] | None, notes: list[str],
) -> tuple[DBCProtectionMap | ChannelProtectionMap, dict[int, DBCProtectionMap]]:
    """Pick the protection map: single DBC, merged, or one DBC per trace channel.

    Returns the map together with the per-channel DBC split (empty for the
    single/merged cases, which have no channel dimension).
    """
    if cfg.dbc_channels:
        by_path = {str(Path(path).resolve()): pm
                   for pm in dbc_maps for path in pm.dbc_paths}
        channel_map = ChannelProtectionMap()
        ch_dbc: dict[int, DBCProtectionMap] = {}
        for channel, path in sorted(cfg.dbc_channels.items()):
            pm = by_path.get(str(Path(path).resolve()))
            if pm is None:
                raise RunnerError(
                    f"dbc_channels[{channel}] DBC was not loaded: {path}")
            channel_map.set_channel(channel, pm)
            ch_dbc[channel] = pm
        notes.append("Explicit channel mapping: " + ", ".join(
            f"CH{channel} -> {Path(pm.dbc_paths[0]).name}"
            for channel, pm in sorted(ch_dbc.items())))
        return channel_map, ch_dbc

    if len(dbc_maps) == 1:
        notes.append(f"Using DBC: {Path(dbc_maps[0].dbc_paths[0]).name}")
        return dbc_maps[0], {}

    if cfg.dbc_merge:
        # When every channel can carry frames from every DBC, per-channel
        # selection would drop a DBC — merge them into one map instead.
        merged = dbc_maps[0]
        for other in dbc_maps[1:]:
            merged.merge(other)
        notes.append(f"Merged {len(dbc_maps)} DBCs into one protection map")
        return merged, {}

    if not trace_samples:
        raise RunnerError("Need a trace file to select a DBC per channel.")

    ch_ids = _sample_channels(trace_samples)
    ch_dbc = select_best_dbc_per_channel(dbc_maps, ch_ids)
    if not ch_dbc:
        raise RunnerError("No DBC matches any trace channel.")

    # Channels whose sampled IDs matched no DBC (e.g. a trace that starts with
    # another bus) still get the globally best DBC rather than being silently
    # left unverified; the DLC/frame-id gates keep false positives out.
    all_ids: set[int] = set()
    for ids in ch_ids.values():
        all_ids.update(ids)
    best_global, _, _ = select_best_dbc(dbc_maps, all_ids)
    if best_global is not None:
        for ch in ch_ids:
            ch_dbc.setdefault(ch, best_global)

    channel_map = ChannelProtectionMap()
    for ch, pm in ch_dbc.items():
        channel_map.set_channel(ch, pm)
    # Channels that first appear after the sampling window are absent from
    # ``ch_ids``. Without a fallback they would verify nothing while their
    # frames still counted toward the report — a silently clean result.
    if best_global is not None:
        channel_map.set_fallback(best_global)
    return channel_map, ch_dbc


def _apply_dataid(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    cfg: RunConfig,
    protection_map: DBCProtectionMap | ChannelProtectionMap,
    ch_dbc: dict[int, DBCProtectionMap],
    notes: list[str],
) -> tuple[int, str, int]:
    """Apply DataID entries; per-channel DBCs load their own sheet, CH0 backfills.

    Returns (entries applied, sheet name, number of fallback entries applied).
    """
    if not (cfg.dataid_xlsx or cfg.dataid_json):
        return 0, "", 0

    entries = 0
    sheet = ""
    fallback = 0

    if isinstance(protection_map, ChannelProtectionMap) and ch_dbc:
        # When dataid.json does not exist yet, parse the xlsx directly for each
        # channel. Letting the first channel generate the JSON would make every
        # later channel load *its* sheet (wrong/missing DataIDs).
        json_missing = (bool(cfg.dataid_json)
                        and not Path(cfg.dataid_json).exists())
        ch0_map = None
        applied_keys: set = set()
        for ch, pm in sorted(ch_dbc.items()):
            ch_dbc_name = Path(pm.dbc_paths[0]).name if pm.dbc_paths else ""
            ch_dataid = cfg.load_dataid(dbc_name=ch_dbc_name,
                                        allow_json=not json_missing)
            if ch_dataid and len(ch_dataid) > 0:
                pm.apply_dataid_map(ch_dataid)
                applied_keys.update(key for key, _value in ch_dataid.items())
                if ch == 0:
                    ch0_map = ch_dataid
                if not sheet and ch_dataid.sheet_name:
                    sheet = ch_dataid.sheet_name
                notes.append(f"CH{ch} DataID: {len(ch_dataid)} entries "
                             f"(sheet: {ch_dataid.sheet_name})")
        # CH1/CH2 borrow CH0's DataID for messages without their own sheet.
        if ch0_map:
            for ch, pm in sorted(ch_dbc.items()):
                if ch == 0:
                    continue
                fallback += pm.apply_dataid_map_fallback(ch0_map)
            if fallback:
                notes.append(f"DataID fallback from CH0: {fallback} entries")
        # The map-level fallback (used by channels that first appear after the
        # sampling window) may not be any channel's winner; it still needs its
        # DataIDs or those late frames would be verified without one.
        fallback_map = getattr(protection_map, "fallback", None)
        mapped_ids = {id(pm) for pm in ch_dbc.values()}
        if fallback_map is not None and id(fallback_map) not in mapped_ids:
            fb_name = (Path(fallback_map.dbc_paths[0]).name
                       if fallback_map.dbc_paths else "")
            fb_dataid = cfg.load_dataid(dbc_name=fb_name,
                                        allow_json=not json_missing)
            if fb_dataid and len(fb_dataid) > 0:
                fallback_map.apply_dataid_map(fb_dataid)
                applied_keys.update(
                    key for key, _value in fb_dataid.items())
                notes.append(
                    f"Fallback DBC DataID: {len(fb_dataid)} entries")
        return len(applied_keys), sheet, fallback

    dbc_paths = list(protection_map.dbc_paths)
    if len(dbc_paths) > 1:
        # Merged multi-DBC map: auto-match one sheet per DBC. Looking only at
        # the first DBC dropped the DataIDs of every other DBC's messages.
        dataid_map = cfg.load_dataid_for_dbcs([Path(p).name for p in dbc_paths])
    else:
        dbc_name = Path(dbc_paths[0]).name if dbc_paths else ""
        dataid_map = cfg.load_dataid(dbc_name=dbc_name)
    if dataid_map:
        protection_map.apply_dataid_map(dataid_map)
        entries = len(dataid_map)
        sheet = dataid_map.sheet_name or ""
        detail = f"DataID: {entries} entries"
        if sheet:
            detail += f" (sheet: {sheet})"
        notes.append(detail)
    return entries, sheet, 0


def build_protection_map(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
                         cfg: RunConfig,
                         trace_sample: str | list[str] | None = None,
                         cancellation_token: CancellationToken | None = None,
                         collect_diagnostics: bool = False,
                         ) -> ProtectionSetup:
    """Parse DBCs and apply DataID + CRC configuration.

    Mirrors the order used by ``canvouch run`` (see ``apply_crc_config``).

    Args:
        cfg: Run configuration (paths already resolved).
        trace_sample: Trace file(s) used to pick a DBC per channel. Pass every
            configured trace so a channel that only appears later is still
            mapped. Only needed when several DBCs are configured and
            ``dbc_merge`` is off.
        cancellation_token: Optional cooperative token checked between the
            setup phases (DBC parse, DataID load, CRC config).
        collect_diagnostics: Record one :class:`ResolvedGroup` per protection
            group on ``ProtectionSetup.resolved_groups`` (resolved-config view).
            Off for normal verification runs.

    Raises:
        RunnerError: no DBC configured, or no DBC matches the trace channels.
        VerificationCancelled: cancellation was requested during setup.
    """
    def check_cancelled() -> None:
        if cancellation_token is not None:
            cancellation_token.raise_if_cancelled()

    check_cancelled()
    try:
        dbc_paths = cfg.get_dbc_paths()
    except FileNotFoundError as exc:
        raise RunnerError(str(exc)) from exc
    if not dbc_paths:
        raise RunnerError("No DBC files found. Check 'dbc' or 'dbcs' in the config.")

    notes: list[str] = [f"DBC files: {len(dbc_paths)} file(s)"]
    # File names only: these notes are serialised to the browser by the web
    # API, which must never expose server filesystem paths.
    notes.extend(f"  {_basename(path)}" for path in dbc_paths)

    try:
        dbc_maps = parse_all_dbc(dbc_paths, build_patterns(cfg),
                                 naming=cfg.build_naming_patterns())
    except (FileNotFoundError, ValueError) as exc:
        raise RunnerError(str(exc)) from exc
    check_cancelled()
    protection_map, ch_dbc = _select_dbcs(cfg, dbc_maps, trace_sample, notes)
    check_cancelled()

    channels: dict[int, str] = {}
    channel_matches: dict[int, tuple[int, int, int]] = {}
    if ch_dbc and trace_sample:
        ch_ids = _sample_channels(trace_sample)
        for ch, pm in sorted(ch_dbc.items()):
            name = Path(pm.dbc_paths[0]).name if pm.dbc_paths else ""
            channels[ch] = name
            matched = len(set(pm.all_frame_ids()) & ch_ids.get(ch, set()))
            channel_matches[ch] = (matched, len(pm.all_frame_ids()),
                                   len(ch_ids.get(ch, set())))
            notes.append(
                f"CH{ch} -> {name} ({matched}/{len(pm.all_frame_ids())} IDs, "
                f"{len(ch_ids.get(ch, set()))} trace IDs)")

    dataid_entries, dataid_sheet, dataid_fallback = _apply_dataid(
        cfg, protection_map, ch_dbc, notes)
    check_cancelled()

    # Snapshot every group before config application: ``crc.skip`` removes
    # objects from the map and comment classification may drop the checksum
    # signal, and the resolved-config view must still be able to name them.
    before_config = [
        (channel, protection, protection.checksum_signal is not None)
        for channel, protection in iter_protection_groups(protection_map)
    ] if collect_diagnostics else []

    counts = apply_crc_config(cfg, protection_map)
    check_cancelled()
    for key, label in (
        ("profiles", "E2E profiles applied"),
        ("dataid_lists", "Profile-2 DataIDLists applied"),
        ("dataid_list_dropped", "Profile 2/22 checksums dropped (no DataIDList)"),
        ("profile_unsupported",
         "Checksums dropped (unsupported E2E profile hint)"),
        ("range_overrides", "CRC range overrides applied"),
        ("skip", "CRC skip list removed"),
        ("auto_classify", "CRC auto-classify (DBC comments)"),
        ("overrides", "CRC overrides applied"),
        ("message_profiles", "Per-message E2E profiles applied"),
        ("rc_skip", "RC skip gates applied"),
    ):
        if counts.get(key):
            notes.append(f"{label}: {counts[key]} groups")

    # DataID fallback runs *after* comment classification: the workbook and a
    # DBC comment are explicit per-message values, while dataid.default is a
    # blanket fallback that must only fill groups still without a DataID.
    if cfg.dataid_default is not None:
        applied = protection_map.apply_dataid_default(cfg.dataid_default)
        if applied:
            notes.append(f"DataID default (0x{cfg.dataid_default:04X}): "
                         f"{applied} groups")

    resolved_groups: list[ResolvedGroup] = []
    if collect_diagnostics:
        merged_profiles = load_profiles(cfg.crc_profiles)
        present = {id(protection) for _, protection
                   in iter_protection_groups(protection_map)}
        for channel, protection, had_checksum in before_config:
            if id(protection) not in present:
                skip_reason = "skip list"
            elif had_checksum and protection.checksum_signal is None:
                if not profile_hint_supported(protection.crc_profile,
                                              merged_profiles):
                    skip_reason = (
                        "checksum dropped (unsupported E2E profile: "
                        f"{protection.crc_profile})")
                elif (profile_key_from_hint(protection.e2e_profile) in ("p02", "p22")
                        and protection.dataid_list is None):
                    skip_reason = "checksum dropped (Profile 2/22: no DataIDList)"
                else:
                    skip_reason = "checksum dropped (DBC comment: not computable)"
            else:
                skip_reason = ""
            resolved_groups.append(
                _resolved_group(channel, protection, skip_reason))

    return ProtectionSetup(
        protection_map=protection_map,
        dbc_names=[Path(p).name for p in dbc_paths],
        channels=channels,
        channel_matches=channel_matches,
        dataid_entries=dataid_entries,
        dataid_sheet=dataid_sheet,
        dataid_fallback=dataid_fallback,
        counts=counts,
        notes=notes,
        resolved_groups=resolved_groups,
    )


def _resolved_group(channel: int | None, protection,
                    skip_reason: str = "") -> ResolvedGroup:
    """Build the resolved-config row for one protection group."""
    signal = protection.checksum_signal
    rc_signal = protection.rolling_counter_signal
    if rc_signal is None:
        rc_limit = None
    elif protection.rc_max_valid is not None:
        rc_limit = protection.rc_max_valid
    else:
        rc_limit = (1 << rc_signal.length) - 1
    return ResolvedGroup(
        channel=channel,
        frame_id=protection.frame_id,
        frame_name=protection.frame_name,
        pair_suffix=protection.pair_suffix,
        checksum_signal=signal.name if signal else "",
        checksum_bits=signal.length if signal else 0,
        algorithm=protection.crc_params.name if protection.crc_params else "",
        profile=protection.e2e_profile or protection.crc_profile,
        range_text=_range_text(protection.crc_range),
        dataid=protection.dataid,
        dataid_source=protection.dataid_source,
        rc_signal=rc_signal.name if rc_signal else "",
        rc_limit=rc_limit,
        skip_reason=skip_reason,
    )


def run_trace(protection_map, algorithms: list, trace_path: str,  # pylint: disable=too-many-arguments,too-many-positional-arguments
              frame_ids: list[int] | None = None,
              max_frames: int | None = None,
              progress_callback=None,
              cancellation_token: CancellationToken | None = None) -> VerifyReport:
    """Verify one trace file and return its report.

    ``progress_callback`` receives every completed eligible frame count. A
    cancellation request takes effect at the next eligible frame boundary.
    """
    engine = VerifyEngine(protection_map, algorithms)
    with TraceReader(trace_path) as reader:
        report = engine.run(reader, frame_ids=frame_ids, max_frames=max_frames,
                            progress_callback=progress_callback,
                            cancellation_token=cancellation_token)
    report.dbc_paths = protection_map.dbc_paths
    return report


# pylint: disable=too-many-locals
def run_config(cfg: RunConfig, trace_paths: list[str] | None = None,
               progress_callback=None,
               frame_progress_callback=None,
               cancellation_token: CancellationToken | None = None
               ) -> tuple[ProtectionSetup, list[VerifyReport]]:
    """Build the protection map from ``cfg`` and verify every configured trace.

    Args:
        cfg: Run configuration.
        trace_paths: Trace files to verify; defaults to ``cfg.get_trace_paths()``.
        progress_callback: Optional ``callback(done, total)`` per trace file.
            This existing callback is called after each trace completes.
        frame_progress_callback: Optional ``callback(processed, None)`` called
            after every eligible frame completes, including frames without
            protection groups.
        cancellation_token: Optional cooperative token checked by the frame
            loop; DBC and trace parser/setup stages are not interruptible.

    Returns:
        (setup, reports) — one report per trace file, in input order.
    """
    # Comment-driven classification gets its fallback from the comment itself
    # (``build_crc_params_from_comment``); groups without a comment must stay
    # RC-only instead of being verified against a guessed CRC8 preset. A
    # global ``crc.preset``/``crc.custom`` still applies as before.
    paths = list(trace_paths) if trace_paths else cfg.get_trace_paths()
    if not paths:
        raise RunnerError("No trace files to verify.")

    # Sample every trace (not just the first): a channel that only appears in a
    # later file would otherwise be silently unmapped/unverified.
    setup = build_protection_map(cfg, trace_sample=paths,
                                 cancellation_token=cancellation_token)
    algorithms = build_algorithms(cfg.build_crc_params())

    reports = []
    processed_offset = 0
    for index, trace_path in enumerate(paths):
        if cancellation_token is not None:
            cancellation_token.raise_if_cancelled(processed_offset)
        trace_callback = None
        if frame_progress_callback:
            def _make_trace_callback(base_offset):
                def callback(done, total):
                    frame_progress_callback(base_offset + done, total)
                return callback

            trace_callback = _make_trace_callback(processed_offset)
        try:
            report = run_trace(
                setup.protection_map, algorithms, trace_path,
                frame_ids=cfg.frame_ids, max_frames=cfg.max_frames,
                progress_callback=trace_callback,
                cancellation_token=cancellation_token)
        except VerificationCancelled as exc:
            exc.processed_frames += processed_offset
            raise
        reports.append(report)
        processed_offset += report.total_frames
        if progress_callback:
            progress_callback(index + 1, len(paths))
    return setup, reports
