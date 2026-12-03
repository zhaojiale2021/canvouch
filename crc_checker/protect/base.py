"""Abstract base class for protection algorithm plugins."""

from __future__ import annotations
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING
from crc_checker.core.models import CanFrame
from crc_checker.dbc.models import MessageProtection

if TYPE_CHECKING:
    from crc_checker.verify.models import VerifyVerdict


class ProtectionAlgorithm(ABC):
    """Abstract interface for all protection verification algorithms.

    Each algorithm (CRC, Rolling Counter, E2E Profile, etc.) implements this
    interface. The verification engine calls verify() for each frame.
    """

    @property
    @abstractmethod
    def algorithm_type(self) -> str:
        """Unique algorithm type identifier: 'crc', 'rolling_counter', 'e2e_profile5', etc."""
        raise NotImplementedError

    @abstractmethod
    def verify(self, frame: CanFrame,
               protection: MessageProtection) -> (VerifyVerdict | list[VerifyVerdict] | None):
        """Verify one protection group on a single CAN frame.

        Args:
            frame: The CAN data frame.
            protection: The protection group definition (signal positions,
                       algorithm params).

        Returns:
            A single VerifyVerdict, a list of verdicts, or None if the algorithm
            cannot be applied (e.g., missing signal definitions).
        """
        raise NotImplementedError

    def reset(self):
        """Reset any stateful tracking (e.g., rolling counter state). Called between runs."""

    def flush(self) -> list[VerifyVerdict]:
        """Return verdicts held back for folding when the run ends.

        Algorithms that fold consecutive failures keep the episode open until
        it closes naturally; this hook lets the engine emit it at the end of a
        trace. Stateless algorithms return an empty list.
        """
        return []


def filter_by_dlc(protections, dlc: int):
    """Keep protection groups whose DBC DLC matches the frame.

    A same-ID frame of a different length is a different message (mixed-bus
    traces); verifying or rewriting it with this group would be wrong.
    Groups with DLC 0 (unknown) are never gated.
    """
    return [protection for protection in protections
            if not protection.dlc or protection.dlc == dlc]


def filter_by_mux(protections, data: bytes):
    """Keep groups whose multiplexed signals match the frame's selector value.

    A DBC often defines one CRC/counter per mux branch on the same bit range
    (``CRC_Mux0`` / ``CRC_Mux1``). Without this gate every branch is verified
    against frames carrying the other branch, producing false CRC errors and
    bogus counter jumps.
    """
    # pylint: disable=import-outside-toplevel
    from crc_checker.bit_utils import extract_signal_bits

    matched = []
    for protection in protections:
        ok = True
        for signal in (protection.checksum_signal,
                       protection.rolling_counter_signal):
            if (signal is None or signal.mux_value is None
                    or signal.mux_signal is None):
                continue
            selector = signal.mux_signal
            value = extract_signal_bits(
                data, selector.start_bit, selector.length, selector.byte_order)
            if value != signal.mux_value:
                ok = False
                break
        if ok:
            matched.append(protection)
    return matched
