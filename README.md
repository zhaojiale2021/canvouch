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

| Project-based workflow | E2E Lab |
| --- | --- |
| ![Project selection and trace upload](docs/screenshots/web-ui.png) | ![E2E profile and PDU protection lab](docs/screenshots/e2e-lab.png) |
| **Passing result** | **Failure diagnosis** |
| ![Passing verification summary](docs/screenshots/web-ui-result.png) | ![CRC and rolling-counter failure details](docs/screenshots/web-ui-failure.png) |
| **Self-contained HTML report (single file, internal pagination)** | |
| ![HTML report with frame details and trends](docs/screenshots/report.png) | |

---

Point it at a DBC and a captured trace. CanVouch finds the checksum and
rolling-counter signals, recomputes expected values with the configured
algorithm, and reports every mismatch in a self-contained HTML report. Signal
patterns, profiles and DataID layouts are configuration, not code. The
repository ships **only synthetic example data**.

## 🚀 Quick start

```bash
git clone https://github.com/zhaojiale2021/canvouch.git
cd canvouch
pip install -r requirements.txt
python -m cli.main run -c examples/example/config.json -v   # 280 frames, 560 checks, 100 % pass

pip install -e .                                            # optional `canvouch` command
canvouch run -c examples/example/config.json -v
canvouch validate-config examples/example/config.json
canvouch explain -c examples/example/config.json
canvouch infer -t examples/example/trace/example.blf
canvouch discover -c examples/example/config.json -t examples/example/trace/example.blf
canvouch recalc -c examples/example/config.json -t examples/example/trace/example.blf -o recalc.blf
canvouch protect -c examples/example/config.json --id 0x100 --data "00 00 00 00 00 00 00 00"
canvouch extract -t examples/example/trace/example.blf --id 0x100 -o 0x100.blf
canvouch codegen --preset CRC16/CCITT -o crc16_ccitt.h

python -m cli.main run -c examples/example/config_bad.json -v   # failures + RC trends
```

Table output is a per-signal summary; add `--show-all` for raw verdicts or
`--group-by frame`. Gate CI with `--fail-on-failure` or `--min-pass-rate 99.5`
(`--junit-xml`, `--sarif` and `--baseline` are also available — see
[docs/ci.md](docs/ci.md)). Discovery skips ambiguous groups instead of guessing.

MF4/MDF4 need `pip install "python-can[mf4]"` (already in `requirements.txt`);
convert MDF3 to MDF4 first. Full walkthrough: [Five-Minute Quickstart](docs/quickstart-5min.md).

### Docker

```bash
docker build -t canvouch .
docker run --rm -p 8000:8000 canvouch
```

## 🌐 Web version

```bash
./run_web.sh 8000          # Windows: run_web.bat 8000
# http://127.0.0.1:8000
```

Pick a project (scanned from `projects/`, `examples/`, or `CANVOUCH_PROJECTS_DIR`),
upload a trace or run a bundled sample. The **E2E Lab** offers a profile gallery,
editable byte grid, protect/verify and step-by-step CRC register view. Reports
are always one self-contained HTML file with internal pagination and cross-page
search; run history compares finished runs. The browser only sends project ids
or uploaded files — paths stay server-side.

The server binds to `127.0.0.1` by default (`CANVOUCH_WEB_HOST` or a host
argument overrides it) and has no built-in auth. For network exposure, put it
behind an authenticated proxy; set `CANVOUCH_API_TOKEN` to require
`X-API-Token` / Bearer on `/api/*`. Upload caps default to 200 MB per file and
400 MB per request (`CANVOUCH_MAX_UPLOAD_MB` / `CANVOUCH_MAX_REQUEST_MB`). Env
vars use the `CANVOUCH_` prefix (`CRC_CHECKER_*` / `CRC_WEB_*` still work as
fallbacks). See [docs/web-api.md](docs/web-api.md).

## ✨ Capabilities

- **E2E profiles** — P1/1A (BOTH/ALT/LOW/NIBBLE), P2, P4, P5 (incl. radar `p05r`),
  P6, P7, P8, P11 (BOTH/NIBBLE), P22. Unknown profile numbers are skipped, not guessed.
- **Non-CRC checksums** — SUM8, SUM8/XOR-FF, XOR8/SEED, XOR8/NIBBLE.
- **Signal discovery** — prefix/suffix regexes, indexed instances, bus markers,
  block-counter exclusion, DBC-comment classification; all YAML-driven.
- **Trace formats** — BLF, ASC, MF4/MDF4, TRC, CSV, LOG, SQLite.
- **Large traces** — streaming verification, cached CRC engines, decimated RC
  trend charts, single-file report with embedded on-demand pages (never
  truncated) written section-by-section so the HTML never has to be held in
  memory at once.
- **Report language** — Chinese by default; set `output.language` to `en` (or
  pass `--report-language en`, or pick English in the web UI) for an English
  report.
- **DataID tables** — `.xlsx`, `.xls` and JSON with named column layouts.
- **No DBC?** — `canvouch infer` recovers CRC position/algorithm and implicit
  DataID from a trace; `canvouch discover` recovers a runnable config from a DBC.
- **Protect / recalc** — `protect` checksums one payload; `recalc` rewrites all
  protected frames in an ASC/BLF trace, optionally in place.
- **Tooling** — `extract` copies selected CAN IDs into a new ASC/BLF trace (or
  several traces into a directory); `codegen` emits a C header with constants,
  lookup table (or `--no-table` bitwise loop), streaming update and one-shot
  checksum for any preset or custom parameters.
- **AUTOSAR-style status** — `Ok` / `OkSomeLost` / `Repeated` / `WrongSequence` /
  `CrcError` / `DataIdError` / `DataLengthError` in JSON output.
- **Reproducible** — CLI and web share one runner (`crc_checker/verify/runner.py`).

## 🧮 Supported algorithms

"Verified with real data" means the algorithm reproduced expected values on
captured CAN traces. Other presets are implemented and unit-tested against
known-answer vectors but not verified with real data; `canvouch presets` prints
the same status.

| Preset | Use | Status |
| --- | --- | --- |
| `CRC16/CCITT` | E2E Profile 5 / 6 | ✅ verified with real data (P5) |
| `CRC8/SAE-J1850-ZERO` | E2E Profile 1 / 1A / 11 | ✅ verified with real data |
| `CRC8/SAE-J1850` | DBC-comment checksums | ✅ verified with real data |
| `SUM8/XOR-FF` | sum `& 0xFF`, then `XOR 0xFF` | ✅ verified with real data |
| `XOR8/SEED` | byte-wise XOR with a constant seed | ✅ verified with real data |
| `SUM8` | plain additive sum `& 0xFF` | ✅ verified (wider variants unverified) |
| `CRC8/H2F` | E2E Profile 2 / 22, DBC-comment checksums | ✅ verified with real data |
| `XOR8/NIBBLE` | byte-wise XOR folded to one nibble | ✅ verified with real data |
| `CRC32/AUTOSAR`, `CRC8/AUTOSAR`, `CRC16/ARC`, `CRC16/MODBUS`, `CRC32/ETHERNET`, `CRC64/AUTOSAR`, `XOR8` | — | ⚠️ not verified with real data |

Details, profile layouts and reference implementations:
[docs/supported-algorithms.md](docs/supported-algorithms.md).

## ⚙️ Configuration

A run is a JSON config file (`canvouch gen-config` writes an annotated example);
[`config.schema.json`](config.schema.json) is the authoritative reference with
editor completion. The main sections are `dbc`/`dbcs`, `crc` (preset, profiles,
range overrides, skip), `range`, `rc`, `dataid`, `signals`, `filter` and `output`.

- **New signal naming** — add a regex to
  [`crc_checker/data/patterns.yaml`](crc_checker/data/patterns.yaml), or point
  `signals.patterns_file` / `signals.checksum_pattern(s)` / `signals.rc_pattern(s)`
  at a custom rule.
- **New DataID layout** — add a named mapping to
  [`crc_checker/data/dataid_mappings.yaml`](crc_checker/data/dataid_mappings.yaml)
  and select it with `dataid.mapping` (or `dataid.mapping_file`).
- **New project** — put `config.json` (+ DBC / DataID / trace) under `projects/`.
  The web project card offers a copyable AI prompt that generates one.

## 📁 Repository layout

```
crc_checker/            Core package
  crc/                  CRC engine, presets, E2E profiles, comment classifier
  dbc/                  DBC parser + signal resolver
  dataid/               DataID Excel/JSON parser
  trace/                Trace reader
  protect/              CRC and rolling-counter verifiers
  verify/               Verification orchestration (shared by CLI and web)
  report/               Self-contained HTML report + RC trend charts
  data/                 Default pattern and DataID-mapping YAML
cli/                    Click CLI (python -m cli.main)
webapp/                 FastAPI backend
frontend/               Vue 3 + Element Plus (dist committed)
examples/               Synthetic example project + generator
tests/                  pytest suite
```

## 🧪 Development

```bash
pytest --tb=short --cov=crc_checker --cov=cli --cov=webapp \
  --cov-report=term --cov-fail-under=80          # CI backend tests
pylint $(git ls-files '*.py')                     # must stay 10.00/10
cd frontend && npm run lint && npm run format:check
cd frontend && npm test && npm run test:component
cd frontend && npm ci && npm run build            # rebuild committed dist
python examples/generate_example.py               # regenerate the example
```

CI runs pylint and coverage-gated pytest on Python 3.11–3.13, a Windows pytest
job, a wheel smoke test and frontend lint/test/build freshness checks.

## 🤝 Contributing

Issues and pull requests are welcome. Run the checks above before opening a PR;
see [docs/roadmap.md](docs/roadmap.md) for current capabilities and planned direction.

## 📄 License

MIT. See [LICENSE](./LICENSE).

---

<div align="center">

**DBC in, trace in, verdicts out — no customer-specific code paths.**

[⭐ Star us on GitHub](https://github.com/zhaojiale2021/canvouch) · [🐛 Report Issues](https://github.com/zhaojiale2021/canvouch/issues)

</div>
