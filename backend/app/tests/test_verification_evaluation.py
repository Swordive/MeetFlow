import json
from pathlib import Path

from app.evaluation.verification_scoring import aggregate_field_verification_results, aggregate_verification_results

DATASET = Path(__file__).parents[1] / "evaluation" / "data" / "verification_cases.json"


def test_verification_dataset_has_unique_valid_adversarial_cases():
    cases = json.loads(DATASET.read_text(encoding="utf-8"))
    assert len(cases) >= 10
    assert len({case["id"] for case in cases}) == len(cases)
    assert {case["expected_supported"] for case in cases} == {True, False}
    for case in cases:
        assert case["item_type"] in {"TASK", "DECISION", "OPEN_QUESTION"}
        assert case["evidence_segments"]
        indexes = {segment["index"] for segment in case["segments"]}
        assert set(case["evidence_segments"]).issubset(indexes)
        assert case.get("rationale")
        assert case.get("field_expectations")


def test_verification_scoring_distinguishes_false_acceptance_from_false_rejection():
    report = aggregate_verification_results([
        {"expected_supported": True, "predicted_supported": True},
        {"expected_supported": True, "predicted_supported": False},
        {"expected_supported": False, "predicted_supported": False},
        {"expected_supported": False, "predicted_supported": True},
    ])
    assert report == {
        "cases": 4, "true_positives": 1, "false_positives": 1,
        "true_negatives": 1, "false_negatives": 1,
        "precision": 0.5, "recall": 0.5, "specificity": 0.5,
        "f1": 0.5, "accuracy": 0.5,
    }


def test_verification_scoring_handles_empty_dataset():
    report = aggregate_verification_results([])
    assert report["cases"] == 0
    assert report["precision"] is None
    assert report["recall"] is None


def test_field_scoring_separates_partial_support_and_reports_each_field():
    report = aggregate_field_verification_results([
        {"field_name": "scope", "expected_supported": True, "predicted_supported": True},
        {"field_name": "scope", "expected_supported": False, "predicted_supported": False},
        {"field_name": "deadline", "expected_supported": False, "predicted_supported": True},
    ])
    assert report["overall"]["true_positives"] == 1
    assert report["overall"]["true_negatives"] == 1
    assert report["overall"]["false_positives"] == 1
    assert report["by_field"]["scope"]["accuracy"] == 1.0
    assert report["by_field"]["deadline"]["false_positives"] == 1
