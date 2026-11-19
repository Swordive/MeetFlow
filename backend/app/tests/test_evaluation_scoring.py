from app.evaluation.scoring import aggregate_reports, score_case


def test_scores_missed_and_invented_tasks_and_metadata_accuracy():
    case = {
        "id": "one",
        "expected_tasks": [
            {"title": "Confirm hardware delivery", "assignee_name": "Rahul", "deadline_text": "Thursday"},
            {"title": "Complete testing plan", "assignee_name": "Priya", "deadline_text": "Friday"},
        ],
        "expected_decisions": [{"kind": "CONFIRMED", "text": "Testing starts after delivery."}],
    }
    prediction = {
        "action_items": [
            {"title": "Confirm hardware delivery", "assignee_name": "Rahul", "deadline_text": "Thursday"},
            {"title": "Invent unrelated task", "assignee_name": "Nobody", "deadline_text": None},
        ],
        "decisions": [{"kind": "PROPOSED", "text": "Testing starts after delivery."}],
    }
    report = score_case(case, prediction, {"results": [{"status": "VERIFIED"}]})
    tasks = report["task_candidates"]
    assert tasks["correctly_matched"] == 1
    assert tasks["missed"] == 1
    assert tasks["invented"] == 1
    assert tasks["assignee_accuracy"] == 1.0
    assert tasks["deadline_accuracy"] == 1.0
    assert report["decisions"]["kind_accuracy"] == 0.0
    assert report["verification"]["checked"] == 1
    assert report["verification"]["verified"] == 1


def test_empty_prediction_and_gold_are_safe():
    case = {"id": "empty", "expected_tasks": [], "expected_decisions": [], "expected_open_questions": []}
    report = score_case(case, {"action_items": [], "decisions": [], "unresolved_issues": []})
    assert report["task_candidates"]["precision"] is None
    assert report["task_candidates"]["recall"] is None
    assert report["decisions"]["kind_accuracy"] is None
    assert report["open_questions"]["precision"] is None


def test_aggregate_uses_micro_counts():
    cases = [
        score_case({"id": "a", "expected_tasks": [{"title": "A"}], "expected_decisions": []},
                   {"action_items": [{"title": "A"}], "decisions": []}),
        score_case({"id": "b", "expected_tasks": [{"title": "B"}], "expected_decisions": []},
                   {"action_items": [], "decisions": []}),
    ]
    aggregate = aggregate_reports(cases)
    assert aggregate["task_candidates"]["correctly_matched"] == 1
    assert aggregate["task_candidates"]["missed"] == 1
    assert aggregate["task_candidates"]["recall"] == 0.5


def test_scoring_compares_resolved_calendar_dates_when_labels_are_available():
    case = {
        "id": "date-check",
        "expected_tasks": [{
            "title": "Complete boot test", "assignee_name": "Kabir",
            "expected_deadline_date": "2026-11-19",
        }],
        "expected_decisions": [],
    }
    correct = score_case(case, {
        "action_items": [{
            "title": "Complete boot test", "assignee_name": "Kabir",
            "deadline_text": "by tomorrow", "resolved_deadline_date": "2026-11-19",
        }],
        "decisions": [],
    })
    wrong = score_case(case, {
        "action_items": [{
            "title": "Complete boot test", "assignee_name": "Kabir",
            "deadline_text": "by tomorrow", "resolved_deadline_date": "2026-11-20",
        }],
        "decisions": [],
    })
    assert correct["task_candidates"]["deadline_accuracy"] == 1.0
    assert wrong["task_candidates"]["deadline_accuracy"] == 0.0


def test_full_employee_name_and_explicit_alias_are_matched_without_substring_guessing():
    case = {
        "id": "identity",
        "expected_tasks": [{
            "title": "Check deployment logs",
            "assignee_name": "Rahul Das",
            "assignee_aliases": ["Rahul"],
        }],
        "expected_decisions": [],
    }
    canonical = score_case(case, {
        "action_items": [{"title": "Check deployment logs", "assignee_name": "Rahul Das"}],
        "decisions": [],
    })
    explicit_alias = score_case(case, {
        "action_items": [{"title": "Check deployment logs", "assignee_name": "Rahul"}],
        "decisions": [],
    })
    wrong_person = score_case(case, {
        "action_items": [{"title": "Check deployment logs", "assignee_name": "Rahul Sharma"}],
        "decisions": [],
    })
    assert canonical["task_candidates"]["assignee_accuracy"] == 1.0
    assert explicit_alias["task_candidates"]["assignee_accuracy"] == 1.0
    assert wrong_person["task_candidates"]["assignee_accuracy"] == 0.0


def test_tentative_and_ownerless_items_are_candidates_but_not_auto_assignable():
    case = {
        "id": "candidate-classes",
        "expected_tasks": [
            {"title": "Confirm supplier delivery", "assignee_name": "Rahul Das",
             "assignment_kind": "CONFIRMED", "accepted_by_assignee": True},
            {"title": "Check deployment logs", "assignee_name": "Arjun Bose",
             "assignment_kind": "TENTATIVE", "accepted_by_assignee": False},
            {"title": "Look into backup power", "assignee_name": None,
             "assignment_kind": "NO_OWNER", "accepted_by_assignee": False},
        ],
        "expected_decisions": [],
    }
    prediction = {
        "action_items": [
            {"title": "Confirm supplier delivery", "assignee_name": "Rahul Das",
             "assignment_kind": "CONFIRMED", "accepted_by_assignee": True},
            {"title": "Check deployment logs", "assignee_name": "Arjun Bose",
             "assignment_kind": "TENTATIVE", "accepted_by_assignee": False},
            {"title": "Look into backup power", "assignee_name": None,
             "assignment_kind": "NO_OWNER", "accepted_by_assignee": False},
        ],
        "decisions": [],
    }
    tasks = score_case(case, prediction)["task_candidates"]
    assert tasks["correctly_matched"] == 3
    assert tasks["assignment_kind_accuracy"] == 1.0
    assert tasks["acceptance_accuracy"] == 1.0
    assert tasks["automatic_assignment_eligibility_accuracy"] == 1.0
    assert tasks["expected_automatic_assignment_eligible"] == 1
    assert tasks["predicted_automatic_assignment_eligible"] == 1
    # Owner accuracy excludes NO_OWNER candidates; their classification is scored separately.
    assert tasks["assignee_evaluated"] == 2
    assert tasks["assignee_accuracy"] == 1.0


def test_open_questions_are_scored_separately_from_decisions_and_tasks():
    case = {
        "id": "open-question",
        "expected_tasks": [],
        "expected_decisions": [],
        "expected_open_questions": [{"question": "Who owns the backup-power investigation?"}],
    }
    prediction = {
        "action_items": [],
        "decisions": [],
        "unresolved_issues": [{"question": "Who owns the backup-power investigation?"}],
    }
    report = score_case(case, prediction)
    assert report["task_candidates"]["expected"] == 0
    assert report["decisions"]["expected"] == 0
    assert report["open_questions"]["correctly_matched"] == 1
    assert report["open_questions"]["f1"] == 1.0


def test_verification_is_broken_down_by_item_type():
    report = score_case(
        {"id": "verification", "expected_tasks": [], "expected_decisions": []},
        {"action_items": [], "decisions": []},
        {"results": [
            {"item_type": "TASK", "status": "VERIFIED"},
            {"item_type": "DECISION", "status": "NEEDS_REVIEW"},
            {"item_type": "OPEN_QUESTION", "status": "VERIFIED"},
        ]},
    )
    assert report["verification"]["by_item_type"]["TASK"] == {
        "checked": 1, "verified": 1, "needs_review": 0,
    }
    assert report["verification"]["by_item_type"]["DECISION"]["needs_review"] == 1
    aggregate = aggregate_reports([report])
    assert aggregate["verification"]["by_item_type"]["OPEN_QUESTION"]["verified"] == 1


def test_starter_dataset_labels_candidate_classes_and_open_questions_explicitly():
    import json
    from pathlib import Path

    dataset_path = Path(__file__).parents[1] / "evaluation" / "data" / "accuracy_cases.json"
    cases = {case["id"]: case for case in json.loads(dataset_path.read_text(encoding="utf-8"))}

    commitments = cases["meeting_commitments_001"]
    assert [task["assignment_kind"] for task in commitments["expected_tasks"]] == [
        "CONFIRMED", "CONFIRMED", "NO_OWNER",
    ]
    assert commitments["expected_tasks"][0]["assignee_name"] == "Rahul Das"
    assert commitments["expected_tasks"][0]["assignee_aliases"] == ["Rahul"]
    assert len(commitments["expected_open_questions"]) == 1

    ambiguous = cases["ambiguous_commitments_002"]
    assert len(ambiguous["expected_tasks"]) == 1
    assert ambiguous["expected_tasks"][0]["assignment_kind"] == "TENTATIVE"
    assert ambiguous["expected_tasks"][0]["accepted_by_assignee"] is False
    assert len(ambiguous["expected_open_questions"]) == 1


def test_aggregate_decision_f1_is_recomputed_from_micro_counts():
    reports = [
        score_case(
            {"id": "a", "expected_tasks": [], "expected_decisions": [
                {"kind": "CONFIRMED", "text": "Decision one"},
                {"kind": "DISAGREEMENT", "text": "Decision two"},
                {"kind": "SUGGESTION", "text": "Decision three"},
            ]},
            {"action_items": [], "decisions": [
                {"kind": "CONFIRMED", "text": "Decision one"},
                {"kind": "DISAGREEMENT", "text": "Decision two"},
            ]},
        ),
        score_case(
            {"id": "b", "expected_tasks": [], "expected_decisions": [
                {"kind": "PROPOSED", "text": "Decision four"},
                {"kind": "UNRESOLVED", "text": "Decision five"},
            ]},
            {"action_items": [], "decisions": [
                {"kind": "PROPOSED", "text": "Decision four"},
                {"kind": "UNRESOLVED", "text": "Decision five"},
            ]},
        ),
        score_case(
            {"id": "c", "expected_tasks": [], "expected_decisions": [
                {"kind": "CONFIRMED", "text": "Decision six"},
            ]},
            {"action_items": [], "decisions": [
                {"kind": "CONFIRMED", "text": "Decision six"},
            ]},
        ),
    ]
    aggregate = aggregate_reports(reports)["decisions"]
    assert aggregate["expected"] == 6
    assert aggregate["predicted"] == 5
    assert aggregate["correctly_matched"] == 5
    assert aggregate["missed"] == 1
    assert aggregate["invented"] == 0
    assert aggregate["precision"] == 1.0
    assert aggregate["recall"] == 0.8333
    assert aggregate["f1"] == 0.9091


def test_unmatched_auto_assignable_candidate_counts_as_eligibility_false_positive():
    case = {
        "id": "eligibility-extra",
        "expected_tasks": [{
            "title": "Confirm hardware delivery", "assignee_name": "Rahul Das",
            "assignment_kind": "CONFIRMED", "accepted_by_assignee": True,
        }],
        "expected_decisions": [],
    }
    prediction = {
        "action_items": [
            {"title": "Confirm hardware delivery", "assignee_name": "Rahul Das",
             "assignment_kind": "CONFIRMED", "accepted_by_assignee": True},
            {"title": "Invent an unrelated confirmed task", "assignee_name": "Priya Sen",
             "assignment_kind": "CONFIRMED", "accepted_by_assignee": True},
        ],
        "decisions": [],
    }
    tasks = score_case(case, prediction)["task_candidates"]
    assert tasks["automatic_assignment_eligibility_true_positive"] == 1
    assert tasks["automatic_assignment_eligibility_false_positive"] == 1
    assert tasks["automatic_assignment_eligibility_precision"] == 0.5
    assert tasks["automatic_assignment_eligibility_recall"] == 1.0
    assert tasks["automatic_assignment_eligibility_f1"] == 0.6667


def test_hinglish_dataset_includes_explicit_followup_results_commitment():
    import json
    from pathlib import Path

    dataset_path = Path(__file__).parents[1] / "evaluation" / "data" / "accuracy_cases.json"
    cases = {case["id"]: case for case in json.loads(dataset_path.read_text(encoding="utf-8"))}
    hinglish = cases["hinglish_vocabulary_003"]
    results_task = next(task for task in hinglish["expected_tasks"] if task["title"] == "Share boot test results")
    assert results_task["assignee_name"] == "Kabir Mehta"
    assert results_task["expected_deadline_date"] == "2026-11-19"
    assert results_task["assignment_kind"] == "CONFIRMED"
    assert results_task["accepted_by_assignee"] is True
