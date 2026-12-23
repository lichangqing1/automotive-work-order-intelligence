"""Read-only presentation of the frozen Task 006 evaluation.

Can also run independently of the API-backed dashboard.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import streamlit as st

from automotive_quality.domains.evaluation.test_case_quality import (
    AnnotationFile,
    RuleFile,
    Snapshot,
    evaluate,
)

DATASET = Path(__file__).resolve().parents[1] / "evaluation/workbench_test_quality/v1"
VIN = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])", re.IGNORECASE | re.ASCII)
METRICS = (
    ("verified_requirement_coverage", "Verified Requirement Coverage", "Covered checkpoints / all defined checkpoints"),
    ("assertion_correctness_rate", "Assertion Correctness", "PASS assertions / all persisted cases"),
    ("executable_test_case_rate", "Executability", "PASS executability / all persisted cases"),
    ("unsupported_assumption_rate", "Unsupported Assumption Rate", "FAIL assumption checks / all persisted cases"),
)
DIMENSIONS = (
    ("assertion_correctness", "Assertion correctness"),
    ("executability", "Executability"),
    ("assumption_check", "Assumption check"),
)


def mask_vins(value: Any) -> Any:
    """Recursively redact display strings, including nested JSON keys, on a copy."""
    if isinstance(value, str):
        return VIN.sub("[VIN REDACTED]", value)
    if isinstance(value, list):
        return [mask_vins(item) for item in value]
    if isinstance(value, dict):
        return {mask_vins(key): mask_vins(item) for key, item in value.items()}
    return value


def load_evaluation(directory: Path = DATASET) -> dict:
    snapshot = Snapshot.model_validate_json((directory / "snapshot.json").read_text(encoding="utf-8"))
    rules = RuleFile.model_validate_json((directory / "rules.json").read_text(encoding="utf-8"))
    annotations = AnnotationFile.model_validate_json((directory / "annotations.json").read_text(encoding="utf-8"))
    report = evaluate(snapshot, rules, annotations, final=True)
    # Never render the unsanitized loaded objects or validation diagnostics.
    return mask_vins({"snapshot": snapshot.model_dump(mode="json"), "report": report})


def assessment_rows(annotation: dict) -> list[dict]:
    rows = [
        {"Dimension": f"Coverage — {entry['rule_id']}", "Label": entry["label"], "Evidence note": entry["note"]}
        for entry in annotation["coverage"]
    ]
    for key, title in DIMENSIONS:
        item = annotation[key]
        rows.append({"Dimension": title, "Label": item["label"], "Evidence note": item["note"]})
    return rows


def display_metric(metric: dict) -> str:
    rate = metric["rate"]
    value = "N/A" if rate is None else f"{rate:.2%}"
    return f"{value} ({metric['numerator']}/{metric['denominator']})"


def render_test_quality() -> None:
    st.subheader("AI Test Quality Evaluation")
    st.caption("Sanitized public derivative of the human-confirmed Task 006 baseline · read-only · no model or database required.")
    try:
        view = load_evaluation()
    except FileNotFoundError:
        st.error("Frozen evaluation files are missing. Quality metrics are unavailable.")
        return
    except OSError:
        st.error("Frozen evaluation files could not be read. Quality metrics are unavailable.")
        return
    except (ValueError, TypeError, KeyError):
        st.error("Frozen evaluation integrity or format validation failed. Quality metrics are unavailable.")
        return

    snapshot, report = view["snapshot"], view["report"]
    batches = [batch for req in snapshot["requirements"] for batch in req["batches"]]
    runs = [batch["generation_run"] or {} for batch in batches]
    models = sorted({
        f"{run.get('model') or 'Unknown model'} · Prompt {run.get('prompt_version') or 'unknown'}"
        for run in runs
    })
    st.text("Model / prompt: " + "; ".join(models))
    st.text(f"Dataset: {snapshot['dataset_id']} · {snapshot['version']}")
    st.caption(f"Snapshot fingerprint: {snapshot['snapshot_sha256']} · Reviewer: {report['human_annotation_author']}")
    cases = [case for req in report["requirements"] for case in req["cases"]]
    note_count = sum(
        row["Label"] != "PASS" and bool(row["Evidence note"].strip())
        for case in cases for row in assessment_rows(case["annotation"])
    )
    counts = st.columns(4)
    counts[0].metric("Requirements", len(report["requirements"]))
    counts[1].metric("Persisted generated cases", report["expected_cases"])
    counts[2].metric("Requirement checkpoints", sum(len(req["coverage"]) for req in report["requirements"]))
    counts[3].metric("Evidence notes (FAIL / NEEDS_CLARIFICATION)", note_count)
    for column, (key, title, definition) in zip(st.columns(4), METRICS):
        column.metric(title, display_metric(report["metrics"][key]))
        column.caption(definition)
    st.caption("Pooled counts; NEEDS_CLARIFICATION remains in the denominator. Coverage is human-verified, "
               "not model-claimed. Executability is an assessment, not an actual test execution result.")
    st.info("Small exploratory sample: these frozen human-review results do not establish overall model accuracy. "
            "No controlled Prompt v3/v4 comparison has been completed.")
    st.caption("Four VIN-like data values were replaced with non-vehicle placeholders in the public dataset. "
               "The private original is retained by the project author; public fingerprints certify the derivative only. "
               "VIN-like placeholders are additionally masked in this view.")

    requirements = {req["requirement_version_id"]: req for req in snapshot["requirements"]}
    requirement_id = st.selectbox("Evaluated requirement", list(requirements),
                                  format_func=lambda key: f"{requirements[key]['summary']} · {key}",
                                  key="quality_requirement")
    if requirement_id is None:
        return
    requirement = requirements[requirement_id]
    assessment = next(req for req in report["requirements"] if req["requirement_version_id"] == requirement_id)
    st.markdown("#### Original requirement")
    st.text(requirement["description"])
    st.markdown("**Acceptance criteria**")
    st.text(requirement["acceptance_criteria"] if requirement["acceptance_criteria"] is not None else "Not recorded")
    st.markdown("#### Human-confirmed checkpoints")
    st.table([
        {"Checkpoint": rule["rule_id"], "Expected behavior / source": rule["expected_behavior"],
         "Coverage status": rule["status"]}
        for rule in assessment["coverage"]
    ])

    st.markdown("#### Failure evidence — recorded labels only")
    gaps = [
        {"Checkpoint": rule["rule_id"], "Status": rule["status"], "Expected behavior / source": rule["expected_behavior"]}
        for rule in assessment["coverage"] if rule["status"] != "COVERED"
    ]
    if gaps:
        st.table(gaps)
    adverse = [
        {"Case": case["test_case_version_id"], "Title": case["title"], **row}
        for case in assessment["cases"] for row in assessment_rows(case["annotation"]) if row["Label"] != "PASS"
    ]
    # The frozen evaluator's dimensions are the categories; no new root-cause judgments.
    with st.expander("All FAIL / NEEDS_CLARIFICATION evidence for this requirement"):
        if adverse:
            st.dataframe(adverse, hide_index=True)
        else:
            st.caption("No adverse labels recorded.")

    st.markdown("#### Persisted test case and human evaluation")
    case_records = {
        case["test_case_version_id"]: (case, batch)
        for batch in requirement["batches"] for case in batch["cases"]
    }
    case_id = st.selectbox("Evaluated test case", list(case_records),
                           format_func=lambda key: f"{case_records[key][0]['content'].get('title', key)} · {key}",
                           key=f"quality_case_{requirement_id}")
    if case_id is None:
        return
    case, batch = case_records[case_id]
    annotation = next(item["annotation"] for item in assessment["cases"] if item["test_case_version_id"] == case_id)
    st.text(f"Test case version ID: {case_id}")
    st.text(f"Workflow case status: {case['status']} · Batch status: {batch['review_status']}")
    st.caption("Workflow APPROVED / REJECTED is separate from human quality PASS / FAIL / NEEDS_CLARIFICATION.")
    content = case["content"]
    st.markdown("**Sanitized persisted case details (display-masked)**")
    for field, title in (
        ("title", "Title"), ("objective", "Objective"), ("preconditions", "Preconditions"),
        ("test_data", "Test data"), ("steps", "Steps"), ("expected_result", "Expected result"),
        ("unsupported_assumptions", "Model-reported unsupported assumptions (not a human label)"),
    ):
        if field in content:
            st.markdown(f"**{title}**")
            value = content[field]
            if isinstance(value, list):
                if value and all(isinstance(item, str) for item in value):
                    st.text("\n".join(f"{i}. {item}" for i, item in enumerate(value, 1)))
                else:
                    st.text(str(value))
            else:
                st.text(str(value))
    with st.expander("Complete persisted case JSON (display-masked)"):
        st.json(content, expanded=False)
    st.markdown("**Human quality labels and evidence**")
    if not annotation["coverage"]:
        st.caption("No verified checkpoint mapping recorded for this case.")
    st.table(assessment_rows(annotation))
    if annotation["review_notes"]:
        st.text(annotation["review_notes"])
    st.caption(f"Coverage reviewed: {annotation['coverage_reviewed']}")
    st.markdown("**Source and review provenance**")
    run = batch["generation_run"] or {}
    st.json({
        "review_id": batch["review_id"], "review_status": batch["review_status"],
        "review_comment": batch["review_comment"], "source_ai_run_id": case["source_ai_run_id"],
        "raw_case_count": batch["raw_case_count"], "persisted_count": len(batch["cases"]),
        "generation_run": {key: value for key, value in run.items() if key != "output"},
    }, expanded=False)
    if "output" in run:
        with st.expander("Sanitized structured model output for this batch (display-masked)"):
            st.json(run["output"], expanded=False)


if __name__ == "__main__":
    st.set_page_config(page_title="AI Test Quality Evaluation", layout="wide")
    render_test_quality()
