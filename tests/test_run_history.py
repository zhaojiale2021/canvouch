"""Run history list and compare API."""

# pylint: disable=redefined-outer-name  # pytest fixtures are injected by name

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from webapp.main import create_app
from webapp.service import RunOutcome, RunStore


def _outcome(run_id, *, failing, created_at=None):
    verdicts = [{
        "frame_id": 0x100,
        "channel": 0,
        "signal_name": "Checksum_A",
        "algorithm": "crc",
        "passed": False,
        "timestamp": 1.0,
        "expected_value": 1,
        "actual_value": 2,
        "detail": "CRC mismatch",
    }] if failing else [{
        "frame_id": 0x100,
        "channel": 0,
        "signal_name": "Checksum_A",
        "algorithm": "crc",
        "passed": True,
        "timestamp": 1.0,
        "expected_value": 2,
        "actual_value": 2,
        "detail": "",
    }]
    passed = 1 if failing else 2
    payload = {"reports": [{
        "trace": "example.blf",
        "summary": {"frames": 1, "checks": 2, "passed": passed},
        "verdicts": verdicts,
    }]}
    return RunOutcome(run_id=run_id, created_at=created_at or time.time(),
                      project_id="examples/example", trace_name="example.blf",
                      payload=payload)


@pytest.fixture()
def store(tmp_path):
    """Two finished runs (one clean, one failing) in an LRU store."""
    run_store = RunStore(tmp_path / "runs")
    run_store.add(_outcome("good", failing=False, created_at=time.time() - 10))
    run_store.add(_outcome("bad", failing=True))
    return run_store


def test_summaries_are_newest_first(store):
    """History lists finished runs with their aggregate counts."""
    runs = store.summaries()
    assert [run["run_id"] for run in runs] == ["bad", "good"]
    assert runs[0]["failed"] == 1
    assert runs[1]["passed"] == 2


def test_compare_reports_new_and_fixed(store):
    """The left run is the baseline; new failures come from the right run."""
    new = store.compare("good", "bad")
    assert new is not None
    assert [row["signal"] for row in new["new"]] == ["Checksum_A"]
    assert new["fixed"] == []

    fixed = store.compare("bad", "good")
    assert fixed is not None
    assert fixed["new"] == []
    assert [row["signal"] for row in fixed["fixed"]] == ["Checksum_A"]
    assert store.compare("missing", "good") is None


def test_compare_uses_full_failure_keys_when_payload_is_bounded(tmp_path):
    """Bounded failure rows must not turn unchanged failures into new/fixed."""
    store = RunStore(tmp_path / "runs")
    huge_failures = [{
        "frame_id": 0x100 + index, "channel": 0,
        "signal": f"SIG_{index}", "algorithm": "crc",
        "timestamp": 1.0, "expected": 1, "actual": 2,
        "detail": "x" * 30000,
    } for index in range(300)]
    huge = RunOutcome(
        run_id="huge", created_at=time.time(), project_id="demo/basic",
        trace_name="t.blf",
        payload={"reports": [{
            "trace_path": "t.blf", "total_frames": 300,
            "check_total": 300, "check_pass": 0,
            "failures": huge_failures,
        }]})
    base = RunOutcome(
        run_id="base", created_at=time.time() + 1, project_id="demo/basic",
        trace_name="t.blf",
        payload={"reports": [{
            "trace_path": "t.blf", "total_frames": 1,
            "check_total": 1, "check_pass": 0,
            "failures": [huge_failures[250]],
        }]})
    store.add(huge)
    store.add(base)
    # The stored payload is bounded (200 rows), while compare keeps all keys.
    assert len(store.get("huge").payload["reports"][0]["failures"]) == 200

    diff = store.compare("huge", "base")
    assert diff is not None
    assert diff["new"] == []
    assert [row["frame_id"] for row in diff["unchanged"]] == ["0x1FA"]
    assert len(diff["fixed"]) == 299

    reverse = store.compare("base", "huge")
    assert reverse["new"][0]["frame_id"] == "0x100"
    assert all(row["frame_id"] != "0x1FA" for row in reverse["new"])


def test_web_result_shape_is_summarised_and_compared(tmp_path):
    """The web payload uses flat counters/failures, not the CLI summary shape."""
    store = RunStore(tmp_path / "runs")
    failing = RunOutcome(
        run_id="web-bad", created_at=time.time(), project_id="demo/basic",
        trace_name="t.blf",
        payload={"reports": [{
            "trace_path": "t.blf", "total_frames": 2, "check_total": 4,
            "check_pass": 3,
            "failures": [{"frame_id": 0x100, "channel": 0,
                          "signal": "CRC_A", "algorithm": "crc"}],
        }]})
    clean = RunOutcome(
        run_id="web-good", created_at=time.time() + 1, project_id="demo/basic",
        trace_name="t.blf",
        payload={"reports": [{
            "trace_path": "t.blf", "total_frames": 2, "check_total": 4,
            "check_pass": 4, "failures": [],
        }]})
    store.add(failing)
    store.add(clean)

    summary = {row["run_id"]: row for row in store.summaries()}
    assert summary["web-bad"]["failed"] == 1
    assert summary["web-good"]["failed"] == 0
    diff = store.compare("web-good", "web-bad")
    assert diff is not None
    assert [row["signal"] for row in diff["new"]] == ["CRC_A"]


def test_history_api_lists_and_compares(store):
    """GET /api/runs and the compare endpoint expose the store."""
    client = TestClient(create_app(store=store))
    response = client.get("/api/runs")
    assert response.status_code == 200
    assert [run["run_id"] for run in response.json()["runs"]] == ["bad", "good"]

    response = client.get("/api/runs/good/compare/bad")
    assert response.status_code == 200
    body = response.json()
    assert body["left"]["run_id"] == "good"
    assert body["right"]["run_id"] == "bad"
    assert body["new"][0]["frame_id"] == "0x100"

    response = client.get("/api/runs/missing/compare/bad")
    assert response.status_code == 404
    assert "不存在" in response.json()["detail"]
