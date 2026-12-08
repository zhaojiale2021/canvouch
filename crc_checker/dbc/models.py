"""Data models for DBC-parsed protection signal information."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from crc_checker.core.models import CRCParams, CRCRange, VALID_RANGE_MODES
from crc_checker.dbc.profile_support import (
    apply_profile_layout as _apply_profile_layout,
    assign_profile as _assign_profile,
)


@dataclass
class SignalInfo:
    """Extracted information about a single protection signal from DBC."""
    name: str                # "Checksum_ACC1"
    start_bit: int           # bit position within payload
    length: int              # bit length (8 for CRC8, 4 for RC)
    byte_order: str = "little_endian"  # "little_endian" or "big_endian"
    # Multiplexed signals only apply when the multiplexor carries this value.
    mux_value: int | None = None
    mux_signal: "SignalInfo | None" = None


@dataclass
class MessageProtection:  # pylint: disable=too-many-instance-attributes
    """Protection information for one CAN message.

    A message may have multiple protection groups (e.g., ACC1, ACC2).
    Each group is a (checksum, rolling_counter) pair identified by a common suffix.
    """
    frame_id: int
    frame_name: str
    dlc: int
    pair_suffix: str = ""                                      # e.g. "ACC1"
    checksum_signal: SignalInfo | None = None
    rolling_counter_signal: SignalInfo | None = None
    crc_params: CRCParams | None = None                        # Algorithm (set by user/config)
    crc_range: CRCRange | None = None                          # Data range (set by user/config)
    dataid: int | None = None                                  # 16-bit DataID from AUTOSAR E2E
    dataid_name: str = ""            # Entry name matched in DataIDMap (msg/signal name)
    dataid_source: str = ""          # Where the value came from (workbook/default/comment)
    # Profile 2/22: 16-byte DataIDList indexed by the counter low nibble.
    # Supplied per message through crc.dataid_lists.
    dataid_list: bytes | None = None
    crc_profile: str = ""               # Profile hint from DataID (e.g. "Profile 1A")
    e2e_profile: str = ""               # Resolved E2E profile name (e.g. "Profile 5")
    checksum_comment: str = ""          # DBC comment of the checksum signal
    frame_protection_count: int = 1                            # How many protection groups
    rc_max_valid: int | None = None                            # Max RC before wrap
    rc_max_delta: int | None = None                            # Max accepted counter jump
    # A silence longer than this (seconds) starts a new counter baseline
    # instead of reporting a sequence error (late join / bus-off recovery).
    rc_resync_after_s: float | None = None
    # A silence longer than this many observed message periods also starts a
    # new baseline; None disables cycle-time awareness.
    rc_cycle_gap_factor: float | None = None
    # (byte offset, mask, value): skip counter verification when
    # ``(data[offset] & mask) == value``. Protocol companion frames repeat the
    # previous counter (e.g. CanTSyn FUP repeats the SYNC sequence counter),
    # so checking them as an increment produces false STALE verdicts.
    rc_skip_when: tuple[int, int, int] | None = None
    dbc_source: str = ""                                       # Source DBC file name


class ProtectionMapOps:  # pylint: disable=protected-access
    """Shared ``apply_*`` API for single- and per-channel protection maps.

    The mutation itself lives on :class:`DBCProtectionMap`; this mixin fans the
    call out over every underlying map and sums the per-map counts. Subclasses
    provide :meth:`_maps`.
    """

    def _maps(self) -> list["DBCProtectionMap"]:
        """Underlying single-DBC maps this view applies operations to."""
        raise NotImplementedError

    def iter_groups(self):
        """Yield every protection group across all underlying maps.

        ``ChannelProtectionMap.messages`` is a flattened, first-map-wins view;
        diagnostics that must not miss a channel use this iterator instead.
        """
        for pm in self._maps():
            for protections in pm.messages.values():
                yield from protections

    def apply_crc_params(self, params):
        """Apply the same CRC params to every protection group."""
        for pm in self._maps():
            pm._apply_crc_params(params)

    def apply_comment_classification(self, default_params=None,
                                     fallback_range=None,
                                     profiles=None) -> int:
        """Auto-classify checksum algorithms from DBC comments."""
        return sum(pm._apply_comment_classification(default_params,
                                                    fallback_range, profiles)
                   for pm in self._maps())

    def apply_crc_overrides(self, overrides: dict) -> int:
        """Apply per-message CRC preset overrides."""
        return sum(pm._apply_crc_overrides(overrides) for pm in self._maps())

    def apply_crc_range(self, crc_range):
        """Apply one CRC range to every protection group."""
        for pm in self._maps():
            pm._apply_crc_range(crc_range)

    def apply_dataid_map(self, dataid_map) -> int:
        """Apply DataID entries to every protection group."""
        return sum(pm._apply_dataid_map(dataid_map) for pm in self._maps())

    def apply_dataid_map_fallback(self, dataid_map) -> int:
        """Apply DataID entries only where no DataID is set yet."""
        return sum(pm._apply_dataid_map_fallback(dataid_map) for pm in self._maps())

    def apply_dataid_default(self, default: int) -> int:
        """Apply a fallback DataID to groups without one."""
        return sum(pm._apply_dataid_default(default) for pm in self._maps())

    def apply_dataid_lists(self, lists: dict) -> int:
        """Apply per-message 16-byte DataIDLists (Profile 2)."""
        return sum(pm._apply_dataid_lists(lists) for pm in self._maps())

    def apply_profile_crc_params(self, default_params, profile_overrides=None):
        """Apply legacy profile-based CRC params."""
        for pm in self._maps():
            pm._apply_profile_crc_params(default_params, profile_overrides)

    def apply_profiles(self, profiles: dict, select_by_width: bool = False,
                       default_key: str | None = None) -> int:
        """Apply E2E profiles to every protection group."""
        return sum(pm._apply_profiles(profiles, select_by_width, default_key)
                   for pm in self._maps())

    def apply_unsupported_profile_skip(self, profiles: dict) -> int:
        """Drop checksums whose DataID hint names an unimplemented profile."""
        return sum(pm._apply_unsupported_profile_skip(profiles)
                   for pm in self._maps())

    def apply_message_profiles(self, overrides: dict, profiles: dict) -> int:
        """Apply explicitly configured E2E profiles per message."""
        return sum(pm._apply_message_profiles(overrides, profiles)
                   for pm in self._maps())

    def apply_range_overrides(self, overrides: dict) -> int:
        """Apply per-message/signal CRC range overrides."""
        return sum(pm._apply_range_overrides(overrides) for pm in self._maps())

    def apply_skip(self, entries) -> int:
        """Drop protection groups listed in the skip config."""
        return sum(pm._apply_skip(entries) for pm in self._maps())

    def apply_rc_config(self, max_valid=None, max_delta=None,
                        resync_after_s=None, cycle_gap_factor=None):
        """Apply global rolling-counter limits to every protection group."""
        for pm in self._maps():
            pm._apply_rc_config(max_valid, max_delta, resync_after_s,
                                cycle_gap_factor)

    def apply_rc_skip(self, overrides: dict) -> int:
        """Apply per-message rolling-counter skip gates."""
        return sum(pm._apply_rc_skip(overrides) for pm in self._maps())


@dataclass
class DBCProtectionMap(ProtectionMapOps):
    """Complete map of all protection signals across all messages."""
    dbc_paths: list[str] = field(default_factory=list)
    messages: dict[int, list[MessageProtection]] = field(default_factory=dict)
    # key = frame_id, value = list of protection groups within that message

    def _maps(self) -> list["DBCProtectionMap"]:
        return [self]

    @property
    def dbc_path(self) -> str:
        """Backward-compat: joined display string of all DBC paths."""
        return ", ".join(self.dbc_paths)

    @dbc_path.setter
    def dbc_path(self, value: str):
        """Backward-compat setter: sets dbc_paths to a single-element list."""
        self.dbc_paths = [value] if value else []

    def get_protections(self, frame_id: int, channel: int = 0) -> list[MessageProtection]:  # pylint: disable=unused-argument
        """Get all protection groups for a given CAN ID.

        The channel parameter is accepted for API compatibility with
        ChannelProtectionMap but ignored (single-DBC mode applies to all channels).
        """
        return self.messages.get(frame_id, [])

    def all_frame_ids(self) -> list[int]:
        """Get all CAN IDs that have protection signals."""
        return list(self.messages.keys())

    def channel_frame_ids(self) -> dict[int | None, set[int]]:
        """Protected CAN IDs keyed by channel (``None`` = applies everywhere)."""
        return {None: set(self.messages)}

    def channel_dbc_names(self) -> dict[int | None, str]:
        """DBC display names keyed by channel (``None`` = applies everywhere)."""
        name = Path(self.dbc_paths[0]).name if self.dbc_paths else ""
        return {None: name}

    def _apply_crc_params(self, params: CRCParams):
        """Apply the same CRC params to all protection groups."""
        for prot_list in self.messages.values():
            for prot in prot_list:
                prot.crc_params = params

    def _apply_comment_classification(self, default_params=None,  # pylint: disable=too-many-statements
                                     fallback_range: CRCRange | None = None,
                                     profiles: dict | None = None) -> int:
        """Auto-classify checksum algorithms from DBC comments.

        ``fallback_range`` is the run-wide range (before any profile was
        applied). A group whose profile came from the *width* rule only has a
        guessed layout; the DBC comment is more specific and may reclassify the
        algorithm, in which case the guessed profile's range/byte-swap must be
        dropped too (otherwise e.g. a SUM comment keeps Profile 5's 0..56 range
        and byte-swap and every frame fails). Explicit DataID-Remark profiles
        (``crc_profile``) still win over the comment.

        Comments that describe an external algorithm or a sub-byte checksum
        cannot be computed; those checksum signals are dropped (the rolling
        counter stays) instead of being verified with the global default.
        """
        # pylint: disable=import-outside-toplevel,too-many-branches,too-many-locals
        from crc_checker.crc.classify import (
            build_crc_params_from_comment, classify_crc_algo,
            parse_dataid_from_comment, parse_sum_byte_range,
        )
        from crc_checker.crc.profiles import (
            BUILTIN_PROFILES, load_profiles, profile_key_from_hint,
        )
        profiles = profiles or load_profiles({})

        applied = 0

        for prot_list in self.messages.values():
            for prot in prot_list:
                if not prot.checksum_signal or not prot.checksum_comment:
                    continue
                # An explicit DataID-profile hint ("Profile Variant 1A") owns
                # the algorithm and layout; only classify groups without one.
                if prot.crc_profile:
                    continue
                algo = classify_crc_algo(prot.checksum_comment)
                if algo == 'skip':
                    # Algorithm described in an external file: we cannot
                    # compute it, so it must not be verified with the global
                    # default (that produced guaranteed false failures). Drop
                    # only the checksum; the rolling counter is still valid.
                    prot.checksum_signal = None
                    applied += 1
                    continue
                if algo in ('p01', 'p01a', 'p01l', 'p01n', 'p11', 'p11n'):
                    # Profile 1 variants: DataID parsed from the comment
                    # ("DataID：0x00EB"). The DataID workbook is applied first
                    # and is the explicit artifact, so the comment only fills
                    # groups the workbook did not cover.
                    dataid = parse_dataid_from_comment(prot.checksum_comment)
                    if dataid is not None and prot.dataid is None:
                        prot.dataid = dataid
                        prot.dataid_source = "DBC comment"
                if algo in ('p01a', 'p01l', 'p01n', 'p02', 'p04', 'p05', 'p06',
                            'p07', 'p08', 'p11', 'p11n', 'p22'):
                    # The comment names an E2E profile. When the profile table
                    # selected it already, that group owns params/range/DataID;
                    # with auto_classify alone it never ran, and keeping the
                    # global preset would fail every frame — apply the built-in.
                    if profile_key_from_hint(prot.e2e_profile) != algo:
                        profile = profiles.get(algo, BUILTIN_PROFILES[algo])
                        prot.crc_params = profile.to_params()
                        prot.e2e_profile = profile.name
                        _apply_profile_layout(prot, profile, fallback_range)
                        applied += 1
                    continue
                if prot.checksum_signal.length < 8:
                    # sub-byte checksum (e.g. nibble) — not auto-verifiable;
                    # same treatment as an externally specified algorithm.
                    prot.checksum_signal = None
                    applied += 1
                    continue
                if algo == 'crc8' and prot.e2e_profile and prot.crc_params is not None:
                    # A generic "CRC"/"Checksum" mention only restates that the
                    # signal is a checksum; it must not downgrade a profile that
                    # was selected from the signal width. In particular a
                    # 16-bit P05 group would otherwise become CRC8/SAE-J1850
                    # over the global range and fail on every frame.
                    if prot.crc_params.width != 8:
                        continue
                if prot.e2e_profile and fallback_range is not None:
                    # Width-selected profile was a guess; the comment now
                    # decides the algorithm, so its range/layout no longer
                    # applies. A P01 comment that confirms the width guess
                    # keeps the applied P01 layout (including any custom
                    # counter_max_valid from crc.profiles).
                    confirmed_p01 = (
                        algo == 'p01'
                        and profile_key_from_hint(prot.e2e_profile) == 'p01')
                    if not confirmed_p01:
                        prot.crc_range = fallback_range
                        prot.e2e_profile = ""
                        # The counter limit was inferred from the guessed
                        # profile, not configured: a reclassified SUM8/CRC8
                        # message may use the full 0..15 range. A deliberate
                        # restriction belongs in the global rc.max_valid,
                        # which is applied after classification.
                        prot.rc_max_valid = None
                        # The delta limit came from the guessed profile too;
                        # let the global rc.max_delta apply instead.
                        prot.rc_max_delta = None
                if algo == 'p01':
                    if profile_key_from_hint(prot.e2e_profile) != 'p01':
                        # Comment-only P01 (no profile table): apply the
                        # configured (or built-in) P01 layout and counter limit.
                        profile = profiles.get('p01', BUILTIN_PROFILES['p01'])
                        _apply_profile_layout(prot, profile, fallback_range)
                        prot.e2e_profile = profile.name
                elif (algo in ('sum_xor', 'sum') and prot.dlc > 8
                        and (prot.crc_range is None
                             or prot.crc_range.mode in ("exclude_crc",
                                                        "full_payload"))):
                    # Multi-segment CAN FD: the global "exclude_crc" fallback would
                    # sum the whole frame, but each checksum only covers the byte
                    # range its comment names (multi-segment frames: byte1..7,
                    # byte9..15, byte17..23, …). An explicit range still wins.
                    byte_range = parse_sum_byte_range(prot.checksum_comment)
                    if byte_range is not None:
                        prot.crc_range = CRCRange(
                            mode="custom_range",
                            start_byte=byte_range[0], end_byte=byte_range[1] + 1)
                params = build_crc_params_from_comment(
                    prot.checksum_comment, default_params)
                if params is not None:
                    prot.crc_params = params
                    applied += 1
        return applied

    def _apply_crc_overrides(self, overrides: dict) -> int:
        """Apply config-driven per-message CRC algorithm overrides.

        Keys may be frame IDs (``"0x287"``, ``287``), frame names
        (``"ICM_5"``) or checksum signal names (``"CCU_1_CRC_2"``, most
        specific first); values are preset names (see
        ``crc_checker.crc.presets.get_preset``). Applied after comment
        auto-classification so explicit overrides always win.

        Returns:
            Number of protection groups that received an override.
        """
        # pylint: disable=import-outside-toplevel
        from crc_checker.crc.presets import get_preset

        by_id: dict[int, CRCParams] = {}
        by_name: dict[str, CRCParams] = {}
        for key, preset in (overrides or {}).items():
            params = get_preset(preset)  # raises KeyError for unknown presets
            if isinstance(key, int):
                by_id[key] = params
                continue
            key_str = str(key)
            try:
                by_id[int(key_str, 0)] = params  # "0x287" or "647"
            except ValueError:
                by_name[key_str] = params

        applied = 0
        for prot_list in self.messages.values():
            for prot in prot_list:
                params = None
                if prot.checksum_signal:
                    params = by_name.get(prot.checksum_signal.name)
                if params is None and prot.frame_name:
                    params = by_name.get(prot.frame_name)
                if params is None:
                    params = by_id.get(prot.frame_id)
                if params is not None:
                    prot.crc_params = params
                    applied += 1
        return applied

    def _apply_crc_range(self, crc_range: CRCRange):
        """Apply the same CRC range to all protection groups."""
        for prot_list in self.messages.values():
            for prot in prot_list:
                prot.crc_range = crc_range

    def _apply_dataid_map(self, dataid_map):
        """Apply DataID values from a DataIDMap to matching protection groups.

        Match strategy (tried in order):
        0. Normalized checksum signal name — rows where the DataID remark names
           the CRC signal ("CCU_1_CRC2" vs DBC "CCU_1_CRC_2")
        1. Exact match by (frame_id, checksum_signal_name) — signal-name layout
        2. Exact match by (frame_id, frame_name) — message-name layout
        3. Match by (frame_id, pair_suffix) — fallback for suffix-based naming
        4. Fuzzy match: if frame_name contains the DataID signal name, or vice versa

        Also stores profile info (e.g. "Profile 1A") from DataID entries.
        """
        # pylint: disable=too-many-locals,too-many-branches
        # Pre-build a reverse index: frame_id → list of (signal_name, dataid, profile)
        rev_index: dict[int, list[tuple[str, int, str]]] = {}
        for (fid, sig), did in dataid_map.items():
            if fid not in rev_index:
                rev_index[fid] = []
            profile = dataid_map.get_profile(fid, sig) or ""
            rev_index[fid].append((sig, did, profile))

        def _try_lookup(fid, key):
            """Try exact lookup in DataIDMap."""
            did = dataid_map.get(fid, key)
            if did is not None:
                return did, dataid_map.get_profile(fid, key) or ""
            return None, ""

        applied = 0
        for prot_list in self.messages.values():
            for prot in prot_list:
                if not prot.checksum_signal:
                    continue
                dataid = None
                profile = ""
                matched_name = ""

                # Strategy 0: exact checksum signal name match (more specific
                # than the normalized match below — both may exist with
                # different values after merging several workbook sheets).
                if prot.checksum_signal:
                    dataid, profile = _try_lookup(
                        prot.frame_id, prot.checksum_signal.name)
                    if dataid is not None:
                        matched_name = prot.checksum_signal.name

                # Strategy 1: normalized checksum signal name (multi-CRC:
                # the DataID Remark holds "CCU_1_CRC2", the DBC signal is
                # "CCU_1_CRC_2" — same name modulo underscores/case)
                if dataid is None and prot.checksum_signal:
                    dataid = dataid_map.get_normalized(
                        prot.frame_id, prot.checksum_signal.name)
                    if dataid is not None:
                        profile = dataid_map.get_profile_normalized(
                            prot.frame_id, prot.checksum_signal.name) or ""
                        matched_name = prot.checksum_signal.name

                # Strategy 2: match by pair_suffix. More specific than the
                # frame name: a multi-CRC message may have a different DataID
                # per instance, and the pair suffix identifies the instance.
                if dataid is None and prot.pair_suffix:
                    dataid, profile = _try_lookup(prot.frame_id, prot.pair_suffix)
                    if dataid is not None:
                        matched_name = prot.pair_suffix

                # Strategy 3: match by frame/message name
                if dataid is None and prot.frame_name:
                    dataid, profile = _try_lookup(prot.frame_id, prot.frame_name)
                    if dataid is not None:
                        matched_name = prot.frame_name

                # Strategy 4: fuzzy substring match in reverse index. Only for
                # messages with a single protection group: on a multi-CRC
                # message a workbook entry named after one instance must not
                # be handed to the other instances.
                if (dataid is None and prot.frame_id in rev_index
                        and prot.frame_protection_count <= 1):
                    fname = prot.frame_name.lower()
                    for sig, did, prof in rev_index[prot.frame_id]:
                        sig_lower = sig.lower()
                        # An empty frame_name would substring-match ANY signal
                        # and hand the frame an unrelated DataID.
                        if fname and (sig_lower in fname or fname in sig_lower):
                            dataid, profile = did, prof
                            matched_name = sig
                            break

                if dataid is not None:
                    prot.dataid = dataid
                    prot.dataid_name = matched_name
                    prot.crc_profile = profile
                    prot.dataid_source = (
                        f"workbook ({dataid_map.sheet_name})"
                        if dataid_map.sheet_name else "workbook")
                    applied += 1
        return applied

    def _apply_dataid_default(self, default: int) -> int:
        """Fill protection groups without DataID with a default value.

        Used when DataID is not configured for some messages (e.g.
        APA_246h with 'No ASIL' DataID → use 0x0000).

        Returns:
            Number of groups that received the default value.
        """
        applied = 0
        for prot_list in self.messages.values():
            for prot in prot_list:
                if prot.checksum_signal and prot.dataid is None:
                    prot.dataid = default
                    prot.dataid_source = "default"
                    applied += 1
        return applied

    def _apply_dataid_map_fallback(self, dataid_map) -> int:
        """Apply DataID only to protection groups that currently have dataid=None.

        Used for multi-channel fallback: CH1/CH2 borrow DataID from CH0
        for messages that couldn't find their own DataID but share the same
        (frame_id, checksum_signal_name) as CH0.

        Also copies profile info for matched entries.
        """
        applied = 0
        for prot_list in self.messages.values():
            for prot in prot_list:
                if prot.checksum_signal and prot.dataid is None:
                    dataid = dataid_map.get(prot.frame_id, prot.checksum_signal.name)
                    if dataid is not None:
                        prot.dataid = dataid
                        prot.dataid_name = prot.checksum_signal.name
                        prot.crc_profile = dataid_map.get_profile(
                            prot.frame_id, prot.checksum_signal.name) or ""
                        prot.dataid_source = "CH0 fallback"
                        applied += 1
        return applied

    def _apply_profile_crc_params(self, default_params, profile_overrides=None):
        """Apply CRC params per protection group based on crc_profile.

        Protection groups with crc_profile containing "Profile 1" get
        CRC8/SAE-J1850-ZERO (init=0x00, xor=0x00). All others use the
        default params.

        Args:
            default_params: CRCParams for the default profile (e.g. Profile 5).
            profile_overrides: Optional dict mapping profile pattern → CRCParams.
                               Defaults to {"Profile 1": CRC8/SAE-J1850-ZERO}.
        """
        # pylint: disable=import-outside-toplevel
        from crc_checker.crc.presets import get_preset

        if profile_overrides is None:
            profile_overrides = {
                "profile 1": get_preset("CRC8/SAE-J1850-ZERO"),
            }

        for prot_list in self.messages.values():
            for prot in prot_list:
                if prot.crc_profile and "profile 1" in prot.crc_profile.lower():
                    # Profile 1 → CRC8/SAE-J1850-ZERO. A custom override dict
                    # may only define some keys — fall back to the default
                    # instead of raising KeyError mid-map-build.
                    prot.crc_params = (
                        profile_overrides.get("profile 1") or default_params)
                else:
                    # Default → Profile 5 (CRC8/SAE-J1850)
                    prot.crc_params = default_params

    def _apply_profiles(self, profiles: dict, select_by_width: bool = False,
                       default_key: str | None = None) -> int:
        """Apply per-group E2E profile settings (algorithm + range + DataID layout).

        The profile for a group is chosen from, in order:

        1. the group's ``crc_profile`` hint (e.g. "Profile Variant 1A" from the
           DataID Remark column),
        2. the checksum signal width when ``select_by_width`` is set
           (2-byte CRC → Profile 5, 1-byte CRC → Profile 1),
        3. ``default_key``.

        Groups without a matching profile keep the global config settings.
        Call this *after* ``apply_crc_range`` so profile ranges win, and before
        ``apply_crc_overrides`` so explicit per-message presets still win.

        Returns:
            Number of groups that received a profile.
        """
        # pylint: disable=import-outside-toplevel
        from crc_checker.crc.profiles import (
            profile_key_from_hint, profile_key_from_width,
        )

        applied = 0
        for prot_list in self.messages.values():
            for prot in prot_list:
                key = profile_key_from_hint(prot.crc_profile)
                if key is not None and key not in profiles:
                    # An explicit hint for an unimplemented profile (e.g.
                    # "Profile 9") must not be downgraded to the width guess:
                    # that verifies frames with a plausible-but-wrong layout.
                    # ``apply_unsupported_profile_skip`` drops the checksum.
                    continue
                if key is None and select_by_width and prot.checksum_signal:
                    key = profile_key_from_width(prot.checksum_signal.length)
                if key is None:
                    key = default_key
                profile = profiles.get(key) if key else None
                if profile is None:
                    continue
                _assign_profile(prot, profile)
                applied += 1
        return applied

    def _apply_unsupported_profile_skip(self, profiles: dict) -> int:
        """Drop checksums whose explicit profile hint cannot be computed.

        The DataID Remark column may name a profile this build does not
        implement (e.g. "Profile 9"). Keeping the global/default CRC would
        verify every frame with a plausible-but-wrong layout, so the checksum
        is dropped (the rolling counter is still verified) — the same
        treatment as an externally specified algorithm.

        Returns:
            Number of checksum signals dropped.
        """
        # pylint: disable=import-outside-toplevel
        from crc_checker.crc.profiles import profile_hint_supported

        dropped = 0
        for prot_list in self.messages.values():
            for prot in prot_list:
                if not prot.checksum_signal or not prot.crc_profile:
                    continue
                if not profile_hint_supported(prot.crc_profile, profiles):
                    prot.checksum_signal = None
                    dropped += 1
        return dropped

    def _apply_message_profiles(self, overrides: dict, profiles: dict) -> int:
        """Assign an explicitly configured E2E profile to matching groups.

        ``crc.message_profiles`` is for messages whose DBC comment does not
        name the profile (e.g. a bare ``"CRC"`` comment on a CanTSyn message
        whose layout is Profile 2). Applied after auto-classification so it
        wins over a generic comment, and before DataIDLists so a P02/P22 group
        can receive its list.

        Keys may be frame IDs, frame names or checksum signal names (most
        specific first); values are resolved profile keys.

        Returns:
            Number of groups that received a profile.
        """
        # pylint: disable=import-outside-toplevel
        from crc_checker.crc.profiles import profile_key_from_hint

        def _resolve(value: str):
            """Profile by key, case-insensitive key, or hint ("Profile 2")."""
            return (profiles.get(value) or profiles.get(value.lower())
                    or profiles.get(profile_key_from_hint(value) or ""))

        by_id: dict[int, str] = {}
        by_name: dict[str, str] = {}
        for key, profile_key in (overrides or {}).items():
            if isinstance(key, int):
                by_id[key] = profile_key
                continue
            key_str = str(key)
            try:
                by_id[int(key_str, 0)] = profile_key
            except ValueError:
                by_name[key_str] = profile_key

        applied = 0
        for prot_list in self.messages.values():
            for prot in prot_list:
                key = None
                if prot.checksum_signal:
                    key = by_name.get(prot.checksum_signal.name)
                if key is None and prot.frame_name:
                    key = by_name.get(prot.frame_name)
                if key is None:
                    key = by_id.get(prot.frame_id)
                if key is None:
                    continue
                profile = _resolve(key)
                if profile is None:
                    raise ValueError(
                        f"crc.message_profiles: unknown profile '{key}' for "
                        f"{prot.frame_name or prot.frame_id}")
                _assign_profile(prot, profile)
                applied += 1
        return applied

    def _apply_range_overrides(self, overrides: dict) -> int:
        """Apply per-group CRC range overrides (e.g. a second E2E segment).

        ``CCU_1`` (0x1AE) carries two E2E instances whose CRC covers
        different byte ranges — CRC_1 protects bytes 0..12, CRC_2 protects
        bytes 13..31 — so a single global ``range`` cannot describe both.

        Keys may be frame IDs (``"0x1AE"``, ``430``), frame names
        (``"CCU_1"``) or checksum signal names (``"CCU_1_CRC_2"``, most
        specific first); values are dicts with ``mode`` / ``start_byte`` /
        ``end_byte``. DataID layout (position, byte order, byte swap) is
        inherited from the group's current range.

        Returns:
            Number of groups that received an override.
        """
        by_id: dict[int, dict] = {}
        by_name: dict[str, dict] = {}
        for key, spec in (overrides or {}).items():
            if isinstance(key, int):
                by_id[key] = spec
                continue
            key_str = str(key)
            try:
                by_id[int(key_str, 0)] = spec
            except ValueError:
                by_name[key_str] = spec

        applied = 0
        for prot_list in self.messages.values():
            for prot in prot_list:
                spec = None
                if prot.checksum_signal:
                    spec = by_name.get(prot.checksum_signal.name)
                if spec is None and prot.frame_name:
                    spec = by_name.get(prot.frame_name)
                if spec is None:
                    spec = by_id.get(prot.frame_id)
                if spec is None:
                    continue
                base = prot.crc_range or CRCRange()
                mode = spec.get("mode", base.mode)
                if mode not in VALID_RANGE_MODES:
                    raise ValueError(
                        f"Unknown CRC range mode '{mode}' for "
                        f"{prot.frame_name or prot.frame_id}. Expected one of: "
                        f"{', '.join(sorted(VALID_RANGE_MODES))}")
                prot.crc_range = replace(
                    base,
                    mode=mode,
                    start_byte=spec.get("start_byte", base.start_byte),
                    end_byte=spec.get("end_byte", base.end_byte),
                )
                applied += 1
        return applied

    def _apply_dataid_lists(self, lists: dict) -> int:
        """Assign 16-byte DataIDLists to matching protection groups (Profile 2/22).

        Keys may be frame IDs (``"0x123"``/``291``), frame names
        (``"Msg_P02"``), pair suffixes or checksum signal names (most specific
        first). Values are already-parsed 16-byte sequences; the counter low
        nibble selects the entry that enters the CRC at verification time.

        Returns:
            Number of groups that received a list.
        """
        # pylint: disable=import-outside-toplevel
        from crc_checker.crc.profiles import profile_key_from_hint

        by_id: dict[int, bytes] = {}
        by_name: dict[str, bytes] = {}
        for key, value in (lists or {}).items():
            if isinstance(key, int):
                by_id[key] = bytes(value)
                continue
            key_str = str(key)
            try:
                by_id[int(key_str, 0)] = bytes(value)
            except ValueError:
                by_name[key_str] = bytes(value)

        applied = 0
        for prot_list in self.messages.values():
            for prot in prot_list:
                # A DataIDList only makes sense for Profile 2/22 (or a custom
                # profile that opted in via dataid_list_index_byte). A message
                # may mix profiles, so never hand the list to a P05 group.
                uses_list = (
                    profile_key_from_hint(prot.e2e_profile) in ('p02', 'p22')
                    or (prot.crc_range is not None
                        and prot.crc_range.dataid_list_index_byte >= 0))
                if not uses_list:
                    continue
                spec = None
                if prot.checksum_signal:
                    spec = by_name.get(prot.checksum_signal.name)
                if spec is None and prot.frame_name:
                    spec = by_name.get(prot.frame_name)
                if spec is None and prot.pair_suffix:
                    spec = by_name.get(prot.pair_suffix)
                if spec is None:
                    spec = by_id.get(prot.frame_id)
                if spec is None:
                    continue
                prot.dataid_list = spec
                applied += 1
        return applied

    def _apply_skip(self, entries) -> int:
        """Drop protection groups from verification.

        For signals that look like E2E protection but are not — e.g. a
        ``CCU_TimeSync`` frame carries an 8-bit ``SYNC_FC_CRC`` time-sync
        checksum with no DataID and no E2E profile, which would otherwise be
        verified with the project's default CRC and always fail.

        Entries are frame IDs (``"0x400"``), frame names (``"CCU_TimeSync"``),
        pair suffixes or checksum signal names (``"SYNC_FC_CRC"``).

        Returns:
            Number of protection groups removed.
        """
        ids: set[int] = set()
        names: set[str] = set()
        for entry in entries or []:
            if isinstance(entry, int):
                ids.add(entry)
                continue
            text = str(entry)
            try:
                ids.add(int(text, 0))
            except ValueError:
                names.add(text)

        removed = 0
        for frame_id, prot_list in list(self.messages.items()):
            kept = []
            for prot in prot_list:
                sig_name = prot.checksum_signal.name if prot.checksum_signal else ""
                if (frame_id in ids or prot.frame_name in names
                        or prot.pair_suffix in names or sig_name in names):
                    removed += 1
                    continue
                kept.append(prot)
            if kept:
                self.messages[frame_id] = kept
            else:
                del self.messages[frame_id]
        return removed

    def _apply_rc_config(self, max_valid: int | None = None,
                         max_delta: int | None = None,
                         resync_after_s: float | None = None,
                         cycle_gap_factor: float | None = None):
        """Apply the legacy global RC limits (see :mod:`crc_checker.dbc.rc_ops`)."""
        # pylint: disable=import-outside-toplevel
        from crc_checker.dbc.rc_ops import apply_rc_config

        apply_rc_config(self.messages, max_valid, max_delta, resync_after_s,
                        cycle_gap_factor)

    def _apply_rc_skip(self, overrides: dict) -> int:
        """Assign per-message RC skip gates (see :mod:`crc_checker.dbc.rc_ops`)."""
        # pylint: disable=import-outside-toplevel
        from crc_checker.dbc.rc_ops import apply_rc_skip

        return apply_rc_skip(self.messages, overrides)

    def merge(self, other: "DBCProtectionMap") -> int:
        """Merge another DBCProtectionMap into this one.

        Within each frame_id, protection groups are merged by pair_suffix:
        existing suffixes are kept (first-wins), new suffixes are appended.

        Returns:
            Number of new protection groups added.
        """
        added = 0
        for frame_id, prot_list in other.messages.items():
            if frame_id in self.messages:
                existing_suffixes = {p.pair_suffix for p in self.messages[frame_id]}
                for prot in prot_list:
                    # An empty suffix is a legitimate group (a signal named
                    # exactly ``CRC``/``Checksum``); only de-duplicate on it.
                    if prot.pair_suffix not in existing_suffixes:
                        self.messages[frame_id].append(prot)
                        existing_suffixes.add(prot.pair_suffix)
                        added += 1
            else:
                self.messages[frame_id] = list(prot_list)
                added += len(prot_list)
        self.dbc_paths.extend(other.dbc_paths)
        return added


class ChannelProtectionMap(ProtectionMapOps):
    """Wraps per-channel DBC protection maps for multi-channel trace verification.

    Each channel has its own DBC; frames are looked up by (channel, frame_id).
    The shared ``apply_*`` API from :class:`ProtectionMapOps` fans every config
    operation out to the underlying maps.
    """

    def __init__(self):
        self._channel_maps: dict[int, DBCProtectionMap] = {}
        self._fallback: DBCProtectionMap | None = None

    def set_channel(self, channel: int, pm: DBCProtectionMap):
        """Assign a DBC protection map to a specific channel."""
        self._channel_maps[channel] = pm

    def set_fallback(self, pm: DBCProtectionMap):
        """Set fallback DBC for channels without an explicit mapping."""
        self._fallback = pm

    @property
    def fallback(self) -> DBCProtectionMap | None:
        """DBC used for channels that first appear after the sampling window."""
        return self._fallback

    def _maps(self) -> list[DBCProtectionMap]:
        """Every distinct underlying map (fallback included once)."""
        result = []
        seen = set()
        for pm in [*self._channel_maps.values(), self._fallback]:
            if pm is not None and id(pm) not in seen:
                seen.add(id(pm))
                result.append(pm)
        return result

    def channel_entries(self) -> list[tuple[int | None, DBCProtectionMap]]:
        """``(channel, map)`` pairs for diagnostics.

        Channels are sorted numerically; the fallback map (used for channels
        that first appear after the sampling window) is reported once under
        ``None`` unless it is also an explicitly mapped channel's map.
        """
        entries: list[tuple[int | None, DBCProtectionMap]] = []
        seen: set[int] = set()
        for channel, pm in sorted(self._channel_maps.items()):
            if id(pm) in seen:
                continue
            seen.add(id(pm))
            entries.append((channel, pm))
        if self._fallback is not None and id(self._fallback) not in seen:
            entries.append((None, self._fallback))
        return entries

    def channel_frame_ids(self) -> dict[int | None, set[int]]:
        """Protected CAN IDs per explicit channel plus the ``None`` fallback."""
        result: dict[int | None, set[int]] = {
            channel: set(pm.messages)
            for channel, pm in self._channel_maps.items()}
        if self._fallback is not None:
            result[None] = set(self._fallback.messages)
        return result

    def channel_dbc_names(self) -> dict[int | None, str]:
        """DBC display names per explicit channel plus the ``None`` fallback."""
        def _name(pm: DBCProtectionMap) -> str:
            return Path(pm.dbc_paths[0]).name if pm.dbc_paths else ""
        result: dict[int | None, str] = {
            channel: _name(pm) for channel, pm in self._channel_maps.items()}
        if self._fallback is not None:
            result[None] = _name(self._fallback)
        return result

    def get_protections(self, frame_id: int, channel: int = 0) -> list[MessageProtection]:
        """Get protection groups for a frame, using channel-specific DBC."""
        pm = self._channel_maps.get(channel, self._fallback)
        if pm is None:
            return []
        return pm.get_protections(frame_id)

    @property
    def dbc_paths(self) -> list[str]:
        """All DBC paths across all channels."""
        seen = set()
        paths = []
        for pm in self._maps():
            for path in pm.dbc_paths:
                if path not in seen:
                    paths.append(path)
                    seen.add(path)
        return paths

    @property
    def dbc_path(self) -> str:
        """Backward-compat: joined display string of all DBC paths."""
        return ", ".join(self.dbc_paths)

    @property
    def messages(self) -> dict[int, list[MessageProtection]]:
        """Flattened view for backward compat (engine pre-population)."""
        result: dict[int, list[MessageProtection]] = {}
        for pm in self._maps():
            for fid, prots in pm.messages.items():
                if fid not in result:
                    result[fid] = prots
        return result
