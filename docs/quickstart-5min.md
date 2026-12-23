# Five-Minute Quickstart

This walkthrough uses only the synthetic trace bundled in the repository. It verifies that CLI, report generation, and failure gating work without vehicle data.

## 1. Install

```bash
git clone https://github.com/zhaojiale2021/canvouch.git
cd canvouch
python -m pip install -r requirements.txt
python -m pip install -e .
```

Python 3.11 or newer is required.

## 2. Choose a first run

- **Existing project / CI:** inspect and validate the inputs, then run them:

  ```bash
  canvouch inspect path/to/network.dbc
  canvouch validate-config path/to/config.json
  canvouch explain -c path/to/config.json
  canvouch run -c path/to/config.json --fail-on-failure
  ```

- **First-time Web UI trial:** start the UI, select `EXAMPLES / example`, and
  click `example.blf`. The bundled sample runs without uploading files.
- **No project config:** create a starter config with
  `canvouch gen-config config.json`, or copy the agent prompt from the Web
  UI's project card to have an assistant generate one from the DBC.

## 3. Run the bundled trace

```bash
canvouch run -c examples/example/config.json --verbose
```

Expected result: 280 frames, 560 checks, 100% pass.

The command creates `examples/example/report.html`. Open it locally to inspect frame-level results and trends.

This synthetic trace checks that the tool works; it does **not** validate an
algorithm against your ECU. Before using results as a CI or release gate, check
`canvouch presets` and compare the selected profile and output with ECU-specific
reference vectors or independently verified traces.

## 4. Exercise failure gating

```bash
canvouch run -c examples/example/config_bad.json --fail-on-failure --verbose
```

The deliberately broken example should exit with status `1`. In CI, treat that result as a verification failure rather than a command-line crash.

## 5. Start the Web UI

```bash
./run_web.sh 8000
```

Windows:

```bat
run_web.bat 8000
```

Open `http://127.0.0.1:8000`.

The server has no authentication by default and binds to localhost. Do not
expose it to a LAN or the internet without an authenticated reverse proxy or
equivalent access control; see [Web API and deployment](web-api.md).

## Docker alternative

```bash
docker build -t canvouch .
docker run --rm -p 8000:8000 canvouch
```

Open `http://127.0.0.1:8000`.

## Package and container releases

Push a `v*` tag such as `v0.6.0` (must match both `crc_checker.__version__`
and `frontend/package.json`). Release automation:

1. verifies the tag against `crc_checker.__version__` and `frontend/package.json`;
2. runs pylint and pytest;
3. builds wheel and source distribution;
4. publishes to PyPI through the configured trusted publisher;
5. publishes `latest` and the version tag to GHCR.
