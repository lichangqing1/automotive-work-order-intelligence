# Portfolio demonstration guide

Goal: explain actual engineering evidence in five minutes, without a paid LLM, live Jira, customer data, database reset or Redis flush. Use the frozen offline route first; the full Workbench is optional. Do not copy a raw model response, unknown VIN, token or connection string into slides, screenshots or public documents.

## 1. Landing prototype

Open the existing [English](https://automotive-ai-quality-engineering.p154820.chatgpt.site/en) or [Chinese](https://automotive-ai-quality-engineering.p154820.chatgpt.site/zh) prototype. Its requirement, generated cases, review actions, execution and RCA example are fixed frontend examples; interactions change local React state, not PostgreSQL records, provider calls or executed test results. The Evidence route presents earlier committed aggregate reports and the corrected RCA metrics. Task 006's latest view is local and independent; this documentation update does not deploy the website.

For a local build, use Node 22.13+ and the project package manager:

```bash
cd landing
pnpm install --frozen-lockfile
pnpm lint
pnpm test
pnpm dev
```

Open the URL printed by the dev server; select the language and Evidence. The tests build and verify rendered navigation and evidence, not real backend connectivity. Stop only your own dev process with Ctrl+C. No deployment is needed.

## 2. Standalone read-only AI Test Quality Evaluation

From the repository root, use Python 3.12 and the installed environment, or create one if absent:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,security]'
python -m streamlit run dashboard/test_quality_view.py --server.address 127.0.0.1
```

Open the Streamlit URL (normally http://127.0.0.1:8501 unless that port is occupied). There is no FastAPI, PostgreSQL, Redis, provider key, or historical runtime database requirement. The viewer validates the committed snapshot, rule set and annotations and recalculates metrics in memory. No writes or generation. It does not require the ignored runtime final report.

1. Check GPT-4.1-mini / Prompt v3, 2 requirements, 26 persisted cases, 20 checkpoints and 36 evidence notes.
2. Check 60.00% (12/20) coverage, 80.77% (21/26) assertion correctness, 42.31% (11/26) executability and 3.85% (1/26) unsupported assumptions. Explain distinct human-verified rules vs all persisted cases; unresolved labels remain in denominators.
3. Select the OTA status/time requirement and inspect A08 (not covered), A01/A09 (no credited case), A15 (not covered); then choose **Boundary test resolved_at equals created_at** (A-T11). The source allows equality when other conditions hold; the frozen expected result is inconclusive. Its coverage, assertion, execution specificity and assumption judgments are FAIL; workflow APPROVED is independent.
4. Select the direct PENDING → RESOLVED case (A-T04): the missing valid resolution timestamp confounds the intended rejection. Coverage and executability FAIL, assertion PASS.
5. Select the resolution-reason requirement, then the missing (null) reason case (B-T04): distinguish null from omission. B02 NEEDS_CLARIFICATION, B05 PASS, assertion PASS, executability FAIL. Select the long-reason case (B-T07) to illustrate a descriptive input and ambiguous oracle.
6. Expand the sanitized structured output and provenance only within the masked view. The public derivative replaces four VIN-like values; its checksums authenticate the derivative, not the private original. The notes document human-confirmed judgments with AI assistance, not automated semantic judgments or test execution outcomes.

Reproduce the same numbers (writes only a separate ignored local report, never the input files):

```bash
python scripts/run_test_case_quality_evaluation.py score --dataset evaluation/workbench_test_quality/v1 --mode final --output results/runtime/portfolio_demo/task006
```

Expected: `final: complete=True, 0 outstanding items`; output `results/runtime/portfolio_demo/task006/final.json` and `final.md`. Inspect the report in a trusted local environment; use the viewer for interview display. See [rubric](../../evaluation/workbench_test_quality/README.md), [scorer](../../src/automotive_quality/domains/evaluation/test_case_quality.py) and [view tests](../../tests/test_dashboard_test_quality.py). Stop your own Streamlit process with Ctrl+C.

## 3. Full Streamlit Workbench

This optional route exercises actual API/database state with a deterministic **MockProvider** and LocalIssueTracker. Unlike Landing, it creates and reviews persisted artifacts. Unlike the offline view, it requires PostgreSQL, Redis, API credentials and Alembic. It does not import the frozen evaluation into the operational database. Do not use an existing business database or production secrets.

### Local setup

Use the Python environment from section 2. Provision dedicated local demo services with your own disposable PostgreSQL database and Redis instance or isolated namespace. The repository's development Compose can start new services in a fresh environment:

```bash
docker compose up -d postgres redis
```

Use that command only when the Compose project and host ports are dedicated to the demo; do not start against existing services. Default host ports are 5432 and 6379 and the Compose publishes them, so restrict network access or use separately provisioned loopback-only instances. Confirm the target database name and endpoints before migration or seeding. In the local nontracked environment, configure `DATABASE_URL`, `REDIS_URL`, and a demo-specific `RATE_LIMIT_NAMESPACE`; never display the actual URLs containing credentials. Leave any existing .env unchanged.

Configure two unique principals with categories appropriate to the local demo, roles operator and reviewer, each with its own generated high-entropy token and SHA-256 digest. Set `API_AUTH_PRINCIPALS_JSON` to the JSON array containing only those digests, using the schema in [API authentication](../API_AUTHENTICATION.md) and [authorization](../API_AUTHORIZATION.md). No raw token in the API configuration; pass each matching raw token as `API_BEARER_TOKEN` to its own server-side Streamlit process. These are local-only credentials; do not reuse OpenAI keys or expose tokens to browser code.

In the API terminal, after confirming the dedicated database and configured authentication:

```bash
source .venv/bin/activate
export ENVIRONMENT=local LLM_PROVIDER=mock ISSUE_TRACKER=local
alembic upgrade head
alembic current
alembic check
python -m uvicorn automotive_quality.api.main:app --host 127.0.0.1 --port 8000
```

Expected migration: `20261112_0006` head; public liveness returns `{"status":"ok"}`; readiness requires bearer credentials. Optional: before starting the API, initialize a separate synthetic work-order dataset for Quality overview and Case retrieval:

```bash
python scripts/run_enterprise_platform.py --rows 100 --seed 42 --dataset-version local-v1
```

Run this only against the dedicated database; use a new dataset version if existing different source contents have that identity. The retrieval default is local-v1; choose your actual version if different. Workbench requirement creation itself does not need pre-seeded work orders.

In two independent terminals, activate the same Python environment and set the appropriate role's raw credential in the process environment (never echo it). Start both dashboards:

```bash
# Operator terminal: API_BEARER_TOKEN already set to the operator token.
export API_BASE_URL=http://127.0.0.1:8000
python -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.port 8501
```

```bash
# Reviewer terminal: API_BEARER_TOKEN already set to the reviewer token.
export API_BASE_URL=http://127.0.0.1:8000
python -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.port 8502
```

### Governed workflow

1. Operator browser on port 8501: AI Test Workbench → Summary `OTA validation`, Description `Resolved OTA work orders must contain resolved_at.`, optionally Acceptance criteria `Reject a resolved transition without resolved_at.`. Create Requirement, then Analyze Requirement and Generate Tests. The mock output is a fixed deterministic fixture, not a measured GPT result.
2. Inspect generation run, case version and Review IDs, saved case details, and REVIEW_REQUIRED status; operator cannot decide their own batch. Copy Review ID.
3. Reviewer browser on port 8502: enter that ID in Review ID to open, choose Open Review, inspect the persisted cases, Start Review, add a comment then Approve or Reject. These are batch decisions. Refresh review status and verify case and batch state. Terminal batches have no further review actions. Do not retry an uncertain write blindly.
4. In either console, AI Test Quality Evaluation shows the offline Task 006 evidence independent of the newly generated mock batch. AI Value shows the earlier benchmark, corrected RCA and BLOCK decisions.
5. The API supports submitting actual test evidence for approved versions, but this MVP does not execute arbitrary generated steps. Do not present Landing's execution button as actual execution.

If authentication fails, verify the matching raw token and server digest and restart only your local demo process if configuration changed. If Redis or PostgreSQL is unavailable, check isolated service health; mutations/paid operations fail closed. If AI returns a conflict or ambiguous status, use the same operation key for safe replay/reconciliation; do not fabricate success. A real OpenAI provider is optional (`.[ai]`, `LLM_PROVIDER=openai`, a configured `LLM_MODEL` and securely supplied `OPENAI_API_KEY`); use separate explicit cost approval and never substitute its credential for API authentication. No real provider invocation is required in this guide.

Stop only your own Uvicorn/Streamlit processes after the session; retain evidence and demo infrastructure as agreed. Never reset or remove existing service resources.

## 4. Five-minute interview route

| Time | Demonstration | Technical point |
| --- | --- | --- |
| 0:00–0:30 | Landing overview and boundary diagram | Prototype vs real API vs offline evidence |
| 0:30–1:30 | Independent evaluation overview | Four metrics, denominators, actual model provenance, small sample |
| 1:30–2:45 | A-T11, A-T04, B-T04 or B-T07 | Boundary oracle, negative test isolation, precise input and executable specs |
| 2:45–3:40 | RCA v1/v2 comparison | Valid citation vs correct evidence vs structured claim support; both BLOCK |
| 3:40–4:30 | [Review workflow tests](../../tests/test_dashboard_workbench.py), [PostgreSQL concurrency](../../tests/integration/test_postgres_authorization.py), [idempotency case](CASE_AI_RETRY_SAFETY.md) | Test layers, row locks, durable claims, ambiguity |
| 4:30–5:00 | Limitations and next experiment | No autonomous execution, not production-ready, v4 not run |

If the interviewer wants live mutations, use the preconfigured full Workbench instead of trying to provision a database during the interview. Do not count prototype interactions as executed backend tests.

## 5. Optional engineering verification commands

Use the installed environment, no live Jira or production integration variables. The offline test bootstrap selects mock/local; unset real-infrastructure credentials before running the full suite.

```bash
python -m pytest -q tests/test_automotive_generator_quality.py tests/test_reconciliation_policy.py
python -m pytest -q tests/test_api_authentication.py tests/test_api_authorization.py
python -m pytest -q tests/test_ai_operation_idempotency.py tests/test_v1_api.py tests/test_dashboard_workbench.py
python -m pytest -q tests/test_test_case_quality.py tests/test_run_test_case_quality_evaluation.py tests/test_dashboard_test_quality.py
python -m pytest -q tests/test_rca_metric_integrity.py tests/test_ai_value_review_completeness.py tests/test_rca_presentation.py tests/test_landing_data.py
python -m ruff check .
python -m pip check
```

Real-infrastructure selections are optional and require a separately verified disposable `automotive_verify` PostgreSQL target and isolated `REDIS_TEST_URL` (some Redis tests need PostgreSQL too). Tests create their own data; never point at the application database.

```bash
python -m pytest -q -m postgres tests/integration/test_postgres_authorization.py
python -m pytest -q -m postgres tests/integration/test_postgres_ai_operation_idempotency.py
python -m pytest -q -m redis tests/integration/test_postgres_ai_operation_idempotency.py
```

The earlier synthetic benchmark detects 1,200/1,200 injected defects among 30,000 controlled records, not production accuracy. RCA historical/corrected evidence and both BLOCK decisions are documented in [RCA case study](CASE_RCA_METRIC_INTEGRITY.md) and [comparison](../reports/RCA_METRIC_INTEGRITY_V2_COMPARISON.md). The latest recorded full local regression was 308 passed, 16 skipped; focused read-only view tests 8 passed; Task 005 isolated PostgreSQL audit 3 passed. Historical [remote CI](https://github.com/lichangqing1/automotive-work-order-intelligence/actions/runs/43178347023) is for 719a0bc, not the latest local commits. See [release gate](../reports/C1_SECURITY_RELEASE_GATE.md).

## 6. Disclosure and limitations

This repository contains the [sanitized public derivative](../../evaluation/workbench_test_quality/v1/PUBLIC_DERIVATIVE.md), with non-vehicle placeholders in place of four VIN-like values. The offline page additionally masks VIN-like values in presentation copies. The original evidence is retained privately and must not be published. No screenshots or raw sensitive downloads are required. Prompt v4 is only a planned comparison; no v4 evidence is presented. Shared/production deployment remains NO-GO.
