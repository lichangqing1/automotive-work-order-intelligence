import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.error import URLError

import pytest
from streamlit.testing.v1 import AppTest

from automotive_quality.api import dashboard_client
from automotive_quality.domains.evaluation.test_case_quality import (
    AnnotationFile,
    RuleFile,
    Snapshot,
    evaluate,
)

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "dashboard/test_quality_view.py"
DATASET = ROOT / "evaluation/workbench_test_quality/v1"
FILES = ("snapshot.json", "rules.json", "annotations.json")


def hashes():
    return {name: hashlib.sha256((DATASET / name).read_bytes()).hexdigest() for name in FILES}


def elements(page):
    # Includes JSON, tables/dataframes, expander content, and widget choices, not just captions.
    return str(page._tree)


def test_frozen_evaluation_offline_and_original_contents(monkeypatch):
    from automotive_quality.domains.ai.providers.mock import MockProvider
    from automotive_quality.domains.ai.providers.openai import OpenAIProvider
    from automotive_quality.infrastructure.database import session

    def forbidden(*args, **kwargs):
        pytest.fail("Read-only evaluation attempted infrastructure or provider access")

    for provider in (MockProvider, OpenAIProvider):
        monkeypatch.setattr(provider, "generate_structured", forbidden)
    monkeypatch.setattr(session, "get_engine", forbidden)
    monkeypatch.setattr(dashboard_client, "request_api", forbidden)
    before = hashes()
    snapshot = Snapshot.model_validate_json((DATASET / "snapshot.json").read_text())
    rules = RuleFile.model_validate_json((DATASET / "rules.json").read_text())
    annotations = AnnotationFile.model_validate_json((DATASET / "annotations.json").read_text())
    report = evaluate(snapshot, rules, annotations, final=True)
    expected_metrics = {
        "Verified Requirement Coverage": "60.00% (12/20)",
        "Assertion Correctness": "80.77% (21/26)",
        "Executability": "42.31% (11/26)",
        "Unsupported Assumption Rate": "3.85% (1/26)",
    }
    page = AppTest.from_file(str(PAGE)).run()
    assert not page.exception and not page.error
    metrics = {m.label: m.value for m in page.metric}
    assert all(metrics[k] == v for k, v in expected_metrics.items())
    assert metrics["Requirements"] == "2"
    assert metrics["Persisted generated cases"] == "26"
    assert metrics["Requirement checkpoints"] == "20"
    assert metrics["Evidence notes (FAIL / NEEDS_CLARIFICATION)"] == "36"
    assert report["complete"]
    # Verify each persisted case is selectable and all individual quality labels are rendered,
    # without silently merging workflow review status into the evaluation.
    reviewed = []
    all_vins = {
        item["value"] for req in snapshot.requirements for batch in req.batches for case in batch.cases
        for item in case.content["test_data"]
        if isinstance(item["value"], str) and re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", item["value"])
    }
    assert len(all_vins) == 4
    for requirement, assessment in zip(snapshot.requirements, report["requirements"]):
        page.selectbox(key="quality_requirement").select(requirement.requirement_version_id).run()
        assert not page.exception
        assert page.table[0].value["Checkpoint"].tolist() == [r["rule_id"] for r in assessment["coverage"]]
        records = [case for batch in requirement.batches for case in batch.cases]
        selector = page.selectbox(key=f"quality_case_{requirement.requirement_version_id}")
        assert len(selector.options) == len(records)
        expected_by_id = {c["test_case_version_id"]: c["annotation"] for c in assessment["cases"]}
        for case in records:
            page.selectbox(key=f"quality_case_{requirement.requirement_version_id}").select(
                case.test_case_version_id
            ).run()
            assert not page.exception
            reviewed.append(case.test_case_version_id)
            content = json.loads(page.json[0].value)
            for field in ("title", "preconditions", "steps", "expected_result", "test_data"):
                original = json.dumps(case.content[field], ensure_ascii=False)
                for vin in all_vins:
                    original = original.replace(vin, "[VIN REDACTED]")
                assert content[field] == json.loads(original)
            annotation = expected_by_id[case.test_case_version_id]
            table = page.table[-1].value
            expected_labels = [entry["label"] for entry in annotation["coverage"]] + [
                annotation[k]["label"] for k in ("assertion_correctness", "executability", "assumption_check")
            ]
            assert table["Label"].tolist() == expected_labels
            notes = [entry["note"] for entry in annotation["coverage"]] + [
                annotation[k]["note"] for k in ("assertion_correctness", "executability", "assumption_check")
            ]
            assert table["Evidence note"].tolist() == notes
            assert any(f"Workflow case status: {case.status}" in item.value for item in page.text)
            # Check raw batch output, details, all table payloads and text/options for exact VIN leaks.
            output = "\n".join(
                [elements(page), *(str(item.value) for item in page.json),
                 *(str(item.value.to_dict()) for item in page.table),
                 *(str(item.value.to_dict()) for item in page.dataframe),
                 *(str(item.options) for item in page.selectbox)]
            )
            assert not any(vin in output for vin in all_vins)
    assert len(set(reviewed)) == 26
    assert hashes() == before


def test_mask_recurses_through_notes_and_raw_outputs(monkeypatch):
    monkeypatch.syspath_prepend(str(PAGE.parent))
    from test_quality_view import mask_vins

    vin = "00000000000000001"
    original = {"output": [{"notes": f"fixture {vin.lower()}", "data": {vin: vin}}]}
    copy = mask_vins(original)
    assert copy == {"output": [{"notes": "fixture [VIN REDACTED]", "data": {"[VIN REDACTED]": "[VIN REDACTED]"}}]}
    assert original["output"][0]["data"] == {vin: vin}


@pytest.mark.parametrize("scenario", ["missing", "malformed", "tampered_snapshot", "wrong_reference", "missing_label"])
def test_bad_frozen_inputs_show_no_metrics(monkeypatch, scenario):
    original_read = Path.read_text

    def read(path, *args, **kwargs):
        if path.parent != DATASET:
            return original_read(path, *args, **kwargs)
        if scenario == "missing" and path.name == "snapshot.json":
            raise FileNotFoundError("private file location")
        if scenario == "malformed" and path.name == "rules.json":
            return "{"
        raw = original_read(path, *args, **kwargs)
        value = json.loads(raw)
        if scenario == "tampered_snapshot" and path.name == "snapshot.json":
            value["requirements"][0]["summary"] = "tampered"
        elif scenario == "wrong_reference" and path.name == "rules.json":
            value["snapshot_sha256"] = "other"
        elif scenario == "missing_label" and path.name == "annotations.json":
            value["annotations"][0]["executability"] = None
        return json.dumps(value)

    monkeypatch.setattr(Path, "read_text", read)
    page = AppTest.from_file(str(PAGE)).run()
    assert not page.exception
    assert len(page.error) == 1 and "Quality metrics are unavailable" in page.error[0].value
    assert not page.metric and not page.selectbox
    assert "private file location" not in elements(page)


def test_main_dashboard_has_offline_evidence_when_api_unreachable(monkeypatch):
    calls = []

    def unavailable(_url, _token, path, method="GET", payload=None, **kwargs):
        calls.append((method, path))
        assert method == "GET"
        raise URLError("offline")

    # The module is intentionally importable from Streamlit's script directory.
    monkeypatch.syspath_prepend(str(PAGE.parent))
    sys.modules.pop("test_quality_view", None)
    monkeypatch.setattr(dashboard_client, "request_api", unavailable)
    page = AppTest.from_file(str(ROOT / "dashboard/app.py")).run()
    assert not page.exception
    assert [tab.label for tab in page.tabs][-1] == "AI Test Quality Evaluation"
    assert any(m.label == "Executability" and m.value == "42.31% (11/26)" for m in page.metric)
    assert set(calls) == {
        ("GET", "/api/v1/metrics/overview"),
        ("GET", "/api/v1/test-runs"),
        ("GET", "/api/v1/ai-value/experiments"),
    }
