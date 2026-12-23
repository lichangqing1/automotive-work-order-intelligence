import json
from copy import deepcopy
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from automotive_quality.api import dashboard_client
from automotive_quality.domains.evaluation.rca_presentation import validate_rca_v2_provenance

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "dashboard/app.py"
HISTORICAL = ROOT / "artifacts/ai_value/rca_report.json"
CORRECTION = ROOT / "docs/portfolio/data/rca_metrics_v2.json"


def _records():
    return json.loads(HISTORICAL.read_text()), json.loads(CORRECTION.read_text())


@pytest.mark.parametrize(
    "change", ["policy", "review_count", "missing_metric", "invalid_metric", "source_path"],
)
def test_shared_provenance_rejects_invalid_correction(change):
    report, correction = _records()
    if change == "policy":
        correction["corrected_v2"]["quality_gate"] = "PASS"
    elif change == "review_count":
        correction["review_completeness"]["reviewed"] = 89
    elif change == "missing_metric":
        del correction["corrected_v2"]["evidence_support_rate"]
    elif change == "invalid_metric":
        correction["corrected_v2"]["evidence_support_rate"] = float("nan")
    else:
        correction["source_historical_report"] = "unrelated.json"
    with pytest.raises((ValueError, KeyError)):
        validate_rca_v2_provenance(report, correction)


@pytest.mark.parametrize(
    "scenario", ["fallback", "matching_api", "unrelated", "outer_identity_mismatch",
                 "missing", "malformed", "unsupported_version", "already_v2"],
)
def test_dashboard_rca_version_display(monkeypatch, scenario):
    historical, correction = _records()
    summary = deepcopy(historical)
    outer_id = summary["experiment"]["experiment_id"]
    if scenario == "unrelated":
        summary["experiment"]["experiment_id"] = outer_id = "EXP-OTHER"
    elif scenario == "outer_identity_mismatch":
        outer_id = "EXP-OTHER"
    elif scenario == "already_v2":
        # Numeric values deliberately differ from the historical correction.
        summary["metric_version"] = "rca-metrics-v2"
        summary["ai_assisted"]["evidence_support_rate"]["mean"] = 0.25
    experiment = {
        **{k: summary["experiment"][k] for k in ("experiment", "provider", "model", "dataset_version")},
        "experiment_id": outer_id, "summary": summary,
    }

    def request(_url, _token, path, method="GET", payload=None, **kwargs):
        assert method == "GET"
        if path == "/api/v1/metrics/overview":
            return {"total_work_orders": 0, "open_backlog": 0, "ota_work_orders": 0}
        if path == "/api/v1/ai-value/experiments":
            return [] if scenario == "fallback" else [experiment]
        return []

    monkeypatch.setattr(dashboard_client, "request_api", request)
    original_read = Path.read_text

    def read(path, *args, **kwargs):
        if path == CORRECTION:
            if scenario == "missing":
                raise FileNotFoundError("private path")
            if scenario == "malformed":
                return "{"
            if scenario == "unsupported_version":
                return json.dumps({**correction, "scoring_version": "unknown"})
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    before = historical["ai_assisted"]["evidence_support_rate"]["mean"]
    page = AppTest.from_file(str(APP)).run()
    assert not page.exception
    metrics = {item.label: item.value for item in page.metric}
    assert "Evidence support" not in metrics
    if scenario in {"fallback", "matching_api"}:
        assert metrics["Evidence support (corrected v2)"] == "13.33%"
        assert metrics["Evidence support (historical v1)"] == "94.52%"
        assert metrics["Unsupported claims (corrected v2)"] == "76.67%"
        assert metrics["Unsupported claims (historical v1)"] == "5.48%"
        assert metrics["Root-cause accuracy (corrected v2)"] == "0.00%"
        labels = [item.label for item in page.metric]
        assert labels.index("Evidence support (corrected v2)") < labels.index("Evidence support (historical v1)")
        assert {"RCA corrected v2 policy — BLOCK", "RCA historical v1 policy — BLOCK"} <= {
            item.value for item in page.error
        }
        assert any("Recorded RCA source report" in item.label for item in page.expander)
    elif scenario == "already_v2":
        assert metrics["Evidence support (v2)"] == "25.00%"
        assert "Evidence support (corrected v2)" not in metrics
        assert "Evidence support (historical v1)" not in metrics
    else:
        assert "Evidence support (corrected v2)" not in metrics
        assert any("unavailable" in item.value for item in page.warning)
        if scenario != "outer_identity_mismatch":
            assert metrics["Evidence support (recorded, not verified as v2)"] == "94.52%"
        assert not any("private path" in item.value for item in page.warning)
    assert historical["ai_assisted"]["evidence_support_rate"]["mean"] == before
