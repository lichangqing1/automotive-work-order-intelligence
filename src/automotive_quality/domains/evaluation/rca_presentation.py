"""Shared provenance checks for presenting the published RCA correction."""
from math import isfinite

from automotive_quality.domains.evaluation.ai_value import RCA_METRIC_VERSION

RCA_V2_SOURCE_REPORT = "artifacts/ai_value/rca_report.json"
RCA_V2_COMPARISON_REPORT = "docs/reports/RCA_METRIC_INTEGRITY_V2_COMPARISON.md"
RCA_PRESENTATION_METRICS = (
    "evidence_support_rate", "unsupported_claim_rate", "root_cause_accuracy", "correct_abstention",
)


def mean(section: dict, key: str) -> float:
    return float(section[key]["mean"])


def validate_rca_v2_provenance(rca: dict, rca_v2: dict) -> None:
    """Validate that the correction belongs to this historical report, not another run."""
    if rca_v2["scoring_version"] != RCA_METRIC_VERSION:
        raise ValueError("Corrected RCA scoring version is not supported")
    if rca["experiment"]["experiment"] != "rca" or "metric_version" in rca:
        raise ValueError("Corrected RCA metrics require the historical RCA report")
    if rca_v2["source_experiment_id"] != rca["experiment"]["experiment_id"]:
        raise ValueError("Corrected RCA metrics do not match the preserved source experiment")
    if rca_v2["source_historical_report"] != RCA_V2_SOURCE_REPORT:
        raise ValueError("Corrected RCA metrics name an unexpected historical report")
    if rca_v2["source_comparison_report"] != RCA_V2_COMPARISON_REPORT:
        raise ValueError("Corrected RCA metrics name an unexpected comparison report")
    if rca_v2["historical_v1"]["quality_gate"] != rca["quality_gates"]["status"]:
        raise ValueError("Corrected RCA provenance does not match the preserved policy decision")
    if rca_v2["corrected_v2"]["quality_gate"] != rca_v2["historical_v1"]["quality_gate"]:
        raise ValueError("Corrected RCA policy decision does not match the preserved decision")
    reviews = rca["review_completeness"]
    corrected_reviews = rca_v2["review_completeness"]
    if (
        not reviews["complete"]
        or corrected_reviews["reviewed"] != reviews["actual_count"]
        or corrected_reviews["expected"] != reviews["expected_count"]
    ):
        raise ValueError("Corrected RCA review completeness does not match the historical report")
    for metric in ("evidence_support_rate", "unsupported_claim_rate", "root_cause_accuracy"):
        if rca_v2["historical_v1"][metric] != mean(rca["ai_assisted"], metric):
            raise ValueError(f"Corrected RCA provenance does not match historical {metric}")
    for metric in RCA_PRESENTATION_METRICS:
        value = rca_v2["corrected_v2"][metric]
        if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"Corrected RCA metric is invalid: {metric}")
