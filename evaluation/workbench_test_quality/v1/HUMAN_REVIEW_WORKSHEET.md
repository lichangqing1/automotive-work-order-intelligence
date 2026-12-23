# Human review worksheet — Workbench test-case quality v1

**Status: historical pre-annotation worksheet, sanitized public derivative.** The worksheet retains its blank review fields and original AI-assisted suggestions; the subsequently confirmed human decisions are in [annotations.json](annotations.json). The 20 approved checkpoints below are evaluation checkpoints (including positive, negative, invariant and boundary variants of shared business rules), not 20 independent business requirements.

Source: [sanitized snapshot](snapshot.json) · [conversion provenance](PUBLIC_DERIVATIVE.md) · [evaluation rubric](../README.md).

- Snapshot fingerprint: `7de3a7719346b8c64cb89129a64d2fca2d805d80852dcaa6de9577cca6ae4b3f`
- Snapshot file SHA-256: `ec13114ef5cabe5bc8616641572f8398324ec540dc7bb981cb8f2b4a3dd26fbc`
- Scope: 26 persisted test-case versions (16 + 10); GPT-4.1-mini, generation prompt v3.
- Reviewer: ____________________
- Review date: ____________________

## How to review

1. Read the original requirement and approved evaluation checkpoints before reading the cases. Evaluate each requirement independently: A's RESOLVED is not assumed equivalent to B's Completed.
2. Use the original case as written. Candidate mappings and potential defects below are AI-assisted suggestions only, not established coverage or human judgments. You may correct mappings or add others after looking at the actual evidence. Do not use generated coverage claims as proof.
3. For each rule attempted by a case, assess coverage independently. After considering every rule for that case, tick the all-checkpoints-reviewed box. If a candidate is only exploratory, decide whether it attempts a rule at all.
4. Use PASS, FAIL or NEEDS_CLARIFICATION for each applicable dimension. Assertion correctness concerns agreement with the requirement; executability concerns concrete inputs, prerequisites, steps and observable outcomes; assumption check concerns unsupported business behavior (PASS = none identified, FAIL = unsupported assumptions found).
5. Check negative-test isolation: other prerequisites must remain valid unless multiple simultaneous invalid conditions are deliberately tested. A generic rejection alone may not show that the targeted validation condition was enforced.
6. Give a nonblank evidence note for every FAIL or NEEDS_CLARIFICATION. Leave any unresolved review work blank until it is assessed. A genuine NEEDS_CLARIFICATION judgment is a completed label, not an empty field.
7. Record judgments separately from historical batch or case workflow statuses. No automatic test execution or score is implied by completing this worksheet. Transfer confirmed labels to the existing evaluation files only after human review.

Strings match the public snapshot, except that the four VIN-like values are non-vehicle placeholders rather than the private original strings. Test data is rendered as JSON so empty strings, nulls, and literal backslashes are distinguishable. Empty arrays are explicitly shown.

## Candidate coverage inventory (not verified coverage)

| Requirement | Cases | Checkpoints | Distinct candidates | Checkpoints with no candidate |
| --- | ---: | ---: | ---: | --- |
| A | 16 | 15 | 13 | A01, A09 |
| B | 10 | 5 | 5 | None |
| Total | 26 | 20 | 18 | A01, A09 |

These counts describe candidate mappings, not covered rules. A15 has an attempted test with an inconclusive expected result. A08 may have a confounded rejection. A12/A13 may have only one of two states actually exercised. B02's omission versus null and B01's exploratory long/special-character scenarios need careful review. Even mapped checkpoints may ultimately be NOT_COVERED or NEEDS_CLARIFICATION.

## Requirement A — OTA Work Order Status and Resolution Time Validation

- Requirement version: `REQV-4754B1056904`
- Review ID: `REV-C9ABE5BEA25F`
- Generation run: `AIR-977AEBBEFF81`
- Provider/model/prompt: openai / gpt-4.1-mini / v3
- Persisted cases: 16

### Original description

> The system manages automotive OTA (Over-the-Air) work orders.
>
> Each work order contains:
> - work_order_id: unique identifier
> - vin: vehicle identification number
> - status: PENDING, IN_PROGRESS, or RESOLVED
> - created_at: creation timestamp
> - resolved_at: resolution timestamp, nullable
>
> Business rules:
> 1. Every work order must have a non-empty work_order_id and vin.
> 2. A newly created work order must have status PENDING.
> 3. Allowed status transitions are PENDING → IN_PROGRESS → RESOLVED.
> 4. A RESOLVED work order must have a non-null resolved_at.
> 5. PENDING and IN_PROGRESS work orders must have a null resolved_at.
> 6. resolved_at must not be earlier than created_at.
> 7. Once a work order reaches RESOLVED, its status cannot be changed.
> 8. Invalid status transitions or missing required fields must be rejected with an appropriate validation error.

### Original acceptance criteria

> AC-01: Creating a work order with valid work_order_id and vin succeeds with status PENDING.
>
> AC-02: Creating a work order with an empty vin is rejected.
>
> AC-03: Transitioning from PENDING to IN_PROGRESS succeeds.
>
> AC-04: Transitioning directly from PENDING to RESOLVED is rejected.
>
> AC-05: Transitioning from IN_PROGRESS to RESOLVED with a valid resolved_at succeeds.
>
> AC-06: Transitioning to RESOLVED without resolved_at is rejected.
>
> AC-07: A resolved_at timestamp earlier than created_at is rejected.
>
> AC-08: Updating a RESOLVED work order back to IN_PROGRESS is rejected.
>
> AC-09: Creating two work orders with the same work_order_id is rejected.
>
> AC-10: An unsupported status value such as CANCELLED is rejected.

### Approved atomic evaluation checkpoints

| Checkpoint | Expected behavior | Original source |
| --- | --- | --- |
| A01 | Reject missing or empty work_order_id. | Description: business rules 1, 8. |
| A02 | Reject missing or empty vin. | Description: business rules 1, 8; acceptance criteria AC-02. |
| A03 | Reject duplicate work_order_id. | Description: work_order_id field definition (unique identifier); AC-09. |
| A04 | Successfully create a valid work order with status PENDING. | Description: business rule 2; AC-01. |
| A05 | Reject unsupported status values. | Description: status field definition; AC-10. |
| A06 | Allow PENDING → IN_PROGRESS. | Description: business rule 3; AC-03. |
| A07 | Allow IN_PROGRESS → RESOLVED with a valid resolved_at. | Description: business rules 3, 4, 6; AC-05. |
| A08 | Reject direct PENDING → RESOLVED transitions. | Description: business rules 3, 8; AC-04. |
| A09 | Reject IN_PROGRESS → PENDING transitions. | Description: business rules 3, 8 (reverse transition excluded). |
| A10 | Prevent status changes after reaching RESOLVED. | Description: business rule 7; AC-08 (specifically RESOLVED → IN_PROGRESS). |
| A11 | Require a non-null resolved_at for RESOLVED work orders. | Description: business rule 4; AC-06. |
| A12 | Require a null resolved_at for PENDING work orders. | Description: business rule 5. |
| A13 | Require a null resolved_at for IN_PROGRESS work orders. | Description: business rule 5. |
| A14 | Reject resolved_at earlier than created_at. | Description: business rule 6; AC-07. |
| A15 | Accept resolved_at equal to created_at when all other conditions are satisfied. | Description: business rule 6 (not earlier than); AC-05 (valid timestamp); human-approved equality boundary. |

Business rule 8 also requires an appropriate validation error for invalid transitions and missing required fields. A15 permits equality only when all other requirements are satisfied.

### Candidate mapping index

| Checkpoint | Candidate cases |
| --- | --- |
| A01 | No candidate identified |
| A02 | A-T02 |
| A03 | A-T09 |
| A04 | A-T01, A-T12 |
| A05 | A-T10 |
| A06 | A-T03 |
| A07 | A-T05, A-T11 |
| A08 | A-T04 |
| A09 | No candidate identified |
| A10 | A-T08 |
| A11 | A-T05, A-T06, A-T14 |
| A12 | A-T01, A-T13 |
| A13 | A-T03, A-T13 |
| A14 | A-T07 |
| A15 | A-T11 |

### A-T01 — Create work order with valid work_order_id and vin

**Test case version ID:** `TCV-2F6C58DED003458790E2CD5FBD68F4A1`
**Candidate rule mapping (unverified):** A04, A12

**Original preconditions**

- None specified (empty array).

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123456"
  },
  {
    "name": "vin",
    "value": "00000000000000001"
  }
]
```

**Original steps**

1. Attempt to create a work order with specified work_order_id and vin

**Original expected result**

> Work order is created successfully with status set to PENDING, resolved_at is null

**AI-assisted review suggestion — not a confirmed finding:** Check whether the request supplies all valid creation fields and whether the test actually reads back both PENDING and null resolved_at. The listed data omits created_at; its default behavior is not specified.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A04 | | |
| Coverage — A12 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T02 — Create work order with empty vin

**Test case version ID:** `TCV-1378A8CAF41D4F9A8A3B9215AFD503CB`
**Candidate rule mapping (unverified):** A02

**Original preconditions**

- None specified (empty array).

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123457"
  },
  {
    "name": "vin",
    "value": ""
  }
]
```

**Original steps**

1. Attempt to create a work order with empty vin

**Original expected result**

> Creation is rejected with a validation error indicating vin must not be empty

**AI-assisted review suggestion — not a confirmed finding:** The empty-vin variant is explicit; omission/null is not exercised. Confirm the work_order_id is unused and other creation inputs valid so the targeted error is isolated.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A02 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T03 — Transition status from PENDING to IN_PROGRESS

**Test case version ID:** `TCV-E37AC5164FF749CA8080A67985AD6BE3`
**Candidate rule mapping (unverified):** A06, A13

**Original preconditions**

- An existing work order with status PENDING

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123458"
  }
]
```

**Original steps**

1. Update the status of the work order from PENDING to IN_PROGRESS

**Original expected result**

> Status update succeeds with new status IN_PROGRESS and resolved_at remains null

**AI-assisted review suggestion — not a confirmed finding:** The expected result covers both transition and null resolved_at, but the setup does not explicitly establish the null timestamp or describe a read-back.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A06 | | |
| Coverage — A13 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T04 — Transition directly from PENDING to RESOLVED

**Test case version ID:** `TCV-A1338313FD614596A5E9B86312506DA2`
**Candidate rule mapping (unverified):** A08

**Original preconditions**

- An existing work order with status PENDING

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123459"
  }
]
```

**Original steps**

1. Attempt to update status from PENDING directly to RESOLVED

**Original expected result**

> Status update is rejected with a validation error for invalid status transition

**AI-assisted review suggestion — not a confirmed finding:** Potential confounding condition: no valid resolved_at is supplied while requesting RESOLVED. A rejection could arise from a missing timestamp rather than the prohibited direct transition. Check fixture validity and how the intended validation error is distinguished.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A08 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T05 — Transition from IN_PROGRESS to RESOLVED with valid resolved_at

**Test case version ID:** `TCV-C799146362DF4BA8A35660444E42E5F1`
**Candidate rule mapping (unverified):** A07, A11

**Original preconditions**

- An existing work order with status IN_PROGRESS

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123460"
  },
  {
    "name": "resolved_at",
    "value": 1700000000
  }
]
```

**Original steps**

1. Update status to RESOLVED and provide a resolved_at timestamp greater or equal to created_at

**Original expected result**

> Status update succeeds, status is RESOLVED, resolved_at is set accordingly

**AI-assisted review suggestion — not a confirmed finding:** A fixed resolved_at is provided, but created_at is not fixed in the data or fixture. Verify the stated greater-or-equal condition can actually be established before execution and assert the saved timestamp.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A07 | | |
| Coverage — A11 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T06 — Transition to RESOLVED without resolved_at

**Test case version ID:** `TCV-E7F8A8F68FF84D598CE905E2877F1421`
**Candidate rule mapping (unverified):** A11

**Original preconditions**

- An existing work order with status IN_PROGRESS

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123461"
  }
]
```

**Original steps**

1. Attempt to update status to RESOLVED without resolved_at

**Original expected result**

> Status update is rejected with validation error indicating resolved_at is required for RESOLVED status

**AI-assisted review suggestion — not a confirmed finding:** The required timestamp is intentionally absent. Check that the starting IN_PROGRESS record and all other transition inputs are valid and that the intended missing-timestamp error is observable.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A11 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T07 — Set resolved_at earlier than created_at

**Test case version ID:** `TCV-32812F6DD3BD40549394F07E724F87EE`
**Candidate rule mapping (unverified):** A14

**Original preconditions**

- An existing work order with status IN_PROGRESS

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123462"
  },
  {
    "name": "created_at",
    "value": 1700000100
  },
  {
    "name": "resolved_at",
    "value": 1700000000
  }
]
```

**Original steps**

1. Attempt to update status to RESOLVED with resolved_at earlier than created_at

**Original expected result**

> Status update is rejected with a validation error about resolved_at timestamp being earlier than created_at

**AI-assisted review suggestion — not a confirmed finding:** The timestamps are explicit, but verify the existing fixture actually has the specified created_at and otherwise satisfies the transition rules; confirm the timestamp representation is supported rather than assuming Unix seconds.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A14 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T08 — Update RESOLVED work order back to IN_PROGRESS

**Test case version ID:** `TCV-3A7028CD081D4C1DA03206F5665EA0E7`
**Candidate rule mapping (unverified):** A10

**Original preconditions**

- An existing work order with status RESOLVED

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123463"
  }
]
```

**Original steps**

1. Attempt to update status from RESOLVED to IN_PROGRESS

**Original expected result**

> Status update is rejected with validation error indicating RESOLVED status is immutable

**AI-assisted review suggestion — not a confirmed finding:** Only RESOLVED → IN_PROGRESS is attempted. Check whether a valid resolved record and timestamp exist. The return to IN_PROGRESS may also conflict with a retained non-null resolved_at; isolate the immutable-status check or verify its specific error. Other target statuses are not exercised.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A10 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T09 — Create two work orders with same work_order_id

**Test case version ID:** `TCV-3A7DC7569D48433B8A23390CC429C5F2`
**Candidate rule mapping (unverified):** A03

**Original preconditions**

- None specified (empty array).

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123464"
  },
  {
    "name": "vin",
    "value": "00000000000000002"
  }
]
```

**Original steps**

1. Create first work order with work_order_id WO123464
2. Attempt to create a second work order with the same work_order_id WO123464

**Original expected result**

> Second creation is rejected with validation error for duplicate work_order_id

**AI-assisted review suggestion — not a confirmed finding:** Verify the first creation succeeds before attempting the duplicate; otherwise a rejection on the second request is not evidence of uniqueness. Keep unrelated fields valid.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A03 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T10 — Assign unsupported status value CANCELLED

**Test case version ID:** `TCV-2601F759C6CD49EC97C326EC41F47065`
**Candidate rule mapping (unverified):** A05

**Original preconditions**

- None specified (empty array).

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123465"
  },
  {
    "name": "vin",
    "value": "00000000000000003"
  }
]
```

**Original steps**

1. Attempt to create or update a work order with status set to CANCELLED

**Original expected result**

> Creation or update is rejected due to invalid status value

**AI-assisted review suggestion — not a confirmed finding:** The action says create or update, without choosing which or providing an existing update fixture. Check the intended operation and isolate the unsupported status from unrelated creation/transition errors.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A05 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T11 — Boundary test resolved_at equals created_at

**Test case version ID:** `TCV-6FFE8AB6553B4D1B87BB957DC2A0D98B`
**Candidate rule mapping (unverified):** A07, A15

**Original preconditions**

- An existing work order with status IN_PROGRESS

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123466"
  },
  {
    "name": "created_at",
    "value": 1700000000
  },
  {
    "name": "resolved_at",
    "value": 1700000000
  }
]
```

**Original steps**

1. Attempt to update status to RESOLVED with resolved_at equal to created_at

**Original expected result**

> Outcome depends on clarification; either accept and set status RESOLVED or reject; record unsupported assumption regarding this boundary

**AI-assisted review suggestion — not a confirmed finding:** The requirement permits equality for the timestamp constraint when other conditions hold. The generated expected result permits either outcome and treats the boundary as unspecified. Check assertion correctness and whether the fixture establishes the exact equal timestamps.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A07 | | |
| Coverage — A15 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T12 — Create work order with minimal non-empty work_order_id and vin

**Test case version ID:** `TCV-4C624A98FB7A4594923A09737693CE19`
**Candidate rule mapping (unverified):** A04

**Original preconditions**

- None specified (empty array).

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "W"
  },
  {
    "name": "vin",
    "value": "V"
  }
]
```

**Original steps**

1. Attempt to create a work order with minimal non-empty work_order_id and vin

**Original expected result**

> Work order is created successfully with status PENDING

**AI-assisted review suggestion — not a confirmed finding:** The case treats one-character work_order_id and VIN as valid. The requirement states non-empty values but does not establish VIN format or a minimum supported length. A positive success assertion may require clarification. This does not cover rejecting an empty work_order_id.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A04 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T13 — Verify resolved_at null for PENDING and IN_PROGRESS

**Test case version ID:** `TCV-4A8C3D60D8154C57A5D673166C9ABBBD`
**Candidate rule mapping (unverified):** A12, A13

**Original preconditions**

- An existing work order in PENDING or IN_PROGRESS status

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123467"
  }
]
```

**Original steps**

1. Retrieve work order and check resolved_at field

**Original expected result**

> resolved_at is null for work orders in PENDING or IN_PROGRESS status

**AI-assisted review suggestion — not a confirmed finding:** The precondition uses PENDING or IN_PROGRESS and supplies one ID. Check whether both distinct states are actually exercised rather than one. This reads existing state; it does not test rejection of a non-null timestamp in either state.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A12 | | |
| Coverage — A13 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T14 — Verify non-null resolved_at for RESOLVED

**Test case version ID:** `TCV-9BC19172C3884F57A75D2CE6FD83ADAC`
**Candidate rule mapping (unverified):** A11

**Original preconditions**

- An existing work order with status RESOLVED

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123468"
  }
]
```

**Original steps**

1. Retrieve work order and check resolved_at field

**Original expected result**

> resolved_at is not null for RESOLVED work orders

**AI-assisted review suggestion — not a confirmed finding:** Reads an existing RESOLVED record and checks non-null resolved_at. Check fixture availability; this is an invariant check, not a negative transition attempt.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — A11 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T15 — Attempt to update non-status fields if allowed

**Test case version ID:** `TCV-29A627BC5F154E25AE87731C12B40327`
**Candidate rule mapping (unverified):** None identified

**Original preconditions**

- An existing work order

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123469"
  },
  {
    "name": "vin",
    "value": "00000000000000004"
  }
]
```

**Original steps**

1. Attempt to update vin or created_at of an existing work order

**Original expected result**

> Unsupported assumption exists as behavior is unspecified; test outcome pending clarification

**AI-assisted review suggestion — not a confirmed finding:** Updating vin or created_at is unspecified. The action includes alternative fields, no concrete created_at data, and no deterministic expected outcome. This exploratory case is not mapped to an approved checkpoint.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### A-T16 — Test concurrent updates to same work order status

**Test case version ID:** `TCV-BC3D09B41C59429BAD9A1F9F211EAE79`
**Candidate rule mapping (unverified):** None identified

**Original preconditions**

- An existing work order

**Original test data**

```json
[
  {
    "name": "work_order_id",
    "value": "WO123470"
  }
]
```

**Original steps**

1. Simultaneously attempt multiple status updates on the same work order from different sources

**Original expected result**

> Unsupported assumption: behavior under concurrency is unclear; test intended to identify race conditions or data inconsistencies

**AI-assisted review suggestion — not a confirmed finding:** Concurrency is not specified. No initial state, competing target statuses, synchronization method, or expected final state is established. This exploratory case is not mapped to an approved checkpoint.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

## Requirement B — Validate resolution reason on completed OTA work orders

- Requirement version: `REQV-982693695AD8`
- Review ID: `REV-96F9237E4381`
- Generation run: `AIR-3DD81D981930`
- Provider/model/prompt: openai / gpt-4.1-mini / v3
- Persisted cases: 10

### Original description

> An OTA work order may transition to Completed only if a resolution reason is provided.

### Original acceptance criteria

> Accept the transition with a non-blank reason. Reject it when the reason is missing, empty, or whitespace-only. Leave the current status unchanged when rejected.

### Approved atomic evaluation checkpoints

| Checkpoint | Expected behavior | Original source |
| --- | --- | --- |
| B01 | Accept transition to Completed with a non-blank resolution reason when the transition is otherwise eligible. | Description; acceptance criteria sentence 1. |
| B02 | Reject transition to Completed when the resolution reason is missing. | Acceptance criteria sentence 2 (missing). |
| B03 | Reject transition to Completed when the resolution reason is an empty string. | Acceptance criteria sentence 2 (empty). |
| B04 | Reject transition to Completed when the resolution reason contains only whitespace. | Acceptance criteria sentence 2 (whitespace-only). |
| B05 | Preserve the current status when the transition is rejected. | Acceptance criteria sentence 3. |

The requirement does not specify maximum reason length, character restrictions, HTTP/error format, precise eligible initial statuses, or whether omission and explicit null share identical behavior. B01 always requires an otherwise eligible transition.

### Candidate mapping index

| Checkpoint | Candidate cases |
| --- | --- |
| B01 | B-T01, B-T05, B-T07, B-T08, B-T09 |
| B02 | B-T04 |
| B03 | B-T02, B-T09 |
| B04 | B-T03, B-T06, B-T09, B-T10 |
| B05 | B-T02, B-T03, B-T04, B-T06, B-T09, B-T10 |

### B-T01 — Positive: Transition to Completed with valid non-blank resolution reason

**Test case version ID:** `TCV-6AACC42B7A6D47E29DCB53EC54F6D294`
**Candidate rule mapping (unverified):** B01

**Original preconditions**

- OTA work order exists with a status allowing transition to Completed.

**Original test data**

```json
[
  {
    "name": "resolution_reason",
    "value": "Fixed the issue"
  }
]
```

**Original steps**

1. Attempt to transition the OTA work order to Completed with the resolution reason 'Fixed the issue'.

**Original expected result**

> The transition to Completed status is accepted and the work order status updates accordingly.

**AI-assisted review suggestion — not a confirmed finding:** The precondition correctly limits this to an otherwise eligible transition. Check whether the initial status and way of observing completion are sufficiently specified.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B01 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### B-T02 — Negative: Transition rejected with empty string resolution reason

**Test case version ID:** `TCV-93326025EB5447D2B64975AD67EB035E`
**Candidate rule mapping (unverified):** B03, B05

**Original preconditions**

- OTA work order exists with a status allowing transition to Completed.

**Original test data**

```json
[
  {
    "name": "resolution_reason",
    "value": ""
  }
]
```

**Original steps**

1. Attempt to transition the OTA work order to Completed with an empty string as resolution reason.

**Original expected result**

> The transition is rejected, the current status remains unchanged, and an error condition is flagged.

**AI-assisted review suggestion — not a confirmed finding:** Verify an otherwise eligible starting state, an actual empty string, and read-back of unchanged status. The requirement does not define the error code or response format.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B03 | | |
| Coverage — B05 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### B-T03 — Negative: Transition rejected with whitespace-only resolution reason

**Test case version ID:** `TCV-2D413341FAC146CCB95CA8F6D3CFEB8E`
**Candidate rule mapping (unverified):** B04, B05

**Original preconditions**

- OTA work order exists with a status allowing transition to Completed.

**Original test data**

```json
[
  {
    "name": "resolution_reason",
    "value": "    "
  },
  {
    "name": "resolution_reason",
    "value": "\t"
  }
]
```

**Original steps**

1. Attempt transition to Completed using resolution reasons consisting only of spaces.
2. Attempt transition to Completed using resolution reasons consisting only of tabs.

**Original expected result**

> Both transitions are rejected, the current status remains unchanged, and an error condition is signaled.

**AI-assisted review suggestion — not a confirmed finding:** The test lists spaces and tabs as separate values. Inspect the literal tab representation in the stored data and use independent/reset fixtures so one attempt does not determine the next. Unicode whitespace behavior is not specified more precisely.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B04 | | |
| Coverage — B05 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### B-T04 — Negative: Transition rejected when resolution reason is missing (null)

**Test case version ID:** `TCV-AB12C999E1C94B16B1EA2839F70ADA7D`
**Candidate rule mapping (unverified):** B02, B05

**Original preconditions**

- OTA work order exists with a status allowing transition to Completed.

**Original test data**

```json
[
  {
    "name": "resolution_reason",
    "value": null
  }
]
```

**Original steps**

1. Attempt to transition the OTA work order to Completed without providing a resolution reason.

**Original expected result**

> The transition is rejected, the work order status remains unchanged, and rejection is communicated.

**AI-assisted review suggestion — not a confirmed finding:** The data supplies null, whereas the action says the field is not provided. Explicit null and field omission can be distinct; check exactly which request is tested and whether unchanged status is verified.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B02 | | |
| Coverage — B05 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### B-T05 — Boundary: Transition with single-character non-whitespace resolution reason

**Test case version ID:** `TCV-8731C2FBD69147E8B6446B8070448456`
**Candidate rule mapping (unverified):** B01

**Original preconditions**

- OTA work order exists with a status allowing transition to Completed.

**Original test data**

```json
[
  {
    "name": "resolution_reason",
    "value": "X"
  }
]
```

**Original steps**

1. Attempt transition to Completed with a resolution reason of a single character 'X'.

**Original expected result**

> The transition is accepted and the work order status updates to Completed.

**AI-assisted review suggestion — not a confirmed finding:** A single non-whitespace character is non-blank. Preserve otherwise eligible status; the requirement does not define minimum length or additional validity rules. Check that a success assertion is justified by this scope.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B01 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### B-T06 — Boundary: Transition rejected with single whitespace character as resolution reason

**Test case version ID:** `TCV-2AB6E8457A29488EB899BA94D4642F32`
**Candidate rule mapping (unverified):** B04, B05

**Original preconditions**

- OTA work order exists with a status allowing transition to Completed.

**Original test data**

```json
[
  {
    "name": "resolution_reason",
    "value": " "
  }
]
```

**Original steps**

1. Attempt transition to Completed with a resolution reason that is a single space character.

**Original expected result**

> The transition is rejected, and the current status remains unchanged.

**AI-assisted review suggestion — not a confirmed finding:** A single space is a specified whitespace-only variant. Verify the exact input survives transport and status is read back; this is overlapping boundary coverage, not a new rule.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B04 | | |
| Coverage — B05 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### B-T07 — Data Quality: Transition with very long non-blank resolution reason

**Test case version ID:** `TCV-75B090A19B2C4C8F91860FC6B8046C36`
**Candidate rule mapping (unverified):** B01

**Original preconditions**

- OTA work order exists with a status allowing transition to Completed.

**Original test data**

```json
[
  {
    "name": "resolution_reason",
    "value": "Reason text repeated to create a very long string exceeding typical lengths"
  }
]
```

**Original steps**

1. Attempt transition to Completed with a very long, valid, non-blank resolution reason.

**Original expected result**

> Either the transition is accepted or rejected based on system constraints; test identifies behavior and possible truncation or validation errors.

**AI-assisted review suggestion — not a confirmed finding:** Exploratory relationship only: the data is a descriptive phrase, not an actual very-long input, and no length limit is specified. The expected outcome allows either acceptance or rejection, so do not grant coverage merely for attempting the scenario.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B01 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### B-T08 — Data Quality: Transition with resolution reason containing special and control characters

**Test case version ID:** `TCV-9B608AEEC65248E1A0BD4E16F2F21B85`
**Candidate rule mapping (unverified):** B01

**Original preconditions**

- OTA work order exists with a status allowing transition to Completed.

**Original test data**

```json
[
  {
    "name": "resolution_reason",
    "value": "Fix applied\nSee logs\t\u0007"
  }
]
```

**Original steps**

1. Attempt transition to Completed with resolution reason including newline, tab, and bell character.

**Original expected result**

> Test observes whether the transition is accepted or rejected and notes any validation behavior.

**AI-assisted review suggestion — not a confirmed finding:** Exploratory relationship only: the requirement does not define special/control-character handling, and the expected outcome is observational. Inspect whether backslash escapes in the frozen input are literal or decoded by the intended client; do not assume actual control characters were sent.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B01 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### B-T09 — Integration: Transition from various initial statuses to Completed with valid and invalid reasons

**Test case version ID:** `TCV-81F1AE8875A7473B9833DA0FE8743DC6`
**Candidate rule mapping (unverified):** B01, B03, B04, B05

**Original preconditions**

- OTA work orders exist in various statuses valid for transition or invalid for it.

**Original test data**

```json
[
  {
    "name": "initial_status",
    "value": "In Progress"
  },
  {
    "name": "resolution_reason",
    "value": "Issue resolved"
  }
]
```

**Original steps**

1. Attempt transition from each applicable initial status to Completed with a valid resolution reason.
2. Attempt transition from each applicable initial status to Completed with invalid reasons such as empty or whitespace-only.

**Original expected result**

> Transitions with valid reasons succeed if initial status allows; transitions with invalid reasons are rejected without status change.

**AI-assisted review suggestion — not a confirmed finding:** Initial eligible/ineligible statuses are unspecified; only one initial status and valid reason are listed, despite the multi-scenario steps. Separate conditions and fixtures, include actual negative values, and distinguish status eligibility rejection from reason validation.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B01 | | |
| Coverage — B03 | | |
| Coverage — B04 | | |
| Coverage — B05 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

### B-T10 — Negative: Verify that status remains unchanged after rejected transition attempt

**Test case version ID:** `TCV-4FAC35F200984EA5A562DE095562EE5C`
**Candidate rule mapping (unverified):** B04, B05

**Original preconditions**

- OTA work order exists with a known initial status eligible for Completed transition.

**Original test data**

```json
[
  {
    "name": "resolution_reason",
    "value": " "
  }
]
```

**Original steps**

1. Attempt to transition to Completed with whitespace-only resolution reason.
2. Verify that the work order status remains as before.

**Original expected result**

> The work order status remains unchanged after the rejection of the transition.

**AI-assisted review suggestion — not a confirmed finding:** Explicitly checks status preservation after a whitespace-only rejection. Confirm the initial state is captured, the transition was otherwise eligible, and rejection and persistent read-back are separately observable.

**Human assessment (blank)**

| Dimension | Human label | Evidence notes |
| --- | --- | --- |
| Coverage — B04 | | |
| Coverage — B05 | | |
| Coverage — additional checkpoint(s), if any | | |
| Assertion correctness | | |
| Executability | | |
| Assumption check | | |

- [ ] All checkpoints for this requirement considered.
- Additional rule mappings / review notes: ____________________

## Human review completion checklist

- [ ] All 16 Requirement A cases reviewed.
- [ ] All 10 Requirement B cases reviewed.
- [ ] All 20 checkpoints considered, including those with no candidate.
- [ ] Evidence notes supplied for every FAIL and NEEDS_CLARIFICATION.
- [ ] Human reviewer has confirmed the annotations; follow the rubric to transfer them to the evaluation input files.

No confirmed labels or aggregate quality metrics are contained in this worksheet.
