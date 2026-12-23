from copy import deepcopy

import pytest
from pydantic import ValidationError

from automotive_quality.domains.evaluation.test_case_quality import (
    VERSION,
    AnnotationFile,
    RuleFile,
    Snapshot,
    digest,
    evaluate,
    ratio,
)


@pytest.fixture
def inputs():
    # Synthetic fixtures, never human evaluation evidence.
    raw = [{"test_id": "same-display-id", "title": title, "covers": ["R2"]}
           for title in ("one", "two", "filtered")]
    payload = {
        "dataset_id": "synthetic", "version": VERSION,
        "requirements": [{
            "requirement_version_id": "req", "summary": "Example", "description": "Example",
            "acceptance_criteria": None, "content_hash": "fixture",
            "batches": [{
                "review_id": "rev", "review_status": "REJECTED", "review_comment": None,
                "generation_run": {"run_id": "run", "output": {"cases": raw}},
                "raw_case_count": 3,
                "cases": [{"test_case_version_id": f"case-{i}", "source_ai_run_id": "run",
                           "status": "REJECTED", "content": case} for i, case in enumerate(raw[:2])],
            }],
        }],
    }
    snapshot = Snapshot.model_validate({**payload, "snapshot_sha256": digest(payload)})
    rules = RuleFile.model_validate({
        "snapshot_sha256": snapshot.snapshot_sha256, "human_author": "fixture",
        "requirements": [{"requirement_version_id": "req", "confirmed": True, "rules": [
            {"rule_id": rule, "expected_behavior": rule} for rule in ("R1", "R2", "R3")
        ]}],
    })
    passed = {"label": "PASS"}
    fail = {"label": "FAIL", "note": "synthetic failure"}
    clarify = {"label": "NEEDS_CLARIFICATION", "note": "synthetic ambiguity"}
    labels = AnnotationFile.model_validate({
        "snapshot_sha256": snapshot.snapshot_sha256, "human_author": "fixture", "human_confirmed": True,
        "annotations": [{
            "requirement_version_id": "req", "test_case_version_id": f"case-{i}", "coverage_reviewed": True,
            "coverage": [{"rule_id": "R1", **passed}, {"rule_id": "R3", **clarify}],
            "assertion_correctness": passed if i == 0 else fail,
            "executability": passed if i == 0 else clarify,
            "assumption_check": fail if i == 0 else passed,
        } for i in range(2)],
    })
    return snapshot, rules, labels


def test_final_metrics_count_persisted_cases_and_distinct_verified_rules(inputs):
    report = evaluate(*inputs, final=True)
    assert report["complete"]
    metrics = report["metrics"]
    assert metrics["verified_requirement_coverage"] == {
        "numerator": 1, "denominator": 3, "rate": 1 / 3, "needs_clarification": 1,
    }
    assert metrics["assertion_correctness_rate"]["rate"] == 0.5
    assert metrics["executable_test_case_rate"]["rate"] == 0.5
    assert metrics["unsupported_assumption_rate"]["rate"] == 0.5
    assert [r["status"] for r in report["requirements"][0]["coverage"]] == [
        "COVERED", "NOT_COVERED", "NEEDS_CLARIFICATION",
    ]
    assert report["requirements"][0]["batches"][0]["raw_minus_persisted"] == 1
    assert report == evaluate(*inputs, final=True)


def test_draft_reports_incomplete_labels_and_final_refuses(inputs):
    snapshot, rules, labels = inputs
    labels.annotations.pop()
    report = evaluate(snapshot, rules, labels)
    assert report["metrics"] is None
    assert not report["complete"]
    assert report["annotated_cases"] == 1
    assert report["requirements"][0]["coverage"][1]["status"] == "NEEDS_CLARIFICATION"
    with pytest.raises(ValueError, match="Final evaluation incomplete"):
        evaluate(snapshot, rules, labels, final=True)


def test_draft_never_publishes_rates_even_when_complete(inputs):
    report = evaluate(*inputs)
    assert report["complete"] and report["metrics"] is None


@pytest.mark.parametrize("error", ["duplicate", "unknown_case", "unknown_rule", "wrong_requirement", "wrong_hash"])
def test_invalid_annotations_rejected_in_both_modes(inputs, error):
    snapshot, rules, labels = inputs
    if error == "duplicate":
        labels.annotations.append(labels.annotations[0])
    elif error == "unknown_case":
        labels.annotations[0].test_case_version_id = "unknown"
    elif error == "unknown_rule":
        labels.annotations[0].coverage[0].rule_id = "unknown"
    elif error == "wrong_requirement":
        labels.annotations[0].requirement_version_id = "unknown"
    else:
        labels.snapshot_sha256 = "unknown"
    for final in (False, True):
        with pytest.raises(ValueError):
            evaluate(snapshot, rules, labels, final=final)


@pytest.mark.parametrize("label", ["FAIL", "NEEDS_CLARIFICATION"])
def test_negative_or_uncertain_label_requires_note(inputs, label):
    payload = inputs[2].model_dump(mode="json")
    payload["annotations"][0]["executability"] = {"label": label, "note": "   "}
    with pytest.raises(ValidationError, match="evidence notes"):
        AnnotationFile.model_validate(payload)


def test_snapshot_tampering_and_raw_mismatch(inputs):
    payload = inputs[0].model_dump(mode="json")
    modified = deepcopy(payload)
    modified["requirements"][0]["summary"] = "changed"
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        Snapshot.model_validate(modified)
    payload["requirements"][0]["batches"][0]["cases"][0]["content"]["title"] = "altered"
    payload["snapshot_sha256"] = digest({k: v for k, v in payload.items() if k != "snapshot_sha256"})
    with pytest.raises(ValidationError, match="original generation output"):
        Snapshot.model_validate(payload)


def test_zero_denominators_are_undefined():
    assert ratio(0, 0) == {"numerator": 0, "denominator": 0, "rate": None}
