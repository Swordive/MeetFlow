from app.services.employee_matching_logic import DirectoryEmployee as E, MatchContext, match_assignee, normalise_name

DIRECTORY = [
    E("rahul-s", "Rahul Sharma", "eng"), E("rahul-v", "Rahul Verma", "ops"),
    E("priya", "Priya Nair", "eng"), E("anita", "Anita Rao", "eng"), E("zoe", "Zoë Müller", "eng"),
]


def ctx(**kw):
    return MatchContext(**kw)


def test_normalisation_handles_accents_titles_and_punctuation():
    assert normalise_name("Dr. Zoë  Müller") == "zoe muller"
    assert match_assignee("zoe muller", DIRECTORY, ctx(participant_ids={"zoe"})).employee_id == "zoe"


def test_unique_first_name_on_participant_list():
    r = match_assignee("Priya", DIRECTORY, ctx(participant_ids={"priya", "anita"}))
    assert r.status == "MATCHED" and r.employee_id == "priya" and r.confidence >= 0.9 and r.reason is None


def test_duplicate_first_names_are_never_picked_arbitrarily():
    r = match_assignee("Rahul", DIRECTORY, ctx(participant_ids={"rahul-s", "rahul-v"}))
    assert r.status == "AMBIGUOUS" and set(r.candidate_ids) == {"rahul-s", "rahul-v"}


def test_duplicate_names_resolved_by_participant_list_speaker_project_or_department():
    assert match_assignee("Rahul", DIRECTORY, ctx(participant_ids={"rahul-v", "anita"})).employee_id == "rahul-v"
    r = match_assignee("Rahul", DIRECTORY, ctx(participant_ids={"rahul-s", "rahul-v"}, evidence_speaker_ids={"rahul-s"}))
    assert r.employee_id == "rahul-s" and "speaker" in r.method
    r = match_assignee("Rahul", DIRECTORY, ctx(participant_ids={"rahul-s", "rahul-v"}, project_member_ids={"rahul-v"}))
    assert r.employee_id == "rahul-v" and r.confidence == 0.85
    r = match_assignee("Rahul", DIRECTORY, ctx(participant_ids={"rahul-s", "rahul-v"}, department_id="ops"))
    assert r.employee_id == "rahul-v" and r.confidence == 0.8


def test_full_name_resolves_duplicates_directly():
    r = match_assignee("Rahul Verma", DIRECTORY, ctx(participant_ids={"rahul-v"}))
    assert r.employee_id == "rahul-v" and r.confidence >= 0.99
    assert match_assignee("Rahul S.", DIRECTORY, ctx(participant_ids={"rahul-s"})).employee_id == "rahul-s"


def test_person_outside_the_participant_list_gets_low_confidence():
    r = match_assignee("Priya", DIRECTORY, ctx(participant_ids={"anita"}))
    assert r.status == "MATCHED" and r.confidence <= 0.65 and "participant list" in r.reason


def test_no_participant_list_caps_confidence():
    r = match_assignee("Priya", DIRECTORY, ctx())
    assert r.status == "MATCHED" and r.confidence <= 0.75


def test_unknown_and_empty_names():
    assert match_assignee("Bob", DIRECTORY, ctx()).status == "NOT_FOUND"
    assert match_assignee("", DIRECTORY, ctx()).status == "NOT_FOUND"
    assert match_assignee("Dr.", DIRECTORY, ctx()).status == "NOT_FOUND"


def test_speaking_in_the_discussion_raises_confidence_slightly():
    base = match_assignee("Priya", DIRECTORY, ctx(participant_ids={"priya"}))
    boosted = match_assignee("Priya", DIRECTORY, ctx(participant_ids={"priya"}, evidence_speaker_ids={"priya"}))
    assert boosted.confidence > base.confidence


def test_assigned_by_is_never_inferred_when_not_explicitly_claimed():
    from app.services.analysis_stages import _verified_assigned_by_employee_id

    result = _verified_assigned_by_employee_id(
        None,
        {"fields": {"assigned_by": {"status": "NOT_CLAIMED"}}},
        DIRECTORY,
        {"participant_ids": {"anita"}},
    )
    assert result is None


def test_assigned_by_is_resolved_only_when_explicitly_verified():
    from app.services.analysis_stages import _verified_assigned_by_employee_id

    result = _verified_assigned_by_employee_id(
        "Anita Rao",
        {"fields": {"assigned_by": {"status": "VERIFIED"}}},
        DIRECTORY,
        {"participant_ids": {"anita"}},
    )
    assert result == "anita"

    unsupported = _verified_assigned_by_employee_id(
        "Anita Rao",
        {"fields": {"assigned_by": {"status": "NEEDS_REVIEW"}}},
        DIRECTORY,
        {"participant_ids": {"anita"}},
    )
    assert unsupported is None
