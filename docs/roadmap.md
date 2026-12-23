# CanVouch roadmap

Last updated: 2026-12-23 · Current release: **v0.5.0**

CanVouch verifies that captured CAN traces match the protection the DBC
promises, from both the CLI and the web UI. Everything listed below is
implemented and covered by automated tests.

## Current capabilities

| Area | Capabilities |
| --- | --- |
| Input | DBC (single/list/merge, per-channel selection), BLF/ASC/MF4/MDF4/TRC/CSV/LOG/SQLite traces, DataID `.xlsx`/`.xls`/JSON |
| Signal discovery | Prefix/suffix regexes, bus markers, indexed instances, block-counter exclusion, custom YAML |
| Algorithms | E2E P1/1A (BOTH/ALT/LOW/NIBBLE)/P2/P4/P5 (incl. radar `p05r`)/P6/P7/P8/P11 (BOTH/NIBBLE)/P22, CRC8/16/32/64 presets, SUM8, SUM8/XOR-FF, XOR8/SEED, XOR8/NIBBLE, custom params, DBC-comment classification, per-message overrides/profiles |
| Verification | CRC, RC continuity (PASS/STALE/SKIP/RESET/INVALID), per-channel state, DLC gate, folded failure episodes, dropped-frame tolerance (`rc.max_gap`), timeout/cycle resync |
| Output | Sample-aware CLI summary (`--group-by signal/frame`, `--show-all` raw), JSON (`schema_version: 1`), JUnit XML / SARIF / baseline, single self-contained HTML with byte highlighting, per-channel coverage, RC trend charts, embedded on-demand pagination, cross-page search, streamed section-by-section writer, English report copy (`output.language` / `--report-language`) |
| Web | Project mode with copyable agent prompt, sample traces, E2E lab, single-file paginated reports, report language selector, async jobs, cancel, token gate, upload caps, coverage table, run history + compare, version panel |
| Tooling | `extract` isolates CAN IDs into new ASC/BLF traces; `codegen` emits C headers (preset or custom params, table or bitwise, CRC and non-CRC checksums) |
| Engineering | Automated regression tests, 80 % coverage gate, pylint, Python 3.11–3.13 + Windows CI, wheel smoke, Docker build smoke, PR dependency review, PyPI/GHCR release with automatic GitHub Release, reproducible phase benchmark (`scripts/benchmark_pipeline.py`) |

## Future plans

### Near term — trust and performance

- Expand representative workloads and measure peak RSS; keep parsing,
  verification and reporting benchmarks separate (`scripts/benchmark_pipeline.py`).
- Promote the remaining presets from known-answer to verified using a public
  benchmark corpus.
- Continue strengthening inference confidence scoring and explicit coverage
  reporting so ambiguous results are never reported as clean.

### Longer term — candidates, not commitments

| Item | Direction |
| --- | --- |
| **Multi-trace batch dashboard** | Test-suite summaries with drill-down into individual traces |
| **Windows portable package** | No-install distribution for users without a Python environment |
| **Web auth / RBAC** | Native accounts and roles for shared deployments (authenticated reverse proxy works today) |
| **Plugin API for custom algorithms** | Stable extension contract for project-specific checksums |
| **E2E coverage** | P04M/P07M metadata variants, Profile 11 `FORWARD`, and additional status checks |
| **E2E lab simulator** | Counter/loss simulation and signal-level views |
| **Tooling** | Broaden the CRC catalogue (1–64 bit, streaming APIs) |

## Design principles

1. **Trust the verdict.** A false failure costs more than a missed feature; a
   false-clean report is worse. Coverage is always explicit.
2. **Configuration is the hard part.** Tooling should infer and explain CRC
   range, profile, DataID layout and counter semantics.
3. **Fit into the pipeline.** A result should fail a build, annotate a PR and
   compare with the previous run.
4. **No customer data in the repository.** All examples stay synthetic; every
   capability stays configuration-driven.

## Non-goals

- Real-time bus monitoring or CAN interface control.
- Replacing CANoe/CANalyzer trace capture.
- Shipping customer DBCs, traces or DataID tables.
- A hosted multi-tenant SaaS.

## How this roadmap is maintained

- Correctness fixes always outrank features.
- Every change lands with a test that would fail without it.
- Features must fit the configuration-driven architecture (YAML/JSON, no
  customer-specific code).
