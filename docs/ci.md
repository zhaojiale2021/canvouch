# CI integration

CanVouch gates a build with `--fail-on-failure`, and can publish results in the
formats CI systems understand.

## Command line

```bash
# Fail the job on any failed check
canvouch run -c config.json --fail-on-failure

# Require at least 95% of observed frames on every channel to reach a
# protection group, with at least one check per channel.
canvouch run -c config.json --min-coverage 95

# Require at least 90% of DBC-protected IDs on each channel to be observed.
canvouch run -c config.json --min-protected-id-coverage 90

# Require every configured CRC and RC signal to produce a verdict.
canvouch run -c config.json --min-signal-coverage 100

# JUnit XML (Jenkins / GitLab / Azure DevOps)
canvouch run -c config.json --junit-xml results.xml

# SARIF 2.1.0 (GitHub code scanning)
canvouch run -c config.json --sarif canvouch.sarif

# Compare against a separately retained previous run.
# Configure the current run's JSON output to "current.json", not previous.json:
#   "output": {"format": "json", "file": "current.json"}
canvouch run -c config.json --baseline previous.json

# `verify` writes it directly:
canvouch verify --dbc dbc/ --trace trace.blf --output json --json-file previous.json
```

`--junit-xml` and `--sarif` work on both `canvouch run` and `canvouch verify`.
`--baseline` accepts a previously saved document written by `--output json` and
replaces `--fail-on-failure` with “new failures only”. Previously failing
signals observed passing in a complete current run are printed as `FIXED`;
missing or incompletely observed failures are printed as `UNOBSERVED`.
Keep baseline and output files separate so the current run cannot overwrite the
input before comparison.

`--baseline`, `--min-coverage`, `--min-protected-id-coverage` and
`--min-signal-coverage` also enable the usual fail-closed checks for empty
results and truncated traces, unless `--allow-empty` or `--allow-truncated` is
explicitly supplied. Coverage remains a separate gate.
`--min-coverage` applies per trace and channel: the numerator is frames that
reached a protection group after DLC and mux filtering, and the denominator is
all observed frames after the frame-ID filter. Every channel must have a
protection map and at least one emitted verdict. This is not a guarantee that
every protection group or algorithm was checked; unprotected traffic reduces
the ratio, so choose the threshold for the trace.
`--min-protected-id-coverage` independently gates the matched protected IDs
divided by all protected IDs per trace and channel. A match means at least one
frame reached a protection group; it does not prove that an algorithm ran for
that ID. Channels without frames or protected IDs fail this gate.
`--min-signal-coverage` checks the proportion of configured signals that
actually produced a verdict, separately for CRC and rolling counter on each
trace and channel. Both passing and failing verdicts count as observed.
Missing, filtered, skipped or unavailable signals are listed as `UNOBSERVED`;
each algorithm is gated only when its configured signals are present. Channels
without frames or protection fail.

## Composite GitHub Action

`.github/actions/verify/action.yml` installs CanVouch, runs a config, gates the
job and uploads the HTML report (plus optional JUnit/SARIF files). `v0.4.0` is
the first tag that contains this action; pin to that tag or newer.

```yaml
- uses: actions/checkout@v7
- uses: zhaojiale2021/canvouch/.github/actions/verify@v0.5.0
  with:
    config: path/to/config.json
    report-path: path/to/report.html   # the config's output.file
    junit-xml: canvouch-junit.xml
    sarif: canvouch.sarif
```

Use `version: "."` with `uses: ./.github/actions/verify` to run the checkout
instead of the PyPI release.

To publish SARIF to GitHub code scanning, add:

```yaml
permissions:
  contents: read
  security-events: write

steps:
  - uses: actions/checkout@v7
  - uses: zhaojiale2021/canvouch/.github/actions/verify@v0.5.0
    with:
      config: config.json
      sarif: canvouch.sarif
  - uses: github/codeql-action/upload-sarif@v3
    if: always()
    with:
      sarif_file: canvouch.sarif
```

A complete sample lives in `examples/ci/canvouch.yml`. Point it at
`examples/example/config_bad.json` to watch the gate fail, then back at
`config.json` to see it pass.
