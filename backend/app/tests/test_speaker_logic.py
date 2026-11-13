from app.services.speaker_logic import (
    Person, Turn, assign_labels, cosine, find_introduction, match_name, match_voice, resolve_speakers,
)

ROSTER = [Person("1", "Anita Rao"), Person("2", "Rahul Sharma"), Person("3", "Priya Nair")]


def test_segment_gets_speaker_with_most_overlap():
    turns = [Turn(0, 10, "A"), Turn(10, 20, "B")]
    result = assign_labels([(1, 5), (12, 18), (8, 12), (25, 30)], turns)
    assert result == [("A", 1.0), ("B", 1.0), ("A", 0.5), (None, 0.0)]


def test_low_overlap_leaves_segment_unassigned():
    assert assign_labels([(0, 10)], [Turn(0, 2, "A")])[0][0] is None


def test_name_matching_never_guesses():
    roster = ROSTER + [Person("4", "Rahul Verma")]
    assert match_name("Priya", roster).employee_id == "3"
    assert match_name("Rahul", roster) is None  # two Rahuls
    assert match_name("Rahul Verma", roster).employee_id == "4"
    assert match_name("Nobody", roster) is None


def test_introductions():
    assert find_introduction(["Hi, I'm Priya. Let's go"], ROSTER)[0].employee_id == "3"
    assert find_introduction(["Anita here, welcome."], ROSTER)[0].employee_id == "1"
    assert find_introduction(["I'm Sorry about that", "I am Done"], ROSTER) == (None, None)
    person, problem = find_introduction(["I'm Priya", "my name is Anita"], ROSTER)
    assert person is None and problem


def test_voice_match_needs_threshold_and_margin():
    profiles = {"1": [1, 0, 0], "2": [0, 1, 0]}
    assert match_voice([0.99, 0.05, 0], profiles, 0.8, 0.05)[0] == "1"
    assert match_voice([0.7, 0.7, 0], profiles, 0.8, 0.05)[0] is None  # ambiguous
    assert match_voice([0, 0, 1], profiles, 0.8, 0.05)[0] is None  # nobody close
    assert cosine([1, 0], [1, 0]) == 1.0 and cosine([], [1]) == 0.0


def test_resolution_by_introduction():
    res = resolve_speakers(
        ["s1", "s2", "s3"],
        {"s1": ["Good morning, I'm Anita."], "s2": ["Hi, I'm Rahul."], "s3": ["I'm Priya, and I'll do it"]},
        {}, ROSTER, {}, 0.8, 0.05,
    )
    assert [res[k].employee_id for k in ("s1", "s2", "s3")] == ["1", "2", "3"]
    assert all(r.method == "introduction" for r in res.values())


def test_two_speakers_cannot_be_the_same_person():
    res = resolve_speakers(["a", "b"], {"a": ["I'm Anita"], "b": ["I'm Anita"]}, {}, ROSTER, {}, 0.8, 0.05)
    assert res["a"].employee_id is None and res["b"].employee_id is None
    assert "same participant" in res["a"].reason


def test_voice_and_introduction_disagreement_is_flagged_not_guessed():
    res = resolve_speakers(
        ["a"], {"a": ["I'm Anita"]}, {"a": [0, 1, 0]}, ROSTER, {"1": [1, 0, 0], "2": [0, 1, 0]}, 0.8, 0.05
    )
    assert res["a"].employee_id is None and "different people" in res["a"].reason


def test_voice_and_introduction_agreement_boosts_confidence():
    res = resolve_speakers(
        ["a"], {"a": ["I'm Anita"]}, {"a": [1, 0, 0]}, ROSTER, {"1": [1, 0, 0], "2": [0, 1, 0]}, 0.8, 0.05
    )
    assert res["a"].employee_id == "1" and res["a"].method == "voice+introduction" and res["a"].confidence > 0.9


def test_only_participants_are_candidates():
    res = resolve_speakers(["a"], {"a": ["hello"]}, {"a": [0, 1, 0]}, [Person("1", "Anita Rao")], {"9": [0, 1, 0]}, 0.8, 0.05)
    assert res["a"].employee_id is None
