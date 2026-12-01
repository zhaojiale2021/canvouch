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


def _field_candidates(stats: list[ByteStats], width: int) -> list[int]:
    """Offsets where a ``width``-bit field could live, best first."""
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
    return [offset for _counters, _distinct, offset in scored[:6]]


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


def _infer_crc(payloads: list[bytes], stats: list[ByteStats],  # pylint: disable=too-many-locals,too-many-branches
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
        for offset in _field_candidates(stats, width):
            for params in variants:
                if params.width != width:
                    continue
                engine = _engine(params)
                for end in _range_ends(len(payloads[0])):
                    for order in orders:
                        tried += 1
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
                                total=len(payloads), range_end=end), tried

    # Pass 2: implicit 16-bit DataID. An 8-bit CRC cannot identify all 16
    # DataID bits (rank <= 8), so keep the first ambiguous fit while looking
    # for a uniquely determined (rank 16) one.
    ambiguous: CrcCandidate | None = None
    for width in (8, 16, 32, 64):
        size = width // 8
        if size > len(payloads[0]):
            continue
        for offset in _field_candidates(stats, width):
            for params in variants:
                if params.width != width:
                    continue
                engine = _engine(params)
                for end in _range_ends(len(payloads[0])):
                    for order in (("little",) if width == 8
                                  else ("little", "big")):
                        for position in ("append", "prepend"):
                            tried += 1
                            dataid, rank = None, 0
                            matched = 0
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
                                dataid_ambiguous=rank < 16)
                            if rank >= 16:
                                return candidate, tried
                            if ambiguous is None:
                                ambiguous = candidate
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
