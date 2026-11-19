"""Deterministic scoring for meeting-analysis predictions against human-labelled cases.

This is an evaluation aid, not a substitute for human adjudication. Text matching is lexical and
intentionally conservative; ambiguous matches should be reviewed in the resulting report.

Important semantics:
- ``action_items`` are scored as *candidates*, including CONFIRMED, TENTATIVE, NO_OWNER and
  HYPOTHETICAL items. Candidate extraction does not mean the item should be assigned.
- Automatic-assignment eligibility is scored separately from candidate extraction.
- Assignee aliases must be explicitly declared in the labelled dataset. We do not use substring
  matching (for example, "Rahul" must not silently match "Rahul Sharma").
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any


def _norm(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(re.sub(r"[^\w\s]", " ", str(value).casefold()).split())


def _similarity(left: Any, right: Any) -> float:
    a, b = _norm(left), _norm(right)
    if not a or not b:
        return 1.0 if a == b else 0.0
    ta, tb = set(a.split()), set(b.split())
    jaccard = len(ta & tb) / len(ta | tb) if ta or tb else 1.0
    return max(jaccard, SequenceMatcher(None, a, b).ratio())


def _match_items(
    expected: list[dict], predicted: list[dict], text_key: str, threshold: float = 0.45,
):
    """Greedy one-to-one lexical matching, strongest similarity first."""
    candidates: list[tuple[float, int, int]] = []
    for i, gold in enumerate(expected):
        for j, pred in enumerate(predicted):
            score = _similarity(gold.get(text_key), pred.get(text_key))
            if score >= threshold:
                candidates.append((score, i, j))
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    used_gold: set[int] = set()
    used_pred: set[int] = set()
    matches = []
    for score, i, j in candidates:
        if i not in used_gold and j not in used_pred:
            used_gold.add(i)
            used_pred.add(j)
            matches.append((i, j, round(score, 3)))
    return matches, used_gold, used_pred


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _identity_matches(expected: dict, predicted: dict) -> bool:
    """Match canonical names or an explicit, case-insensitive label alias.

    Aliases are intentionally explicit: automatic first-name/substring matching can incorrectly
    treat two employees with the same first name as the same person.
    """
    predicted_name = _norm(predicted.get("assignee_name"))
    expected_name = _norm(expected.get("assignee_name"))
    if not expected_name:
        return not predicted_name
    if predicted_name == expected_name:
        return True
    aliases = {_norm(alias) for alias in expected.get("assignee_aliases", []) if _norm(alias)}
    return predicted_name in aliases


def _is_auto_assignable(item: dict) -> bool:
    """Whether the extracted candidate is explicitly classified for automatic assignment.

    This is a classification metric only. The production gate also requires independent evidence
    verification, a resolved employee identity, confidence thresholds and conflict checks.
    """
    return (
        _norm(item.get("assignment_kind")) == "confirmed"
        and bool(_norm(item.get("assignee_name")))
    )


def _score_text_section(
    expected: list[dict], predicted: list[dict], text_key: str, threshold: float,
) -> tuple[dict, list[tuple[int, int, float]]]:
    matches, matched_gold, matched_pred = _match_items(expected, predicted, text_key, threshold)
    tp = len(matches)
    fp = len(predicted) - len(matched_pred)
    fn = len(expected) - len(matched_gold)
    return ({
        "expected": len(expected),
        "predicted": len(predicted),
        "correctly_matched": tp,
        "missed": fn,
        "invented": fp,
        "precision": _rate(tp, tp + fp),
        "recall": _rate(tp, tp + fn),
        "f1": _rate(2 * tp, 2 * tp + fp + fn),
        "matched_pairs": [
            {
                "expected_index": i,
                "predicted_index": j,
                "text_similarity": score,
                "expected_text": expected[i].get(text_key),
                "predicted_text": predicted[j].get(text_key),
            }
            for i, j, score in matches
        ],
    }, matches)


def score_case(case: dict, prediction: dict, verification: dict | None = None) -> dict:
    """Score task candidates, assignment metadata, decisions and unresolved questions."""
    gold_tasks = case.get("expected_tasks", [])
    predicted_tasks = prediction.get("action_items", [])
    task_report, task_matches = _score_text_section(gold_tasks, predicted_tasks, "title", 0.45)

    owner_correct = owner_evaluated = 0
    deadline_correct = deadline_evaluated = 0
    assignment_kind_correct = assignment_kind_evaluated = 0
    acceptance_correct = acceptance_evaluated = 0
    auto_eligibility_correct = auto_eligibility_evaluated = 0
    eligibility_tp = eligibility_fp = eligibility_fn = eligibility_tn = 0
    owner_mismatches: list[dict[str, Any]] = []
    deadline_mismatches: list[dict[str, Any]] = []
    assignment_kind_mismatches: list[dict[str, Any]] = []
    acceptance_mismatches: list[dict[str, Any]] = []
    eligibility_mismatches: list[dict[str, Any]] = []

    for gold_i, pred_i, _ in task_matches:
        gold, pred = gold_tasks[gold_i], predicted_tasks[pred_i]

        # Owner accuracy is evaluated only where the gold label names an owner. An unowned
        # candidate is evaluated through assignment_kind/eligibility instead.
        if _norm(gold.get("assignee_name")):
            owner_evaluated += 1
            owner_matches = _identity_matches(gold, pred)
            owner_correct += owner_matches
            if not owner_matches:
                owner_mismatches.append({
                    "expected_index": gold_i, "predicted_index": pred_i,
                    "expected_assignee": gold.get("assignee_name"),
                    "predicted_assignee": pred.get("assignee_name"),
                })

        if "expected_deadline_date" in gold:
            deadline_evaluated += 1
            deadline_matches = (
                _norm(gold.get("expected_deadline_date"))
                == _norm(pred.get("resolved_deadline_date"))
            )
            deadline_correct += deadline_matches
            if not deadline_matches:
                deadline_mismatches.append({
                    "expected_index": gold_i, "predicted_index": pred_i,
                    "expected_deadline_date": gold.get("expected_deadline_date"),
                    "predicted_deadline_date": pred.get("resolved_deadline_date"),
                    "predicted_deadline_text": pred.get("deadline_text"),
                })
        elif "deadline_text" in gold:
            # Backwards-compatible fallback for datasets without resolved-date labels.
            deadline_evaluated += 1
            deadline_matches = (
                _norm(gold.get("deadline_text")) == _norm(pred.get("deadline_text"))
            )
            deadline_correct += deadline_matches
            if not deadline_matches:
                deadline_mismatches.append({
                    "expected_index": gold_i, "predicted_index": pred_i,
                    "expected_deadline_text": gold.get("deadline_text"),
                    "predicted_deadline_text": pred.get("deadline_text"),
                })

        if "assignment_kind" in gold:
            assignment_kind_evaluated += 1
            kind_matches = _norm(gold.get("assignment_kind")) == _norm(pred.get("assignment_kind"))
            assignment_kind_correct += kind_matches
            if not kind_matches:
                assignment_kind_mismatches.append({
                    "expected_index": gold_i, "predicted_index": pred_i,
                    "expected_assignment_kind": gold.get("assignment_kind"),
                    "predicted_assignment_kind": pred.get("assignment_kind"),
                })

        if "accepted_by_assignee" in gold:
            acceptance_evaluated += 1
            accepted_matches = gold.get("accepted_by_assignee") is pred.get("accepted_by_assignee")
            acceptance_correct += accepted_matches
            if not accepted_matches:
                acceptance_mismatches.append({
                    "expected_index": gold_i, "predicted_index": pred_i,
                    "expected_accepted_by_assignee": gold.get("accepted_by_assignee"),
                    "predicted_accepted_by_assignee": pred.get("accepted_by_assignee"),
                })

        # This is separate from task-candidate extraction. Tentative and ownerless candidates
        # are valid extracted candidates but must not be treated as ready for automatic assignment.
        if "assignment_kind" in gold and "accepted_by_assignee" in gold:
            auto_eligibility_evaluated += 1
            expected_eligible = _is_auto_assignable(gold)
            predicted_eligible = _is_auto_assignable(pred)
            eligibility_matches = expected_eligible == predicted_eligible
            auto_eligibility_correct += eligibility_matches
            if expected_eligible and predicted_eligible:
                eligibility_tp += 1
            elif expected_eligible and not predicted_eligible:
                eligibility_fn += 1
            elif not expected_eligible and predicted_eligible:
                eligibility_fp += 1
            else:
                eligibility_tn += 1
            if not eligibility_matches:
                eligibility_mismatches.append({
                    "expected_index": gold_i, "predicted_index": pred_i,
                    "expected_eligible": expected_eligible,
                    "predicted_eligible": predicted_eligible,
                })

    # Count eligible predictions with no matched gold candidate as false positives, and
    # expected eligible candidates with no prediction as false negatives. This prevents the
    # eligibility metric from appearing perfect when an extra confirmed task was invented.
    matched_gold_indices = {gold_i for gold_i, _, _ in task_matches}
    matched_pred_indices = {pred_i for _, pred_i, _ in task_matches}
    for pred_i, pred in enumerate(predicted_tasks):
        if pred_i not in matched_pred_indices and _is_auto_assignable(pred):
            eligibility_fp += 1
            eligibility_mismatches.append({
                "expected_index": None, "predicted_index": pred_i,
                "expected_eligible": False, "predicted_eligible": True,
                "reason": "unmatched_auto_assignable_prediction",
            })
    for gold_i, gold in enumerate(gold_tasks):
        if gold_i not in matched_gold_indices and _is_auto_assignable(gold):
            eligibility_fn += 1
            eligibility_mismatches.append({
                "expected_index": gold_i, "predicted_index": None,
                "expected_eligible": True, "predicted_eligible": False,
                "reason": "missing_auto_assignable_candidate",
            })

    eligibility_total = eligibility_tp + eligibility_fp + eligibility_fn + eligibility_tn
    task_report.update({
        "assignee_accuracy": _rate(owner_correct, owner_evaluated),
        "assignee_correct": owner_correct,
        "assignee_evaluated": owner_evaluated,
        "deadline_accuracy": _rate(deadline_correct, deadline_evaluated),
        "deadline_correct": deadline_correct,
        "deadline_evaluated": deadline_evaluated,
        "assignment_kind_accuracy": _rate(assignment_kind_correct, assignment_kind_evaluated),
        "assignment_kind_correct": assignment_kind_correct,
        "assignment_kind_evaluated": assignment_kind_evaluated,
        "acceptance_accuracy": _rate(acceptance_correct, acceptance_evaluated),
        "acceptance_correct": acceptance_correct,
        "acceptance_evaluated": acceptance_evaluated,
        "automatic_assignment_eligibility_accuracy": _rate(
            eligibility_tp + eligibility_tn, eligibility_total
        ),
        "automatic_assignment_eligibility_correct": eligibility_tp + eligibility_tn,
        "automatic_assignment_eligibility_evaluated": eligibility_total,
        "automatic_assignment_eligibility_matched_accuracy": _rate(
            auto_eligibility_correct, auto_eligibility_evaluated
        ),
        "automatic_assignment_eligibility_matched_correct": auto_eligibility_correct,
        "automatic_assignment_eligibility_matched_evaluated": auto_eligibility_evaluated,
        "automatic_assignment_eligibility_true_positive": eligibility_tp,
        "automatic_assignment_eligibility_false_positive": eligibility_fp,
        "automatic_assignment_eligibility_false_negative": eligibility_fn,
        "automatic_assignment_eligibility_true_negative": eligibility_tn,
        "automatic_assignment_eligibility_precision": _rate(
            eligibility_tp, eligibility_tp + eligibility_fp
        ),
        "automatic_assignment_eligibility_recall": _rate(
            eligibility_tp, eligibility_tp + eligibility_fn
        ),
        "automatic_assignment_eligibility_f1": _rate(
            2 * eligibility_tp,
            2 * eligibility_tp + eligibility_fp + eligibility_fn,
        ),
        "expected_automatic_assignment_eligible": sum(_is_auto_assignable(x) for x in gold_tasks),
        "predicted_automatic_assignment_eligible": sum(_is_auto_assignable(x) for x in predicted_tasks),
        "owner_mismatches": owner_mismatches,
        "deadline_mismatches": deadline_mismatches,
        "assignment_kind_mismatches": assignment_kind_mismatches,
        "acceptance_mismatches": acceptance_mismatches,
        "automatic_assignment_eligibility_mismatches": eligibility_mismatches,
    })

    gold_decisions = case.get("expected_decisions", [])
    predicted_decisions = prediction.get("decisions", [])
    decision_report, decision_matches = _score_text_section(
        gold_decisions, predicted_decisions, "text", 0.42
    )
    kind_correct = kind_evaluated = 0
    for gold_i, pred_i, _ in decision_matches:
        expected_kind = _norm(gold_decisions[gold_i].get("kind"))
        predicted_kind = _norm(predicted_decisions[pred_i].get("kind"))
        if expected_kind:
            kind_evaluated += 1
            kind_correct += expected_kind == predicted_kind
    decision_kind_mismatches = []
    for gold_i, pred_i, _ in decision_matches:
        expected_kind = _norm(gold_decisions[gold_i].get("kind"))
        predicted_kind = _norm(predicted_decisions[pred_i].get("kind"))
        if expected_kind and expected_kind != predicted_kind:
            decision_kind_mismatches.append({
                "expected_index": gold_i, "predicted_index": pred_i,
                "expected_kind": gold_decisions[gold_i].get("kind"),
                "predicted_kind": predicted_decisions[pred_i].get("kind"),
                "expected_text": gold_decisions[gold_i].get("text"),
                "predicted_text": predicted_decisions[pred_i].get("text"),
            })
    decision_report.update({
        "kind_accuracy": _rate(kind_correct, kind_evaluated),
        "kind_correct": kind_correct,
        "kind_evaluated": kind_evaluated,
        "kind_mismatches": decision_kind_mismatches,
    })

    # Open questions are a distinct analysis output in MeetingAnalysis, not decision rows.
    # Score them separately so an unresolved owner/date can be captured without being forced
    # into an action item or double-counted as a decision.
    gold_questions = case.get("expected_open_questions", [])
    predicted_questions = prediction.get("unresolved_issues", [])
    question_report, _ = _score_text_section(
        gold_questions, predicted_questions, "question", 0.42
    )

    verification_results = (verification or {}).get("results", [])
    verified_count = sum(
        1 for row in verification_results
        if isinstance(row, dict) and row.get("status") == "VERIFIED"
    )
    needs_review_count = sum(
        1 for row in verification_results
        if isinstance(row, dict) and row.get("status") != "VERIFIED"
    )
    verification_by_type: dict[str, dict[str, int]] = {}
    for row in verification_results:
        if not isinstance(row, dict):
            continue
        item_type = str(row.get("item_type") or "UNKNOWN")
        section = verification_by_type.setdefault(item_type, {"checked": 0, "verified": 0, "needs_review": 0})
        section["checked"] += 1
        if row.get("status") == "VERIFIED":
            section["verified"] += 1
        else:
            section["needs_review"] += 1

    return {
        "case_id": case.get("id", "unnamed"),
        "task_candidates": task_report,
        "decisions": decision_report,
        "open_questions": question_report,
        "verification": {
            "checked": len(verification_results),
            "verified": verified_count,
            "needs_review": needs_review_count,
            "by_item_type": verification_by_type,
        },
    }


def aggregate_reports(reports: list[dict]) -> dict:
    """Micro-aggregate counts and field accuracies using raw numerators/denominators."""
    def counts(section: str):
        return {
            key: sum(row[section][key] for row in reports)
            for key in ("expected", "predicted", "correctly_matched", "missed", "invented")
        }

    def accuracy(section: str, numerator: str, denominator: str) -> float | None:
        return _rate(
            sum(row[section].get(numerator, 0) for row in reports),
            sum(row[section].get(denominator, 0) for row in reports),
        )

    def aggregate_text_section(section: str) -> dict:
        values = counts(section)
        tp, fp, fn = values["correctly_matched"], values["invented"], values["missed"]
        return {
            **values,
            "precision": _rate(tp, tp + fp),
            "recall": _rate(tp, tp + fn),
            "f1": _rate(2 * tp, 2 * tp + fp + fn),
        }

    tasks = aggregate_text_section("task_candidates")
    tasks.update({
        "assignee_accuracy": accuracy("task_candidates", "assignee_correct", "assignee_evaluated"),
        "assignee_correct": sum(r["task_candidates"].get("assignee_correct", 0) for r in reports),
        "assignee_evaluated": sum(r["task_candidates"].get("assignee_evaluated", 0) for r in reports),
        "deadline_accuracy": accuracy("task_candidates", "deadline_correct", "deadline_evaluated"),
        "deadline_correct": sum(r["task_candidates"].get("deadline_correct", 0) for r in reports),
        "deadline_evaluated": sum(r["task_candidates"].get("deadline_evaluated", 0) for r in reports),
        "assignment_kind_accuracy": accuracy("task_candidates", "assignment_kind_correct", "assignment_kind_evaluated"),
        "assignment_kind_correct": sum(r["task_candidates"].get("assignment_kind_correct", 0) for r in reports),
        "assignment_kind_evaluated": sum(r["task_candidates"].get("assignment_kind_evaluated", 0) for r in reports),
        "acceptance_accuracy": accuracy("task_candidates", "acceptance_correct", "acceptance_evaluated"),
        "acceptance_correct": sum(r["task_candidates"].get("acceptance_correct", 0) for r in reports),
        "acceptance_evaluated": sum(r["task_candidates"].get("acceptance_evaluated", 0) for r in reports),
        "automatic_assignment_eligibility_accuracy": accuracy(
            "task_candidates", "automatic_assignment_eligibility_correct",
            "automatic_assignment_eligibility_evaluated",
        ),
        "automatic_assignment_eligibility_correct": sum(
            r["task_candidates"].get("automatic_assignment_eligibility_correct", 0) for r in reports
        ),
        "automatic_assignment_eligibility_evaluated": sum(
            r["task_candidates"].get("automatic_assignment_eligibility_evaluated", 0) for r in reports
        ),
        "automatic_assignment_eligibility_matched_accuracy": accuracy(
            "task_candidates", "automatic_assignment_eligibility_matched_correct",
            "automatic_assignment_eligibility_matched_evaluated",
        ) if reports and all("automatic_assignment_eligibility_matched_correct" in r["task_candidates"] for r in reports) else None,
        "automatic_assignment_eligibility_true_positive": sum(
            r["task_candidates"].get("automatic_assignment_eligibility_true_positive", 0) for r in reports
        ),
        "automatic_assignment_eligibility_false_positive": sum(
            r["task_candidates"].get("automatic_assignment_eligibility_false_positive", 0) for r in reports
        ),
        "automatic_assignment_eligibility_false_negative": sum(
            r["task_candidates"].get("automatic_assignment_eligibility_false_negative", 0) for r in reports
        ),
        "automatic_assignment_eligibility_true_negative": sum(
            r["task_candidates"].get("automatic_assignment_eligibility_true_negative", 0) for r in reports
        ),
        "automatic_assignment_eligibility_precision": _rate(
            sum(r["task_candidates"].get("automatic_assignment_eligibility_true_positive", 0) for r in reports),
            sum(r["task_candidates"].get("automatic_assignment_eligibility_true_positive", 0) + r["task_candidates"].get("automatic_assignment_eligibility_false_positive", 0) for r in reports),
        ),
        "automatic_assignment_eligibility_recall": _rate(
            sum(r["task_candidates"].get("automatic_assignment_eligibility_true_positive", 0) for r in reports),
            sum(r["task_candidates"].get("automatic_assignment_eligibility_true_positive", 0) + r["task_candidates"].get("automatic_assignment_eligibility_false_negative", 0) for r in reports),
        ),
        "automatic_assignment_eligibility_f1": _rate(
            2 * sum(r["task_candidates"].get("automatic_assignment_eligibility_true_positive", 0) for r in reports),
            2 * sum(r["task_candidates"].get("automatic_assignment_eligibility_true_positive", 0) for r in reports)
            + sum(r["task_candidates"].get("automatic_assignment_eligibility_false_positive", 0) for r in reports)
            + sum(r["task_candidates"].get("automatic_assignment_eligibility_false_negative", 0) for r in reports),
        ),
        "expected_automatic_assignment_eligible": sum(
            r["task_candidates"].get("expected_automatic_assignment_eligible", 0) for r in reports
        ),
        "predicted_automatic_assignment_eligible": sum(
            r["task_candidates"].get("predicted_automatic_assignment_eligible", 0) for r in reports
        ),
    })

    decisions = aggregate_text_section("decisions")
    decisions.update({
        "kind_accuracy": accuracy("decisions", "kind_correct", "kind_evaluated"),
        "kind_correct": sum(r["decisions"].get("kind_correct", 0) for r in reports),
        "kind_evaluated": sum(r["decisions"].get("kind_evaluated", 0) for r in reports),
    })

    questions = aggregate_text_section("open_questions")
    all_types = sorted({
        item_type
        for report in reports
        for item_type in report["verification"].get("by_item_type", {})
    })
    verification_by_type = {
        item_type: {
            key: sum(
                report["verification"].get("by_item_type", {}).get(item_type, {}).get(key, 0)
                for report in reports
            )
            for key in ("checked", "verified", "needs_review")
        }
        for item_type in all_types
    }

    return {
        "cases": len(reports),
        "task_candidates": tasks,
        "decisions": decisions,
        "open_questions": questions,
        "verification": {
            "checked": sum(r["verification"]["checked"] for r in reports),
            "verified": sum(r["verification"]["verified"] for r in reports),
            "needs_review": sum(r["verification"]["needs_review"] for r in reports),
            "by_item_type": verification_by_type,
        },
    }
