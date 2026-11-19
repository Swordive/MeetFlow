from app.services.deadline_logic import DeadlineResult
from app.services.employee_matching_logic import MatchResult
from app.services.task_validation_logic import (
    HIGH, LOW, MEDIUM, ActionInput, Thresholds, already_covered, classify, resolve_duplicates_and_conflicts, similar_titles,
)

T = Thresholds()
OK_DEADLINE = DeadlineResult(None, "Thursday", False)
MATCH = MatchResult("MATCHED", "rahul", 0.97, "participant list", None, ["rahul"])


def action(i=0, title="Confirm hardware delivery", assignee="Rahul", kind="CONFIRMED", accepted=True, conf=0.97):
    return ActionInput(i, title, assignee, kind, accepted, conf)


def test_clear_verified_assignment_is_high_confidence():
    v = classify(action(), MATCH, OK_DEADLINE, True, T)
    assert v.band == HIGH and v.flags == [] and v.score > 0.9


def test_unaccepted_but_explicit_assignment_can_still_be_high():
    assert classify(action(accepted=False), MATCH, OK_DEADLINE, False, T).band == HIGH


def test_no_owner_and_hypothetical_never_become_tasks():
    assert classify(action(kind="NO_OWNER", assignee=None), None, OK_DEADLINE, False, T).band == LOW
    assert classify(action(kind="HYPOTHETICAL"), MATCH, OK_DEADLINE, True, T).band == LOW
    assert classify(action(kind="CONFIRMED", assignee="  "), MATCH, OK_DEADLINE, True, T).band == LOW


def test_tentative_assignment_is_flagged_not_assigned():
    v = classify(action(kind="TENTATIVE"), MATCH, OK_DEADLINE, False, T)
    assert v.band == MEDIUM and "tentative" in v.clarification_reason


def test_unresolved_or_ambiguous_assignee_needs_clarification():
    amb = MatchResult("AMBIGUOUS", reason="2 employees match 'Rahul'", candidate_ids=["a", "b"])
    v = classify(action(), amb, OK_DEADLINE, False, T)
    assert v.band == MEDIUM and "assignee unresolved" in v.clarification_reason
    assert classify(action(conf=0.4), amb, OK_DEADLINE, False, T).band == LOW
    assert classify(action(), None, OK_DEADLINE, False, T).band == MEDIUM


def test_ambiguous_deadline_blocks_automatic_assignment():
    v = classify(action(), MATCH, DeadlineResult(None, "next Friday", True, "could mean this week's or next"), True, T)
    assert v.band == MEDIUM and "deadline unclear" in v.clarification_reason


def test_low_model_confidence_or_weak_identity_downgrades():
    assert classify(action(conf=0.7), MATCH, OK_DEADLINE, True, T).band == MEDIUM
    weak = MatchResult("MATCHED", "rahul", 0.65, "first name", "Rahul is not on the participant list", ["rahul"])
    v = classify(action(), weak, OK_DEADLINE, True, T)
    assert v.band == MEDIUM and "participant list" in v.clarification_reason
    assert classify(action(conf=0.5), MATCH, OK_DEADLINE, True, T).band == LOW


def test_thresholds_are_configurable():
    strict = Thresholds(high=0.99, medium=0.90)
    assert classify(action(), MATCH, OK_DEADLINE, True, strict).band == MEDIUM
    lenient = Thresholds(high=0.5, medium=0.3)
    assert classify(action(conf=0.7), MATCH, OK_DEADLINE, True, lenient).band == HIGH


def test_similar_titles():
    assert similar_titles("Confirm hardware delivery", "Confirm the hardware delivery")
    assert not similar_titles("Confirm hardware delivery", "Complete testing plan")


def test_duplicates_are_merged_keeping_the_stronger_item():
    a = classify(action(0, conf=0.9), MATCH, OK_DEADLINE, True, T)
    b = classify(action(1, title="Confirm the hardware delivery", conf=0.97), MATCH, OK_DEADLINE, True, T)
    kept = resolve_duplicates_and_conflicts([a, b])
    assert [k.action.index for k in kept] == [1] and a.duplicate_of == 1


def test_conflicting_deadlines_flag_both_and_demote_high():
    a = classify(action(0), MATCH, DeadlineResult(None, "Thursday", False), True, T)
    b = classify(action(1, title="Confirm hardware delivery"), MATCH, DeadlineResult(None, "Friday", False), True, T)
    kept = resolve_duplicates_and_conflicts([a, b])
    assert len(kept) == 2 and all(k.band == MEDIUM and "conflicting" in k.clarification_reason for k in kept)


def test_conflicting_assignees_flag_both():
    other = MatchResult("MATCHED", "priya", 0.97, "participant list", None, ["priya"])
    a = classify(action(0), MATCH, OK_DEADLINE, True, T)
    b = classify(action(1, assignee="Priya"), other, OK_DEADLINE, True, T)
    kept = resolve_duplicates_and_conflicts([a, b])
    assert all(k.band == MEDIUM and "assignees" in k.clarification_reason for k in kept)


def test_different_tasks_are_left_alone():
    a = classify(action(0), MATCH, OK_DEADLINE, True, T)
    b = classify(action(1, title="Complete testing plan", assignee="Priya"),
                 MatchResult("MATCHED", "priya", 0.97, "x", None, ["priya"]), OK_DEADLINE, True, T)
    kept = resolve_duplicates_and_conflicts([a, b])
    assert len(kept) == 2 and all(k.band == HIGH and not k.flags for k in kept)


def test_pending_item_is_skipped_when_an_open_question_already_covers_the_same_line():
    assert already_covered(["seg-6"], {"seg-6", "seg-9"})
    assert already_covered(["seg-1", "seg-6"], {"seg-6"})
    assert not already_covered(["seg-2"], {"seg-6"})
    assert not already_covered([], {"seg-6"})


def test_low_asr_confidence_downgrades_and_flags_task():
    low_asr = ActionInput(0, "Confirm hardware delivery", "Rahul", "CONFIRMED", True, 0.97, 0.45)
    v = classify(low_asr, MATCH, OK_DEADLINE, True, T)
    assert v.band == MEDIUM
    assert any("speech recognition confidence is low" in flag for flag in v.flags)


def test_high_asr_confidence_preserves_clear_high_confidence_task():
    high_asr = ActionInput(0, "Confirm hardware delivery", "Rahul", "CONFIRMED", True, 0.97, 0.95)
    assert classify(high_asr, MATCH, OK_DEADLINE, True, T).band == HIGH


def test_missing_asr_confidence_does_not_penalize_legacy_or_imported_transcripts():
    no_asr = ActionInput(0, "Confirm hardware delivery", "Rahul", "CONFIRMED", True, 0.97, None)
    assert classify(no_asr, MATCH, OK_DEADLINE, True, T).band == HIGH
