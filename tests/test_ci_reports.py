"""Tests for the CI report formats and baseline comparison."""

from __future__ import annotations

import json
from pathlib import Path
import xml.etree.ElementTree as ET

from click.testing import CliRunner

from cli.main import cli
from crc_checker.config import load_config
from crc_checker.report.ci import (build_junit, build_sarif,
                                   compare_baseline, failing_keys)
from crc_checker.report.serializer import reports_to_dict
from crc_checker.verify.runner import run_config

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "example"
TRACE = EXAMPLE / "trace" / "example.blf"
BAD_TRACE = EXAMPLE / "trace" / "example_bad.blf"


def _reports(config_name: str, trace: Path):
    config = json.loads((EXAMPLE / config_name).read_text(encoding="utf-8"))
    config["dbc"] = str(EXAMPLE / "dbc")
    config["traces"] = [str(trace)]
    config["dataid"] = {"json": str(EXAMPLE / "dbc" / "dataid.json")}
    import tempfile  # pylint: disable=import-outside-toplevel
    temp = tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8")
    with temp:
        json.dump(config, temp)
    try:
        _, reports = run_config(load_config(temp.name))
    finally:
        Path(temp.name).unlink(missing_ok=True)
    temp.close()
    return reports


def _good_reports():
    return _reports("config.json", TRACE)


def _bad_reports():
    return _reports("config_bad.json", BAD_TRACE)


def test_junit_reports_every_signal_and_failure():
    """One testcase per signal; a broken trace fails the suite."""
    root = ET.fromstring(build_junit(_good_reports()))
    suite = root.find("testsuite")
    assert suite is not None
    assert suite.get("tests") == "14"
    assert suite.get("failures") == "0"

    root = ET.fromstring(build_junit(_bad_reports()))
    suite = root.find("testsuite")
    assert suite is not None
    assert int(suite.get("failures")) > 0
    assert suite.findall(".//failure")


def test_sarif_has_results_and_rules_for_failures():
    """SARIF carries one result per failing signal and its trace location."""
    good = build_sarif(_good_reports())
    assert good["version"] == "2.1.0"
    assert not good["runs"][0]["results"]

    bad = build_sarif(_bad_reports())
    results = bad["runs"][0]["results"]
    assert results
    rules = {rule["id"] for rule in bad["runs"][0]["tool"]["driver"]["rules"]}
    assert all(result["ruleId"] in rules for result in results)
    assert all(result["locations"][0]["physicalLocation"]["artifactLocation"]
               ["uri"].endswith(".blf") for result in results)


def test_baseline_reports_new_and_fixed_failures():
    """A baseline suppresses known failures and reports the fixed ones."""
    good = {"schema_version": 1, "reports": reports_to_dict(
        _good_reports())["reports"]}
    bad = {"schema_version": 1, "reports": reports_to_dict(
        _bad_reports())["reports"]}

    assert not compare_baseline(good, good).has_new
    assert failing_keys(good) == set()
    assert compare_baseline(good, bad).fixed
    diff = compare_baseline(bad, good)
    assert diff.has_new
    assert not diff.fixed
    assert diff.unchanged == set()


def _write_config(tmp_path: Path, source: str, trace: Path, out_name: str) -> Path:
    config = json.loads((EXAMPLE / source).read_text(encoding="utf-8"))
    config["dbc"] = str(EXAMPLE / "dbc")
    config["traces"] = [str(trace)]
    config["dataid"] = {"json": str(EXAMPLE / "dbc" / "dataid.json")}
    config["output"] = {"format": "json", "file": str(tmp_path / out_name)}
    path = tmp_path / source
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return path


def test_ci_messages_do_not_corrupt_json_stdout(tmp_path):
    """JSON on stdout stays parseable when --junit-xml/--sarif print notices."""
    config = json.loads((EXAMPLE / "config.json").read_text(encoding="utf-8"))
    config["dbc"] = str(EXAMPLE / "dbc")
    config["traces"] = [str(TRACE)]
    config["dataid"] = {"json": str(EXAMPLE / "dbc" / "dataid.json")}
    config["output"] = {"format": "json"}          # no file → stdout
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    junit = tmp_path / "junit.xml"

    result = CliRunner().invoke(cli, [
        "run", "-c", str(path), "--junit-xml", str(junit)])
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["schema_version"] == 1
    assert "JUnit:" not in result.stdout
    assert "JUnit:" in result.stderr
    assert junit.is_file()


def test_cli_writes_ci_reports_and_gates_on_new_failures(tmp_path):
    """--junit-xml/--sarif write files; --baseline fails only on new failures."""
    good_cfg = _write_config(tmp_path, "config.json", TRACE, "good.json")
    bad_cfg = _write_config(tmp_path, "config_bad.json", BAD_TRACE, "bad.json")
    junit = tmp_path / "junit.xml"
    sarif = tmp_path / "sarif.json"

    result = CliRunner().invoke(cli, [
        "run", "-c", str(good_cfg), "--junit-xml", str(junit),
        "--sarif", str(sarif), "--fail-on-failure"])
    assert result.exit_code == 0, result.output
    assert junit.is_file() and sarif.is_file()

    assert CliRunner().invoke(cli, ["run", "-c", str(bad_cfg)]).exit_code == 0
    assert CliRunner().invoke(cli, ["run", "-c", str(good_cfg)]).exit_code == 0

    same = CliRunner().invoke(cli, [
        "run", "-c", str(bad_cfg), "--baseline", str(tmp_path / "bad.json")])
    assert same.exit_code == 0, same.output
    assert "0 new failure(s)" in same.output

    new = CliRunner().invoke(cli, [
        "run", "-c", str(bad_cfg), "--baseline", str(tmp_path / "good.json")])
    assert new.exit_code == 1
    assert "NEW:" in new.output
