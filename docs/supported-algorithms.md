# Supported algorithms — validation status

The tool ships several checksum presets. Only some of them have been checked
against captured CAN data; the rest are implemented and unit-tested against
published known-answer vectors, but have **not** been verified with real vehicle
data. `canvouch presets` prints the same status.

## Verified with real data

| Preset | How it was verified |
|--------|---------------------|
| `CRC16/CCITT` (E2E Profile 5 / 6) | Full E2E runs over captured CAN FD traces for Profile 5: expected values matched for every protected frame, including DataID append and CRC byte swap. Profile 6 uses the same CRC over a different header layout and is pinned to AUTOSAR reference vectors. |
| `CRC8/SAE-J1850-ZERO` (E2E Profile 1 / 1A / 11) | Full E2E runs over captured traces for Profile 1/1A, including prepended DataID and the 4-bit counter range 0..14. The ALT/LOW/NIBBLE DataID modes and Profile 11 BOTH/NIBBLE are pinned to AUTOSAR reference vectors. |
| `CRC8/SAE-J1850` | Per-message comment-driven classification over captured traces. |
| `SUM8/XOR-FF` | Sum-of-bytes-then-XOR checksums over captured traces, including multi-segment CAN FD frames. |
| `XOR8/SEED` | Byte-wise XOR with a seed constant over captured radar sensor frames. |
| `SUM8` | Plain additive sum over captured traces. Wider (16-bit) checksum fields in the same family have not been verified. |
| `CRC8/H2F` | Captured WCBS_ESP_3 / WCBS_ESP_4 frames (ascending 0..4 and reversed 7..3 ranges). |
| `XOR8/NIBBLE` | Byte XOR folded to one nibble; captured EPS_SAS (0x180) frames including the counter nibble. |

## E2E profile coverage

| Profile | CRC | Layout | Validation | Reference |
|---------|-----|--------|------------|-----------|
| 1 / 1A | CRC8/SAE-J1850-ZERO | DataID prepended; BOTH/ALT/LOW/NIBBLE; 4-bit counter | captured traces (BOTH); reference vectors (modes) | [zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) |
| 2 | CRC8/H2F | `CRC(1) \| counter low nibble + payload`; `DataIDList[counter]` appended | AUTOSAR reference vectors | [zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) |
| 4 | CRC32/AUTOSAR | `length(2) \| counter(2) \| DataID(4) \| CRC(4)`; DataID is explicit | AUTOSAR reference vectors | [zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) |
| 5 | CRC16/CCITT | DataID appended, CRC byte-swapped, 0..56 byte range | captured traces | project traces |
| 5 radar (`p05r`) | CRC16/CCITT | CRC big-endian bytes 0..1, counter byte 2; CRC input payload 3..63, counter trailer, DataID high byte first | captured frames | vendor radar layout |
| 6 | CRC16/CCITT | `CRC(2) \| length(2) \| counter(1)`; DataID appended high byte first | AUTOSAR reference vectors | [zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) |
| 7 | CRC64/AUTOSAR | `CRC(8) \| length(4) \| counter(4) \| DataID(4)`; DataID is explicit | reference vectors + synthetic example | [zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) |
| 8 | CRC32/AUTOSAR | `CRC(4) \| length(4) \| counter(4) \| DataID(4)`; DataID is explicit | reference vectors + synthetic example | [handohun/autosar-e2e](https://github.com/handohun/autosar-e2e) |
| 11 | CRC8/SAE-J1850-ZERO | CRC byte 0, 4-bit counter, DATAID_BOTH | AUTOSAR reference vectors | [zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) |
| 11 NIBBLE | CRC8/SAE-J1850-ZERO | DataID low byte + zero high byte in CRC; high nibble in payload byte 1 | AUTOSAR reference vectors | [zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) |
| 22 | CRC8/H2F | `CRC(1) \| counter low nibble + payload`; `DataIDList[counter]`, offset-aware | reference vectors + synthetic example | [handohun/autosar-e2e](https://github.com/handohun/autosar-e2e) |

Profile 1 supports DATAID_BOTH (default), ALT (low byte on even counters, high
byte on odd), LOW and NIBBLE; select a mode with a `Profile 1A ... ALT/LOW/
NIBBLE` comment or hint (profile keys `p01a`/`p01l`/`p01n`). Profile 11 defines
only BOTH and NIBBLE. Profiles 2 and 22 require a per-message 16-byte DataIDList:

```json
"crc": {
  "auto_classify": true,
  "dataid_lists": {
    "Msg_P02": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
  }
}
```

A Profile 2/22 checksum without a list is dropped with a warning instead of
being verified against the wrong CRC input. Profiles 2/4/6/7/8/11/22 require an
explicit DBC comment or DataID profile hint — the CRC-width heuristic only
selects P01/P05, because several profiles share the 8/16-bit widths.

The reference vectors live in `tests/test_e2e_reference_vectors.py`. P01/P02/
P04/P05/P06/P07/P11 vectors are from
[zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) (MIT,
Copyright Artur Drogunow); P08/P22 vectors are from
[handohun/autosar-e2e](https://github.com/handohun/autosar-e2e) (MIT OR
Apache-2.0, Copyright DoHun Han).

## Not verified with real data

| Preset | Notes |
|--------|-------|
| `CRC8/AUTOSAR` | Known-answer vectors only. |
| `CRC16/ARC` | Known-answer vectors only. |
| `CRC16/MODBUS` | Known-answer vectors only. |
| `CRC32/AUTOSAR` | Known-answer vectors only. |
| `CRC32/ETHERNET` | Known-answer vectors only. |
| `CRC64/AUTOSAR` | AUTOSAR reference vectors only (P07). |
| `XOR8` | Known-answer vectors only (the seeded variant `XOR8/SEED` is verified). |

Custom CRC parameters (`crc.custom`) are always unverified until you run them
against data you trust.

## Promotion checklist

To mark an algorithm as verified:

1. Capture a trace containing the message, with enough frames to cover counter
   wrap-around.
2. Configure the preset and the correct CRC byte range.
3. Confirm CRC and rolling-counter verdicts are clean over the whole trace
   (`fail_count == 0`, or failures explained by known sensor/test conditions).
4. Add a regression test with synthetic data that reproduces the same values,
   and update this table plus `VALIDATION` in `crc_checker/crc/presets.py`.

The shipped `examples/example` project exercises Profile 1A, Profile 5, plain
CRC-8, SUM8/XOR-FF, Profile 7, Profile 8 and Profile 22 (with a DataIDList) end
to end on a synthetic trace. The P07/P08/P22 example traffic is generated, not
captured from a vehicle, so it validates the full pipeline but does not count as
"verified with real data".
