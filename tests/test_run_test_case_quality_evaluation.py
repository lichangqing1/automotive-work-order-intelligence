import importlib.util
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from automotive_quality.infrastructure.database import models

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/run_test_case_quality_evaluation.py"
spec = importlib.util.spec_from_file_location("quality_cli", SCRIPT)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


def test_extract_and_score_without_mutating_source(tmp_path):
    # SQLite tests the extraction logic only; the production export requires PostgreSQL.
    engine = create_engine("sqlite://")
    models.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(models.RequirementVersion(
            requirement_version_id="req", requirement_id="root", version=1,
            external_system="LOCAL", external_reference="root", summary="Example",
            description="Example", content_hash="synthetic",
        ))
        session.add(models.TestCase(
            test_case_id="case", suite="example", title="Example", severity="P1",
            specification={}, review_status="REVIEW_REQUIRED",
        ))
        session.add(models.TestCaseVersion(
            test_case_version_id="version", test_case_id="case", version=1,
            requirement_version_id="req", status="REVIEW_REQUIRED", content={"title": "Example"},
        ))
        session.add(models.ReviewRequest(
            review_id="review", artifact_type="TEST_CASE_BATCH", artifact_ids=["version"],
            status="REVIEW_REQUIRED",
        ))
        session.commit()
        snapshot = cli.extract_snapshot(session, ["review"], "synthetic")
        assert snapshot.requirements[0].batches[0].generation_run is None
        assert not session.dirty
        with pytest.raises(ValueError, match="Duplicate requested review"):
            cli.extract_snapshot(session, ["review", "review"], "synthetic")
        with pytest.raises(ValueError, match="missing or invalid"):
            cli.extract_snapshot(session, ["unknown"], "synthetic")
    directory = tmp_path / "dataset"
    output = tmp_path / "reports"
    path = directory / "snapshot.json"
    cli.create_json(path, snapshot.model_dump(mode="json"))
    original = path.read_bytes()
    with pytest.raises(FileExistsError):
        cli.create_json(path, {})
    cli.initialize(snapshot, directory)
    with pytest.raises(ValueError, match="already exist"):
        cli.initialize(snapshot, directory)
    report = cli.score(directory, output, False)
    assert not report["complete"]
    assert report["metrics"] is None
    first = (output / "draft.json").read_bytes(), (output / "draft.md").read_bytes()
    cli.score(directory, output, False)
    assert first == ((output / "draft.json").read_bytes(), (output / "draft.md").read_bytes())
    with pytest.raises(ValueError, match="Final evaluation incomplete"):
        cli.score(directory, output, True)
    assert not (output / "final.json").exists()
    labels = json.loads((directory / "annotations.json").read_text())
    assert labels["annotations"][0]["assertion_correctness"] is None
    rule_file = directory / "rules.json"
    rules = json.loads(rule_file.read_text())
    rules["human_author"] = "synthetic"
    rules["requirements"][0]["confirmed"] = True
    rules["requirements"][0]["rules"] = [{"rule_id": "R1", "expected_behavior": "Example"}]
    rule_file.write_text(json.dumps(rules))
    labels["human_author"] = "synthetic"
    labels["human_confirmed"] = True
    labels["annotations"][0].update({
        "coverage_reviewed": True,
        "coverage": [{"rule_id": "R1", "label": "FAIL", "note": "synthetic coverage evidence"}],
        "assertion_correctness": {"label": "FAIL", "note": "synthetic assertion evidence"},
        "executability": {"label": "NEEDS_CLARIFICATION", "note": "synthetic clarification evidence"},
        "assumption_check": {"label": "PASS"},
    })
    (directory / "annotations.json").write_text(json.dumps(labels))
    report = cli.score(directory, output, True)
    assert report["complete"]
    assert report["fully_labeled_cases"] == 1
    first = (output / "final.json").read_bytes(), (output / "final.md").read_bytes()
    for note in ("synthetic coverage evidence", "synthetic assertion evidence", "synthetic clarification evidence"):
        assert note.encode() in first[0] and note.encode() in first[1]
    cli.score(directory, output, True)
    assert first == ((output / "final.json").read_bytes(), (output / "final.md").read_bytes())
    assert path.read_bytes() == original
