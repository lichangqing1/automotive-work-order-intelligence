from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from uuid import uuid4

import pandas as pd
import streamlit as st
from test_quality_view import render_test_quality

from automotive_quality.api.dashboard_client import ApiAuthenticationError, request_api
from automotive_quality.domains.evaluation.ai_value import RCA_METRIC_VERSION
from automotive_quality.domains.evaluation.rca_presentation import validate_rca_v2_provenance

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
API_BEARER_TOKEN = os.getenv("API_BEARER_TOKEN")
ROOT = Path(__file__).resolve().parents[1]


def api(
    path: str, method: str = "GET", payload: dict[str, object] | None = None, *, idempotency_key: str | None = None
) -> object:
    return request_api(API_BASE_URL, API_BEARER_TOKEN, path, method, payload, idempotency_key=idempotency_key)


def api_error_message(exc: Exception) -> str:
    if isinstance(exc, ApiAuthenticationError):
        return "API authentication failed. Check the dashboard credential."
    if isinstance(exc, HTTPError):
        return {
            401: "API authentication failed. Check the dashboard credential.",
            403: "This account does not have permission for that action.",
            404: "The requested record was not found.",
            409: "The API rejected this operation. Check its status before proceeding.",
            422: "The API rejected the input. Check required fields and their lengths.",
            429: "Request limit reached. Wait before trying again.",
            502: "The issue tracker is temporarily unavailable.",
            503: "The service is temporarily unavailable.",
        }.get(exc.code, "The API could not complete the request.")
    return "The API could not be reached or returned an unreadable response."


API_ERRORS = (ApiAuthenticationError, HTTPError, URLError, TimeoutError, ValueError)
OPERATION_STATES = {
    "OPERATION_IN_PROGRESS": "RUNNING",
    "OPERATION_AMBIGUOUS": "AMBIGUOUS",
    "OPERATION_FAILED": "FAILED",
}
BLOCKED_AI_STATES = {"RUNNING", "AMBIGUOUS", "FAILED"}


def capture_operation_error(operation: dict, exc: HTTPError) -> None:
    if exc.code not in {409, 503}:
        return
    try:
        body = json.loads(exc.read(16_384))
        detail = body.get("detail") if isinstance(body, dict) else None
    except (ValueError, OSError):
        return
    if not isinstance(detail, dict) or not isinstance(detail.get("code"), str):
        return
    state = OPERATION_STATES.get(detail["code"])
    if state:
        operation["state"] = state
        if isinstance(detail.get("operation_id"), str):
            operation["id"] = detail["operation_id"]


def ai_action(workbench: dict, slug: str, label: str, *, disabled: bool = False) -> None:
    operation = workbench.setdefault(slug, {})
    state = operation.get("state")
    result = operation.get("result")
    if st.button(label, key=f"workbench_{slug}", disabled=disabled or result is not None or state in BLOCKED_AI_STATES):
        if "key" not in operation:
            operation["key"] = uuid4().hex
        requirement_id = quote(workbench["requirement_version_id"], safe="")
        try:
            operation["result"] = api(
                f"/api/v1/requirements/{requirement_id}/{slug}", "POST", idempotency_key=operation["key"]
            )
            operation["state"] = "SUCCEEDED"
        except API_ERRORS as exc:
            if isinstance(exc, HTTPError):
                capture_operation_error(operation, exc)
            st.error(f"{label}: {api_error_message(exc)}")

    if operation.get("id") and st.button("Check operation status", key=f"workbench_status_{slug}"):
        try:
            status = api(f"/api/v1/ai-operations/{quote(operation['id'], safe='')}")
            operation["state"] = status["state"]
        except API_ERRORS as exc:
            st.error(api_error_message(exc))
    if operation.get("state") in BLOCKED_AI_STATES:
        st.warning(f"{label}: {operation['state']}. Use operation status to reconcile before proceeding.")
        if operation.get("id"):
            st.text(f"Operation ID: {operation['id']}")
    elif "key" in operation and "result" not in operation:
        st.info("Any manual retry of this action uses the same operation key.")


def render_workbench() -> None:
    st.session_state.setdefault("ai_test_workbench", {})
    workbench = st.session_state["ai_test_workbench"]
    with st.form("open_review_batch"):
        lookup = st.text_input("Review ID to open", max_chars=36)
        open_review = st.form_submit_button("Open Review")
    if open_review and lookup.strip():
        workbench["open_review_id"] = lookup.strip()
    if "open_review_id" in workbench:
        render_review_batch(workbench["open_review_id"])
    with st.form("local_requirement"):
        summary = st.text_input("Summary", max_chars=256)
        description = st.text_area("Description", max_chars=12_000)
        criteria = st.text_area("Acceptance criteria (optional)", max_chars=12_000)
        create = st.form_submit_button("Create Requirement")
    if create:
        if not summary.strip() or not description.strip():
            st.error("Summary and Description are required.")
        else:
            try:
                created = api("/api/v1/requirements", "POST", {
                    "summary": summary, "description": description, "acceptance_criteria": criteria.strip() or None,
                })
            except API_ERRORS as exc:
                st.error(api_error_message(exc))
                if (
                    not isinstance(exc, (HTTPError, ApiAuthenticationError))
                    or isinstance(exc, HTTPError) and exc.code >= 500
                ):
                    st.warning("Creation may have completed. Verify before submitting the form again.")
            else:
                workbench.clear()
                workbench["requirement_version_id"] = created["requirement_version_id"]
                st.success("Requirement created.")

    if "requirement_version_id" not in workbench:
        return
    st.text(f"Requirement version ID: {workbench['requirement_version_id']}")
    ai_action(workbench, "analyze", "Analyze Requirement")
    analysis = workbench["analyze"].get("result")
    if analysis is not None:
        for field, title in (
            ("business_rules", "Business rules"),
            ("risks", "Risks"),
            ("boundary_conditions", "Boundary conditions"),
            ("missing_information", "Missing information"),
            ("recommended_test_scenarios", "Recommended test scenarios"),
        ):
            st.markdown(f"**{title}**")
            st.text("\n".join(f"• {item}" for item in analysis["analysis"].get(field, [])) or "None reported")

    ai_action(workbench, "generate-tests", "Generate Tests", disabled=analysis is None)
    generated = workbench["generate-tests"].get("result")
    if generated is None:
        return
    review_id = generated["review_id"]
    st.text(f"Generation run ID: {generated['generation_run_id']}")
    for label, field in (
        ("Generated count", "generated"),
        ("Accepted for review", "accepted_for_review"),
        ("Rejected by validation", "rejected_by_validation"),
    ):
        st.metric(label, generated[field])
    st.text(f"Review ID: {review_id}")
    st.markdown("**Test case version IDs**")
    st.text("\n".join(generated["test_case_version_ids"]))
    workbench["review_id"] = review_id
    if workbench.get("open_review_id") != review_id:
        review = render_review_batch(review_id)
        if review is not None:
            workbench["review_status"] = review["status"]


def render_review_batch(review_id: str) -> dict | None:
    review_path = f"/api/v1/reviews/{quote(review_id, safe='')}"
    refresh = st.button("Refresh review status", key=f"refresh_review_{review_id}")
    try:
        review = api(review_path)
    except API_ERRORS as exc:
        st.error(api_error_message(exc))
        return None
    render_saved_case(review)
    st.subheader("Batch review")
    st.text(f"Review ID: {review_id}")
    st.text(f"Last known batch review status: {review['status']}")
    st.text(f"Reviewer: {review['reviewer'] or 'Unassigned'}")
    if review["review_comment"] is not None:
        st.text(f"Review comment: {review['review_comment']}")
    if review["external_system"] != "LOCAL":
        st.info("Read-only here. Make the decision in the configured issue tracker.")
        return review

    pending_key = f"uncertain_review_{review_id}"
    if refresh:
        st.session_state.pop(pending_key, None)
    if st.session_state.get(pending_key):
        st.warning("Submission outcome is uncertain. Refresh review status before deciding whether to try again.")
        return review
    actions = review["available_actions"]
    if not actions:
        st.caption("No review actions are available for this account or batch state.")
        return review
    action = None
    payload = None
    if "start" in actions and st.button("Start Review", key=f"start_review_{review_id}"):
        action = "start"
    if "approve" in actions or "reject" in actions:
        with st.form(f"decision_{review_id}"):
            comment = st.text_area("Review comment (optional)", max_chars=4_000)
            approve = st.form_submit_button("Approve", disabled="approve" not in actions)
            reject = st.form_submit_button("Reject", disabled="reject" not in actions)
        if approve or reject:
            action = "decision"
            payload = {"status": "APPROVED" if approve else "REJECTED", "comment": comment.strip() or None}
    if action is not None:
        try:
            api(f"{review_path}/{action}", "POST", payload)
        except API_ERRORS as exc:
            if not isinstance(exc, (HTTPError, ApiAuthenticationError)) or isinstance(exc, HTTPError) and exc.code >= 500:
                st.session_state[pending_key] = True
                st.warning("Submission outcome is uncertain. Refresh review status before deciding whether to try again.")
            st.error(api_error_message(exc))
        else:
            st.rerun()
    return review


def render_saved_case(review: dict) -> None:
    st.subheader("Saved test case details")
    review_id = review["review_id"]
    if not review["requirement_version_id"]:
        st.warning("The saved batch has no valid requirement association.")
        return
    selected = st.selectbox(
        "Test case version", review["artifact_ids"],
        key=f"workbench_test_case_{review_id}",
    )
    if selected is None:
        return
    requirement_id = quote(review["requirement_version_id"], safe="")
    version_id = quote(selected, safe="")
    try:
        detail = api(f"/api/v1/requirements/{requirement_id}/test-case-versions/{version_id}")
    except API_ERRORS as exc:
        st.error(f"Could not display the saved test case. {api_error_message(exc)}")
        return
    st.text(f"Title: {detail['title']}")
    st.text(f"Version: {detail['version']}")
    st.text(f"Test case version status: {detail['status']}")
    st.markdown("**Steps**")
    st.text("\n".join(f"{index}. {step}" for index, step in enumerate(detail["steps"], start=1)))
    st.markdown("**Expected result**")
    st.text(detail["expected_result"])


def published_ai_value_evidence() -> list[dict[str, object]]:
    reports = []
    for filename in ("test_generation_report.json", "rca_report.json"):
        path = ROOT / "artifacts/ai_value" / filename
        if not path.exists():
            continue
        summary = json.loads(path.read_text(encoding="utf-8"))
        experiment = summary["experiment"]
        reports.append({
            "experiment_id": experiment["experiment_id"], "experiment": experiment["experiment"],
            "provider": experiment["provider"], "model": experiment["model"],
            "dataset_version": experiment["dataset_version"], "summary": summary,
        })
    return reports


def render_rca_evaluation(experiment: dict, summary: dict) -> None:
    ai_metrics = summary["ai_assisted"]
    differences = summary["difference_ai_minus_baseline"]
    metric_version = summary.get("metric_version")
    if experiment["experiment_id"] != summary["experiment"]["experiment_id"]:
        st.warning("RCA source experiment mismatch. Corrected metrics unavailable.")
        return

    if metric_version == RCA_METRIC_VERSION:
        # New experiments already evaluated by v2 need no historical overlay.
        st.caption(f"Scoring version: {RCA_METRIC_VERSION} (as recorded in this experiment).")
        st.metric("Evidence support (v2)", f"{ai_metrics['evidence_support_rate']['mean']:.2%}")
        st.metric("Unsupported claims (v2)", f"{ai_metrics['unsupported_claim_rate']['mean']:.2%}")
        st.metric("Root-cause accuracy (v2)", f"{ai_metrics['root_cause_accuracy']['mean']:.2%}")
        st.metric("Correct abstention (v2)", f"{ai_metrics['correct_abstention']['mean']:.2%}")
    else:
        try:
            rca_v2 = json.loads((ROOT / "docs/portfolio/data/rca_metrics_v2.json").read_text(encoding="utf-8"))
            validate_rca_v2_provenance(summary, rca_v2)
        except (OSError, ValueError, KeyError, TypeError):
            st.warning("Corrected RCA v2 unavailable: source experiment, version or provenance could not be verified.")
            st.caption("Recorded metrics only; not verified as the current corrected interpretation.")
            st.metric("Evidence support (recorded, not verified as v2)", f"{ai_metrics['evidence_support_rate']['mean']:.2%}")
            st.metric("Unsupported claims (recorded, not verified as v2)", f"{ai_metrics['unsupported_claim_rate']['mean']:.2%}")
        else:
            corrected = rca_v2["corrected_v2"]
            historical = rca_v2["historical_v1"]
            st.markdown("#### Corrected RCA results (v2)")
            st.caption("Current interpretation: rca-metrics-v2 — rescored preserved evidence; no new model run.")
            support, unsupported, accuracy, abstention = st.columns(4)
            support.metric("Evidence support (corrected v2)", f"{corrected['evidence_support_rate']:.2%}")
            unsupported.metric("Unsupported claims (corrected v2)", f"{corrected['unsupported_claim_rate']:.2%}")
            accuracy.metric("Root-cause accuracy (corrected v2)", f"{corrected['root_cause_accuracy']:.2%}")
            abstention.metric("Correct abstention (corrected v2)", f"{corrected['correct_abstention']:.2%}")
            st.error(f"RCA corrected v2 policy — {corrected['quality_gate']}")
            st.markdown("#### Historical RCA results (v1, preserved)")
            st.caption("Historical v1 overstated evidence support; these values are not the current interpretation.")
            old_support, old_unsupported, old_accuracy = st.columns(3)
            old_support.metric("Evidence support (historical v1)", f"{historical['evidence_support_rate']:.2%}")
            old_unsupported.metric("Unsupported claims (historical v1)", f"{historical['unsupported_claim_rate']:.2%}")
            old_accuracy.metric("Root-cause accuracy (historical v1)", f"{historical['root_cause_accuracy']:.2%}")
            st.error(f"RCA historical v1 policy — {historical['quality_gate']}")
            st.caption(f"Source: {rca_v2['source_comparison_report']} · {rca_v2['source_experiment_id']}")

    st.markdown("#### Recorded investigation measurements")
    time_col, useful_col = st.columns(2)
    time_col.metric("Investigation time", f"{ai_metrics['active_investigation_seconds']['mean']:.1f} s",
                    f"{differences['active_investigation_seconds']:+.1f} s", delta_color="inverse")
    useful_col.metric("Recommended-check usefulness", f"{ai_metrics['recommended_check_usefulness']['mean']:.1%}")


st.set_page_config(page_title="Automotive Quality Platform", page_icon="🚗", layout="wide")
st.title("Automotive Quality Platform")
st.caption("FastAPI-backed quality, testing, retrieval, and AI workflows")

try:
    metrics = api("/api/v1/metrics/overview")
except API_ERRORS as exc:
    st.error(api_error_message(exc))
    metrics = None

cols = st.columns(3)
if metrics is not None:
    for col, label, key in zip(cols, ["Work orders", "Open backlog", "OTA work orders"], ["total_work_orders", "open_backlog", "ota_work_orders"]):
        col.metric(label, f"{metrics[key]:,}")

overview, runs, retrieval, ai_value, workbench, test_quality = st.tabs([
    "Quality overview", "Test runs", "Case retrieval", "AI Value", "AI Test Workbench",
    "AI Test Quality Evaluation",
])
with test_quality:
    render_test_quality()
with workbench:
    render_workbench()
with overview:
    if metrics is not None:
        st.json(metrics)
with runs:
    try:
        st.dataframe(pd.DataFrame(api("/api/v1/test-runs")), width="stretch")
    except API_ERRORS as exc:
        st.error(api_error_message(exc))
with retrieval:
    dataset_version = st.text_input("Dataset version", "local-v1")
    description = st.text_area("Issue description", "Central display intermittently black after OTA")
    error_code = st.text_input("Error code", "IVI_E104")
    ota_version = st.text_input("OTA version", "6.2.1")
    if st.button("Retrieve authoritative evidence", type="primary"):
        payload = {"dataset_version": dataset_version, "vehicle_model": "Model-X", "description": description, "error_code": error_code, "ota_version": ota_version}
        try:
            matches = api("/api/v1/retrieval/search?top_k=5", "POST", payload)
            st.dataframe(pd.DataFrame(matches), width="stretch")
        except API_ERRORS as exc:
            st.error(api_error_message(exc))
with ai_value:
    st.subheader("Measured AI value")
    st.caption("Publishable means the evidence is complete. Policy status determines whether the evaluated configuration is approved.")
    try:
        experiments = api("/api/v1/ai-value/experiments")
    except API_ERRORS as exc:
        st.error(api_error_message(exc))
        experiments = []
    if not experiments:
        experiments = published_ai_value_evidence()
        if experiments:
            st.info("Showing the committed, sanitized real-provider evidence artifacts. Runtime persistence is currently empty.")
        else:
            st.info("No persisted real-provider benchmark exists. Mock runs are regression-only and must not be presented as AI value.")
    publishable_experiments = [
        experiment for experiment in experiments
        if (experiment.get("summary") or {}).get("experiment", {}).get("publishable")
    ]
    if publishable_experiments:
        st.markdown("#### Current policy decisions")
        decision_columns = st.columns(len(publishable_experiments))
        for column, experiment in zip(decision_columns, publishable_experiments):
            summary = experiment.get("summary") or {}
            status = summary.get("quality_gates", {}).get("status", "UNKNOWN")
            with column:
                if status == "PASS":
                    st.success(f"{experiment['experiment'].upper()} — PASS")
                else:
                    st.error(f"{experiment['experiment'].upper()} — {status}")
                st.caption("Publishable evidence; autonomous promotion remains blocked." if status != "PASS" else "Publishable evidence; policy thresholds passed.")
    for experiment in experiments:
        st.markdown(f"### {experiment['experiment_id']} — {experiment['experiment']}")
        st.caption(f"Provider: {experiment['provider']} · Model: {experiment['model']} · Dataset: {experiment['dataset_version']}")
        summary = experiment.get("summary") or {}
        if summary.get("experiment", {}).get("publishable"):
            gate_status = summary.get("quality_gates", {}).get("status", "UNKNOWN")
            if gate_status == "PASS":
                st.success(f"{experiment['experiment'].upper()} POLICY — PASS")
            else:
                st.error(f"{experiment['experiment'].upper()} POLICY — {gate_status}")

            differences = summary.get("difference_ai_minus_baseline", {})
            ai_metrics = summary.get("ai_assisted", {})
            if experiment["experiment"] == "test-generation":
                improved, failed = st.columns(2)
                with improved:
                    st.markdown("#### What AI improved")
                    st.metric("Requirement coverage vs deterministic", f"{ai_metrics['requirement_coverage']['mean']:.1%}", f"{differences['requirement_coverage']:+.1%}")
                    st.metric("Negative coverage", f"{ai_metrics['negative_coverage']['mean']:.1%}", f"{differences['negative_coverage']:+.1%}")
                    st.metric("Human effort saving", f"{summary['efficiency']['human_effort_saving_rate']:.1%}")
                with failed:
                    st.markdown("#### Where AI failed")
                    st.metric("Unsupported assumptions", f"{ai_metrics['unsupported_assumption_rate']['mean']:.1%}", delta_color="inverse")
                    st.metric("Approval rate", f"{ai_metrics['approval_rate']['mean']:.1%}")
                    human_coverage = summary.get("human_only", {}).get("requirement_coverage", {}).get("mean")
                    if human_coverage is not None:
                        st.metric("Human-only coverage", f"{human_coverage:.1%}", f"AI {ai_metrics['requirement_coverage']['mean'] - human_coverage:+.1%}")
            else:
                render_rca_evaluation(experiment, summary)

            st.warning("Decision: AI provides measurable productivity value but is not approved for autonomous use.")
            details_label = (
                "Recorded RCA source report (original values, not overlaid)"
                if experiment["experiment"] == "rca" else "Detailed metrics and policy evaluations"
            )
            with st.expander(details_label):
                st.json(summary)
        else:
            st.warning("Not publishable: a real-provider run and required human review are incomplete.")
            with st.expander("Incomplete experiment details"):
                st.json(summary)
