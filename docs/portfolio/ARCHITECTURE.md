# Portfolio architecture

These diagrams show implemented components only. The bilingual Landing is an interactive fixed-example prototype plus a read-only aggregate evidence site, not the authoritative runtime. The standalone Task 006 view is a separate offline path. Celery workers and pgvector are intentionally absent because they are not implemented.

## A. Platform architecture

```mermaid
flowchart TB
  subgraph Presentation["Presentation boundaries"]
    Landing["Bilingual Landing\nfixed examples + exported metrics"]
    Console["Streamlit engineering console\noperational API client"]
    OfflineView["Task 006 read-only Streamlit view\nstandalone or console tab"]
  end

  subgraph API["Operational API boundary"]
    FastAPI["FastAPI /api/v1"]
    Security["Bearer authentication · RBAC\nrequest limits · schema validation"]
    Redis["Redis 7\nquotas · rate limits · AI leases"]
  end

  subgraph Services["Domain and application services"]
    DQ["Data-quality rules\nquarantine · reconciliation"]
    Testing["Test management\nversions · runs · evidence"]
    Review["Review workflows\nactor attribution · traceability"]
    AIService["AI workflow service\nstructured contracts · validation"]
    Baseline["Deterministic baselines\nand AI evaluation policies"]
  end

  subgraph Persistence["Authoritative persistence"]
    ORM["SQLAlchemy 2 · Alembic"]
    PG["PostgreSQL 16\ndatasets · DQ · tests · reviews"]
    Audit["AI Run audit · durable AI operations\ningestion and sync audit"]
  end

  subgraph External["Adapter boundary"]
    Providers["LLMProvider\nMockProvider · optional OpenAIProvider"]
    Trackers["IssueTracker\nLocalIssueTracker · optional Jira"]
  end

  subgraph Offline["Offline evidence (no runtime services)"]
    Frozen["Frozen snapshot · rules · annotations"]
    Scorer["Existing deterministic scorer\nidentity and completeness checks"]
    Mask["Display-only VIN masking"]
    Published["Historical aggregate reports\ncorrected RCA derived record"]
    Export["Landing metrics export"]
  end

  Published --> Export --> Landing
  Frozen --> Scorer --> Mask --> OfflineView
  Console --> FastAPI
  FastAPI --> Security --> Redis
  Redis --> DQ
  Redis --> Testing
  Redis --> Review
  Redis --> AIService
  DQ --> ORM
  Testing --> ORM
  Review --> ORM
  AIService --> ORM
  Baseline --> ORM
  ORM --> PG
  ORM --> Audit
  AIService --> Providers
  Review --> Trackers
```

Arrows within the operational boundary represent calls or persistence. The offline arrows represent read-only file processing; the Landing does not query the runtime database and its interactive buttons change frontend state only. The offline view also runs independently of the API. Jira and OpenAI are optional adapters; the safe operational demo uses local/mock implementations.

### A.1 Implemented business and evidence flows

```mermaid
flowchart TD
  subgraph DQ["Real data-quality runtime"]
    Synthetic["Synthetic generator / source data"] --> Ingest["Versioned ingestion"]
    Ingest --> Validate["Python/SQL DQ checks"]
    Validate --> Quarantine["Clean / quarantine"]
    Quarantine --> Reconcile["Source-to-target reconciliation and marts"]
    Reconcile --> KPIs["API metrics / Streamlit overview"]
  end
  subgraph Governed["Real AI-assisted test design"]
    Req["Local or Jira requirement version"] --> Analysis["Structured requirement analysis"]
    Analysis --> Generate["Versioned prompt + provider"]
    Generate --> Schema["Structured schema and candidate validation"]
    Schema --> Cases["Persisted case versions / REVIEW_REQUIRED"]
    Cases --> Review["Independent reviewer / batch decision"]
    Review --> Approval{"Approved?"}
    Approval -- "no" --> Block["No execution evidence submission"]
    Approval -- "yes" --> Submit["Caller submits actual evidence with version IDs\ncompare against saved expected result"]
    Submit --> Results["Recorded result and advisory RCA if applicable"]
  end
  subgraph Evidence["Offline human evaluation"]
    Exported["Preserved generation snapshot"] --> Label["Human-approved rules and annotations"]
    Label --> Score["Deterministic coverage and case-level scores"]
    Score --> View["Masked read-only evaluation"]
  end
  Cases -. "previously captured, not live import" .-> Exported
```

The test-result API validates submitted evidence; it does not automatically perform arbitrary generated steps. The frozen offline judgments are separate from business batch approval.

## B. Protected AI operation lifecycle

```mermaid
flowchart TD
  Request["Authenticated API request\nIdempotency-Key + payload"] --> Auth{"Authentication valid?"}
  Auth -- "no" --> R401["401 · no business action"]
  Auth -- "yes" --> RBAC{"Authorized for resource?"}
  RBAC -- "no" --> R403["403 · no quota or business action"]
  RBAC -- "yes" --> Admission{"Redis quota and lease admitted?"}
  Admission -- "no" --> R429["429 or sanitized 503"]
  Admission -- "yes" --> Claim["PostgreSQL durable operation claim\nprincipal + type + target + key + request hash"]

  Claim --> Existing{"Existing scoped identity?"}
  Existing -- "different payload" --> RConflict["409 IDEMPOTENCY_KEY_CONFLICT"]
  Existing -- "RUNNING" --> RRunning["409 OPERATION_IN_PROGRESS"]
  Existing -- "AMBIGUOUS or FAILED" --> RBlocked["409 · no automatic execution"]
  Existing -- "SUCCEEDED" --> Replay["Replay stored response\nIdempotent-Replay: true"]
  Existing -- "new" --> Provider["Provider execution"]

  Provider --> Lease{"Lease still owned?"}
  Lease -- "lost or timeout" --> Ambiguous["Persist AMBIGUOUS\nreturn sanitized 503 + operation ID"]
  Lease -- "yes" --> Validate["Structured output and evidence validation"]
  Validate --> Persist["Business persistence\nAI Run · generated assets"]
  Persist --> Governed["Review / optional Jira sync\nstable external identity"]
  Governed --> Complete["Owner-token terminal update\nSUCCEEDED + stored response"]
  Complete --> Response["Response + X-AI-Operation-ID"]

  Status["GET /api/v1/ai-operations/{id}\nauthenticated owner-scoped lookup"] --> Claim
  Ambiguous -. "manual reconciliation" .-> Status

  RedisNote["Redis lease and PostgreSQL transaction\nare not one atomic distributed transaction"]
  RedisNote -.-> Lease
```

The lifecycle prevents automatic duplicate execution under the tested retry and concurrency conditions. It does not guarantee exactly-once external-provider execution or billing across arbitrary process/network failure.
