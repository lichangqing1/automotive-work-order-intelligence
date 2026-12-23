import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import TEST_AUTH_HEADERS, TEST_READER_HEADERS, TEST_REVIEWER_HEADERS
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, event, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from automotive_quality.api import v1
from automotive_quality.api.dependencies import database_session
from automotive_quality.api.main import app
from automotive_quality.api.v1 import _issue_tracker
from automotive_quality.domains.ai.schemas import GeneratedTestSuite, RequirementAnalysis
from automotive_quality.domains.work_orders.ingestion import ingest_generated_dataset
from automotive_quality.infrastructure.database import models
from automotive_quality.infrastructure.database.base import Base
from automotive_quality.infrastructure.sources.synthetic import generate_dataset
from automotive_quality.integrations.issue_tracker import LocalIssueTracker

engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)


@event.listens_for(engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


Base.metadata.create_all(engine)
with Session(engine) as seed_session:
    ingest_generated_dataset(seed_session, generate_dataset(rows=200, seed=7, defect_rate=0), version="api-test")
    seed_session.commit()


def _session_override():
    with Session(engine) as session:
        yield session
        if session.in_transaction():
            session.commit()


app.dependency_overrides[database_session] = _session_override
client = TestClient(app, headers=TEST_AUTH_HEADERS)
reviewer_client = TestClient(app, headers=TEST_REVIEWER_HEADERS)

CONTEXT_CASES = json.loads((Path(__file__).parent / "fixtures/acceptance_criteria_cases.json").read_text())


class RecordingProvider:
    def __init__(self, fixture_provider):
        self.name = fixture_provider.name
        self.model = fixture_provider.model
        self.responses = fixture_provider.responses
        self.calls = []

    def generate_structured(self, *, prompt, response_model):
        user_data = prompt.split("\n\n", 1)[1]
        payload = json.loads(user_data.split(" BEGIN\n", 1)[1].removesuffix("\nUNTRUSTED_TASK_DATA_JSON END"))
        self.calls.append((response_model, prompt, payload, hashlib.sha256(user_data.encode()).hexdigest()))
        return response_model.model_validate(self.responses[response_model])


@pytest.mark.parametrize(
    "case", CONTEXT_CASES + [
        {**CONTEXT_CASES[0], "id": "exact-duplicate", "acceptance_criteria": CONTEXT_CASES[0]["description"]},
        {**CONTEXT_CASES[0], "id": "normalized-duplicate", "acceptance_criteria": "Ｃlosed  work orders\nrequire a resolution."},
        {**CONTEXT_CASES[0], "id": "legacy-blank", "acceptance_criteria": " \n\t"},
    ],
    ids=lambda case: case["id"],
)
def test_persisted_requirement_uses_context_in_both_prompts(case, monkeypatch):
    factory = v1._ai_workflow
    recorder = None

    def workflow(session):
        nonlocal recorder
        service = factory(session)
        if recorder is None:
            recorder = RecordingProvider(service.provider)
        service.provider = recorder
        return service

    monkeypatch.setattr(v1, "_ai_workflow", workflow)
    payload = {field: case[field] for field in ("summary", "description", "acceptance_criteria")}
    legacy_blank = case["id"] == "legacy-blank"
    if legacy_blank:
        payload["acceptance_criteria"] = None
    created = client.post("/api/v1/requirements", json=payload)
    assert created.status_code == 201
    version_id = created.json()["requirement_version_id"]
    if legacy_blank:
        with Session(engine) as session:
            session.get(models.RequirementVersion, version_id).acceptance_criteria = case["acceptance_criteria"]
            session.commit()
    # Generate without prior analysis to exercise the shared context and auto-analysis.
    url = f"/api/v1/requirements/{version_id}/generate-tests"
    headers = {"Idempotency-Key": uuid4().hex}
    result = client.post(url, headers=headers)
    assert result.status_code == 200
    replay = client.post(url, headers=headers)
    assert replay.status_code == 200 and replay.json() == result.json()
    assert replay.headers["Idempotent-Replay"] == "true"
    assert recorder is not None
    first, second = recorder.calls
    expected = {field: case[field] for field in ("summary", "description", "acceptance_criteria")}
    if case["id"].endswith("duplicate") or legacy_blank:
        expected["acceptance_criteria"] = None
    assert first[0] is RequirementAnalysis and second[0] is GeneratedTestSuite
    assert first[2] == second[2]["requirement_context"] == expected
    assert "do not assign priority" in second[1].lower()
    assert "ask for clarification" in first[1]
    assert "12,000 characters" in second[1]
    with Session(engine) as session:
        record = session.get(models.RequirementVersion, version_id)
        assert record.acceptance_criteria == case["acceptance_criteria"]
        for run_id, prompt_version, call in (
            (record.analysis_ai_run_id, "v2", first), (result.json()["generation_run_id"], "v3", second),
        ):
            audit = session.get(models.AIRun, run_id)
            assert audit.prompt_version == prompt_version and audit.input_hash == call[3]
        assert second[2]["analysis"] == record.analysis
        review = session.get(models.ReviewRequest, result.json()["review_id"])
        assert review.status == "REVIEW_REQUIRED"
        assert review.artifact_ids == result.json()["test_case_version_ids"]


@pytest.fixture
def local_requirement_payload() -> dict[str, str]:
    return {
        "summary": "OTA work order validation",
        "description": "Resolved OTA work orders must contain resolved_at.",
        "acceptance_criteria": "Reject resolved work orders without resolved_at.",
    }


def test_legacy_analysis_is_reused_without_relabeling_audit(local_requirement_payload, monkeypatch) -> None:
    created = client.post("/api/v1/requirements", json=local_requirement_payload)
    assert created.status_code == 201
    version_id = created.json()["requirement_version_id"]
    with Session(engine) as session:
        service = v1._ai_workflow(session)
        recorder = RecordingProvider(service.provider)
        service.provider = recorder
        record = session.get(models.RequirementVersion, version_id)
        old_analysis = service.analyze_requirement(record.summary + "\n" + record.description)
        old_run_id = service.last_run_id
        record.analysis = old_analysis.model_dump(mode="json")
        record.analysis_ai_run_id = old_run_id
        session.commit()
        service.generate_tests(record.description, old_analysis, prompt_version="v2")
        old_generation_id = service.last_run_id

    direct = client.post("/api/v1/ai/tests/generate", json={
        "requirement": local_requirement_payload["description"], "analysis": old_analysis.model_dump(mode="json"),
    }, headers={"Idempotency-Key": uuid4().hex})
    assert direct.status_code == 200

    factory = v1._ai_workflow

    def workflow(session):
        service = factory(session)
        service.provider = recorder
        return service

    monkeypatch.setattr(v1, "_ai_workflow", workflow)
    result = client.post(f"/api/v1/requirements/{version_id}/generate-tests")
    assert result.status_code == 200
    legacy, historical_generation, generation = recorder.calls
    assert legacy[0] is RequirementAnalysis and isinstance(legacy[2], str)
    assert historical_generation[2]["requirement"] == local_requirement_payload["description"]
    assert generation[0] is GeneratedTestSuite
    assert generation[2]["requirement_context"] == local_requirement_payload
    assert generation[2]["analysis"] == old_analysis.model_dump(mode="json")
    with Session(engine) as session:
        assert session.get(models.RequirementVersion, version_id).analysis_ai_run_id == old_run_id
        assert session.get(models.AIRun, old_run_id).prompt_version == "v1"
        assert session.get(models.AIRun, old_generation_id).prompt_version == "v2"
        assert session.get(models.AIRun, result.json()["generation_run_id"]).prompt_version == "v3"


def test_create_local_requirement_persists_content_identity_and_actor(local_requirement_payload, monkeypatch) -> None:
    # Exercise production cleanup as a FastAPI override, on the existing test engine.
    monkeypatch.setattr("automotive_quality.api.dependencies.get_engine", lambda: engine)
    monkeypatch.setitem(app.dependency_overrides, database_session, database_session)
    first = client.post("/api/v1/requirements", json={**local_requirement_payload, "summary": " OTA work order validation "})
    second = client.post("/api/v1/requirements", json=local_requirement_payload)

    assert first.status_code == second.status_code == 201
    result = first.json()
    assert set(result) == {"requirement_id", "requirement_version_id", "version", "summary"}
    assert result["summary"] == local_requirement_payload["summary"]
    assert result["version"] == 1
    assert result["requirement_id"] != second.json()["requirement_id"]
    assert result["requirement_version_id"] != second.json()["requirement_version_id"]
    with Session(engine) as session:
        record = session.get(models.RequirementVersion, result["requirement_version_id"])
        duplicate = session.get(models.RequirementVersion, second.json()["requirement_version_id"])
        assert record is not None and duplicate is not None
        assert record.requirement_id == result["requirement_id"]
        assert record.external_system == LocalIssueTracker.name == "LOCAL"
        assert record.external_reference.startswith("LOCAL:")
        assert record.description == local_requirement_payload["description"]
        assert record.acceptance_criteria == local_requirement_payload["acceptance_criteria"]
        assert record.created_by_principal_id == "pytest-operator"
        assert len(record.content_hash) == 64 and record.content_hash == duplicate.content_hash


@pytest.mark.parametrize(
    "invalid",
    [
        {"summary": " "},
        {"summary": "x" * 257},
        {"summary": "split\nsummary"},
        {"description": " \n\t"},
        {"description": 123},
        {"description": "x" * 12_001},
        {"description": "invalid\x00text"},
        {"acceptance_criteria": " "},
        {"acceptance_criteria": "x" * 12_001},
        {"external_system": "JIRA"},
    ],
)
def test_create_local_requirement_rejects_invalid_input(local_requirement_payload, invalid) -> None:
    response = client.post("/api/v1/requirements", json={**local_requirement_payload, **invalid})
    assert response.status_code == 422


def test_create_local_requirement_requires_authentication_and_permission(local_requirement_payload) -> None:
    anonymous = TestClient(app).post("/api/v1/requirements", json=local_requirement_payload)
    forbidden = reviewer_client.post("/api/v1/requirements", json=local_requirement_payload)
    assert anonymous.status_code == 401
    assert forbidden.status_code == 403


def test_create_local_requirement_rolls_back_failed_commit(local_requirement_payload) -> None:
    observed = {"commit_attempts": 0, "rollbacks": 0}

    def fail_commit(_connection: Connection) -> None:
        observed["commit_attempts"] += 1
        raise SQLAlchemyError("simulated commit failure")

    def count_rollback(_session: Session) -> None:
        observed["rollbacks"] += 1

    statement = select(func.count()).select_from(models.RequirementVersion)
    with Session(engine) as session:
        before = session.scalar(statement)
    event.listen(engine, "commit", fail_commit)
    event.listen(Session, "after_rollback", count_rollback)
    try:
        response = client.post("/api/v1/requirements", json=local_requirement_payload)
    finally:
        event.remove(engine, "commit", fail_commit)
        event.remove(Session, "after_rollback", count_rollback)
    assert response.status_code == 503
    assert response.json() == {"detail": "Unable to save local requirement"}
    assert observed == {"commit_attempts": 1, "rollbacks": 1}
    with Session(engine) as session:
        assert session.scalar(statement) == before


def test_local_requirement_can_be_analyzed_generated_and_traced(local_requirement_payload) -> None:
    payload = {key: value for key, value in local_requirement_payload.items() if key != "acceptance_criteria"}
    created = client.post("/api/v1/requirements", json=payload)
    assert created.status_code == 201
    requirement_id = created.json()["requirement_version_id"]
    analysis = client.post(f"/api/v1/requirements/{requirement_id}/analyze")
    assert analysis.status_code == 200 and analysis.json()["requirement_version_id"] == requirement_id
    generated = client.post(f"/api/v1/requirements/{requirement_id}/generate-tests")
    assert generated.status_code == 200
    batch = generated.json()
    review = client.get(f"/api/v1/reviews/{batch['review_id']}")
    assert review.status_code == 200
    assert review.json()["status"] == "REVIEW_REQUIRED"
    assert review.json()["artifact_ids"] == batch["test_case_version_ids"]
    trace = client.get(f"/api/v1/traceability/requirements/{requirement_id}")
    assert trace.status_code == 200
    assert trace.json()["requirement"]["analysis_ai_run_id"] == analysis.json()["ai_run_id"]
    assert {item["id"] for item in trace.json()["test_case_versions"]} == set(batch["test_case_version_ids"])
    assert batch["review_id"] in {item["id"] for item in trace.json()["reviews"]}

    version_id = batch["test_case_version_ids"][0]
    detail_url = f"/api/v1/requirements/{requirement_id}/test-case-versions/{version_id}"
    with Session(engine) as session:
        record = session.get(models.TestCaseVersion, version_id)
        assert record is not None
        saved = {**record.content, "title": "Saved title", "steps": ["Saved step"], "expected_result": "Saved outcome"}
        record.content = saved
        session.commit()
    with TestClient(app, headers=TEST_READER_HEADERS) as reader:
        detail = reader.get(detail_url)
        missing = reader.get(f"/api/v1/requirements/{requirement_id}/test-case-versions/TCV-MISSING")
        other = client.post("/api/v1/requirements", json=payload)
        assert other.status_code == 201
        wrong_requirement = reader.get(
            f"/api/v1/requirements/{other.json()['requirement_version_id']}/test-case-versions/{version_id}"
        )
    assert detail.status_code == 200
    assert detail.json() == {
        "test_case_version_id": version_id, "version": 1, "status": "REVIEW_REQUIRED",
        "title": "Saved title", "steps": ["Saved step"], "expected_result": "Saved outcome",
    }
    assert missing.status_code == wrong_requirement.status_code == 404
    assert missing.json() == wrong_requirement.json()

    malformed = [
        {key: value for key, value in saved.items() if key != "title"},
        {**saved, "steps": "private malformed steps"},
        {**saved, "expected_result": "   "},
        ["private malformed content"],
    ]
    for content in malformed:
        with Session(engine) as session:
            record = session.get(models.TestCaseVersion, version_id)
            assert record is not None
            record.content = content
            session.commit()
        response = client.get(detail_url)
        assert response.status_code == 500
        assert response.json() == {
            "detail": {"code": "INVALID_TEST_CASE_CONTENT", "message": "Saved test case details are invalid"}
        }
    with Session(engine) as session:
        record = session.get(models.TestCaseVersion, version_id)
        assert record is not None
        record.content = saved
        session.commit()


def test_liveness_contract() -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_versioned_retrieval_contract() -> None:
    response = client.post("/api/v1/retrieval/search?top_k=2", json={
        "dataset_version": "api-test", "vehicle_model": "Model-X", "ota_version": "6.2.1",
        "description": "central display black after OTA", "error_code": "IVI_E104",
    })
    assert response.status_code == 200
    assert len(response.json()) == 2


def test_unknown_test_run_returns_404() -> None:
    response = client.get("/api/v1/test-runs/TR-MISSING")
    assert response.status_code == 404


def test_overview_metrics_are_database_backed() -> None:
    response = client.get("/api/v1/metrics/overview")
    assert response.status_code == 200
    assert response.json()["total_work_orders"] == 200
    assert response.json()["ota_work_orders"] > 0


def test_requirement_analysis_contract() -> None:
    response = client.post("/api/v1/ai/requirements/analyze", json={"requirement": "Resolved OTA work orders need timestamps"})
    assert response.status_code == 200
    assert response.json()["risks"]


def test_all_structured_ai_workflows_are_exposed() -> None:
    analysis = client.post("/api/v1/ai/requirements/analyze", json={"requirement": "Resolved OTA orders need timestamps"}).json()
    tests = client.post("/api/v1/ai/tests/generate", json={"requirement": "Resolved OTA orders need timestamps", "analysis": analysis})
    rule = client.post("/api/v1/ai/dq-rules/generate", json={"requirement": "Resolved orders require resolved_at"})
    rca = client.post("/api/v1/ai/rca/analyze", json={"evidence": {}})
    assert tests.status_code == rule.status_code == rca.status_code == 200
    assert tests.json()["cases"][0]["review_status"] == "REVIEW_REQUIRED"
    assert rule.json()["rule"]["status"] == "DRAFT"
    assert rca.json()["insufficient_evidence"] is True


def test_legacy_ai_is_explicitly_a_baseline() -> None:
    payload = {"dataset_version": "api-test", "vehicle_model": "Model-X", "description": "display black", "error_code": "IVI_E104"}
    assert client.post("/api/v1/ai/rca", json=payload).status_code == 404
    assert client.post("/api/v1/baselines/ai/rca", json=payload).status_code == 200


def test_retrieval_never_manufactures_missing_data() -> None:
    response = client.post("/api/v1/retrieval/search", json={"dataset_version": "missing", "vehicle_model": "Model-X", "description": "display black"})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "RETRIEVAL_INDEX_NOT_READY"


def test_dataset_version_is_the_public_data_identity() -> None:
    versions = client.get("/api/v1/datasets")
    detail = client.get("/api/v1/datasets/api-test")
    assert versions.status_code == detail.status_code == 200
    assert versions.json()[0]["version"] == "api-test"
    assert detail.json()["snapshot_count"] == 200


def test_ai_assisted_jira_review_execution_defect_and_traceability_workflow() -> None:
    imported = client.post("/api/v1/requirements/import/jira", json={"issue_key": "AUTO-103"})
    assert imported.status_code == 200
    requirement_version_id = imported.json()["requirement_version_id"]

    analysis = client.post(f"/api/v1/requirements/{requirement_version_id}/analyze")
    generated = client.post(f"/api/v1/requirements/{requirement_version_id}/generate-tests")
    assert analysis.status_code == generated.status_code == 200
    generation = generated.json()
    review_id = generation["review_id"]
    version_id = generation["test_case_version_ids"][0]
    with Session(engine) as audit_session:
        requirement_record = audit_session.get(models.RequirementVersion, requirement_version_id)
        version_record = audit_session.get(models.TestCaseVersion, version_id)
        assert requirement_record is not None
        assert requirement_record.created_by_principal_id == "pytest-operator"
        assert version_record is not None
        assert version_record.generated_by_principal_id == "pytest-operator"

    blocked = client.post("/api/v1/test-runs", json={"requirement_version_id": requirement_version_id, "test_case_version_ids": [version_id], "dataset_version": "api-test", "actuals": {version_id: "submitted while pending"}})
    assert blocked.status_code == 409

    tracker = _issue_tracker()
    assert isinstance(tracker, LocalIssueTracker)
    synced = reviewer_client.post(
        f"/api/v1/reviews/{review_id}/decision",
        json={
            "status": "Approved",
            "reviewer": "pytest-reviewer",
            "comment": "Reviewed test intent and evidence",
        },
    )
    assert synced.json()["status"] == "APPROVED"
    with Session(engine) as audit_session:
        review_record = audit_session.get(models.ReviewRequest, review_id)
        assert review_record is not None and review_record.reviewer == "pytest-reviewer"

    executed = client.post("/api/v1/test-runs", json={"requirement_version_id": requirement_version_id, "test_case_version_ids": [version_id], "dataset_version": "api-test", "actuals": {version_id: "Unexpected system behavior"}})
    assert executed.status_code == 200
    assert executed.json()["status"] == "FAILED"
    with Session(engine) as audit_session:
        run_record = audit_session.get(models.TestRun, executed.json()["test_run_id"])
        assert run_record is not None
        assert run_record.submitted_by_principal_id == "pytest-operator"
        result_record = audit_session.scalar(
            select(models.TestResult).where(models.TestResult.test_run_id == run_record.test_run_id)
        )
        assert result_record is not None
        assert result_record.evidence["submitted_by_principal_id"] == "pytest-operator"
    bug_keys = [key for key in tracker.issues if key.startswith("BUG-")]
    assert len(bug_keys) == 1

    duplicate = client.post("/api/v1/test-runs", json={"requirement_version_id": requirement_version_id, "test_case_version_ids": [version_id], "dataset_version": "api-test", "actuals": {version_id: "Unexpected system behavior"}})
    assert duplicate.status_code == 200
    assert [key for key in tracker.issues if key.startswith("BUG-")] == bug_keys

    trace = client.get(f"/api/v1/traceability/requirements/{requirement_version_id}")
    assert trace.status_code == 200
    assert trace.json()["test_case_versions"][0]["status"] == "APPROVED"
    assert any(item["artifact_type"] == "TEST_RESULT" for item in trace.json()["external_issues"])
    result = trace.json()["test_results"][0]
    assert result["test_case_version_id"] == version_id
    assert result["rca_ai_run_id"]
    assert trace.json()["rca_ai_runs"][0]["prompt_version"] == "v1"

    other = client.post("/api/v1/requirements/import/jira", json={"issue_key": "AUTO-OTHER"}).json()
    other_generation = client.post(f"/api/v1/requirements/{other['requirement_version_id']}/generate-tests").json()
    isolated_trace = client.get(f"/api/v1/traceability/requirements/{requirement_version_id}").json()
    assert other_generation["issue_key"] not in {item["issue_key"] for item in isolated_trace["external_issues"]}


def test_jira_outage_never_rolls_back_deterministic_failure(monkeypatch) -> None:
    requirement = client.post("/api/v1/requirements/import/jira", json={"issue_key": "AUTO-OUTAGE"}).json()
    requirement_id = requirement["requirement_version_id"]
    generation = client.post(f"/api/v1/requirements/{requirement_id}/generate-tests").json()
    version_id = generation["test_case_version_ids"][0]
    approved = reviewer_client.post(
        f"/api/v1/reviews/{generation['review_id']}/decision",
        json={"status": "Approved", "reviewer": "pytest-reviewer"},
    )
    assert approved.json()["status"] == "APPROVED"
    tracker = _issue_tracker()
    original_create_defect = tracker.create_defect

    def unavailable(**kwargs):
        del kwargs
        raise RuntimeError("Jira 503")

    monkeypatch.setattr(tracker, "create_defect", unavailable)
    execution = client.post("/api/v1/test-runs", json={"requirement_version_id": requirement_id, "test_case_version_ids": [version_id], "dataset_version": "api-test", "actuals": {version_id: "failure during outage"}})
    assert execution.status_code == 200
    assert execution.json()["status"] == "FAILED"
    assert execution.json()["external_sync"] == ["FAILED"]
    persisted = client.get(f"/api/v1/test-runs/{execution.json()['test_run_id']}")
    assert persisted.status_code == 200
    assert persisted.json()["results"][0]["status"] == "FAILED"
    trace = client.get(f"/api/v1/traceability/requirements/{requirement_id}").json()
    failed_link = next(item for item in trace["external_issues"] if item["artifact_type"] == "TEST_RESULT")
    assert failed_link["sync_status"] == "FAILED"
    monkeypatch.setattr(tracker, "create_defect", original_create_defect)
    retried = client.post(f"/api/v1/external-sync/{failed_link['link_id']}/retry")
    assert retried.status_code == 200
    assert retried.json()["sync_status"] == "SUCCEEDED"
    with Session(engine) as audit_session:
        retried_link = audit_session.get(models.ExternalIssueLink, failed_link["link_id"])
        assert retried_link is not None
        assert retried_link.last_retry_by_principal_id == "pytest-operator"


def test_explicit_review_timing_and_coverage_assessment() -> None:
    requirement = client.post("/api/v1/requirements/import/jira", json={"issue_key": "AUTO-REVIEW-METRICS"}).json()
    generated = client.post(f"/api/v1/requirements/{requirement['requirement_version_id']}/generate-tests").json()
    review_id = generated["review_id"]
    version_id = generated["test_case_version_ids"][0]

    started = reviewer_client.post(f"/api/v1/reviews/{review_id}/start")
    assessed = reviewer_client.post(f"/api/v1/reviews/{review_id}/assessment", json={
        "was_modified": True,
        "validated_coverage": {version_id: ["missing_resolved_at"]},
        "rejection_reasons": [],
    })

    assert started.status_code == assessed.status_code == 200
    assert assessed.json()["active_review_seconds"] >= 0
    assert assessed.json()["was_modified"] is True
    assert assessed.json()["validated_coverage"][version_id] == ["missing_resolved_at"]


def test_local_review_state_machine_and_failed_commit(local_requirement_payload, monkeypatch) -> None:
    created = client.post("/api/v1/requirements", json=local_requirement_payload).json()
    batch = client.post(f"/api/v1/requirements/{created['requirement_version_id']}/generate-tests").json()
    review_id = batch["review_id"]
    path = f"/api/v1/reviews/{review_id}"
    tracker = _issue_tracker()
    tracker_status = tracker.get_issue_status(batch["issue_key"])

    def unavailable(*_args, **_kwargs):
        raise RuntimeError("internal tracker failure")

    monkeypatch.setattr(tracker, "set_issue_status", unavailable)
    assert client.post(f"{path}/decision", json={"status": "APPROVED"}).status_code == 403
    assert reviewer_client.post(f"{path}/decision", json={"status": "RUNNING"}).status_code == 409
    assessment = {"was_modified": False, "validated_coverage": {}}
    assert reviewer_client.post(f"{path}/assessment", json=assessment).status_code == 409
    started = reviewer_client.post(f"{path}/start")
    assert started.status_code == 200
    assert reviewer_client.post(f"{path}/start").json() == started.json()

    def fail_commit(_connection: Connection) -> None:
        raise SQLAlchemyError("internal database failure")

    event.listen(engine, "commit", fail_commit)
    try:
        failed = reviewer_client.post(f"{path}/decision", json={"status": "REJECTED", "comment": "not saved"})
    finally:
        event.remove(engine, "commit", fail_commit)
    assert failed.status_code == 503
    assert failed.json() == {"detail": "Unable to save review state"}
    assert tracker.get_issue_status(batch["issue_key"]) == tracker_status
    with Session(engine) as session:
        review = session.get(models.ReviewRequest, review_id)
        version = session.get(models.TestCaseVersion, review.artifact_ids[0])
        parent = session.get(models.TestCase, version.test_case_id)
        assert review.status == version.status == parent.review_status == "REVIEW_REQUIRED"
        assert review.review_comment is None

    approved = reviewer_client.post(f"{path}/decision", json={"status": "Approved", "comment": "saved"})
    assert approved.status_code == 200 and approved.json()["status"] == "APPROVED"
    for suffix, payload in (
        ("start", None), ("assessment", assessment), ("sync", None),
        ("decision", {"status": "APPROVED"}), ("decision", {"status": "REJECTED"}),
    ):
        assert reviewer_client.post(f"{path}/{suffix}", json=payload).status_code == 409
    assert reviewer_client.get(path).json()["review_comment"] == "saved"
    assert reviewer_client.get(path).json()["available_actions"] == []


def test_jira_review_sync_failure_preserves_pending_review(local_requirement_payload, monkeypatch) -> None:
    created = client.post("/api/v1/requirements", json=local_requirement_payload).json()
    batch = client.post(f"/api/v1/requirements/{created['requirement_version_id']}/generate-tests").json()
    path = f"/api/v1/reviews/{batch['review_id']}"
    with Session(engine) as session:
        session.get(models.ReviewRequest, batch["review_id"]).external_system = "JIRA"
        session.commit()
    settings = v1.get_settings().model_copy(update={"issue_tracker": "jira"})
    monkeypatch.setattr(v1, "get_settings", lambda: settings)

    def unavailable(_key):
        raise RuntimeError("private tracker failure")

    tracker = _issue_tracker()
    monkeypatch.setattr(v1, "_issue_tracker", lambda: tracker)
    monkeypatch.setattr(tracker, "get_issue_status", unavailable)
    assert reviewer_client.get(path).json()["available_actions"] == []
    assert reviewer_client.post(f"{path}/decision", json={"status": "APPROVED"}).status_code == 409
    failed = reviewer_client.post(f"{path}/sync")
    assert failed.status_code == 502
    assert "private tracker failure" not in failed.text
    saved = reviewer_client.get(path).json()
    assert saved["status"] == "REVIEW_REQUIRED" and saved["reviewer"] is None


def test_ai_value_experiment_api_is_database_backed() -> None:
    response = client.get("/api/v1/ai-value/experiments")
    assert response.status_code == 200
    assert isinstance(response.json(), list)
