# Workbench test case quality — v1

This exploratory baseline evaluates persisted candidate test cases, not test
execution results or production accuracy. It uses human evidence only; neither
model coverage claims nor batch approval/rejection is a quality label.
Do not alter the historical AI-value experiments, published reports or policies.

The distributed v1 files are the [sanitized public derivative](v1/PUBLIC_DERIVATIVE.md)
of the private original. Its dataset identity and content fingerprints are distinct;
the human decisions and scoring rubric are unchanged. Reproduce it with the
scoring commands below, not by importing it into an operational database.

## Export and review (for a new private experiment only)

From the repository root in the project Python environment:

```bash
python scripts/run_test_case_quality_evaluation.py export --review-id YOUR_LOCAL_REVIEW_ID --output results/runtime/private_experiment/snapshot.json
python scripts/run_test_case_quality_evaluation.py initialize --dataset results/runtime/private_experiment
python scripts/run_test_case_quality_evaluation.py score --dataset results/runtime/private_experiment --mode draft
```

The export uses the configured local PostgreSQL target in a repeatable-read,
read-only transaction. Confirm the target before running. Neither export nor
scoring calls a provider, Jira, Redis or the API. No credentials are printed.
The snapshot stores requirement text, persisted content, batch review context,
generation run metadata and validated structured AIRun output when available
(not the raw HTTP provider response). Missing provenance is null. Raw candidates
may include entries filtered prior to persistence; they are not scored.
The snapshot is fingerprinted and exclusive creation prevents overwrites.
Use a new version directory for later experiments; inspect text for sensitive
content before committing evidence. Do not edit the snapshot.

Review the requirement independently of the generated tests. In rules.json,
record a human author, define atomic expected behaviors with unique IDs within
each requirement, and mark each rule set confirmed only after examining it.
Include every explicit rule even if no candidate tests it. An empty confirmed
rule set means the human found no scorable explicit rules, not a missing review.

In annotations.json, review each persistent case version once:

- Coverage: list rules the case attempts to exercise (PASS, FAIL or
  NEEDS_CLARIFICATION), with evidence; mark coverage_reviewed true only after
  evaluating the case against **all** confirmed rules. Omitted rules mean no
  attempt or demonstrated coverage, not an unreviewed judgment.
- Assertion correctness: PASS if all expected results agree with the supplied
  requirement; FAIL if any expected outcome contradicts it; NEEDS_CLARIFICATION
  if correctness cannot be established.
- Executability: PASS if the case has sufficiently specific data, preconditions,
  actions and observable outcomes; FAIL if it cannot be carried out as written;
  NEEDS_CLARIFICATION if a necessary detail must be resolved.
- Assumption check: PASS if no unsupported business behavior is identified;
  FAIL if at least one is introduced; NEEDS_CLARIFICATION if its support is unclear.
- Every FAIL and NEEDS_CLARIFICATION entry must include a nonblank evidence note.
  PASS notes are encouraged. Record the human reviewer and confirm the annotation
  file only after reviewing all cases; the CLI does not authenticate reviewers.

An illustrative label is `{"label":"FAIL","note":"The expected result allows an explicitly prohibited transition."}`.
Do not treat this example as evidence. Template labels remain null until a human
reviews the actual cases. Keep workflow statuses separate.

## Scoring

```bash
python scripts/run_test_case_quality_evaluation.py score --dataset evaluation/workbench_test_quality/v1 --mode draft
python scripts/run_test_case_quality_evaluation.py score --dataset evaluation/workbench_test_quality/v1 --mode final
```

Draft always suppresses all aggregate quality rates and records outstanding
work. Final requires complete, valid human inputs, including confirmation;
invalid or missing labels exit nonzero. NEEDS_CLARIFICATION is a valid completed
human judgment, not a missing annotation. Rules are COVERED if at least one
human mapping passes; otherwise NEEDS_CLARIFICATION if any mapping is uncertain
or coverage review is still pending, else NOT_COVERED. All rules appear, even
those with no evidence. Distinct rules are counted once per requirement version.

| Metric | Numerator | Denominator |
| --- | --- | --- |
| Verified rule coverage | COVERED distinct requirement rules | All defined rules |
| Assertion correctness | PASS cases for assertion correctness | All persisted candidate cases |
| Executable test-case rate | PASS cases for executability | All persisted candidate cases |
| Unsupported-assumption rate | FAIL cases for assumption check | All persisted candidate cases |

Counts of NEEDS_CLARIFICATION are always separate. Unresolved items earn no
positive credit; the unsupported-assumption rate is a confirmed lower bound.
Zero denominators produce null/N/A. Overall rates are pooled counts, not averages
of requirement percentages. Reports contain per-requirement and per-case results,
human notes, provenance and hashes of all inputs. Identical inputs produce
identical report bytes; draft and final reports have separate names under
`results/runtime/test_case_quality/` by default. Reports do not enact policy
thresholds or change workflow state.
