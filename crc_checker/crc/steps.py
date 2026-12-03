"""Step-by-step CRC/checksum trace for the web E2E lab.

Only used for display: the verification path uses the table-driven engine.
"""

from __future__ import annotations

from crc_checker.core.models import CRCParams


def _reflect(value: int, width: int) -> int:
    result = 0
    for bit in range(width):
        if value & (1 << bit):
            result |= 1 << (width - 1 - bit)
    return result


def crc_steps(params: CRCParams, data: bytes) -> list[dict]:
    """Return initial, per-byte and final register values."""
    mask = (1 << params.width) - 1
    steps: list[dict] = [{
        "phase": "init",
        "label": f"Init 0x{params.initial_value & mask:X}",
        "crc": params.initial_value & mask,
    }]

    if params.checksum_type in ("sum", "sum_xor"):
        value = 0
        for index, byte in enumerate(data):
            value = (value + byte) & mask
            steps.append({"phase": "byte", "index": index, "byte": byte,
                          "label": f"byte[{index}] + 0x{byte:02X}",
                          "crc": value})
        value = (value ^ params.final_xor) & mask
        steps.append({"phase": "final",
                      "label": f"XOR 0x{params.final_xor:X}", "crc": value})
        return steps

    if params.checksum_type == "xor_seed" or params.polynomial == 0:
        value = params.initial_value & mask
        for index, byte in enumerate(data):
            value = (value ^ byte) & mask
            steps.append({"phase": "byte", "index": index, "byte": byte,
                          "label": f"byte[{index}] XOR 0x{byte:02X}",
                          "crc": value})
        value = (value ^ params.final_xor) & mask
        steps.append({"phase": "final",
                      "label": f"XOR 0x{params.final_xor:X}", "crc": value})
        return steps

    width = params.width
    # ``init`` is the catalogue (MSB-first) value; the right-shifting loop is
    # the bit-reversed implementation and starts from reflect(init).
    value = (_reflect(params.initial_value, width) if params.reflect_in
             else params.initial_value) & mask
    reflected_poly = _reflect(params.polynomial, width)
    for index, byte in enumerate(data):
        if params.reflect_in:
            value ^= byte
            for _ in range(8):
                value = ((value >> 1) ^ reflected_poly
                         if value & 1 else value >> 1) & mask
        else:
            value ^= byte << (width - 8)
            for _ in range(8):
                value = (((value << 1) ^ params.polynomial)
                         if value & (1 << (width - 1)) else value << 1) & mask
        steps.append({"phase": "byte", "index": index, "byte": byte,
                      "label": f"byte[{index}] = 0x{byte:02X}",
                      "crc": value})

    if params.reflect_in != params.reflect_out:
        value = _reflect(value, width)
    value = (value ^ params.final_xor) & mask
    steps.append({"phase": "final",
                  "label": f"XOR 0x{params.final_xor:X}", "crc": value})
    return steps
