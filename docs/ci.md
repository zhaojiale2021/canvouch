# CI integration

CanVouch gates a build with `--fail-on-failure`, and can publish results in the
formats CI systems understand.

## Command line

```bash
# Fail the job on any failed check
canvouch run -c config.json --fail-on-failure

# JUnit XML (Jenkins / GitLab / Azure DevOps)
canvouch run -c config.json --junit-xml results.xml

# SARIF 2.1.0 (GitHub code scanning)
canvouch run -c config.json --sarif canvouch.sarif

# Fail only on failures that were not in the previous JSON run
# `run` writes JSON when the config says so:
#   "output": {"format": "json", "file": "previous.json"}
canvouch run -c config.json                       # writes previous.json
canvouch run -c config.json --baseline previous.json

# `verify` writes it directly:
canvouch verify -d dbc/ -t trace.blf --output json --json-file previous.json
```

`--junit-xml` and `--sarif` work on both `canvouch run` and `canvouch verify`.
`--baseline` accepts the document written by `--output json` (for `run`, set
`"output": {"format": "json", "file": "previous.json"}` in the config), and
replaces `--fail-on-failure` with “new failures only”. Previously failing
signals that now pass are printed as `FIXED`.

## Composite GitHub Action

`.github/actions/verify/action.yml` installs CanVouch, runs a config, gates the
job and uploads the HTML report (plus optional JUnit/SARIF files). `v0.4.0` is
the first tag that contains this action; pin to that tag or newer.

```yaml
- uses: actions/checkout@v7
- uses: zhaojiale2021/canvouch/.github/actions/verify@v0.4.0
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
  - uses: zhaojiale2021/canvouch/.github/actions/verify@v0.4.0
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
