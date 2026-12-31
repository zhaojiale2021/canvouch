"""Tests for the CI report formats and baseline comparison."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from click.testing import CliRunner

from cli.main import cli
from crc_checker.config import load_config
from crc_checker.report.ci import (build_junit, build_sarif,
                                   compare_baseline, failing_keys,
                                   signal_results)
from crc_checker.report.summary import summarize_by_signal
from crc_checker.report.serializer import reports_to_dict
from crc_checker.verify.models import VerifyReport, VerifyVerdict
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


def test_cli_and_ci_share_folded_sample_counts_not_grouping_or_error_order():
    """Sample weights agree while consumer-specific grouping and first errors stay distinct."""
    report = VerifyReport(trace_path="trace.blf", verdicts=[
        VerifyVerdict(
            frame_id=0x100, timestamp=0.2, algorithm="crc",
            signal_name="Checksum_Alpha", expected_value=0x12,
            actual_value=0x34, is_pass=False, detail="first encountered",
            crc_algorithm="CRC8/SAE-J1850", e2e_status="Repeated"),
        VerifyVerdict(
            frame_id=0x100, timestamp=0.1, algorithm="crc",
            signal_name="Checksum_Alpha", expected_value=0x12,
            actual_value=0x34, is_pass=False, detail="earliest timestamp",
            crc_algorithm="CRC8/SAE-J1850", e2e_status="CrcError"),
        VerifyVerdict(
            frame_id=0x100, timestamp=0.3, algorithm="crc",
            signal_name="Checksum_Alpha", expected_value=0x12,
            actual_value=0x12, is_pass=True,
            crc_algorithm="CRC8/SAE-J1850"),
        VerifyVerdict(
            frame_id=0x100, timestamp=0.4, algorithm="rolling_counter",
            signal_name="RollingCounter_Alpha", expected_value=1,
            actual_value=0, is_pass=False, detail="STALE", repeat_count=4),
        VerifyVerdict(
            frame_id=0x100, timestamp=0.5, algorithm="rolling_counter",
            signal_name="RollingCounter_Alpha", expected_value=1,
            actual_value=1, is_pass=True, repeat_count=2),
    ])
    report.set_frame_name(0x100, "MsgAlpha")

    cli_rows = {row.signal_name: row for row in summarize_by_signal(report)}
    ci_rows = {row.signal_name: row for row in signal_results([report])}

    crc_cli = cli_rows["Checksum_Alpha"]
    crc_ci = ci_rows["Checksum_Alpha"]
    assert crc_cli.algorithm == "CRC8/SAE-J1850"
    assert (crc_cli.checks, crc_cli.failed) == (3, 2)
    assert (crc_cli.first_failure, crc_cli.first_detail) == (
        0.1, "earliest timestamp")
    assert crc_ci.algorithm == "crc"
    assert (crc_ci.total, crc_ci.failed) == (3, 2)
    assert (crc_ci.first_timestamp, crc_ci.first_failure, crc_ci.e2e_status) == (
        0.2, "first encountered", "Repeated")

    rc_cli = cli_rows["RollingCounter_Alpha"]
    rc_ci = ci_rows["RollingCounter_Alpha"]
    assert (rc_cli.checks, rc_cli.failed) == (6, 4)
    assert (rc_ci.total, rc_ci.failed) == (6, 4)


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
    good["reports"][0]["trace"] = bad["reports"][0]["trace"]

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
    config = json.loads(bad_cfg.read_text(encoding="utf-8"))
    config["output"]["file"] = str(tmp_path / "current.json")
    bad_cfg.write_text(json.dumps(config), encoding="utf-8")

    same = CliRunner().invoke(cli, [
        "run", "-c", str(bad_cfg), "--baseline", str(tmp_path / "bad.json")])
    assert same.exit_code == 0, same.output
    assert "0 new failure(s)" in same.output

    new = CliRunner().invoke(cli, [
        "run", "-c", str(bad_cfg), "--baseline", str(tmp_path / "good.json")])
    assert new.exit_code == 1
    assert "NEW:" in new.output


def test_baseline_requires_positive_complete_observation():
    """Missing signals, traces and incomplete runs are not fixes."""
    verdict = {"frame_id": 256, "channel": 1, "signal_name": "CRC",
               "algorithm": "crc", "passed": False}
    old = {"reports": [{"trace": "a.blf", "verdicts": [verdict]}]}
    current = copy.deepcopy(old)
    current["reports"][0]["verdicts"][0]["passed"] = True
    assert compare_baseline(current, old).fixed == failing_keys(old)
    for changed in (
            {"reports": []},
            {"reports": [{"trace": "a.blf", "verdicts": []}]},
            {"reports": [{"trace": "other.blf", "verdicts": [
                current["reports"][0]["verdicts"][0]]}]},
            {"reports": [{"trace": "a.blf", "summary": {
                "frames_truncated": True}, "verdicts": current["reports"][0]["verdicts"]}]},
            {"reports": [{"trace": "a.blf", "summary": {
                "dlc_mismatch_skipped": 1}, "verdicts": current["reports"][0]["verdicts"]}]}):
        diff = compare_baseline(changed, old)
        assert not diff.fixed
        assert diff.unobserved == failing_keys(old)


def test_baseline_rejects_all_output_collisions(tmp_path):
    """Neither JSON nor CI output may replace the baseline, including aliases."""
    config = _write_config(tmp_path, "config.json", TRACE, "baseline.json")
    baseline = tmp_path / "baseline.json"
    assert CliRunner().invoke(cli, ["run", "-c", str(config)]).exit_code == 0
    original = baseline.read_bytes()
    common = ["--baseline", str(baseline)]
    for args in (
            ["run", "-c", str(config), *common],
            ["verify", "--dbc", str(EXAMPLE / "dbc"), "--trace", str(TRACE),
             "--output", "json", "--json-file", str(baseline), *common],
            ["verify", "--dbc", str(EXAMPLE / "dbc"), "--trace", str(TRACE),
             "--junit-xml", str(baseline), *common],
            ["verify", "--dbc", str(EXAMPLE / "dbc"), "--trace", str(TRACE),
             "--sarif", str(baseline), *common]):
        result = CliRunner().invoke(cli, args)
        assert result.exit_code != 0
        assert "Refusing to overwrite" in result.output
        assert baseline.read_bytes() == original


def test_baseline_protects_split_html_part(tmp_path):
    """Split-page targets are guarded before any HTML is written."""
    config = _write_config(tmp_path, "config.json", TRACE, "source.json")
    assert CliRunner().invoke(cli, ["run", "-c", str(config)]).exit_code == 0
    baseline = tmp_path / "report_p2.html"
    baseline.write_bytes((tmp_path / "source.json").read_bytes())
    original = baseline.read_bytes()
    result = CliRunner().invoke(cli, [
        "verify", "--dbc", str(EXAMPLE / "dbc"), "--trace", str(TRACE),
        "--output", "html", "--output-file", str(tmp_path / "report.html"),
        "--baseline", str(baseline)])
    assert result.exit_code != 0
    assert "Refusing to overwrite" in result.output
    assert baseline.read_bytes() == original


def test_baseline_alone_fails_closed_for_empty_and_truncated(tmp_path):
    """Baseline is itself a gate, even when it finds no new failures."""
    config = _write_config(tmp_path, "config.json", TRACE, "baseline.json")
    assert CliRunner().invoke(cli, ["run", "-c", str(config)]).exit_code == 0
    baseline = tmp_path / "baseline.json"
    dbc = tmp_path / "empty.dbc"
    dbc.write_text('VERSION ""\nNS_ :\nBS_ :\nBU_: ECU\n', encoding="utf-8")
    for dbc_path, extra, exception in (
            (dbc, [], "--allow-empty"),
            (EXAMPLE / "dbc", ["--max-frames", "10"], "--allow-truncated")):
        args = ["verify", "--dbc", str(dbc_path), "--trace", str(TRACE),
                "--baseline", str(baseline), *extra]
        assert CliRunner().invoke(cli, args).exit_code == 1
        assert CliRunner().invoke(cli, [*args, exception]).exit_code == 0

    changed = json.loads(config.read_text(encoding="utf-8"))
    changed["output"]["file"] = str(tmp_path / "current.json")
    changed["filter"] = {"max_frames": 10}
    config.write_text(json.dumps(changed), encoding="utf-8")
    args = ["run", "-c", str(config), "--baseline", str(baseline)]
    assert CliRunner().invoke(cli, args).exit_code == 1
    assert CliRunner().invoke(cli, [*args, "--allow-truncated"]).exit_code == 0


def test_shared_exit_gate_reports_reasons_for_failing_and_clean_runs():
    """The pure gate used by the CLI and web lists why a run fails."""
    from crc_checker.report.gates import exit_failures  # pylint: disable=import-outside-toplevel

    assert not exit_failures(_good_reports(), True, None)
    reasons = exit_failures(_bad_reports(), True, 100.0)
    assert any("failed" in reason for reason in reasons)
    assert any("pass rate" in reason for reason in reasons)
    assert exit_failures([], True, None) == ["no checks were performed"]
    assert not exit_failures([], False, None)
