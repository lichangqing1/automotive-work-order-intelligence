# Automotive Work Order Data Quality & AI-Assisted Test Engineering

English | [简体中文](README.zh-CN.md)

A portfolio project for AI test development, AI quality evaluation, SDET and API test development. It combines a real PostgreSQL-backed work-order quality platform with AI-assisted test design, independent human review, and reproducible evaluation of model failures.

## Quick demo

- [Interactive Landing (EN)](https://automotive-ai-quality-engineering.p154820.chatgpt.site/en) — existing bilingual portfolio prototype; simulated workflow, not a live backend.
- [Five-minute demonstration](docs/portfolio/DEMO_GUIDE.md) — browse the actual frozen Task 006 evidence offline, or use the full API-backed Workbench locally.
- [Architecture](docs/portfolio/ARCHITECTURE.md) · [Evidence map](docs/portfolio/README.md) · [Source repository](https://github.com/lichangqing1/automotive-work-order-intelligence).

Fastest meaningful demo, from the installed project environment:

```bash
python -m streamlit run dashboard/test_quality_view.py --server.address 127.0.0.1
```

Open the local URL reported by Streamlit. This page requires no FastAPI, PostgreSQL, Redis or LLM service. It recomputes the frozen scores and displays masked case content and human review evidence.

## Engineering highlights

| Evidence | Engineering contribution |
| --- | --- |
| 26 real-model cases, 20 checkpoints, 36 evidence notes | Human-confirmed quality rubric, deterministic scoring and failure analysis (Task 006) |
| RCA evidence support 94.52% → 13.33% | Evaluator defect reproduction, metric correction and historical rescore without rewriting evidence |
| 30,000 synthetic work orders; 1,200/1,200 injected defects detected | Controlled Python/SQL data quality, quarantine and reconciliation; not production accuracy |
| Durable operation claims and replay | Redis leases, PostgreSQL idempotency, safe recovery of ambiguous outcomes |
| Independent review | Operator/reviewer RBAC, terminal state protection, PostgreSQL row locking and rollback |

## AI evaluation results

### Human-reviewed test-case quality (Task 006)

GPT-4.1-mini / generation Prompt v3; two requirements, two real-provider batches, 26 persisted generated cases, 20 human-approved atomic checkpoints and 36 adverse-judgment evidence notes. Labels were confirmed by a human reviewer; notes are AI-assisted documentation of those decisions.

| Metric | Result | Definition |
| --- | ---: | --- |
| Verified Requirement Coverage | **60.00% (12/20)** | Distinct human-verified covered checkpoints / all 20 defined checkpoints |
| Assertion Correctness | **80.77% (21/26)** | Cases with PASS assertion judgment / all 26 persisted cases |
| Executability | **42.31% (11/26)** | Cases with PASS executability judgment / all 26 persisted cases |
| Unsupported Assumption Rate | **3.85% (1/26)** | Cases with FAIL assumption judgment / all 26 persisted cases |

Model-declared `covers` never earns coverage credit. NEEDS_CLARIFICATION stays in the denominator; coverage is pooled over checkpoints, not mean per-requirement percentages. Executability is human-assessed specification quality, not executed-test success. This small frozen baseline is not overall model accuracy; no v3/v4 comparison has been completed.

Evidence: [rubric and reproduction](evaluation/workbench_test_quality/README.md), [scoring code](src/automotive_quality/domains/evaluation/test_case_quality.py), [read-only evidence viewer](dashboard/test_quality_view.py), [validation tests](tests/test_test_case_quality.py). The versioned dataset under `evaluation/workbench_test_quality/v1/` is a [sanitized public derivative](evaluation/workbench_test_quality/v1/PUBLIC_DERIVATIVE.md), not the private original model output. Four VIN-like values were replaced without changing human judgments or scoring. Use the masked viewer for presentations.

### Separate historical AI benchmark and RCA correction

The earlier `ai-value-v1` benchmark compared 30 test-generation requirements and 30 RCA cases over three real-model runs. Its test-generation coverage was 49.35% AI-assisted, 5.83% deterministic template and 63.78% human-only; measured human-effort saving was 48.98% (mean human design time versus mean AI-candidate review time), and recorded unsupported-assumption rate was 100% under that historical metric definition. These are a separate population and rubric, not Task 006 scores. Efficiency is not equal-quality completion or production accuracy.

| AI RCA metric | Historical v1 (preserved) | Corrected v2 |
| --- | ---: | ---: |
| Citation validity | 100.00% | 90.00% |
| Evidence correctness | 94.52% | 84.52% |
| Evidence support | 94.52% | **13.33%** |
| Unsupported claims | 5.48% | 76.67% |
| Root-cause accuracy | 0% | 0% |
| RCA quality policy | BLOCK | BLOCK |

V1 conflated citation correctness and claim support, rewarded omitted structured claims and could let duplicate citations or incorrect root-cause identities inflate scores. V2 separates valid IDs (exist in the case), correct IDs (member of the curated supporting set), and supported assertions (a correct claim-level citation and matching root-cause identity when asserted). It deduplicates references, uses normalized exact or curated equivalent labels, and treats abstention explicitly. A regression case with a known but unrelated evidence ID is valid as a citation but not correct or supporting; another rejects a wrong root cause even with a correct-looking citation. The same preserved outputs and 90 human reviews were rescored, not regenerated. This is deterministic curated-relationship scoring, not unrestricted prose entailment.

Both historical AI quality policies (test generation and RCA) remain **BLOCK**; corrected RCA also remains BLOCK. See [RCA case study](docs/portfolio/CASE_RCA_METRIC_INTEGRITY.md), [comparison](docs/reports/RCA_METRIC_INTEGRITY_V2_COMPARISON.md), [versioned metrics](docs/portfolio/data/rca_metrics_v2.json), and [regression tests](tests/test_rca_metric_integrity.py).

## Selected failure cases

These are confirmed Task 006 judgments; the case shorthand follows the frozen worksheet. Use the masked viewer to inspect the associated persistent IDs and evidence.

| Case and source | Observed problem | Confirmed human judgment / impact |
| --- | --- | --- |
| A-T04 — A08, AC-04 direct PENDING → RESOLVED prohibited | No valid resolved_at supplied; another rule can cause rejection | Coverage FAIL, assertion PASS, executability FAIL: intended rejection not isolated |
| A-T11 — A07/A15, timestamp must not precede creation | Equal timestamps allowed when other conditions hold, but expected outcome permits rejection | Coverage FAIL for both, assertion FAIL, executability FAIL, assumption FAIL: invalid boundary oracle |
| B-T04 — B02/B05, reject missing reason and preserve status | Test data is explicit null but steps describe omission | B02 NEEDS_CLARIFICATION, B05 PASS, assertion PASS, executability FAIL: ambiguous request representation |
| B-T07 — B01, accept non-blank reason when otherwise eligible | Descriptive long-string placeholder; expected acceptance or rejection under unspecified limits | B01 FAIL, assertion NEEDS_CLARIFICATION, executability FAIL: no reproducible input or determinate oracle |

The low executability rate identifies a concrete improvement area: valid fixtures, single-condition negative tests, explicit data and observable expected results, rather than merely better schema conformity.

## System architecture

The operational runtime is a modular monolith: Streamlit Workbench → FastAPI /api/v1 → application/domain services → SQLAlchemy/Alembic/PostgreSQL; Redis handles quotas and AI concurrency leases. Mock/OpenAI and Local/Jira are optional adapters. DQ ingestion, versioning, quarantine and source-to-target reconciliation share the database. Test creation, AI review-required generation, independent batch review and submitted test-result evidence are traceable via persistent IDs.

The offline evaluation reads frozen JSON, validates identities and hashes, then calculates deterministic rates for the standalone page and Workbench evaluation tab. The static Landing uses a separate fixed-example prototype and published aggregate evidence. See [architecture diagrams](docs/portfolio/ARCHITECTURE.md) for the actual boundaries.

Core sources: [API](src/automotive_quality/api/v1.py), [AI testing workflow](src/automotive_quality/application/ai_testing_workflow.py), [AI prompt workflow](src/automotive_quality/domains/ai/workflows.py), [runtime](src/automotive_quality/application/runtime.py).

## Testing & reliability

| Verification | Actual scope |
| --- | --- |
| Latest full local regression | 308 passed, 16 skipped (PostgreSQL/Redis integration unavailable or intentionally disabled, live Jira excluded) |
| Read-only view commit verification | 8 focused tests passed; includes all 26 cases and VIN masking |
| PostgreSQL review integration | 3 passed against isolated PostgreSQL 16.15 after migration to `20261112_0006` (Task 005) |
| Historical remote [CI run 43178347023](https://github.com/lichangqing1/automotive-work-order-intelligence/actions/runs/43178347023) | At commit `719a0bc`: 246 passed, 1 intentional live-Jira skip; PostgreSQL 12 and Redis 4 passed, zero skips |

The historical remote run is not evidence of CI for the latest local commits. Local checks also passed Ruff. Tests use synthetic data, MockProvider and independent test principals; no paid model is needed for regression.

- [Review API and transaction tests](tests/test_v1_api.py) and [real PostgreSQL authorization/concurrency tests](tests/integration/test_postgres_authorization.py): separate operator/reviewer, self-review restrictions, atomic status updates, competing assignments/decisions and rollback.
- [Idempotency tests](tests/test_ai_operation_idempotency.py) and [case study](docs/portfolio/CASE_AI_RETRY_SAFETY.md): durable operation identity, replay, payload conflicts, lease-loss AMBIGUOUS state and safe status reconciliation. Exactly-once external billing is not promised.
- [Data quality case study](docs/portfolio/CASE_DATA_QUALITY.md): synthetic injected-defect oracle and reconciliation.
- [Security and release evidence](docs/reports/C1_SECURITY_RELEASE_GATE.md): RBAC, request limits, structured validation, Redis admission, and sanitized external errors. Both historical AI quality policies remain BLOCK.

## Quick start & reproduction

From the repository root (Python 3.12 recommended; use a new environment only if one does not already exist):

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,security]'
python -m streamlit run dashboard/test_quality_view.py --server.address 127.0.0.1
```

For the complete Workbench, first configure a dedicated local PostgreSQL/Redis target and distinct operator/reviewer tokens; follow the [safe full-stack steps](docs/portfolio/DEMO_GUIDE.md#3-full-streamlit-workbench) rather than reusing a business database. The guide explicitly selects MockProvider and LocalIssueTracker. Optional real OpenAI usage is separate and not required for the demo.

Offline validation (do not configure live Jira or production test infrastructure):

```bash
python -m pytest -q tests/test_test_case_quality.py tests/test_run_test_case_quality_evaluation.py tests/test_dashboard_test_quality.py
python -m pytest -q tests/test_rca_metric_integrity.py tests/test_ai_value_review_completeness.py tests/test_rca_presentation.py
python -m ruff check .
```

See [demo guide](docs/portfolio/DEMO_GUIDE.md) for the exact scoring command, isolated setup and optional tests. Detailed references: [local runbook](docs/runbooks/local-development.md), [API authentication](docs/API_AUTHENTICATION.md), [authorization](docs/API_AUTHORIZATION.md), [rate limits](docs/API_RATE_LIMITING.md), [security hardening](docs/API_SECURITY_HARDENING.md), [AI operations](docs/AI_OPERATION_IDEMPOTENCY.md), [evaluation protocol](docs/AI_VALUE_EVALUATION.md), [architecture decision](docs/adr/ADR-001-modular-monolith.md), [v2.0.0 evidence release](docs/releases/v2.0.0.md).

## Limitations

- Synthetic/curated benchmarks and two Task 006 requirements do not demonstrate general model or production accuracy. No Prompt v4 improvement has been measured.
- Generated cases require human review. The API records and validates caller-submitted execution evidence, not arbitrary generated steps executed automatically.
- Retrieval is TF-IDF lexical similarity, not semantic/vector RAG; no autonomous agent, Celery workers, pgvector or full React engineering console.
- Prompt injection defenses reduce risk but do not eliminate it. External execution/billing is not absolutely exactly-once.
- Local development and isolated verification: GO; controlled synthetic staging: CONDITIONAL GO; shared and production: NO-GO. Network isolation, Redis HA/TLS, secret delivery, backup recovery and operational security are unverified in production.
- The public derivative substitutes four unverified VIN-like values; the author retains the original evidence privately. The replacement identifiers are not valid road-vehicle VINs and must not be used for VIN validation. No new web deployment is claimed.
