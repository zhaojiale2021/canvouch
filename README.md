<div align="center">

# CanVouch

*Every frame vouched for.*

DBC-aware CAN bus CRC / rolling-counter verification for BLF, ASC, MF4 and TRC traces.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![CI](https://github.com/zhaojiale2021/canvouch/actions/workflows/ci.yml/badge.svg)](https://github.com/zhaojiale2021/canvouch/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/zhaojiale2021/canvouch)](https://github.com/zhaojiale2021/canvouch/releases/latest)

[English](./README.md) | [🌍 中文](./docs/zh-CN/README.md)

</div>

---

| Project-based workflow | Manual DBC / trace uploads |
| --- | --- |
| ![Project selection and trace upload](docs/screenshots/web-ui.png) | ![Manual DBC, trace and DataID upload](docs/screenshots/web-ui-manual.png) |
| **Manual verification options** | **E2E Lab** |
| ![Manual CRC and range options](docs/screenshots/web-ui-manual-config.png) | ![E2E profile and PDU protection lab](docs/screenshots/e2e-lab.png) |
| **Passing result** | **Failure diagnosis** |
| ![Passing verification summary](docs/screenshots/web-ui-result.png) | ![CRC and rolling-counter failure details](docs/screenshots/web-ui-failure.png) |
| **Self-contained HTML report** | |
| ![HTML report with frame details and trends](docs/screenshots/report.png) | |

---

Point it at a DBC and a captured trace. It finds the checksum and rolling-counter
signals by name, computes the expected values with the configured algorithm, and
reports every mismatch with a self-contained HTML report. No vehicle-specific
code: signal-name patterns and DataID workbook layouts are configuration files.

The repository ships **only synthetic example data**.

## 🚀 30-second start

```bash
git clone https://github.com/zhaojiale2021/canvouch.git
cd canvouch
pip install -r requirements.txt

# Run the bundled example (CLI; no packaging step, no .exe)
python -m cli.main run -c examples/example/config.json -v

# Same synthetic DBC + payloads, as ASC instead of BLF
python -m cli.main run -c examples/example/config_asc.json -v

# Optional: install the `canvouch` command
pip install -e .
canvouch run -c examples/example/config.json -v
canvouch presets
canvouch inspect examples/example/dbc/network.dbc
canvouch validate-config examples/example/config.json
canvouch explain -c examples/example/config.json

# No DBC? Recover CRC position/algorithm (and implicit DataID) from a trace
canvouch infer -t examples/example/trace/example.blf --min-frames 20

# Have a DBC? Recover a runnable config (preset/profile/range/DataID per group)
canvouch discover -c examples/example/config.json -t examples/example/trace/example.blf
canvouch discover -d examples/example/dbc -t examples/example/trace/example.blf -o discovered.json

# Recompute every checksum in a trace (ASC/BLF), or protect one payload
canvouch recalc -c examples/example/config.json -t examples/example/trace/example.blf -o recalc.blf
canvouch protect -c examples/example/config.json --id 0x100 --data "00 00 00 00 00 00 00 00"
```

Expected output: 280 frames, 560 checks, 100 % pass.

```bash
# Deliberately broken example → failures + RC error trends
python -m cli.main run -c examples/example/config_bad.json -v
```

Table output is a per-signal summary by default (sample counts, first failure),
so a broken CRC on a large trace does not print one row per frame. Add
`--show-all` for the raw verdict list, `--group-by frame` for a per-frame
summary, or `--only-failures` (on `canvouch verify`, or `output.only_failures`
in a config) to hide passing signals. Use it as a gate:
`--fail-on-failure` exits 1 on any failed check, and `--min-pass-rate 99.5`
exits 1 below the threshold (both also work on `canvouch verify`; the
pre-rename `crc-check` command still works as an alias).

`canvouch validate-config` checks paths, workbook sheets, mappings and output
directories without parsing a trace. `canvouch explain` (or
`inspect --config`) prints the algorithm, E2E profile, CRC range, DataID
value/source and counter limit every protection group will actually use.

For CI, `--junit-xml`, `--sarif` and `--baseline previous.json` publish results
and gate only on new failures; see [docs/ci.md](docs/ci.md) and the composite
action in `examples/ci/canvouch.yml`.

```bash
canvouch run -c examples/example/config.json --fail-on-failure
```

For a complete install, verify, Web UI, Docker, and CI/release walkthrough, see [Five-Minute Quickstart](docs/quickstart-5min.md).

MF4/MDF4 traces need python-can's optional reader; `requirements.txt` already
installs it. MDF3 files must be converted to MDF4 first (python-can's reader
only extracts CAN logging from MDF4). For a bare `pip install -e .`, add the
reader with `pip install "python-can[mf4]"` (or `pip install -e ".[mf4]"`).

### Docker

```bash
docker build -t canvouch .
docker run --rm -p 8000:8000 canvouch
```

The image bundles the synthetic example project and serves the web UI on port
8000. Pushing a `v*` tag runs `release.yml`, which verifies the tag against
`crc_checker.__version__` and `frontend/package.json`, runs the test suite,
publishes the wheel to PyPI and the image to GHCR, then creates the GitHub
Release with generated notes (the PyPI trusted publisher must be configured once
in the repository settings).

The wheel does not bundle `examples/`. After a bare `pip install canvouch[web]`
the project list starts empty: use the page's manual upload mode, or point
`CANVOUCH_PROJECTS_DIR` at a directory of projects.

## 🌐 Web version

```bash
./run_web.sh 8000          # Windows: run_web.bat 8000
# http://127.0.0.1:8000
```

Two ways to run: pick a **project id**, or switch to **manual mode** and upload
DBC file(s) + a trace (plus an optional DataID file), then fill in the config
options (algorithm, range, DataID layout, filters) on the page. A project's
bundled sample traces are one click away — no download-then-upload detour.
The browser only sends project ids or uploaded files; paths stay server-side.
Manual mode has an advanced JSON panel for every non-path config key
(`crc.custom` / `overrides` / `profiles` / `range_overrides` / `skip`, `rc`
thresholds, …), named configurations saved in the browser's localStorage, and a
run-history view that compares two finished runs (`GET /api/runs`).
Set `CANVOUCH_API_TOKEN` to require `X-API-Token` (or `Authorization: Bearer`)
on every `/api/*` call; the value is entered in the UI's version dialog and kept
in the browser's localStorage. Upload caps: 200 MB per file and 400 MB per
request by default (`CANVOUCH_MAX_UPLOAD_MB` / `CANVOUCH_MAX_REQUEST_MB`).
Projects are scanned from `projects/` (or `examples/` when `projects/` does not
exist; override with `CANVOUCH_PROJECTS_DIR`). The Vue frontend is committed
as `frontend/dist`, so a deployment machine needs no Node. The launcher binds to
`127.0.0.1` by default; set `CANVOUCH_WEB_HOST` or pass a host argument to opt into
LAN binding. The web server has no authentication, so network exposure should be
behind an authenticated reverse proxy or equivalent access controls. See
[docs/web-api.md](docs/web-api.md).

Server environment variables use the `CANVOUCH_` prefix (`CANVOUCH_DATA_DIR`, `CANVOUCH_PROJECTS_DIR`, `CANVOUCH_API_TOKEN`, `CANVOUCH_MAX_UPLOAD_MB`, `CANVOUCH_MAX_REQUEST_MB`); the pre-rename `CRC_CHECKER_*` / `CRC_WEB_*` names are still accepted as fallbacks.

## 🌟 What you get

| When you need… | What it does |
| --- | --- |
| **Find protection signals automatically** | Prefix (`Checksum_*`, `CRC_*`) and suffix (`*_CRC`, `*_Counter`) naming, indexed E2E instances, sensor bus markers, block-counter exclusion — all driven by YAML regexes |
| **Verify E2E profiles** | Profile 1/1A BOTH/ALT/LOW/NIBBLE (CRC8/SAE-J1850-ZERO), Profile 2 (CRC8/H2F + 16-byte DataIDList), Profile 4 (CRC32/AUTOSAR, explicit DataID), Profile 5 (CRC16/CCITT, DataID append, byte swap), Profile 6 (CRC16/CCITT, DataID append hi/lo), Profile 7 (CRC64/AUTOSAR, explicit 32-bit DataID), Profile 8 (CRC32/AUTOSAR, explicit 4/4/4/4 header), Profile 11 BOTH/NIBBLE and Profile 22 (CRC8/H2F + DataIDList); other profile numbers are skipped rather than guessed |
| **Non-CRC checksums** | SUM8, SUM8/XOR-FF, XOR8/SEED, selected per message from DBC comments |
| **Many trace formats** | BLF, ASC, MF4/MDF4, TRC, CSV, LOG and SQLite via python-can (MF4/MDF4 via the `python-can[mf4]` extra) |
| **Big traces** | Streaming verification, cached CRC engines, decimated RC trend charts, report size guard |
| **CI gating** | `--fail-on-failure` / `--min-pass-rate`; the frame cap is never silent |
| **DataID tables** | `.xlsx`, legacy `.xls` and preprocessed JSON; named column layouts from YAML |
| **Reproducible results** | CLI and web share one runner (`crc_checker/verify/runner.py`) |
| **No DBC? Infer it** | `canvouch infer` recovers the CRC field position/algorithm, implicit 16-bit DataID and counter-like bytes from a trace alone |
| **AUTOSAR-style status** | CRC + counter verdicts carry `Ok` / `OkSomeLost` / `Repeated` / `WrongSequence` / `CrcError` / `DataIdError` / `DataLengthError` in JSON |
| **Protect / recalc** | `canvouch protect` computes a checksum for one payload; `canvouch recalc` rewrites every protected frame in an ASC/BLF trace, including in place |
| **Web E2E lab** | Profile gallery, editable byte grid, protect/verify and step-by-step CRC register view, all backed by the same Python engine |

## 🧮 Supported algorithms

Verified with real data means the algorithm reproduced expected values on
captured CAN traces during development. Everything else is implemented and
unit-tested against known-answer vectors, but **not verified with real data** —
`canvouch presets` prints the same status.

| Preset | Use | Status |
| --- | --- | --- |
| `CRC16/CCITT` | AUTOSAR E2E Profile 5 / 6 | ✅ verified with real data (P5) |
| `CRC8/SAE-J1850-ZERO` | AUTOSAR E2E Profile 1 / 1A / 11 (BOTH/ALT/LOW/NIBBLE) | ✅ verified with real data |
| `CRC8/SAE-J1850` | DBC-comment checksums | ✅ verified with real data |
| `SUM8/XOR-FF` | sum of bytes `& 0xFF`, then `XOR 0xFF` | ✅ verified with real data |
| `XOR8/SEED` | byte-wise XOR with a constant seed | ✅ verified with real data |
| `SUM8` | plain additive sum `& 0xFF` | ✅ verified (wider variants unverified) |
| `CRC32/AUTOSAR`, `CRC8/AUTOSAR`, `CRC8/H2F`, `CRC16/ARC`, `CRC16/MODBUS`, `CRC32/ETHERNET`, `CRC64/AUTOSAR`, `XOR8` | — | ⚠️ not verified with real data |

Details and promotion checklist: [docs/supported-algorithms.md](docs/supported-algorithms.md).

### Reference implementations

The profile layouts and known-answer vectors are cross-checked against
independent AUTOSAR E2E implementations; no code is vendored and no customer
data is involved.

| Project | Language / license | How it is used |
| --- | --- | --- |
| [zariiii9003/autosar-e2e](https://github.com/zariiii9003/autosar-e2e) | Python + C, MIT | Reference vectors for P01/P02/P04/P05/P06/P07/P11 CRC parameters and protect/check layouts (`tests/test_e2e_reference_vectors.py`) |
| [handohun/autosar-e2e](https://github.com/handohun/autosar-e2e) | Rust, MIT OR Apache-2.0 | P08/P22 reference vectors and E2E status semantics used as a second cross-check |
| [isaac-fraser-work/e2e-analyzer](https://github.com/isaac-fraser-work/e2e-analyzer) | Python, MIT | Reference for the planned no-DBC E2E parameter inference workflow |
| [CedricWangRS/E2ELab](https://github.com/CedricWangRS/E2ELab) | HTML/JS, MIT | UI inspiration for the planned bit-level PDU lab (its profile metadata is not used as an algorithm reference) |
| [turlamai/crc](https://github.com/turlamai/crc) | Racket, MIT | Considered for a broader CRC catalogue/check-value cross-check |

The reference vectors are cited in the test module and in
[docs/supported-algorithms.md](docs/supported-algorithms.md).

## 🧩 Extending without code changes

**New signal naming** — add a regex to
[`crc_checker/data/patterns.yaml`](crc_checker/data/patterns.yaml):

```yaml
checksum:
  prefix: ['(?i)^(checksum|check_sum|crc|e2e_crc)']
  suffix: ['(?i)(_crc|_checksum|_chks)([0-9_]*)$']
rolling_counter:
  prefix: ['(?i)^(rolling.?counter|rc_|alive.?counter)']
  suffix: ['(?i)(_counter|_cntr|_msgcntr)([0-9_]*)$']
  exclude: ['(?i)block_?counter']
```

Or point `signals.patterns_file` at your own YAML, or use
`signals.checksum_patterns` / `signals.rc_patterns` inline.

**New DataID workbook layout** — add a named mapping to
[`crc_checker/data/dataid_mappings.yaml`](crc_checker/data/dataid_mappings.yaml),
then select it with `dataid.mapping`. Use `dataid.mapping_file` for a separate
file. Built-in names: `hi_lo_two_cols`, `single_16bit`, `generic_abc`,
`simple_8bit`, `description_regex`.

**New project** — put `config.json` (+ DBC / DataID / trace) under `projects/`.

### Generate a project config with an AI assistant

Copy this prompt and attach or provide the DBC, trace, and optional DataID files:

```text
Create a CanVouch project configuration for my CAN data.

Please:
1. Identify the DBC file(s), trace file(s), and optional DataID Excel/JSON input.
2. Inspect the DBC protection signals and suggest a CRC preset, range, and DataID layout.
3. Produce `config.json` with paths, algorithm settings, frame filters, and HTML output.
4. Keep every input path relative to the generated config file.
5. Add comments explaining assumptions that need checking.
6. Validate the final JSON and report the exact `canvouch run -c <config> -v` command.
```

## ⚙️ Configuration

A run is a JSON file (`canvouch gen-config` writes an annotated example). The
main sections:

| Section | Field | Description |
| --- | --- | --- |
| top level | `dbc` / `dbcs` | One DBC path, or a list of files/directories |
| | `dbc_merge` | Merge several DBCs into one map instead of selecting per trace channel |
| | `dbc_channels` | Explicit channel → DBC map (e.g. `{"0": "vehicle.dbc", "1": "radar.dbc"}`); unmapped channels stay unverified and are reported by coverage |
| `crc` | `preset` | Preset name, or `custom` for inline parameters |
| | `byte_swap` | Swap computed CRC bytes (Profile 5) |
| | `auto_classify` | Pick the algorithm per message from DBC comments |
| | `profile_by_width` | 2-byte CRC → Profile 5, 1-byte → Profile 1 |
| | `profiles` | Per-profile overrides (algorithm, DataID layout/mode, range, counter max) |
| | `message_profiles` | Explicit per-message profile when the DBC comment does not name one (frame id/name/signal → `p02` / `Profile 2`) |
| | `dataid_lists` | Profile 2/22: per-message 16-byte DataIDList (array or hex string) |
| | `range_overrides` / `skip` | Per-message range / unverified signals |
| `range` | `mode` | `exclude_crc` / `full_payload` / `custom_range` |
| | `start_byte` / `end_byte` | Range for `custom_range` (`-1` = end of payload) |
| `rc` | `max_valid` | Max valid counter value before wrap (null = auto) |
| | `max_gap` | Missing frames tolerated per step (default `1`, `0` = strict); a dropped frame is `OkSomeLost`, not a failure |
| | `max_delta` | Legacy explicit jump limit (delta = missing + 1); overrides `max_gap`, mutually exclusive |
| | `resync_after_s` / `cycle_gap_factor` | Silence longer than N seconds / N observed message periods starts a new counter baseline (late join, bus-off) |
| | `skip_when` | Per-message RC skip gate `[byte, mask, value]` for companion frames that repeat the counter (e.g. CanTSyn FUP) |
| `dataid` | `json` / `xlsx` | Preprocessed JSON (fast) or Excel workbook |
| | `mapping` / `mapping_file` | DataID column layout |
| | `position` / `byte_order` / `default` | `prepend`/`append`, `lo_hi`/`hi_lo`, fallback DataID |
| `signals` | `patterns_file` | Custom signal-name YAML |
| | `checksum_pattern(s)` / `rc_pattern(s)` | Regex overrides |
| `filter` | `frame_ids` / `max_frames` | CAN ID filter; frame cap (`0` = unlimited, default 6000) |
| `rc` | `max_valid` | Max valid counter value (default `2^bits - 1`) |
| `output` | `format` / `file` / `only_failures` | `table`, `html` or `json`, path, failures-only view |
| | `max_report_sections` | Frame-section cap (default 30 000, 0 = unlimited) |

Full schema: `crc_checker/config.py` (`CONFIG_SCHEMA_DOC`). Editors can use
[`config.schema.json`](config.schema.json) for completion and validation
(`"$schema": "./config.schema.json"` in your config file).

Set `output.format` to `json` (or use `--output json --json-file result.json`)
to emit a machine-readable document with `schema_version: 1` — handy for CI
dashboards and custom report tooling. `--only-failures` filters the detail rows
but keeps the aggregate counts.

## 📁 Repository layout

```
crc_checker/            Core package
  crc/                  CRC engine, presets, E2E profiles, comment classifier
  dbc/                  DBC parser + signal resolver
  dataid/               DataID Excel/JSON parser
  trace/                Trace reader (BLF/ASC/MF4/MDF4/TRC/CSV/LOG/SQLite)
  protect/              CRC and rolling-counter verifiers
  verify/               Verification orchestration (shared by CLI and web)
  report/               Self-contained HTML report + RC trend charts
  data/                 Shipped pattern and DataID-mapping defaults
cli/                    Click CLI (python -m cli.main)
webapp/                 FastAPI backend
frontend/               Vue 3 + Element Plus (dist committed)
examples/               Synthetic example project + generator
tests/                  pytest suite
```

## 🧪 Development

```bash
pytest --tb=short --cov=crc_checker --cov=cli --cov=webapp \
  --cov-report=term --cov-fail-under=80          # CI backend test command
pylint $(git ls-files '*.py')                     # must stay 10.00/10
cd frontend && npm run lint                       # eslint
cd frontend && npm run format:check               # prettier
cd frontend && npm test                           # node --test (pure logic)
cd frontend && npm run test:component             # vitest (@vue/test-utils)
cd frontend && npm ci && npm run build            # rebuild committed dist
python examples/generate_example.py               # regenerate the example
```

CI runs pylint on Python 3.11 and coverage-gated pytest on Python 3.11, 3.12
and 3.13, plus a Windows pytest job, a wheel smoke test and frontend
lint/tests/build freshness checks. The pre-push
hook runs pylint and the same 80%-coverage backend pytest command using Python
3.11 when `uv` is installed; otherwise it uses the active Python environment.
It does not replace the full CI matrix or frontend checks.

## 🤝 Contributing

Issues and pull requests are welcome. Before opening a PR, run the development
checks above; CI additionally covers the Python matrix, Windows, frontend
checks, and committed-`dist` freshness. See [docs/roadmap.md](docs/roadmap.md)
for the planned direction and known gaps.

## 📄 License

MIT. See [LICENSE](./LICENSE).

---

<div align="center">

**DBC in, trace in, verdicts out — no customer-specific code paths.**

[⭐ Star us on GitHub](https://github.com/zhaojiale2021/canvouch) · [🐛 Report Issues](https://github.com/zhaojiale2021/canvouch/issues)

</div>
