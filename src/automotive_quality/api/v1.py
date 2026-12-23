from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from functools import lru_cache
from typing import Annotated, Any
from unicodedata import category

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, ValidationInfo, field_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from automotive_quality.application.ai_operations import (
    AIOperationConflict,
    AIOperationState,
    AIOperationStore,
    OperationClaim,
    canonical_request_hash,
)
from automotive_quality.application.ai_testing_workflow import (
    AITestingWorkflow,
    ExternalSyncUnavailable,
    WorkflowConflict,
    apply_review_decision,
    create_local_requirement,
)
from automotive_quality.application.runtime import database_kpis
from automotive_quality.baselines.deterministic_ai import assist_resolution, build_rca, generate_rule
from automotive_quality.baselines.schemas import DQRuleSpec, RCAResult, ResolutionResponse, WorkOrderInput
from automotive_quality.domains.ai.providers.mock import MockProvider
from automotive_quality.domains.ai.providers.openai import OpenAIProvider
from automotive_quality.domains.ai.schemas import (
    AIRootCauseAnalysis,
    GeneratedTestSuite,
    RCAEvidenceRequest,
    RequirementAnalysis,
    RuleDraft,
)
from automotive_quality.domains.ai.workflows import (
    AIWorkflowService,
    RCAEvidenceValidationError,
    RCAProviderError,
)
from automotive_quality.domains.retrieval.models import SimilarCase
from automotive_quality.domains.retrieval.service import RetrievalIndexNotReady, RetrievalService
from automotive_quality.domains.testing.models import TestRun
from automotive_quality.infrastructure.database import models as database_models
from automotive_quality.infrastructure.database.dataset_versions import (
    AmbiguousDatasetVersion,
    UnknownDatasetVersion,
    resolve_dataset_version,
)
from automotive_quality.infrastructure.database.repositories import AIRunRepository, PostgresTestRunRepository
from automotive_quality.integrations.issue_tracker import IssueTracker, LocalIssueTracker
from automotive_quality.integrations.jira import JiraIssueTracker
from automotive_quality.shared.config import get_settings
from automotive_quality.shared.security_logging import log_security_event

from .auth import AuthenticatedPrincipal, authenticated_principal
from .authorization import ROLE_PERMISSIONS, Permission
from .dependencies import database_session, retrieval_service
from .rate_limits import OperationCategory, enforce_rate_limit, ensure_ai_concurrency_protected

router = APIRouter(prefix="/api/v1", dependencies=[Depends(authenticated_principal)])
DatabaseSession = Annotated[Session, Depends(database_session)]
Retrieval = Annotated[RetrievalService, Depends(retrieval_service)]
Reader = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.READ, OperationCategory.READ)),
]
BaselineAIController = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.OPERATE_AI, OperationCategory.AI)),
]
AIController = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.OPERATE_AI, OperationCategory.AI, ai_concurrency=True)),
]
RequirementAIController = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.OPERATE_REQUIREMENTS, OperationCategory.AI, ai_concurrency=True)),
]
JiraRequirementOperator = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.OPERATE_REQUIREMENTS, OperationCategory.JIRA)),
]
RequirementWriter = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.OPERATE_REQUIREMENTS, OperationCategory.MUTATION)),
]
TestSubmitter = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.SUBMIT_TEST_RESULTS, OperationCategory.MUTATION)),
]
Reviewer = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.REVIEW, OperationCategory.MUTATION)),
]
JiraReviewer = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.REVIEW, OperationCategory.JIRA)),
]
SyncOperator = Annotated[
    AuthenticatedPrincipal,
    Depends(enforce_rate_limit(Permission.RETRY_EXTERNAL_SYNC, OperationCategory.JIRA)),
]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]


class RequirementRequest(BaseModel):
    requirement: str = Field(min_length=5, max_length=12_000)


class TestGenerationRequest(BaseModel):
    requirement: str = Field(min_length=5, max_length=12_000)
    analysis: RequirementAnalysis


class RCARequest(BaseModel):
    evidence: RCAEvidenceRequest | dict[str, object]


class RetrievalRequest(WorkOrderInput):
    dataset_version: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


class LocalRequirementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12_000)]
    acceptance_criteria: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12_000)
    ] | None = None

    @field_validator("summary", "description", "acceptance_criteria")
    @classmethod
    def validate_text(cls, value: str | None, info: ValidationInfo) -> str | None:
        allowed_controls = "" if info.field_name == "summary" else "\t\n\r"
        if value is not None and any(category(char) in {"Cc", "Cs"} and char not in allowed_controls for char in value):
            raise ValueError("Requirement text contains unsupported control characters")
        return value


class LocalRequirementResponse(BaseModel):
    requirement_id: str
    requirement_version_id: str
    version: int
    summary: str


class JiraImportRequest(BaseModel):
    issue_key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z][A-Za-z0-9_]*-[A-Za-z0-9][A-Za-z0-9_-]*$",
    )


class TestRunRequest(BaseModel):
    requirement_version_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
    test_case_version_ids: list[str] = Field(max_length=100)
    dataset_version: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
    actuals: dict[str, str] = Field(default_factory=dict, max_length=100)

    @field_validator("test_case_version_ids")
    @classmethod
    def test_case_ids_are_bounded(cls, value: list[str]) -> list[str]:
        if any(not item or len(item) > 128 for item in value):
            raise ValueError("test-case version IDs must be between 1 and 128 characters")
        return value

    @field_validator("actuals")
    @classmethod
    def actual_results_are_bounded(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not key or len(key) > 128 or len(result) > 8_000 for key, result in value.items()):
            raise ValueError("actual-result keys or values exceed their limits")
        return value


class TestRunResponse(BaseModel):
    test_run_id: str
    status: str
    execution_mode: str
    automatically_executed: bool
    submitted_results: int
    passed: int
    failed: int
    total: int
    external_sync: list[str]


class TestCaseVersionDetail(BaseModel):
    model_config = ConfigDict(strict=True)

    test_case_version_id: str
    title: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    steps: list[Annotated[str, StringConstraints(min_length=1, max_length=4_000)]] = Field(min_length=1, max_length=100)
    expected_result: Annotated[str, StringConstraints(min_length=1, max_length=8_000)]
    version: int
    status: str

    @field_validator("title", "steps", "expected_result")
    @classmethod
    def require_nonblank_content(cls, value: str | list[str]) -> str | list[str]:
        items = [value] if isinstance(value, str) else value
        if any(not item.strip() for item in items):
            raise ValueError("Test case content must not be blank")
        return value


class ReviewDecisionRequest(BaseModel):
    status: str = Field(min_length=1, max_length=64)
    reviewer: str | None = Field(default=None, max_length=128)
    comment: str | None = Field(default=None, max_length=4_000)


class ReviewAssessmentRequest(BaseModel):
    was_modified: bool
    validated_coverage: dict[str, list[str]] = Field(max_length=100)
    rejection_reasons: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("validated_coverage")
    @classmethod
    def coverage_is_bounded(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        if any(
            not key or len(key) > 128 or len(labels) > 100
            or any(not label or len(label) > 512 for label in labels)
            for key, labels in value.items()
        ):
            raise ValueError("validated coverage exceeds its limits")
        return value

    @field_validator("rejection_reasons")
    @classmethod
    def rejection_reasons_are_bounded(cls, value: list[str]) -> list[str]:
        if any(not item.strip() or len(item) > 4_000 for item in value):
            raise ValueError("rejection reasons must be non-blank and bounded")
        return value


@lru_cache(maxsize=1)
def _issue_tracker() -> IssueTracker:
    settings = get_settings()
    if settings.issue_tracker == "local":
        return LocalIssueTracker()
    if settings.issue_tracker == "jira" and settings.jira_base_url and settings.jira_email and settings.jira_api_token:
        return JiraIssueTracker(settings.jira_base_url, settings.jira_email, settings.jira_api_token, settings.jira_project_key, settings.jira_review_issue_type, settings.jira_bug_issue_type)
    raise RuntimeError("Jira issue tracker is enabled but credentials are incomplete")


def _testing_workflow(session: Session) -> AITestingWorkflow:
    settings = get_settings()
    return AITestingWorkflow(session, _ai_workflow(session), _issue_tracker(), set(settings.jira_approved_statuses.split(",")), set(settings.jira_rejected_statuses.split(",")))


def _ai_workflow(session: Session) -> AIWorkflowService:
    settings = get_settings()
    if settings.llm_provider == "openai":
        provider = OpenAIProvider(settings.llm_model, settings.openai_api_key)
    elif settings.llm_provider == "mock":
        provider = MockProvider({
            RequirementAnalysis: {
                "business_rules": ["Resolved OTA work orders require supported versions and resolution timestamps"],
                "risks": ["Unsupported OTA release", "Missing closure evidence"],
                "boundary_conditions": ["First supported OTA version", "Closed order without resolved timestamp"],
                "missing_information": ["Compatibility matrix approval source"],
                "recommended_test_scenarios": ["Reject unsupported OTA version", "Require resolution timestamp"],
            },
            GeneratedTestSuite: {
                "requirement": "Resolved OTA work orders require supported versions and timestamps",
                "cases": [{"test_id": "AI-TC-001", "title": "Reject missing resolution timestamp", "objective": "Verify closure evidence", "preconditions": ["OTA work order exists"], "test_data": [{"name": "status", "value": "RESOLVED"}, {"name": "resolved_at", "value": None}], "steps": ["Submit the work order"], "expected_result": "The deterministic quality gate rejects the row", "category": "negative", "priority": "P1"}],
            },
            RuleDraft: {"rule": {"name": "resolved_timestamp_required", "type": "conditional_not_null", "status": "DRAFT", "severity": "critical", "condition": {"status": ["RESOLVED", "CLOSED"]}, "columns": ["resolved_at"]}},
            AIRootCauseAnalysis: {"failure_class": "INSUFFICIENT_EVIDENCE", "probable_root_causes": [], "supporting_evidence": [], "recommended_checks": ["Collect diagnostic events and release compatibility evidence"], "confidence": 0.1, "insufficient_evidence": True},
        })
    else:
        raise HTTPException(status_code=503, detail=f"Unsupported LLM provider: {settings.llm_provider}")
    return AIWorkflowService(provider, AIRunRepository(session))


def _query(case: WorkOrderInput) -> str:
    return " ".join(filter(None, [case.error_code, case.description, case.ota_version]))


def _operation_error(code: str, operation_id: str, message: str, status_code: int = 409) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "operation_id": operation_id, "message": message},
    )


def _execute_idempotent_ai(
    *,
    session: Session,
    principal: AuthenticatedPrincipal,
    idempotency_key: str | None,
    operation_type: str,
    target_resource: str,
    payload: object,
    response: Response,
    execute: Callable[[OperationClaim | None], Any],
    ai_run_id: Callable[[], str | None],
) -> Any:
    settings = get_settings()
    if not idempotency_key:
        if settings.environment.lower() in {"shared", "staging", "production"}:
            raise HTTPException(
                status_code=428,
                detail={"code": "IDEMPOTENCY_KEY_REQUIRED", "message": "Idempotency-Key is required"},
            )
        result = execute(None)
        ensure_ai_concurrency_protected(principal)
        return result

    store = AIOperationStore(session)
    try:
        claim = store.claim(
            principal_id=principal.principal_id,
            operation_type=operation_type,
            target_resource=target_resource,
            idempotency_key=idempotency_key,
            request_hash=canonical_request_hash(payload),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_IDEMPOTENCY_KEY", "message": str(exc)}) from exc
    except AIOperationConflict as exc:
        raise _operation_error(exc.code, exc.operation_id, str(exc)) from exc

    response.headers["X-AI-Operation-ID"] = claim.operation_id
    if not claim.is_owner:
        if claim.state is AIOperationState.SUCCEEDED and claim.response_payload is not None:
            response.headers["Idempotent-Replay"] = "true"
            return claim.response_payload
        messages = {
            AIOperationState.RUNNING: ("OPERATION_IN_PROGRESS", "AI operation is already in progress"),
            AIOperationState.AMBIGUOUS: (
                "OPERATION_AMBIGUOUS",
                "AI operation completion is ambiguous; inspect status and reconcile without automatic retry",
            ),
            AIOperationState.FAILED: ("OPERATION_FAILED", "AI operation previously failed"),
        }
        code, message = messages[claim.state]
        raise _operation_error(code, claim.operation_id, message)

    try:
        result = execute(claim)
        ensure_ai_concurrency_protected(principal)
        serialized = result.model_dump(mode="json") if isinstance(result, BaseModel) else dict(result)
        store.succeed(claim, serialized, ai_run_id=ai_run_id())
        return result
    except HTTPException as exc:
        ambiguous = exc.status_code >= 500
        store.fail(
            claim,
            "CONTROL_FAILURE" if ambiguous else "REQUEST_REJECTED",
            ambiguous=ambiguous,
            ai_run_id=ai_run_id(),
        )
        if ambiguous:
            raise _operation_error(
                "OPERATION_AMBIGUOUS",
                claim.operation_id,
                "AI operation completion is ambiguous; inspect status and reconcile without automatic retry",
                status_code=503,
            ) from exc
        raise
    except AIOperationConflict as exc:
        raise _operation_error(exc.code, exc.operation_id, str(exc)) from exc
    except Exception as exc:
        store.fail(
            claim,
            "PROVIDER_COMPLETION_UNKNOWN",
            ambiguous=True,
            ai_run_id=ai_run_id(),
        )
        raise _operation_error(
            "OPERATION_AMBIGUOUS",
            claim.operation_id,
            "AI operation completion is ambiguous; inspect status and reconcile without automatic retry",
            status_code=503,
        ) from exc


def _review_versions(session: Session, review: database_models.ReviewRequest) -> list[database_models.TestCaseVersion]:
    versions = [session.get(database_models.TestCaseVersion, artifact_id) for artifact_id in review.artifact_ids]
    typed = [version for version in versions if version is not None]
    if (
        review.artifact_type != "TEST_CASE_BATCH" or not typed or len(typed) != len(versions)
        or len({version.requirement_version_id for version in typed}) != 1
    ):
        raise HTTPException(status_code=409, detail="Review artifact relationships are invalid")
    return typed


def _check_reviewer(
    review: database_models.ReviewRequest,
    versions: list[database_models.TestCaseVersion],
    principal: AuthenticatedPrincipal,
) -> None:
    if review.reviewer is not None and review.reviewer != principal.principal_id:
        raise HTTPException(status_code=403, detail="Review is assigned to a different authenticated principal")
    if "administrator" not in principal.roles:
        generators = {version.generated_by_principal_id for version in versions}
        if None in generators:
            raise HTTPException(status_code=403, detail="Unattributed historical reviews require an administrator")
        if principal.principal_id in generators:
            raise HTTPException(status_code=403, detail="A principal cannot review its own generated output")


def _bind_reviewer(
    session: Session,
    review_id: str,
    principal: AuthenticatedPrincipal,
    *,
    claimed_reviewer: str | None = None,
    bind: bool = True,
) -> database_models.ReviewRequest:
    review = session.scalar(
        select(database_models.ReviewRequest)
        .where(database_models.ReviewRequest.review_id == review_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    if claimed_reviewer is not None and claimed_reviewer != principal.principal_id:
        raise HTTPException(status_code=409, detail="Reviewer identity must match the authenticated principal")
    if review.status != "REVIEW_REQUIRED":
        raise HTTPException(status_code=409, detail="Review is no longer pending")
    _check_reviewer(review, _review_versions(session, review), principal)
    if bind:
        review.reviewer = principal.principal_id
    return review


@router.post("/retrieval/search", response_model=list[SimilarCase])
def search(case: RetrievalRequest, _principal: Reader, service: Retrieval, top_k: int = Query(5, ge=1, le=20)) -> list[SimilarCase]:
    try:
        return service.search(case.dataset_version, _query(case), top_k=top_k)
    except RetrievalIndexNotReady as exc:
        raise HTTPException(status_code=503, detail={"code": "RETRIEVAL_INDEX_NOT_READY", "message": str(exc)}) from exc


@router.post("/baselines/ai/resolution", response_model=ResolutionResponse)
def resolution(case: RetrievalRequest, _principal: BaselineAIController, service: Retrieval, top_k: int = Query(5, ge=1, le=20)) -> ResolutionResponse:
    try:
        similar = service.search(case.dataset_version, _query(case), top_k=top_k)
    except RetrievalIndexNotReady as exc:
        raise HTTPException(status_code=503, detail={"code": "RETRIEVAL_INDEX_NOT_READY", "message": str(exc)}) from exc
    return assist_resolution(case, similar)


@router.post("/baselines/ai/rca", response_model=RCAResult)
def rca(case: RetrievalRequest, _principal: BaselineAIController, service: Retrieval, top_k: int = Query(5, ge=1, le=20)) -> RCAResult:
    try:
        similar = service.search(case.dataset_version, _query(case), top_k=top_k)
    except RetrievalIndexNotReady as exc:
        raise HTTPException(status_code=503, detail={"code": "RETRIEVAL_INDEX_NOT_READY", "message": str(exc)}) from exc
    return build_rca(case, similar)


@router.post("/baselines/dq/rules/draft", response_model=DQRuleSpec)
def draft_rule(_principal: BaselineAIController, requirement: str = Query(min_length=5)) -> DQRuleSpec:
    return generate_rule(requirement)


@router.get("/test-runs", response_model=list[TestRun])
def list_test_runs(_principal: Reader, session: DatabaseSession) -> list[TestRun]:
    return PostgresTestRunRepository(session).list()


@router.get("/test-runs/{run_id}", response_model=TestRun)
def get_test_run(run_id: str, _principal: Reader, session: DatabaseSession) -> TestRun:
    run = PostgresTestRunRepository(session).get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Test run not found")
    return run


@router.get("/metrics/overview")
def overview(_principal: Reader, session: DatabaseSession, dataset_version: str | None = None) -> dict[str, object]:
    try:
        return database_kpis(session, dataset_version)
    except UnknownDatasetVersion as exc:
        raise HTTPException(status_code=404, detail="Dataset version not found") from exc
    except AmbiguousDatasetVersion as exc:
        raise HTTPException(status_code=409, detail="Dataset version label is ambiguous; use dataset_version_id") from exc


@router.get("/datasets")
def list_datasets(_principal: Reader, session: DatabaseSession) -> list[dict[str, object]]:
    versions = session.scalars(select(database_models.DatasetVersion).order_by(database_models.DatasetVersion.created_at.desc())).all()
    return [{"dataset_version_id": item.dataset_version_id, "dataset_id": item.dataset_id, "version": item.version, "row_count": item.row_count, "content_hash": item.content_hash, "created_at": item.created_at} for item in versions]


@router.get("/datasets/{version}")
def get_dataset(version: str, _principal: Reader, session: DatabaseSession) -> dict[str, object]:
    try:
        item = resolve_dataset_version(session, version)
    except UnknownDatasetVersion:
        raise HTTPException(status_code=404, detail="Dataset version not found")
    except AmbiguousDatasetVersion as exc:
        raise HTTPException(status_code=409, detail="Dataset version label is ambiguous; use dataset_version_id") from exc
    snapshot_count = len(session.scalars(select(database_models.WorkOrderSnapshot.snapshot_id).where(database_models.WorkOrderSnapshot.dataset_version_id == item.dataset_version_id)).all())
    ingestion_runs = session.scalars(select(database_models.IngestionRun).where(
        database_models.IngestionRun.dataset_version_id == item.dataset_version_id
    )).all()
    if len(ingestion_runs) > 1:
        raise HTTPException(status_code=409, detail="Dataset version has multiple ingestion runs")
    ingestion = ingestion_runs[0] if ingestion_runs else None
    attempts = session.scalars(select(database_models.IngestionAttempt).where(
        database_models.IngestionAttempt.dataset_version_id == item.dataset_version_id
    ).order_by(database_models.IngestionAttempt.started_at)).all()
    quarantined = ingestion.rejected_rows if ingestion else 0
    source_count = (ingestion.ingested_rows + quarantined) if ingestion else item.row_count
    return {"dataset_version_id": item.dataset_version_id, "dataset_id": item.dataset_id, "version": item.version, "row_count": item.row_count, "source_row_count": source_count, "clean_row_count": snapshot_count, "quarantined_row_count": quarantined, "snapshot_count": snapshot_count, "content_hash": item.content_hash, "source_hash_version": item.source_hash_version, "ingestion_status": ingestion.status if ingestion else None, "ingestion_attempt_count": len(attempts), "last_ingestion_attempt_status": attempts[-1].status if attempts else None, "created_at": item.created_at}


@router.post("/ai/requirements/analyze", response_model=RequirementAnalysis)
def analyze_requirement(
    request: RequirementRequest,
    principal: AIController,
    session: DatabaseSession,
    response: Response,
    idempotency_key: IdempotencyKey = None,
) -> RequirementAnalysis:
    workflow = _ai_workflow(session)
    return _execute_idempotent_ai(
        session=session, principal=principal, idempotency_key=idempotency_key,
        operation_type="REQUIREMENT_ANALYSIS", target_resource="direct",
        payload=request.model_dump(mode="json"), response=response,
        execute=lambda _claim: workflow.analyze_requirement(request.requirement),
        ai_run_id=lambda: workflow.last_run_id,
    )


@router.post("/ai/tests/generate", response_model=GeneratedTestSuite)
def generate_tests(
    request: TestGenerationRequest,
    principal: AIController,
    session: DatabaseSession,
    response: Response,
    idempotency_key: IdempotencyKey = None,
) -> GeneratedTestSuite:
    workflow = _ai_workflow(session)
    return _execute_idempotent_ai(
        session=session, principal=principal, idempotency_key=idempotency_key,
        operation_type="TEST_GENERATION", target_resource="direct",
        payload=request.model_dump(mode="json"), response=response,
        execute=lambda _claim: workflow.generate_tests(request.requirement, request.analysis),
        ai_run_id=lambda: workflow.last_run_id,
    )


@router.post("/ai/dq-rules/generate", response_model=RuleDraft)
def generate_dq_rule(
    request: RequirementRequest,
    principal: AIController,
    session: DatabaseSession,
    response: Response,
    idempotency_key: IdempotencyKey = None,
) -> RuleDraft:
    workflow = _ai_workflow(session)
    return _execute_idempotent_ai(
        session=session, principal=principal, idempotency_key=idempotency_key,
        operation_type="DQ_RULE_GENERATION", target_resource="direct",
        payload=request.model_dump(mode="json"), response=response,
        execute=lambda _claim: workflow.generate_rule(request.requirement),
        ai_run_id=lambda: workflow.last_run_id,
    )


@router.post("/ai/rca/analyze", response_model=AIRootCauseAnalysis)
def analyze_root_cause(
    request: RCARequest,
    principal: AIController,
    session: DatabaseSession,
    response: Response,
    idempotency_key: IdempotencyKey = None,
) -> AIRootCauseAnalysis:
    workflow = _ai_workflow(session)

    def execute(_claim: OperationClaim | None) -> AIRootCauseAnalysis:
        try:
            return workflow.analyze_rca(request.evidence)
        except RCAEvidenceValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": exc.code, "message": str(exc), "diagnostics": exc.diagnostics},
            ) from exc
        except RCAProviderError as exc:
            raise HTTPException(
                status_code=502,
                detail={"code": exc.code, "message": str(exc), "diagnostics": exc.diagnostics},
            ) from exc

    return _execute_idempotent_ai(
        session=session, principal=principal, idempotency_key=idempotency_key,
        operation_type="RCA_ANALYSIS", target_resource="direct",
        payload=request.model_dump(mode="json"), response=response,
        execute=execute, ai_run_id=lambda: workflow.last_run_id,
    )


@router.post("/requirements", status_code=201, response_model=LocalRequirementResponse)
def create_requirement(
    request: LocalRequirementRequest, principal: RequirementWriter, session: DatabaseSession
) -> LocalRequirementResponse:
    try:
        # Commit before returning so a database error cannot follow a 201.
        with session.begin():
            record = create_local_requirement(
                session,
                summary=request.summary,
                description=request.description,
                acceptance_criteria=request.acceptance_criteria,
                actor_principal_id=principal.principal_id,
            )
            result = LocalRequirementResponse(
                requirement_id=record.requirement_id,
                requirement_version_id=record.requirement_version_id,
                version=record.version,
                summary=record.summary,
            )
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Unable to save local requirement") from exc
    return result


@router.post("/requirements/import/jira")
def import_jira_requirement(request: JiraImportRequest, principal: JiraRequirementOperator, session: DatabaseSession) -> dict[str, object]:
    try:
        record = _testing_workflow(session).import_requirement(
            request.issue_key,
            actor_principal_id=principal.principal_id,
        )
    except ExternalSyncUnavailable as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "EXTERNAL_SYNC_UNAVAILABLE", "message": str(exc)},
        ) from exc
    return {"requirement_version_id": record.requirement_version_id, "requirement_id": record.requirement_id, "version": record.version, "external_reference": record.external_reference}


@router.post("/requirements/{requirement_version_id}/analyze")
def analyze_persisted_requirement(
    requirement_version_id: str,
    principal: RequirementAIController,
    session: DatabaseSession,
    response: Response,
    idempotency_key: IdempotencyKey = None,
) -> dict:
    workflow = _testing_workflow(session)

    def execute(_claim: OperationClaim | None) -> dict:
        try:
            return workflow.analyze(
                requirement_version_id,
                lambda: ensure_ai_concurrency_protected(principal),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Requirement version not found") from exc

    return _execute_idempotent_ai(
        session=session, principal=principal, idempotency_key=idempotency_key,
        operation_type="PERSISTED_REQUIREMENT_ANALYSIS", target_resource=requirement_version_id,
        payload={"requirement_version_id": requirement_version_id}, response=response,
        execute=execute, ai_run_id=lambda: workflow.ai.last_run_id,
    )


@router.post("/requirements/{requirement_version_id}/generate-tests")
def generate_persisted_tests(
    requirement_version_id: str,
    principal: RequirementAIController,
    session: DatabaseSession,
    response: Response,
    idempotency_key: IdempotencyKey = None,
) -> dict:
    workflow = _testing_workflow(session)

    def execute(claim: OperationClaim | None) -> dict:
        try:
            return workflow.generate_tests(
                requirement_version_id,
                actor_principal_id=principal.principal_id,
                ai_operation_id=claim.operation_id if claim else None,
                before_side_effects=lambda: ensure_ai_concurrency_protected(principal),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Requirement version not found") from exc
        except WorkflowConflict as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return _execute_idempotent_ai(
        session=session, principal=principal, idempotency_key=idempotency_key,
        operation_type="PERSISTED_TEST_GENERATION", target_resource=requirement_version_id,
        payload={"requirement_version_id": requirement_version_id}, response=response,
        execute=execute, ai_run_id=lambda: workflow.ai.last_run_id,
    )


@router.get("/reviews/{review_id}")
def get_review(review_id: str, principal: Reader, session: DatabaseSession) -> dict[str, object]:
    review = session.get(database_models.ReviewRequest, review_id)
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    link = session.scalar(select(database_models.ExternalIssueLink).where(database_models.ExternalIssueLink.artifact_type == "REVIEW", database_models.ExternalIssueLink.artifact_id == review_id))
    requirement_version_id = None
    actions = []
    try:
        versions = _review_versions(session, review)
        requirement_version_id = versions[0].requirement_version_id
        if (
            review.status == "REVIEW_REQUIRED" and review.external_system == LocalIssueTracker.name
            and get_settings().issue_tracker == "local"
            and any(Permission.REVIEW in ROLE_PERMISSIONS.get(role, ()) for role in principal.roles)
        ):
            _check_reviewer(review, versions, principal)
            actions = ["approve", "reject"] if review.review_started_at else ["start"]
    except HTTPException:
        pass
    return {
        "review_id": review.review_id, "status": review.status, "artifact_ids": review.artifact_ids,
        "external_reference": link.issue_key if link else None, "external_system": review.external_system,
        "reviewer": review.reviewer, "review_comment": review.review_comment,
        "review_started_at": review.review_started_at, "requirement_version_id": requirement_version_id,
        "available_actions": actions,
    }


@router.post("/reviews/{review_id}/sync")
def sync_review(review_id: str, principal: JiraReviewer, session: DatabaseSession) -> dict[str, object]:
    try:
        pending = _bind_reviewer(session, review_id, principal, bind=False)
        if pending.external_system != "JIRA" or get_settings().issue_tracker != "jira":
            raise WorkflowConflict("Only Jira reviews support external status synchronization")
        review = _testing_workflow(session).sync_review(review_id)
        review.reviewer = principal.principal_id
        result = {"review_id": review.review_id, "status": review.status, "artifact_ids": review.artifact_ids}
        _commit_review(session)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Review not found") from exc
    except WorkflowConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ExternalSyncUnavailable as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "EXTERNAL_SYNC_UNAVAILABLE", "message": str(exc)},
        ) from exc
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(status_code=503, detail="Unable to save review state") from None
    return result


@router.post("/reviews/{review_id}/start")
def start_review(review_id: str, principal: Reviewer, session: DatabaseSession) -> dict[str, object]:
    review = _bind_reviewer(session, review_id, principal)
    if review.review_started_at is None:
        review.review_started_at = datetime.now(timezone.utc)
    _commit_review(session)
    return {"review_id": review.review_id, "review_started_at": review.review_started_at}


@router.post("/reviews/{review_id}/assessment")
def complete_review_assessment(review_id: str, request: ReviewAssessmentRequest, principal: Reviewer, session: DatabaseSession) -> dict[str, object]:
    review = _bind_reviewer(session, review_id, principal)
    if review.review_started_at is None:
        raise HTTPException(status_code=409, detail="Review timing has not been started")
    completed_at = datetime.now(timezone.utc)
    started_at = review.review_started_at
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    review.completed_at = completed_at
    review.active_review_seconds = max(0.0, (completed_at - started_at).total_seconds())
    review.was_modified = request.was_modified
    review.validated_coverage = request.validated_coverage
    review.rejection_reasons = request.rejection_reasons
    _commit_review(session)
    return {
        "review_id": review.review_id, "active_review_seconds": review.active_review_seconds,
        "was_modified": review.was_modified, "validated_coverage": review.validated_coverage,
        "rejection_reasons": review.rejection_reasons,
    }


@router.post("/reviews/{review_id}/decision")
def decide_local_review(review_id: str, request: ReviewDecisionRequest, principal: Reviewer, session: DatabaseSession) -> dict[str, object]:
    decision = request.status.strip().upper()
    if decision not in {"APPROVED", "REJECTED"}:
        raise HTTPException(status_code=409, detail="Review decision must be APPROVED or REJECTED")
    try:
        review = _bind_reviewer(session, review_id, principal, claimed_reviewer=request.reviewer)
        if review.external_system != LocalIssueTracker.name or get_settings().issue_tracker != "local":
            raise HTTPException(status_code=409, detail="Review decisions must be made in the configured external issue tracker")
        review.review_comment = request.comment
        apply_review_decision(session, review, decision)
        result = {"review_id": review.review_id, "status": review.status, "artifact_ids": review.artifact_ids}
        _commit_review(session)
    except WorkflowConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(status_code=503, detail="Unable to save review state") from None
    log_security_event(
        "review_decision",
        principal_id=principal.principal_id,
        reason="administrator_override" if "administrator" in principal.roles else "reviewer_decision",
    )
    return result


def _commit_review(session: Session) -> None:
    try:
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(status_code=503, detail="Unable to save review state") from None


@router.post("/test-runs", response_model=TestRunResponse)
def launch_test_run(request: TestRunRequest, principal: TestSubmitter, session: DatabaseSession) -> dict:
    """Validate complete caller-submitted results; this does not execute test steps."""
    try:
        return _testing_workflow(session).execute(
            request.requirement_version_id,
            request.test_case_version_ids,
            request.actuals,
            request.dataset_version,
            actor_principal_id=principal.principal_id,
        )
    except WorkflowConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get(
    "/requirements/{requirement_version_id}/test-case-versions/{test_case_version_id}",
    response_model=TestCaseVersionDetail,
)
def get_test_case_version_detail(
    requirement_version_id: str, test_case_version_id: str, _principal: Reader, session: DatabaseSession,
) -> TestCaseVersionDetail:
    version = session.scalar(select(database_models.TestCaseVersion).where(
        database_models.TestCaseVersion.requirement_version_id == requirement_version_id,
        database_models.TestCaseVersion.test_case_version_id == test_case_version_id,
    ))
    if version is None:
        raise HTTPException(status_code=404, detail="Test case version not found")
    content = version.content if isinstance(version.content, dict) else {}
    try:
        return TestCaseVersionDetail(
            test_case_version_id=version.test_case_version_id,
            title=content.get("title"),
            steps=content.get("steps"),
            expected_result=content.get("expected_result"),
            version=version.version,
            status=version.status,
        )
    except ValidationError:
        raise HTTPException(
            status_code=500,
            detail={"code": "INVALID_TEST_CASE_CONTENT", "message": "Saved test case details are invalid"},
        ) from None


@router.get("/traceability/requirements/{requirement_version_id}")
def requirement_traceability(requirement_version_id: str, _principal: Reader, session: DatabaseSession) -> dict:
    try:
        return _testing_workflow(session).traceability(requirement_version_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Requirement version not found") from exc


@router.get("/ai-value/experiments")
def list_ai_value_experiments(_principal: Reader, session: DatabaseSession) -> list[dict[str, object]]:
    runs = session.scalars(select(database_models.EvaluationRun).order_by(database_models.EvaluationRun.created_at.desc())).all()
    return [{
        "experiment_id": run.evaluation_run_id, "experiment": run.experiment_group,
        "variant": run.variant, "provider": run.provider, "model": run.model,
        "dataset_version": run.dataset_version, "status": run.status,
        "summary": run.summary,
    } for run in runs]


@router.get("/ai-operations/{operation_id}")
def get_ai_operation_status(
    operation_id: str,
    principal: Reader,
    session: DatabaseSession,
) -> dict[str, object]:
    operation = AIOperationStore(session).status(operation_id, principal.principal_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="AI operation not found")
    review = session.scalar(select(database_models.ReviewRequest).where(
        database_models.ReviewRequest.ai_operation_id == operation_id
    ))
    return {
        "operation_id": operation.operation_id,
        "operation_type": operation.operation_type,
        "target_resource": operation.target_resource,
        "state": operation.state,
        "ai_run_id": operation.ai_run_id,
        "review_id": review.review_id if review else None,
        "created_at": operation.created_at,
        "completed_at": operation.completed_at,
        "recovery": (
            "MANUAL_RECONCILIATION_REQUIRED"
            if operation.state in {AIOperationState.RUNNING.value, AIOperationState.AMBIGUOUS.value}
            else "NONE"
        ),
    }


@router.post("/external-sync/{link_id}/retry")
def retry_external_sync(link_id: int, principal: SyncOperator, session: DatabaseSession) -> dict[str, object]:
    try:
        link = _testing_workflow(session).retry_external_sync(
            link_id,
            actor_principal_id=principal.principal_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="External sync record not found") from exc
    except WorkflowConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "link_id": link.link_id,
        "issue_key": link.issue_key,
        "sync_status": link.sync_status,
        "sync_error": link.sync_error,
        "retry_count": link.retry_count,
    }
