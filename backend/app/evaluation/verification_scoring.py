"""Scoring helpers for the labelled second-pass verification benchmark."""
from __future__ import annotations

from typing import Iterable


def aggregate_verification_results(rows: Iterable[dict]) -> dict:
    """Score verifier decisions against labelled supported/unsupported claims.

    A VERIFIED result predicts supported=True. NEEDS_REVIEW predicts supported=False.
    A provider error or missing result must be represented as predicted_supported=False, so
    unavailable/uncertain results never inflate the verifier's acceptance score.
    """
    tp = fp = tn = fn = 0
    for row in rows:
        expected = bool(row["expected_supported"])
        predicted = bool(row["predicted_supported"])
        if expected and predicted:
            tp += 1
        elif not expected and predicted:
            fp += 1
        elif not expected and not predicted:
            tn += 1
        else:
            fn += 1

    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    specificity = tn / (tn + fp) if tn + fp else None
    f1 = (2 * precision * recall / (precision + recall)) if precision is not None and recall is not None and precision + recall else (0.0 if precision == 0 or recall == 0 else None)
    total = tp + fp + tn + fn
    return {
        "cases": total,
        "true_positives": tp,
        "false_positives": fp,
        "true_negatives": tn,
        "false_negatives": fn,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "specificity": round(specificity, 4) if specificity is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "accuracy": round((tp + tn) / total, 4) if total else None,
    }


def aggregate_field_verification_results(rows: Iterable[dict]) -> dict:
    """Score each material field independently; rows contain expected/predicted field outcomes."""
    by_field: dict[str, dict[str, int]] = {}
    for row in rows:
        name = str(row["field_name"])
        counts = by_field.setdefault(name, {"true_positives": 0, "false_positives": 0,
                                             "true_negatives": 0, "false_negatives": 0})
        expected, predicted = bool(row["expected_supported"]), bool(row["predicted_supported"])
        if expected and predicted:
            counts["true_positives"] += 1
        elif not expected and predicted:
            counts["false_positives"] += 1
        elif not expected and not predicted:
            counts["true_negatives"] += 1
        else:
            counts["false_negatives"] += 1

    def metrics(counts: dict[str, int]) -> dict:
        tp, fp = counts["true_positives"], counts["false_positives"]
        tn, fn = counts["true_negatives"], counts["false_negatives"]
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        specificity = tn / (tn + fp) if tn + fp else None
        f1 = (2 * precision * recall / (precision + recall)) if precision is not None and recall is not None and precision + recall else (0.0 if precision == 0 or recall == 0 else None)
        total = tp + fp + tn + fn
        return {**counts, "cases": total,
                "precision": round(precision, 4) if precision is not None else None,
                "recall": round(recall, 4) if recall is not None else None,
                "specificity": round(specificity, 4) if specificity is not None else None,
                "f1": round(f1, 4) if f1 is not None else None,
                "accuracy": round((tp + tn) / total, 4) if total else None}

    aggregate_counts = {key: sum(v[key] for v in by_field.values())
                        for key in ("true_positives", "false_positives", "true_negatives", "false_negatives")}
    return {"cases": sum(sum(v.values()) for v in by_field.values()),
            "overall": metrics(aggregate_counts),
            "by_field": {name: metrics(counts) for name, counts in sorted(by_field.items())}}
