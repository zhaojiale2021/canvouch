"""Generate C headers for CRC presets and custom checksum parameters.

The generated header contains the algorithm constants, an optional 256-entry
lookup table and a streaming ``update`` plus a one-shot checksum function. The
C implementation mirrors :class:`crc_checker.crc.engine.CRCEngine`.
"""

from __future__ import annotations

import re

from crc_checker.core.models import CRCParams
from crc_checker.crc.engine import CRCEngine, reflect_bits


def c_identifier(name: str | None) -> str:
    """Turn a preset or user-provided name into a valid C identifier."""
    ident = re.sub(r"[^0-9A-Za-z]+", "_", name or "").strip("_").lower()
    if not ident:
        ident = "crc"
    if ident[0].isdigit():
        ident = "crc_" + ident
    return ident


def _c_type(width: int) -> str:
    if width <= 8:
        return "uint8_t"
    if width <= 16:
        return "uint16_t"
    if width <= 32:
        return "uint32_t"
    return "uint64_t"


def _literal(value: int, width: int) -> str:
    digits = max(2, (width + 3) // 4)
    suffix = "ULL" if width > 32 else "u"
    return f"0x{value:0{digits}X}{suffix}"


def _kind(params: CRCParams) -> str:
    if params.checksum_type == "crc" and params.polynomial != 0:
        return "crc"
    if params.checksum_type == "crc":
        return "xor8"
    return params.checksum_type


def _reflect_helper(sym: str, ctype: str, width: int) -> list[str]:
    return [
        f"static {ctype} {sym}_reflect({ctype} value) {{",
        f"    {ctype} result = 0;",
        f"    for (unsigned int i = 0; i < {width}u; i++) {{",
        "        if ((value >> i) & 1u) {",
        f"            result |= ({ctype})(({ctype})1u << ({width}u - 1u - i));",
        "        }",
        "    }",
        "    return result;",
        "}",
        "",
    ]


def _crc_update(sym: str, ctype: str, params: CRCParams,
                use_table: bool) -> list[str]:
    width = params.width
    mask = _literal((1 << width) - 1, width)
    lines = [
        f"static {ctype} {sym}_update({ctype} crc, const uint8_t *data, "
        "size_t length) {",
        "    while (length-- > 0u) {",
    ]
    if use_table:
        if params.reflect_in:
            lines.append(
                "        uint8_t index = (uint8_t)((crc ^ *data++) & 0xFFu);")
            lines.append(
                f"        crc = ({ctype})(((crc >> 8) ^ {sym}_table[index]) "
                f"& {mask});")
        elif width <= 8:
            lines.append(
                "        uint8_t index = (uint8_t)((crc ^ *data++) & 0xFFu);")
            lines.append(
                f"        crc = ({ctype})({sym}_table[index] & {mask});")
        else:
            lines.append(
                f"        uint8_t index = (uint8_t)(((crc >> {width - 8}) "
                "^ *data++) & 0xFFu);")
            lines.append(
                f"        crc = ({ctype})(((crc << 8) ^ {sym}_table[index]) "
                f"& {mask});")
    elif params.reflect_in:
        rpoly = _literal(reflect_bits(params.polynomial, width), width)
        lines.extend([
            f"        crc ^= ({ctype})(*data++);",
            "        for (unsigned int bit = 0; bit < 8u; bit++) {",
            "            if (crc & 1u) {",
            f"                crc = ({ctype})((crc >> 1) ^ {rpoly});",
            "            } else {",
            "                crc >>= 1;",
            "            }",
            "        }",
            f"        crc &= {mask};",
        ])
    else:
        poly = _literal(params.polynomial, width)
        top_bit = _literal(1 << (width - 1), width)
        lines.extend([
            f"        crc ^= ({ctype})(({ctype})(*data++) << {width - 8});",
            "        for (unsigned int bit = 0; bit < 8u; bit++) {",
            f"            if ((crc & {top_bit}) != 0u) {{",
            f"                crc = ({ctype})((crc << 1) ^ {poly});",
            "            } else {",
            "                crc <<= 1;",
            "            }",
            f"            crc &= {mask};",
            "        }",
        ])
    lines.extend(["    }", "    return crc;", "}", ""])
    return lines


def _crc_wrapper(sym: str, ctype: str, params: CRCParams) -> list[str]:
    width = params.width
    mask = _literal((1 << width) - 1, width)
    init_macro = f"{sym.upper()}_INIT"
    xor_macro = f"{sym.upper()}_XOROUT"
    lines = [
        f"static {ctype} {sym}(const uint8_t *data, size_t length) {{",
        f"    {ctype} crc = ({ctype})({init_macro} & {mask});",
    ]
    if params.reflect_in:
        lines.append(f"    crc = {sym}_reflect(crc);")
    lines.append(f"    crc = {sym}_update(crc, data, length);")
    if params.reflect_in != params.reflect_out:
        lines.append(f"    crc = {sym}_reflect(crc);")
    lines.extend([
        f"    return ({ctype})((crc ^ {xor_macro}) & {mask});",
        "}",
        "",
    ])
    return lines


def _simple_update(sym: str, ctype: str, width: int, op: str) -> list[str]:
    mask = _literal((1 << width) - 1, width)
    return [
        f"static {ctype} {sym}_update({ctype} crc, const uint8_t *data, "
        "size_t length) {",
        "    while (length-- > 0u) {",
        f"        crc = ({ctype})(({op}) & {mask});",
        "    }",
        "    return crc;",
        "}",
        "",
    ]


def _non_crc_helpers(sym: str, ctype: str, params: CRCParams) -> list[str]:
    width = params.width
    mask = _literal((1 << width) - 1, width)
    kind = _kind(params)
    init_macro = f"{sym.upper()}_INIT"
    xor_macro = f"{sym.upper()}_XOROUT"
    if kind in ("sum", "sum_xor"):
        lines = _simple_update(sym, ctype, width, "crc + *data++")
        lines.extend([
            f"static {ctype} {sym}(const uint8_t *data, size_t length) {{",
            f"    {ctype} crc = {sym}_update(0, data, length);",
        ])
        if kind == "sum_xor":
            lines.append(f"    crc = ({ctype})(crc ^ {xor_macro});")
        lines.extend([f"    return ({ctype})(crc & {mask});", "}", ""])
        return lines
    if kind == "xor_nibble":
        lines = _simple_update(sym, ctype, width, "crc ^ *data++")
        lines.extend([
            f"static {ctype} {sym}(const uint8_t *data, size_t length) {{",
            f"    {ctype} crc = {sym}_update(({ctype})({init_macro} & {mask}), "
            "data, length);",
            f"    {ctype} folded = ({ctype})"
            "(((crc >> 4) ^ (crc & 0x0Fu)) & 0x0Fu);",
            f"    return ({ctype})((folded ^ {xor_macro}) & 0x0Fu);",
            "}",
            "",
        ])
        return lines
    # xor_seed and XOR8 (CRC type with a zero polynomial).
    lines = _simple_update(sym, ctype, width, "crc ^ *data++")
    lines.extend([
        f"static {ctype} {sym}(const uint8_t *data, size_t length) {{",
        f"    {ctype} crc = {sym}_update(({ctype})({init_macro} & {mask}), "
        "data, length);",
    ])
    if kind == "xor8":
        lines.append(f"    return ({ctype})((crc ^ {xor_macro}) & {mask});")
    else:
        lines.append(f"    return ({ctype})(crc & {mask});")
    lines.extend(["}", ""])
    return lines


def generate_c_header(params: CRCParams, symbol: str | None = None,
                      *, use_table: bool = True) -> str:
    """Build a C header for ``params``.

    Args:
        params: CRC or non-CRC checksum parameters.
        symbol: C identifier prefix; defaults to a sanitized ``params.name``.
        use_table: Emit the 256-entry lookup table for CRC algorithms instead
            of the equivalent bitwise loop.
    """
    sym = c_identifier(symbol or params.name or "crc")
    upper = sym.upper()
    ctype = _c_type(params.width)
    width = params.width
    mask = _literal((1 << width) - 1, width)
    kind = _kind(params)
    lines = [
        "/*",
        " * Generated by CanVouch. Do not edit.",
        f" * Algorithm: {params.name or sym}",
        f" * type={params.checksum_type} width={width} "
        f"poly={_literal(params.polynomial, width)} "
        f"init={_literal(params.initial_value, width)} "
        f"xorout={_literal(params.final_xor, width)} "
        f"reflect_in={int(params.reflect_in)} "
        f"reflect_out={int(params.reflect_out)}",
        " */",
        f"#ifndef CANVOUCH_{upper}_H",
        f"#define CANVOUCH_{upper}_H",
        "",
        "#include <stddef.h>",
        "#include <stdint.h>",
        "",
        f"#define {upper}_WIDTH {width}u",
        f"#define {upper}_POLY {_literal(params.polynomial, width)}",
        f"#define {upper}_INIT {_literal(params.initial_value, width)}",
        f"#define {upper}_XOROUT {_literal(params.final_xor, width)}",
        f"#define {upper}_REFLECT_IN {int(params.reflect_in)}",
        f"#define {upper}_REFLECT_OUT {int(params.reflect_out)}",
        f"#define {upper}_MASK {mask}",
        "",
        f"typedef {ctype} {sym}_t;",
        "",
    ]
    if kind == "crc" and use_table:
        values = CRCEngine(params).lookup_table
        per_row = 4 if width > 32 else 8
        rows = []
        for offset in range(0, len(values), per_row):
            chunk = ", ".join(
                _literal(value, width) for value in values[offset:offset + per_row])
            rows.append(f"    {chunk},")
        lines.append(
            f"static const {sym}_t {sym}_table[256] = {{")
        lines.extend(rows)
        lines.extend(["};", ""])
    if kind == "crc":
        if params.reflect_in or params.reflect_out:
            lines.extend(_reflect_helper(sym, f"{sym}_t", width))
        lines.extend(_crc_update(sym, f"{sym}_t", params, use_table))
        lines.extend(_crc_wrapper(sym, f"{sym}_t", params))
    else:
        lines.extend(_non_crc_helpers(sym, f"{sym}_t", params))
    lines.append(f"#endif /* CANVOUCH_{upper}_H */")
    return "\n".join(lines) + "\n"
