from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest
from conftest import TEST_AUTH_HEADERS, TEST_REVIEWER_TOKEN
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

from automotive_quality.api import dashboard_client
from automotive_quality.api.dependencies import database_session
from automotive_quality.api.main import app
from automotive_quality.domains.ai.providers.mock import MockProvider
from automotive_quality.domains.ai.schemas import GeneratedTestSuite
from automotive_quality.infrastructure.database import models
from automotive_quality.infrastructure.database.base import Base

APP_PATH = Path(__file__).resolve().parents[1] / "dashboard/app.py"


def button(page: AppTest, label: str):
    return next(item for item in page.button if item.label == label)


def fill_requirement(page: AppTest) -> None:
    next(item for item in page.text_input if item.label == "Summary").set_value("OTA validation")
    next(item for item in page.text_area if item.label == "Description").set_value("Resolved orders need timestamps.")
    next(item for item in page.text_area if item.label.startswith("Acceptance criteria")).set_value("Reject missing timestamps.")


@pytest.fixture
def workbench_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def workbench_api(monkeypatch: pytest.MonkeyPatch, workbench_engine) -> Iterator[list]:
    def session_override():
        with Session(workbench_engine, expire_on_commit=False) as session:
            yield session
            if session.in_transaction():
                session.commit()

    monkeypatch.setitem(app.dependency_overrides, database_session, session_override)
    calls = []
    with TestClient(app, headers=TEST_AUTH_HEADERS) as client:
        def request(_url, _token, path, method="GET", payload=None, *, idempotency_key=None):
            calls.append((method, path, idempotency_key))
            headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
            if _token == TEST_REVIEWER_TOKEN:
                headers["Authorization"] = f"Bearer {_token}"
            response = client.request(method, path, json=payload, headers=headers)
            if response.is_error:
                raise HTTPError(path, response.status_code, "internal detail", {}, BytesIO(response.content))
            return response.json()

        monkeypatch.setattr(dashboard_client, "request_api", request)
        yield calls


@pytest.mark.parametrize(
    ("label", "terminal", "lost_response"),
    [("Approve", "APPROVED", False), ("Reject", "REJECTED", False), ("Approve", "APPROVED", True)],
)
def test_independent_reviewer_opens_and_decides(
    workbench_api, workbench_engine, monkeypatch, label, terminal, lost_response,
):
    operator = AppTest.from_file(str(APP_PATH)).run()
    fill_requirement(operator)
    button(operator, "Create Requirement").click().run()
    button(operator, "Analyze Requirement").click().run()
    button(operator, "Generate Tests").click().run()
    review_id = operator.session_state["ai_test_workbench"]["review_id"]
    assert all(item.label != "Start Review" for item in operator.button)
    monkeypatch.setenv("API_BEARER_TOKEN", TEST_REVIEWER_TOKEN)
    reviewer = AppTest.from_file(str(APP_PATH)).run()
    next(item for item in reviewer.text_input if item.label == "Review ID to open").set_value(review_id)
    button(reviewer, "Open Review").click().run()
    assert "requirement_version_id" not in reviewer.session_state["ai_test_workbench"]
    assert any(item.value.startswith("Title: ") for item in reviewer.text)
    button(reviewer, "Start Review").click().run()
    next(item for item in reviewer.text_area if item.label == "Review comment (optional)").set_value("Checked batch")
    if lost_response:
        request_api = dashboard_client.request_api

        def request_then_timeout(*args, **kwargs):
            result = request_api(*args, **kwargs)
            if args[2].endswith("/decision"):
                raise TimeoutError("private transport detail")
            return result

        monkeypatch.setattr(dashboard_client, "request_api", request_then_timeout)
    button(reviewer, label).click().run()
    if lost_response:
        assert any("outcome is uncertain" in item.value for item in reviewer.warning)
    button(reviewer, "Refresh review status").click().run()
    reviewer.run()
    assert not reviewer.exception
    assert {
        f"Last known batch review status: {terminal}", f"Test case version status: {terminal}",
        "Reviewer: pytest-reviewer", "Review comment: Checked batch",
    } <= {item.value for item in reviewer.text}
    assert [path.rsplit("/", 1)[-1] for method, path, _ in workbench_api if method == "POST"] == [
        "requirements", "analyze", "generate-tests", "start", "decision",
    ]
    with Session(workbench_engine) as session:
        review = session.get(models.ReviewRequest, review_id)
        version = session.get(models.TestCaseVersion, review.artifact_ids[0])
        case = session.get(models.TestCase, version.test_case_id)
        assert review.status == version.status == case.review_status == terminal
        assert review.was_modified is None and review.active_review_seconds is None


def test_workbench_create_analyze_generate_and_preserve_state(workbench_api, workbench_engine, monkeypatch) -> None:
    generate = MockProvider.generate_structured

    def two_cases(self, *, prompt, response_model):
        result = generate(self, prompt=prompt, response_model=response_model)
        if isinstance(result, GeneratedTestSuite):
            first = result.cases[0]
            return result.model_copy(update={"cases": [first, first.model_copy(update={"title": "Second candidate"})]})
        return result

    monkeypatch.setattr(MockProvider, "generate_structured", two_cases)
    page = AppTest.from_file(str(APP_PATH)).run()
    assert [tab.label for tab in page.tabs] == [
        "Quality overview", "Test runs", "Case retrieval", "AI Value", "AI Test Workbench",
        "AI Test Quality Evaluation",
    ]
    assert not page.exception
    assert all(item.label != "Analyze Requirement" for item in page.button)
    fill_requirement(page)
    button(page, "Create Requirement").click().run()
    requirement_id = page.session_state["ai_test_workbench"]["requirement_version_id"]
    assert button(page, "Generate Tests").disabled
    button(page, "Analyze Requirement").click().run()
    assert any("Business rules" in item.value for item in page.markdown)
    button(page, "Generate Tests").click().run()
    state = page.session_state["ai_test_workbench"]
    assert state["analyze"]["result"]["requirement_version_id"] == requirement_id
    assert state["generate-tests"]["result"]["accepted_for_review"] == 2
    assert state["review_id"] == state["generate-tests"]["result"]["review_id"]
    assert state["review_status"] == "REVIEW_REQUIRED"
    assert any(item.label == "Generated count" and item.value == "2" for item in page.metric)
    first, second = state["generate-tests"]["result"]["test_case_version_ids"]
    with Session(workbench_engine) as session:
        record = session.get(models.TestCaseVersion, second)
        assert record is not None
        record.content = {
            **record.content, "title": "Stored title", "steps": ["Stored step"], "expected_result": "Stored expectation",
        }
        record.status = "APPROVED"
        record.version = 2
        session.commit()
    selector = next(item for item in page.selectbox if item.label == "Test case version")
    assert selector.value == first
    selector.select(second).run()
    visible = {item.value for item in page.text}
    assert {
        "Title: Stored title", "1. Stored step", "Stored expectation", "Version: 2",
        "Last known batch review status: REVIEW_REQUIRED", "Test case version status: APPROVED",
    } <= visible
    assert ("GET", f"/api/v1/requirements/{requirement_id}/test-case-versions/{second}", None) in workbench_api
    button(page, "Refresh review status").click().run()
    page.run()
    assert page.session_state["ai_test_workbench"]["requirement_version_id"] == requirement_id
    assert button(page, "Analyze Requirement").disabled and button(page, "Generate Tests").disabled
    assert not page.exception
    writes = [(path, key) for method, path, key in workbench_api if method == "POST"]
    assert [path for path, _ in writes] == [
        "/api/v1/requirements", f"/api/v1/requirements/{requirement_id}/analyze",
        f"/api/v1/requirements/{requirement_id}/generate-tests",
    ]
    assert writes[1][1] and writes[2][1] and writes[1][1] != writes[2][1]


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (401, "authentication failed"), (403, "does not have permission"),
        (422, "rejected the input"), (429, "Request limit reached"),
        (503, "temporarily unavailable"), (None, "could not be reached"),
    ],
)
def test_workbench_creation_errors_are_safe(monkeypatch, status, message) -> None:
    def request(_url, _token, path, *_args, **_kwargs):
        if path == "/api/v1/requirements":
            if status is None:
                raise URLError("private-value")
            raise HTTPError(path, status, "private-value", {}, BytesIO(b"private-value"))
        if path.endswith("overview"):
            return {"total_work_orders": 0, "open_backlog": 0, "ota_work_orders": 0}
        return []

    monkeypatch.setattr(dashboard_client, "request_api", request)
    page = AppTest.from_file(str(APP_PATH)).run()
    fill_requirement(page)
    button(page, "Create Requirement").click().run()
    assert any(message in item.value for item in page.error)
    assert all("private-value" not in item.value for item in page.error)
    assert not page.session_state["ai_test_workbench"]
    assert not page.exception


@pytest.mark.parametrize(
    ("status", "code", "state"),
    [(409, "OPERATION_IN_PROGRESS", "RUNNING"), (503, "OPERATION_AMBIGUOUS", "AMBIGUOUS")],
)
def test_workbench_retry_reuses_key_and_blocks_unresolved_operation(workbench_api, monkeypatch, status, code, state):
    request_api = dashboard_client.request_api
    keys = []

    def request(*args, **kwargs):
        path = args[2]
        if path == "/api/v1/ai-operations/AIO-001":
            return {"state": state}
        if path.endswith("/analyze"):
            keys.append(kwargs["idempotency_key"])
            if len(keys) == 1:
                raise TimeoutError("private-value")
            detail = f'{{"detail":{{"code":"{code}","operation_id":"AIO-001","message":"private-value"}}}}'
            raise HTTPError(path, status, "private-value", {}, BytesIO(detail.encode()))
        return request_api(*args, **kwargs)

    monkeypatch.setattr(dashboard_client, "request_api", request)
    page = AppTest.from_file(str(APP_PATH)).run()
    fill_requirement(page)
    button(page, "Create Requirement").click().run()
    button(page, "Analyze Requirement").click().run()
    page.run()
    assert len(keys) == 1
    button(page, "Analyze Requirement").click().run()
    assert len(keys) == 2 and keys[0] == keys[1]
    assert any(state in item.value for item in page.warning)
    assert all("private-value" not in item.value for item in page.error)
    button(page, "Check operation status").click().run()
    page.run()
    assert button(page, "Analyze Requirement").disabled
    assert len(keys) == 2
    assert not page.exception
