"""No-DBC E2E parameter inference (experimental).

Given a trace without a DBC, inspect each CAN ID's payload columns and try to
recover the CRC field position/algorithm and any implicit 16-bit DataID, plus
counter-like byte columns. This is a minimal, dependency-free take on the
workflow described by ``isaac-fraser-work/e2e-analyzer``; it does not need
numpy or galois.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from crc_checker.core.models import CRCParams
from crc_checker.crc.engine import CRCEngine
from crc_checker.crc.presets import PRESETS
from crc_checker.trace.reader import TraceReader


@dataclass(frozen=True)
class CounterByte:
    """A payload column that advances by a constant step."""
    offset: int
    step: int
    ratio: float


@dataclass(frozen=True)
class CrcCandidate:  # pylint: disable=too-many-instance-attributes
    """One verified CRC hypothesis for an ID."""
    offset: int
    width: int
    preset: str
    byte_order: str              # "big" | "little"
    matched: int
    total: int
    range_end: int
    dataid: int | None = None
    dataid_position: str = ""    # "append" | "prepend"
    dataid_byte_order: str = ""  # "little" (lo_hi) | "big" (hi_lo)
    dataid_ambiguous: bool = False
    # Profile 2/22 style: a 16-byte DataIDList selected by a counter nibble.
    dataid_list: bytes | None = None
    dataid_index_byte: int | None = None
    dataid_index_mode: str = ""  # "low_nibble" | "byte"
    dataid_list_ambiguous: bool = False
    linear_consistency: float = 0.0
    reason: str = ""


@dataclass
class IdInference:  # pylint: disable=too-many-instance-attributes
    """Inference result for one (channel, CAN ID) identity."""
    frame_id: int
    channel: int
    is_extended: bool
    length: int
    frames: int
    counters: list[CounterByte] = field(default_factory=list)
    crc: CrcCandidate | None = None
    candidates_tried: int = 0


@dataclass(frozen=True)
class DataIdRule:
    """A relationship between CAN ID and the inferred implicit DataID."""
    description: str
    matched: int
    total: int


@dataclass(frozen=True)
class ByteStats:
    """Per-column variability summary."""
    offset: int
    distinct: int
    step: int
    step_ratio: float
    counter: bool


# Curated automotive/CRC-catalogue variants. Names are resolved to a shipped
# preset when the full parameter tuple matches one.
_VARIANT_PARAMS = (
    (8, 0x1D, 0x00, 0x00, False),
    (8, 0x1D, 0xFF, 0xFF, False),
    (8, 0x2F, 0xFF, 0xFF, False),
    (8, 0x2F, 0xFF, 0x00, False),
    (8, 0x31, 0x00, 0x00, False),
    (8, 0x07, 0x00, 0x00, False),
    (8, 0x9B, 0x00, 0x00, False),
    (16, 0x1021, 0xFFFF, 0x0000, False),
    (16, 0x1021, 0x0000, 0x0000, False),
    (16, 0x8005, 0x0000, 0x0000, True),
    (16, 0x8005, 0xFFFF, 0x0000, True),
    (16, 0x3D65, 0xFFFF, 0xFFFF, False),
    (32, 0xF4ACFB13, 0xFFFFFFFF, 0xFFFFFFFF, True),
    (32, 0x04C11DB7, 0xFFFFFFFF, 0xFFFFFFFF, True),
    (64, 0x42F0E1EBA9EA3693, 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFFFFFFFFFF, True),
)


def _preset_name(params: CRCParams) -> str:
    """Return the shipped preset name for these parameters, or a compact label."""
    for name, preset in PRESETS.items():
        if (preset.width, preset.polynomial, preset.initial_value,
                preset.final_xor, preset.reflect_in, preset.reflect_out) == (
                params.width, params.polynomial, params.initial_value,
                params.final_xor, params.reflect_in, params.reflect_out):
            return name
    return (f"CRC{params.width}/poly=0x{params.polynomial:X}"
            f"/init=0x{params.initial_value:X}/xor=0x{params.final_xor:X}"
            f"{'/ref' if params.reflect_in else ''}")


def _variants() -> list[CRCParams]:
    out = []
    for width, poly, init, xor, reflected in _VARIANT_PARAMS:
        params = CRCParams(
            width=width, polynomial=poly, initial_value=init, final_xor=xor,
            reflect_in=reflected, reflect_out=reflected,
            name=f"CRC{width}")
        out.append(CRCParams(
            width=width, polynomial=poly, initial_value=init, final_xor=xor,
            reflect_in=reflected, reflect_out=reflected,
            name=_preset_name(params)))
    return out


_ENGINE_CACHE: dict[CRCParams, CRCEngine] = {}


def _engine(params: CRCParams) -> CRCEngine:
    """CRC engine cached by value (CRCParams is frozen)."""
    engine = _ENGINE_CACHE.get(params)
    if engine is None:
        engine = CRCEngine(params)
        _ENGINE_CACHE[params] = engine
    return engine


def _matches(matched: int, total: int) -> bool:
    """Allow a small number of genuinely corrupt frames (2%, at least one)."""
    return matched >= total - max(1, int(total * 0.02))


def _column_vector(diffs: list[int], bit: int) -> int:
    """Bit column ``bit`` of the frame-difference rows, packed into an int."""
    value = 0
    for row, diff in enumerate(diffs):
        if (diff >> bit) & 1:
            value |= 1 << row
    return value


def _gf2_basis(columns: list[int]) -> dict[int, int]:
    basis: dict[int, int] = {}
    for column in columns:
        while column:
            pivot = column.bit_length() - 1
            if pivot in basis:
                column ^= basis[pivot]
            else:
                basis[pivot] = column
                break
    return basis


def _in_span(column: int, basis: dict[int, int]) -> bool:
    while column:
        pivot = column.bit_length() - 1
        if pivot in basis:
            column ^= basis[pivot]
        else:
            return False
    return True


def _linear_consistency(payloads: list[bytes], offset: int, size: int,
                        rows: int = 60) -> float:
    """GF(2) score: are the candidate field bits in the data-difference span?

    CRC is affine: for any two frames, ``crc(a) XOR crc(b)`` is a linear
    function of the payload bit differences. Build a basis from the data bit
    columns (candidate field excluded) and test the field bit columns against
    it. A real CRC field scores 1.0; a counter or unrelated byte usually does
    not.
    """
    sample = payloads[:min(len(payloads), rows + 1)]
    if len(sample) < 3:
        return 0.0
    base = int.from_bytes(sample[0], "little")
    diffs = [int.from_bytes(payload, "little") ^ base for payload in sample[1:]]
    if not any(diffs):
        return 0.0
    field_start = offset * 8
    field_end = (offset + size) * 8
    data_columns = [
        _column_vector(diffs, bit)
        for bit in range(len(payloads[0]) * 8)
        if not field_start <= bit < field_end
    ]
    basis = _gf2_basis([column for column in data_columns if column])
    hits = 0
    for bit in range(field_start, field_end):
        column = _column_vector(diffs, bit)
        if column == 0 or _in_span(column, basis):
            hits += 1
    return hits / (field_end - field_start)


def _byte_stats(payloads: list[bytes]) -> list[ByteStats]:
    count = len(payloads)
    stats = []
    for offset in range(len(payloads[0])):
        column = [payload[offset] for payload in payloads]
        distinct = len(set(column))
        diffs = Counter((column[i] - column[i - 1]) & 0xFF
                        for i in range(1, count))
        step, hits = diffs.most_common(1)[0] if diffs else (0, 0)
        ratio = hits / (count - 1) if count > 1 else 0.0
        stats.append(ByteStats(
            offset=offset, distinct=distinct, step=step,
            step_ratio=ratio,
            counter=distinct >= 3 and step != 0 and ratio >= 0.8))
    return stats


def _crc_data(payload: bytes, offset: int, size: int, end: int) -> bytes:
    end = min(end, len(payload))
    if offset >= end:
        return payload[:end]
    return payload[:offset] + payload[offset + size:end]


def _try_variant(engine: CRCEngine, payloads: list[bytes], offset: int,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                 size: int, byte_order: str, end: int) -> int:
    matched = 0
    for payload in payloads:
        actual = int.from_bytes(payload[offset:offset + size], byte_order)
        if engine.compute(_crc_data(payload, offset, size, end)) == actual:
            matched += 1
    return matched


def _crc_with_dataid(engine: CRCEngine, payload: bytes, offset: int, size: int,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                     dataid_bytes: bytes, position: str, end: int) -> int:
    data = _crc_data(payload, offset, size, end)
    if position == "prepend":
        data = dataid_bytes + data
    else:
        data = data + dataid_bytes
    return engine.compute(data)


def _gf2_solve(equations: list[tuple[int, int]], bits: int) -> tuple[int | None, int]:
    """Solve ``XOR(mask_i * d_i) = rhs`` over GF(2); returns (value, rank)."""
    basis: dict[int, tuple[int, int]] = {}
    for mask, rhs in equations:
        while mask:
            pivot = mask.bit_length() - 1
            if pivot in basis:
                base_mask, base_rhs = basis[pivot]
                mask ^= base_mask
                rhs ^= base_rhs
            else:
                basis[pivot] = (mask, rhs)
                break
        else:
            if rhs:
                return None, len(basis)
    value = 0
    for pivot in sorted(basis):
        mask, rhs = basis[pivot]
        lower = mask & ~(1 << pivot)
        parity = bin(lower & value).count("1") & 1
        if rhs ^ parity:
            value |= 1 << pivot
    return value & ((1 << bits) - 1), len(basis)


def _solve_dataid(engine: CRCEngine, payloads: list[bytes], offset: int,  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
                  width: int, position: str, order: str,
                  end: int) -> tuple[int | None, int]:
    """Recover the 16-bit implicit DataID from frame CRCs; returns (id, rank)."""
    if not payloads:
        return None, 0
    size = width // 8
    sample = payloads
    zero = b"\x00\x00"
    first = sample[0]
    base0 = _crc_with_dataid(engine, first, offset, size, zero, position, end)
    influence = []
    for bit in range(16):
        dataid_bytes = (1 << bit).to_bytes(2, order)
        influence.append(
            _crc_with_dataid(
                engine, first, offset, size, dataid_bytes, position, end)
            ^ base0)

    masks = [
        sum(1 << bit for bit in range(16) if (influence[bit] >> row) & 1)
        for row in range(width)
    ]
    equations: list[tuple[int, int]] = []
    for payload in sample:
        base = _crc_with_dataid(
            engine, payload, offset, size, zero, position, end)
        actual = int.from_bytes(payload[offset:offset + size], order)
        target = actual ^ base
        equations.extend(
            (masks[row], (target >> row) & 1) for row in range(width))
    return _gf2_solve(equations, 16)


def _verify_dataid(engine: CRCEngine, payloads: list[bytes], offset: int,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                   width: int, position: str, order: str, dataid: int,
                   end: int) -> int:
    size = width // 8
    dataid_bytes = dataid.to_bytes(2, order)
    matched = 0
    for payload in payloads:
        expected = _crc_with_dataid(
            engine, payload, offset, size, dataid_bytes, position, end)
        actual = int.from_bytes(payload[offset:offset + size], order)
        if expected == actual:
            matched += 1
    return matched


def _crc_with_byte(engine: CRCEngine, payload: bytes, offset: int, size: int,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                  value: int, position: str, end: int) -> int:
    data = _crc_data(payload, offset, size, end)
    chunk = bytes([value])
    if position == "prepend":
        data = chunk + data
    else:
        data = data + chunk
    return engine.compute(data)


def _dataid_list_index(payload: bytes, index_byte: int, mode: str) -> int | None:
    if index_byte < 0 or index_byte >= len(payload):
        return None
    if mode == "low_nibble":
        return payload[index_byte] & 0x0F
    return payload[index_byte]


def _group_candidates(engine: CRCEngine, frames: list[bytes], offset: int,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                      size: int, position: str, order: str, end: int,
                      ) -> tuple[list[int], bool]:
    """Candidate DataID-list bytes for one counter index.

    Returns ``(candidates, recovered_from_bad_frame)``. A one-frame group is
    rejected upstream; a group whose strict fit fails gets a leave-one-out
    retry (3+ frames) or a best-effort fit (2 frames, flagged).
    """
    def matches(candidate: int, subset: list[bytes]) -> int:
        return sum(
            1 for payload in subset
            if _crc_with_byte(engine, payload, offset, size, candidate,
                              position, end) ==
            int.from_bytes(payload[offset:offset + size], order))

    # Appending one byte is injective per frame: at most one candidate can
    # match the first frame, so only that candidate needs the full group.
    def seed(subset: list[bytes]) -> list[int]:
        return [candidate for candidate in range(256)
                if matches(candidate, [subset[0]]) == 1]

    strict = [candidate for candidate in seed(frames)
              if matches(candidate, frames) == len(frames)]
    if strict:
        return strict, False
    if len(frames) >= 2:
        for drop in range(len(frames)):
            subset = frames[:drop] + frames[drop + 1:]
            if not subset:
                continue
            found = [candidate for candidate in seed(subset)
                     if matches(candidate, subset) == len(subset)]
            if found:
                return found, True
    counts = [(matches(candidate, frames), candidate)
              for candidate in range(256)]
    best = max(count for count, _candidate in counts)
    if best == 0 or best < len(frames) - 1:
        return [], False
    return [candidate for count, candidate in counts if count == best], True


def _solve_dataid_list(engine: CRCEngine, payloads: list[bytes], offset: int,  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-return-statements
                       width: int, position: str, order: str, end: int,
                       index_byte: int, mode: str,
                       ) -> tuple[bytes | None, bool]:
    """Recover a 16-byte DataIDList selected by a counter nibble.

    Every observed counter index needs at least two frames; with one frame per
    index the 256-candidate search can fit any data and would report a bogus
    list.
    """
    size = width // 8
    grouped: dict[int, list[bytes]] = defaultdict(list)
    for payload in payloads:
        index = _dataid_list_index(payload, index_byte, mode)
        if index is None:
            return None, False
        grouped[index].append(payload)
    if not grouped or any(len(frames) < 2 for frames in grouped.values()):
        return None, False
    values = [0] * 16
    observed: list[int] = []
    ambiguous = mode == "low_nibble" and len(grouped) < 16
    for index, frames in grouped.items():
        if index >= 16:
            return None, False
        matches, recovered = _group_candidates(
            engine, frames, offset, size, position, order, end)
        if not matches:
            return None, False
        if len(matches) > 1 or recovered:
            ambiguous = True
        values[index] = matches[0]
        observed.append(matches[0])
    if len(set(observed)) <= 1:
        # A constant one-byte DataID is not a DataIDList; leave it to a
        # dedicated constant-byte model rather than reporting a misleading list.
        return None, False
    dataid_list = bytes(values)
    matched = 0
    for payload in payloads:
        index = _dataid_list_index(payload, index_byte, mode)
        expected = _crc_with_byte(
            engine, payload, offset, size, dataid_list[index], position, end)
        actual = int.from_bytes(payload[offset:offset + size], order)
        if expected == actual:
            matched += 1
    if not _matches(matched, len(payloads)):
        return None, False
    return dataid_list, ambiguous


def _nibble_counter_columns(payloads: list[bytes]) -> list[int]:
    """Bytes whose low nibble advances by 1 for most transitions."""
    columns = []
    count = len(payloads)
    for offset in range(len(payloads[0])):
        hits = 0
        for index in range(1, count):
            if ((payloads[index][offset] & 0x0F)
                    - (payloads[index - 1][offset] & 0x0F)) & 0x0F == 1:
                hits += 1
        ratio = hits / (count - 1) if count > 1 else 0.0
        if ratio >= 0.8:
            columns.append(offset)
    return columns


def _field_candidates(stats: list[ByteStats], width: int,
                      payloads: list[bytes] | None = None) -> list[int]:
    """Offsets where a ``width``-bit field could live, best first.

    With payloads, candidates are re-ranked by the GF(2) linear-consistency
    score (CRC bits must lie in the span of the data bit differences).
    """
    size = width // 8
    scored = []
    for offset in range(0, len(stats) - size + 1):
        window = stats[offset:offset + size]
        if any(column.distinct < 2 for column in window):
            continue
        counter_bytes = sum(column.counter for column in window)
        distinct = sum(column.distinct for column in window)
        scored.append((counter_bytes, -distinct, offset))
    scored.sort()
    shortlist = [offset for _counters, _distinct, offset in scored[:12]]
    if payloads:
        # scored stores (counter_bytes, -distinct, offset) — keep the sign.
        rank = {offset: (counters, neg_distinct)
                for counters, neg_distinct, offset in scored}
        shortlist.sort(key=lambda offset: (
            -_linear_consistency(payloads, offset, size),
            rank[offset], offset))
    return shortlist[:12]


def _dataid_ends(length: int) -> list[int]:
    """Protected-range ends worth trying for an implicit 2-byte DataID."""
    ends = [length]
    for end in (8, 16, 24, 32, 40, 48, 56):
        if 4 <= end < length:
            ends.append(end)
    return ends


def _range_ends(length: int) -> list[int]:
    """Protected-range end candidates: the full frame first, then common cuts.

    AUTOSAR Profile 5 protects at most 56 bytes of a 64-byte CAN FD frame, and
    OEMs often leave trailing padding outside the CRC range.
    """
    ends = [length]
    # Multiples of 8 cover segmented CAN FD, plus common OEM segment lengths.
    for end in (8, 10, 12, 14, 16, 18, 20, 24, 26, 28, 30, 32, 40, 48, 56, 64):
        if 4 <= end < length:
            ends.append(end)
    return ends


def _candidate_reason(width: int, offset: int, end: int, matched: int,  # pylint: disable=too-many-arguments,too-many-positional-arguments
                      total: int, linear: float, dataid: int | None = None,
                      dataid_ambiguous: bool = False,
                      dataid_list: bytes | None = None,
                      index_byte: int | None = None,
                      index_mode: str = "") -> str:
    parts = [f"{width}-bit CRC at byte {offset}",
             f"range 0..{end}", f"{matched}/{total} frames"]
    if linear:
        parts.append(f"linear consistency {linear:.0%}")
    if dataid is not None:
        parts.append(f"DataID 0x{dataid:04X}"
                     + (" (ambiguous)" if dataid_ambiguous else ""))
    if dataid_list is not None:
        parts.append(f"DataIDList indexed by byte {index_byte} {index_mode}")
    return "; ".join(parts)


def _infer_crc(payloads: list[bytes], stats: list[ByteStats],  # pylint: disable=too-many-locals,too-many-branches,too-many-arguments,too-many-positional-arguments,too-many-statements
               sample_size: int = 200) -> tuple[CrcCandidate | None, int]:
    # pylint: disable=too-many-nested-blocks
    sample = payloads[:min(len(payloads), sample_size)]
    variants = _variants()
    tried = 0

    # Pass 1: explicit CRC over the frame only. Preferring these avoids an
    # underdetermined 8-bit + implicit-DataID fit shadowing the real variant.
    for width in (8, 16, 32, 64):
        size = width // 8
        if size > len(payloads[0]):
            continue
        orders = ("big",) if width == 8 else ("big", "little")
        for offset in _field_candidates(stats, width, payloads):
            linear = _linear_consistency(payloads, offset, size)
            for params in variants:
                if params.width != width:
                    continue
                engine = _engine(params)
                for end in _range_ends(len(payloads[0])):
                    for order in orders:
                        tried += 1
                        if _try_variant(
                                engine, sample[:1], offset, size, order,
                                end) != 1:
                            continue
                        if not _matches(_try_variant(
                                engine, sample, offset, size, order, end),
                                len(sample)):
                            continue
                        matched = _try_variant(
                            engine, payloads, offset, size, order, end)
                        if _matches(matched, len(payloads)):
                            return CrcCandidate(
                                offset=offset, width=width, preset=params.name,
                                byte_order=order, matched=matched,
                                total=len(payloads), range_end=end,
                                linear_consistency=linear,
                                reason=_candidate_reason(
                                    width, offset, end, matched,
                                    len(payloads), linear)), tried

    # Pass 2: implicit 16-bit DataID. An 8-bit CRC cannot identify all 16
    # DataID bits (rank <= 8), so keep the first ambiguous fit while looking
    # for a uniquely determined (rank 16) one.
    ambiguous: CrcCandidate | None = None
    # Implicit DataID is an 8/16-bit CRC feature in the AUTOSAR profiles;
    # 32/64-bit profiles carry an explicit DataID, so do not sweep them here.
    for width in (8, 16):
        size = width // 8
        if size > len(payloads[0]):
            continue
        for offset in _field_candidates(stats, width, payloads):
            linear = _linear_consistency(payloads, offset, size)
            for params in variants:
                if params.width != width:
                    continue
                engine = _engine(params)
                for end in _dataid_ends(len(payloads[0])):
                    for order in (("little",) if width == 8
                                  else ("little", "big")):
                        for position in ("append", "prepend"):
                            tried += 1
                            dataid, rank = None, 0
                            matched = 0
                            quick, _quick_rank = _solve_dataid(
                                engine, sample[:2], offset, width, position,
                                order, end)
                            if quick is None:
                                continue
                            # One corrupt frame can make the GF(2) system
                            # inconsistent; retry with leave-one-out subsets
                            # from a small head before giving up.
                            head = sample[:6]
                            subsets = [sample[:20]]
                            subsets += [head[:i] + head[i + 1:]
                                        for i in range(len(head))]
                            for subset in subsets:
                                solved, solved_rank = _solve_dataid(
                                    engine, subset, offset, width, position,
                                    order, end)
                                if solved is None:
                                    continue
                                hits = _verify_dataid(
                                    engine, payloads, offset, width, position,
                                    order, solved, end)
                                if _matches(hits, len(payloads)):
                                    dataid, rank, matched = solved, solved_rank, hits
                                    break
                            if dataid is None:
                                continue
                            candidate = CrcCandidate(
                                offset=offset, width=width,
                                preset=params.name, byte_order=order,
                                matched=matched, total=len(payloads),
                                range_end=end, dataid=dataid,
                                dataid_position=position,
                                dataid_byte_order=order,
                                dataid_ambiguous=rank < 16,
                                linear_consistency=linear,
                                reason=_candidate_reason(
                                    width, offset, end, matched,
                                    len(payloads), linear, dataid,
                                    rank < 16))
                            if rank >= 16:
                                return candidate, tried
                            if ambiguous is None:
                                ambiguous = candidate

    # Pass 3: 16-byte DataIDList selected by a counter nibble (P02/P22).
    # P02/P22 protect small packets and the list entry is external to the
    # payload, so the CRC field is *not* linearly consistent with the data.
    # Both facts bound the search and avoid the 64-byte blow-up.
    if len(payloads[0]) > 24:
        return ambiguous, tried
    list_ambiguous: CrcCandidate | None = None
    for width in (8, 16):
        size = width // 8
        if size > len(payloads[0]):
            continue
        for offset in _field_candidates(stats, width, payloads):
            linear = _linear_consistency(payloads, offset, size)
            if linear >= 0.9:
                continue
            index_bytes = [offset + size] + _nibble_counter_columns(payloads)
            for index_byte in list(dict.fromkeys(index_bytes))[:4]:
                if not 0 <= index_byte < len(payloads[0]):
                    continue
                for params in variants:
                    if params.width != width:
                        continue
                    engine = _engine(params)
                    for end in (len(payloads[0]),):
                        for position in ("append", "prepend"):
                            tried += 1
                            dataid_list, list_amb = _solve_dataid_list(
                                engine, payloads, offset, width, position,
                                "little", end, index_byte, "low_nibble")
                            if dataid_list is None:
                                continue
                            candidate = CrcCandidate(
                                offset=offset, width=width,
                                preset=params.name, byte_order="little",
                                matched=len(payloads), total=len(payloads),
                                range_end=end, dataid_list=dataid_list,
                                dataid_index_byte=index_byte,
                                dataid_index_mode="low_nibble",
                                dataid_list_ambiguous=list_amb,
                                linear_consistency=linear,
                                reason=_candidate_reason(
                                    width, offset, end, len(payloads),
                                    len(payloads), linear,
                                    dataid_list=dataid_list,
                                    index_byte=index_byte,
                                    index_mode="low_nibble"))
                            if not list_amb:
                                return candidate, tried
                            if list_ambiguous is None:
                                list_ambiguous = candidate
    if list_ambiguous is not None:
        return list_ambiguous, tried
    return ambiguous, tried


def load_payloads(trace_paths: Iterable[str], *, max_frames: int = 2000,  # pylint: disable=too-many-locals
                  ids: set[int] | None = None, min_frames: int = 10,
                  max_ids: int | None = None) -> list[IdInference]:
    """Read traces and infer protected-CRC candidates per CAN ID."""
    if max_frames <= 0:
        raise ValueError("max_frames must be positive")
    if min_frames <= 0:
        raise ValueError("min_frames must be positive")
    if max_ids is not None and max_ids <= 0:
        raise ValueError("max_ids must be positive or None")

    groups: dict[tuple[int, int, bool], list[bytes]] = defaultdict(list)
    for path in trace_paths:
        with TraceReader(str(path)) as reader:
            for frame in reader.frames():
                if ids is not None and frame.arbitration_id not in ids:
                    continue
                if not frame.data:
                    continue
                key = (frame.channel, frame.arbitration_id, frame.is_extended)
                bucket = groups[key]
                if len(bucket) < max_frames:
                    bucket.append(bytes(frame.data))

    keys = list(groups)
    if max_ids is not None:
        # Bound the expensive sweep before running it, not after.
        keys.sort(key=lambda key: len(groups[key]), reverse=True)
        keys = keys[:max_ids]

    results: list[IdInference] = []
    for channel, frame_id, is_extended in keys:
        payloads = groups[(channel, frame_id, is_extended)]
        if not payloads or len(payloads) < min_frames:
            continue
        length_counts = Counter(len(payload) for payload in payloads)
        length = length_counts.most_common(1)[0][0]
        payloads = [p for p in payloads if len(p) == length]
        if len(payloads) < min_frames:
            continue
        stats = _byte_stats(payloads)
        counters = [CounterByte(offset=s.offset, step=s.step, ratio=s.step_ratio)
                    for s in stats if s.counter]
        crc, tried = _infer_crc(payloads, stats)
        results.append(IdInference(
            frame_id=frame_id, channel=channel, is_extended=is_extended,
            length=length, frames=len(payloads), counters=counters,
            crc=crc, candidates_tried=tried))

    results.sort(key=lambda item: (item.frames, item.frame_id), reverse=True)
    return results


def infer_dataid_rules(results: list[IdInference]) -> list[DataIdRule]:
    """Derive simple CAN-ID→DataID rules from unambiguous constant DataIDs."""
    pairs = [(result.frame_id, result.crc.dataid)
             for result in results
             if result.crc is not None and result.crc.dataid is not None
             and not result.crc.dataid_ambiguous]
    if len(pairs) < 2:
        return []

    x0, y0 = pairs[0]
    rules: list[DataIdRule] = []

    def add(description: str, func) -> None:
        hits = sum(1 for can_id, dataid in pairs
                   if (func(can_id) & 0xFFFF) == dataid)
        if hits >= 2:
            rules.append(DataIdRule(description, hits, len(pairs)))

    add(f"DataID = (CAN ID + 0x{(y0 - x0) & 0xFFFF:04X}) & 0xFFFF",
        lambda can_id: can_id + ((y0 - x0) & 0xFFFF))
    add(f"DataID = (CAN ID - 0x{(x0 - y0) & 0xFFFF:04X}) & 0xFFFF",
        lambda can_id: can_id - ((x0 - y0) & 0xFFFF))
    add(f"DataID = CAN ID XOR 0x{x0 ^ y0:04X}",
        lambda can_id: can_id ^ (x0 ^ y0))
    add("DataID = CAN ID & 0xFFFF", lambda can_id: can_id)
    add("DataID = CAN ID low byte", lambda can_id: can_id & 0xFF)
    add("DataID = CAN ID high byte", lambda can_id: (can_id >> 8) & 0xFF)
    add("DataID = byte-swapped CAN ID",
        lambda can_id: ((can_id & 0xFF) << 8) | ((can_id >> 8) & 0xFF))
    for shift in (1, 2, 4, 8):
        add(f"DataID = (CAN ID << {shift}) & 0xFFFF",
            lambda can_id, shift=shift: (can_id << shift) & 0xFFFF)
        add(f"DataID = CAN ID >> {shift}",
            lambda can_id, shift=shift: (can_id >> shift) & 0xFFFF)

    rules.sort(key=lambda rule: rule.matched, reverse=True)
    return rules[:3]
