"""Export selected persisted batches, then score locally without infrastructure."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from automotive_quality.domains.evaluation.ai_value import file_sha256, write_json
from automotive_quality.domains.evaluation.test_case_quality import (
    VERSION,
    AnnotationFile,
    RuleFile,
    Snapshot,
    digest,
    evaluate,
    unique,
)
from automotive_quality.infrastructure.database import models
from automotive_quality.infrastructure.database.session import get_engine


def extract_snapshot(session: Session, review_ids: list[str], dataset_id: str) -> Snapshot:
    unique(review_ids, "requested review")
    if not review_ids:
        raise ValueError("At least one review is required")
    requirements: dict[str, dict] = {}
    for review_id in sorted(review_ids):
        review = session.get(models.ReviewRequest, review_id)
        if review is None or review.artifact_type != "TEST_CASE_BATCH" or not review.artifact_ids:
            raise ValueError(f"{review_id}: missing or invalid test case batch")
        unique(review.artifact_ids, "review artifact")
        cases = [session.get(models.TestCaseVersion, cid) for cid in review.artifact_ids]
        if any(c is None for c in cases):
            raise ValueError(f"{review_id}: missing persisted case")
        requirement_ids = {c.requirement_version_id for c in cases}
        run_ids = {c.source_ai_run_id for c in cases}
        if len(requirement_ids) != 1 or len(run_ids) != 1:
            raise ValueError(f"{review_id}: mixed requirement or generation run")
        rid = next(iter(requirement_ids))
        requirement = session.get(models.RequirementVersion, rid)
        if requirement is None:
            raise ValueError(f"{review_id}: missing requirement")
        run_id = next(iter(run_ids))
        run = session.get(models.AIRun, run_id) if run_id else None
        provenance = None
        raw_count = None
        if run is not None:
            if run.task_type != "test_generation":
                raise ValueError(f"{review_id}: source is not a generation run")
            provenance = {key: getattr(run, key) for key in (
                "run_id", "task_type", "provider", "model", "prompt_version", "prompt_hash",
                "input_hash", "schema_valid", "status", "output",
            )}
            provenance["output_sha256"] = digest(run.output)
            raw = run.output.get("cases") if isinstance(run.output, dict) else None
            raw_count = len(raw) if isinstance(raw, list) else None
        requirement_data = requirements.setdefault(rid, {
            "requirement_version_id": rid, "summary": requirement.summary,
            "description": requirement.description, "acceptance_criteria": requirement.acceptance_criteria,
            "content_hash": requirement.content_hash, "batches": [],
        })
        requirement_data["batches"].append({
            "review_id": review_id, "review_status": review.status, "review_comment": review.review_comment,
            "generation_run": provenance, "raw_case_count": raw_count,
            "cases": [{
                "test_case_version_id": c.test_case_version_id, "source_ai_run_id": c.source_ai_run_id,
                "content": c.content, "status": c.status,
            } for c in cases],
        })
    payload = {"dataset_id": dataset_id, "version": VERSION,
               "requirements": [requirements[rid] for rid in sorted(requirements)]}
    return Snapshot.model_validate({**payload, "snapshot_sha256": digest(payload)})


def create_json(path: Path, payload: dict) -> None:
    # Exclusive creation: never replace even an identical existing snapshot.
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8") as file:
        file.write(serialized)


def export(review_ids: list[str], dataset_id: str, output: Path) -> None:
    if output.exists():
        raise ValueError("Snapshot already exists; choose a new version")
    engine = get_engine()
    if engine.dialect.name != "postgresql":
        raise ValueError("Export requires the intended PostgreSQL source")
    with engine.connect() as connection, connection.begin():
        connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        with Session(bind=connection, autoflush=False) as session:
            snapshot = extract_snapshot(session, review_ids, dataset_id)
    create_json(output, snapshot.model_dump(mode="json"))
    print(f"Exported {sum(len(b.cases) for r in snapshot.requirements for b in r.batches)} persisted cases.")


def initialize(snapshot: Snapshot, directory: Path) -> None:
    paths = [directory / name for name in ("rules.json", "annotations.json")]
    if any(p.exists() for p in paths):
        raise ValueError("Human input files already exist; will not replace them")
    create_json(paths[0], {
        "snapshot_sha256": snapshot.snapshot_sha256, "human_author": None,
        "requirements": [{"requirement_version_id": r.requirement_version_id, "confirmed": False, "rules": []}
                         for r in snapshot.requirements],
    })
    create_json(paths[1], {
        "snapshot_sha256": snapshot.snapshot_sha256, "human_author": None, "human_confirmed": False,
        "annotations": [{
            "requirement_version_id": r.requirement_version_id, "test_case_version_id": c.test_case_version_id,
            "coverage_reviewed": False, "coverage": [], "assertion_correctness": None,
            "executability": None, "assumption_check": None, "review_notes": "",
        } for r in snapshot.requirements for b in r.batches for c in b.cases],
    })


def markdown(report: dict) -> str:
    lines = [f"# Test case quality evaluation — {report['mode'].upper()}", "",
             f"Dataset: {report['dataset_id']}", f"Metric version: {report['metric_version']}",
             f"Snapshot SHA-256: {report['snapshot_sha256']}",
             f"Rules SHA-256: {report['rules_sha256']}", f"Annotations SHA-256: {report['annotations_sha256']}",
             f"Input files SHA-256: {report.get('input_files_sha256', {})}",
             f"Complete: {report['complete']}",
             f"Annotation records: {report['annotated_cases']}/{report['expected_cases']}",
             f"Fully labeled cases: {report['fully_labeled_cases']}/{report['expected_cases']}",
             f"Confirmed rule sets: {report['confirmed_rule_sets']}/{len(report['requirements'])}"]
    if report["metrics"] is None:
        lines += ["", "Draft only — no official quality rates."]
    else:
        lines += ["", "## Aggregate metrics", ""]
        for name, value in report["metrics"].items():
            rate = "N/A" if value["rate"] is None else f"{value['rate']:.2%}"
            lines.append(f"- {name}: {value['numerator']}/{value['denominator']} ({rate}); "
                         f"clarification: {value['needs_clarification']}")
    lines += ["", "## Outstanding work", ""]
    lines += [f"- {item}" for item in report["outstanding"]] or ["None."]
    for req in report["requirements"]:
        lines += ["", f"## {req['requirement_version_id']} — {req['summary']}", "",
                  f"Rules confirmed: {req['rules_confirmed']}"]
        for batch in req["batches"]:
            provenance = batch["generation_run"] or {}
            lines.append(f"- Batch {batch['review_id']}: {batch['persisted_count']} persisted, "
                         f"{batch['raw_case_count']} raw; workflow status: {batch['review_status']}; "
                         f"provider/model/prompt/run: {provenance.get('provider')}/{provenance.get('model')}/"
                         f"{provenance.get('prompt_version')}/{provenance.get('run_id')}")
        if "metrics" in req:
            for name, value in req["metrics"].items():
                rate = "N/A" if value["rate"] is None else f"{value['rate']:.2%}"
                lines.append(f"- {name}: {value['numerator']}/{value['denominator']} ({rate})")
        lines += ["", "### Rule coverage", ""]
        for rule in req["coverage"]:
            lines.append(f"- {rule['rule_id']} — {rule['status']}: {rule['expected_behavior']}")
        lines += ["", "### Case assessments (including failures and clarifications)", ""]
        for case in req["cases"]:
            annotation = case["annotation"]
            lines.append(f"- {case['test_case_version_id']} — {case['title']}")
            lines.append(f"  - Coverage reviewed: {annotation['coverage_reviewed']}")
            for entry in annotation["coverage"]:
                lines.append(f"  - {entry['rule_id']}: {entry['label']} — {entry['note']}")
            for name in ("assertion_correctness", "executability", "assumption_check"):
                entry = annotation[name]
                lines.append(f"  - {name}: {entry['label']} — {entry['note']}" if entry else f"  - {name}: unlabeled")
            if annotation["review_notes"]:
                lines.append(f"  - Human notes: {annotation['review_notes']}")
    return "\n".join(lines) + "\n"


def score(directory: Path, output: Path, final: bool) -> dict:
    snapshot = Snapshot.model_validate_json((directory / "snapshot.json").read_text(encoding="utf-8"))
    rules = RuleFile.model_validate_json((directory / "rules.json").read_text(encoding="utf-8"))
    labels = AnnotationFile.model_validate_json((directory / "annotations.json").read_text(encoding="utf-8"))
    report = evaluate(snapshot, rules, labels, final=final)
    report["input_files_sha256"] = {name: file_sha256(directory / name)
                                    for name in ("snapshot.json", "rules.json", "annotations.json")}
    if output.resolve() == directory.resolve() or output.resolve().is_relative_to(directory.resolve()):
        raise ValueError("Reports must be outside the source dataset")
    output.mkdir(parents=True, exist_ok=True)
    name = "final" if final else "draft"
    write_json(output / f"{name}.json", report)
    (output / f"{name}.md").write_text(markdown(report), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export_parser = commands.add_parser("export")
    export_parser.add_argument("--review-id", action="append", required=True)
    export_parser.add_argument("--dataset-id", default=VERSION)
    export_parser.add_argument("--output", type=Path, required=True)
    init_parser = commands.add_parser("initialize")
    init_parser.add_argument("--dataset", type=Path, required=True)
    score_parser = commands.add_parser("score")
    score_parser.add_argument("--dataset", type=Path, required=True)
    score_parser.add_argument("--output", type=Path, default=Path("results/runtime/test_case_quality"))
    score_parser.add_argument("--mode", choices=["draft", "final"], default="draft")
    args = parser.parse_args()
    try:
        if args.command == "export":
            export(args.review_id, args.dataset_id, args.output)
        elif args.command == "initialize":
            snapshot = Snapshot.model_validate_json((args.dataset / "snapshot.json").read_text(encoding="utf-8"))
            initialize(snapshot, args.dataset)
        else:
            report = score(args.dataset, args.output, args.mode == "final")
            print(f"{report['mode']}: complete={report['complete']}, {len(report['outstanding'])} outstanding items")
    except ValueError as exc:
        # Validation errors can include input excerpts. Only print controlled messages.
        if type(exc) is ValueError:
            print(f"Evaluation rejected: {exc}", file=sys.stderr)
        else:
            print("Evaluation rejected: invalid input schema or integrity check", file=sys.stderr)
        return 1
    except (OSError, SQLAlchemyError) as exc:
        print(f"Evaluation failed: {type(exc).__name__} (details withheld)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
