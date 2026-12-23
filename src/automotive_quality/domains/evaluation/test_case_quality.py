"""Offline human-annotated scoring of persisted Workbench cases."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

VERSION = "workbench-test-quality-v1"
Label = Literal["PASS", "FAIL", "NEEDS_CLARIFICATION"]
DIMENSIONS = ("assertion_correctness", "executability", "assumption_check")


def digest(value: Any) -> str:
    """Versioned canonical JSON fingerprint (not a signature)."""
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")).hexdigest()


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Case(Record):
    test_case_version_id: str = Field(min_length=1)
    source_ai_run_id: str | None
    status: str
    content: dict[str, Any]


class Batch(Record):
    review_id: str = Field(min_length=1)
    review_status: str
    review_comment: str | None
    generation_run: dict[str, Any] | None
    raw_case_count: int | None = Field(ge=0)
    cases: list[Case]


class Requirement(Record):
    requirement_version_id: str = Field(min_length=1)
    summary: str
    description: str
    acceptance_criteria: str | None
    content_hash: str
    batches: list[Batch]


class Snapshot(Record):
    dataset_id: str = Field(min_length=1)
    version: Literal["workbench-test-quality-v1"]
    requirements: list[Requirement]
    snapshot_sha256: str

    @model_validator(mode="after")
    def verify_snapshot(self) -> Snapshot:
        if digest(self.model_dump(mode="json", exclude={"snapshot_sha256"})) != self.snapshot_sha256:
            raise ValueError("Snapshot fingerprint mismatch")
        unique([r.requirement_version_id for r in self.requirements], "requirement")
        batches = [b for r in self.requirements for b in r.batches]
        unique([b.review_id for b in batches], "review")
        unique([c.test_case_version_id for b in batches for c in b.cases], "case version")
        for batch in batches:
            if not batch.cases:
                raise ValueError("Empty review batch")
            run_ids = {c.source_ai_run_id for c in batch.cases}
            if len(run_ids) != 1:
                raise ValueError("Mixed source runs in review batch")
            if batch.generation_run is not None:
                if batch.generation_run.get("run_id") not in run_ids:
                    raise ValueError("Generation run does not match persisted cases")
                output_hash = batch.generation_run.get("output_sha256")
                if output_hash is not None and output_hash != digest(batch.generation_run.get("output")):
                    raise ValueError("Generation output fingerprint mismatch")
                output = batch.generation_run.get("output")
                raw = output.get("cases") if isinstance(output, dict) else None
                if isinstance(raw, list):
                    if batch.raw_case_count != len(raw):
                        raise ValueError("Raw case count mismatch")
                    persisted = Counter(digest({
                        k: v for k, v in c.content.items() if k not in {"provider_test_id", "platform_test_case_id"}
                    }) for c in batch.cases)
                    if persisted - Counter(digest(c) for c in raw):
                        raise ValueError("Persisted cases do not match original generation output")
                elif batch.raw_case_count is not None:
                    raise ValueError("Raw case count without original output")
            elif batch.raw_case_count is not None:
                raise ValueError("Raw case count without generation run")
        return self


class Rule(Record):
    rule_id: str = Field(min_length=1)
    expected_behavior: str = Field(min_length=1)

    @model_validator(mode="after")
    def nonblank(self) -> Rule:
        if not self.rule_id.strip() or not self.expected_behavior.strip():
            raise ValueError("Rule identity and expected behavior must be nonblank")
        return self


class RequirementRules(Record):
    requirement_version_id: str
    confirmed: bool = False
    rules: list[Rule] = Field(default_factory=list)


class RuleFile(Record):
    snapshot_sha256: str
    human_author: str | None = None
    requirements: list[RequirementRules] = Field(default_factory=list)


class Assessment(Record):
    label: Label
    note: str = ""

    @model_validator(mode="after")
    def require_evidence(self) -> Assessment:
        if self.label != "PASS" and not self.note.strip():
            raise ValueError("FAIL and NEEDS_CLARIFICATION require evidence notes")
        return self


class CoverageAssessment(Assessment):
    rule_id: str


class Annotation(Record):
    requirement_version_id: str
    test_case_version_id: str
    coverage_reviewed: bool = False
    coverage: list[CoverageAssessment] = Field(default_factory=list)
    assertion_correctness: Assessment | None = None
    executability: Assessment | None = None
    assumption_check: Assessment | None = None
    review_notes: str = ""


class AnnotationFile(Record):
    snapshot_sha256: str
    human_author: str | None = None
    human_confirmed: bool = False
    annotations: list[Annotation] = Field(default_factory=list)


def unique(values: list[str], name: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"Duplicate {name} identity")


def ratio(numerator: int, denominator: int) -> dict:
    return {"numerator": numerator, "denominator": denominator,
            "rate": numerator / denominator if denominator else None}


def evaluate(snapshot: Snapshot, rules: RuleFile, labels: AnnotationFile, *, final: bool = False) -> dict:
    if any(x.snapshot_sha256 != snapshot.snapshot_sha256 for x in (rules, labels)):
        raise ValueError("Rules/annotations must reference the exact snapshot")
    unique([r.requirement_version_id for r in rules.requirements], "rule set")
    unique([a.test_case_version_id for a in labels.annotations], "annotation")
    by_req = {r.requirement_version_id: r for r in rules.requirements}
    expected = {r.requirement_version_id for r in snapshot.requirements}
    if set(by_req) - expected:
        raise ValueError("Unknown requirement in rules")
    by_case = {a.test_case_version_id: a for a in labels.annotations}
    case_ids = {c.test_case_version_id for r in snapshot.requirements for b in r.batches for c in b.cases}
    if set(by_case) - case_ids:
        raise ValueError("Unknown case in annotations")
    outstanding = []
    result = []
    all_cases: list[dict] = []
    all_rules: list[dict] = []
    if not (rules.human_author or "").strip():
        outstanding.append("Human rule author not recorded")
    if not (labels.human_author or "").strip() or not labels.human_confirmed:
        outstanding.append("Human annotation confirmation not recorded")
    for req in snapshot.requirements:
        rid = req.requirement_version_id
        rule_set = by_req.get(rid, RequirementRules(requirement_version_id=rid))
        rule_ids = [r.rule_id for r in rule_set.rules]
        unique(rule_ids, "rule within requirement")
        if not rule_set.confirmed:
            outstanding.append(f"{rid}: rule set not confirmed")
        cases = []
        for batch in req.batches:
            for case in batch.cases:
                cid = case.test_case_version_id
                annotation = by_case.get(cid)
                if annotation is not None:
                    if annotation.requirement_version_id != rid:
                        raise ValueError("Annotation requirement does not match case")
                    references = [c.rule_id for c in annotation.coverage]
                    unique(references, "coverage reference")
                    if set(references) - set(rule_ids):
                        raise ValueError("Unknown coverage rule reference")
                else:
                    annotation = Annotation(requirement_version_id=rid, test_case_version_id=cid)
                if not annotation.coverage_reviewed:
                    outstanding.append(f"{cid}: coverage not reviewed")
                for dimension in DIMENSIONS:
                    if getattr(annotation, dimension) is None:
                        outstanding.append(f"{cid}: missing {dimension}")
                cases.append({
                    "review_id": batch.review_id, "test_case_version_id": cid,
                    "title": case.content.get("title"), "workflow_status": case.status,
                    "source_ai_run_id": case.source_ai_run_id,
                    "annotation": annotation.model_dump(mode="json"),
                })
        coverage = []
        for rule in rule_set.rules:
            evidence = [
                {"test_case_version_id": c["test_case_version_id"], **entry}
                for c in cases for entry in c["annotation"]["coverage"] if entry["rule_id"] == rule.rule_id
            ]
            statuses = {entry["label"] for entry in evidence}
            if "PASS" in statuses:
                status = "COVERED"
            elif "NEEDS_CLARIFICATION" in statuses or not all(c["annotation"]["coverage_reviewed"] for c in cases):
                status = "NEEDS_CLARIFICATION"
            else:
                status = "NOT_COVERED"
            coverage.append({**rule.model_dump(), "status": status, "evidence": evidence})
        all_cases.extend(cases)
        all_rules.extend(coverage)
        result.append({
            "requirement_version_id": rid, "summary": req.summary,
            "rules_confirmed": rule_set.confirmed, "coverage": coverage, "cases": cases,
            "batches": [{
                "review_id": b.review_id, "review_status": b.review_status, "review_comment": b.review_comment,
                "persisted_count": len(b.cases), "raw_case_count": b.raw_case_count,
                "raw_minus_persisted": None if b.raw_case_count is None else b.raw_case_count - len(b.cases),
                "generation_run": None if b.generation_run is None else {
                    k: v for k, v in b.generation_run.items() if k != "output"
                },
            } for b in req.batches],
        })
    if final and outstanding:
        raise ValueError("Final evaluation incomplete: " + "; ".join(outstanding))
    if final:
        for req_result in result:
            req_result["metrics"] = metrics(req_result["cases"], req_result["coverage"])
    return {
        "dataset_id": snapshot.dataset_id, "metric_version": VERSION,
        "snapshot_sha256": snapshot.snapshot_sha256,
        "rules_sha256": digest(rules.model_dump(mode="json")),
        "annotations_sha256": digest(labels.model_dump(mode="json")),
        "mode": "final" if final else "draft", "complete": not outstanding,
        "human_rule_author": rules.human_author, "human_annotation_author": labels.human_author,
        "outstanding": outstanding, "expected_cases": len(case_ids), "annotated_cases": len(by_case),
        "fully_labeled_cases": sum(
            c["annotation"]["coverage_reviewed"] and all(c["annotation"][d] is not None for d in DIMENSIONS)
            for c in all_cases
        ),
        "confirmed_rule_sets": sum(r["rules_confirmed"] for r in result),
        "requirements": result, "metrics": metrics(all_cases, all_rules) if final else None,
    }


def metrics(cases: list[dict], coverage: list[dict]) -> dict:
    result = {
        "verified_requirement_coverage": ratio(sum(r["status"] == "COVERED" for r in coverage), len(coverage)),
    }
    for dimension, metric, success in (
        ("assertion_correctness", "assertion_correctness_rate", "PASS"),
        ("executability", "executable_test_case_rate", "PASS"),
        ("assumption_check", "unsupported_assumption_rate", "FAIL"),
    ):
        counts = Counter(c["annotation"][dimension]["label"] for c in cases)
        result[metric] = {**ratio(counts[success], len(cases)),
                          "needs_clarification": counts["NEEDS_CLARIFICATION"]}
    result["verified_requirement_coverage"]["needs_clarification"] = sum(
        r["status"] == "NEEDS_CLARIFICATION" for r in coverage
    )
    return result
