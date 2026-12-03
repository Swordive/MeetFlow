from types import SimpleNamespace as Seg

from app.services.track_logic import (
    Candidate, alignment_warnings, merge_track_segments, next_label, parse_participant_name, resolve_owner,
)

PEOPLE = [Candidate("1", "Rahul Verma"), Candidate("2", "Rahul Mehta"), Candidate("3", "Priya Nair"), Candidate("4", "Anita Rao")]


def test_names_are_read_from_typical_file_names():
    assert parse_participant_name("audioPriya Nair12345678901.m4a") == "Priya Nair"
    assert parse_participant_name("Anita_Rao.wav") == "Anita Rao"
    assert parse_participant_name("Rahul Verma (1).mp3") == "Rahul Verma"
    assert parse_participant_name("folder/Priya-Nair-20261121.m4a") == "Priya Nair"
    assert parse_participant_name("12345.m4a") is None and parse_participant_name("") is None
    assert parse_participant_name("Audrey Lane.wav") == "Audrey Lane"  # "Aud..." is not the "audio" prefix


def test_owner_matching_never_guesses():
    assert resolve_owner("Priya Nair", PEOPLE)[1] == "MATCHED"
    assert resolve_owner("priya", PEOPLE)[0].id == "3"          # a unique first name is fine
    assert resolve_owner("Rahul", PEOPLE) == (None, "AMBIGUOUS")  # two Rahuls: do not pick
    assert resolve_owner("Rahul Verma", PEOPLE)[0].id == "1"
    assert resolve_owner("Vikram", PEOPLE) == (None, "UNMATCHED")
    assert resolve_owner(None, PEOPLE) == (None, "UNMATCHED")
    assert resolve_owner("Rahul Sharma", PEOPLE) == (None, "UNMATCHED")  # a different Rahul is not a match


def test_labels_continue_after_the_highest_used():
    assert next_label([]) == "speaker_01"
    assert next_label(["speaker_01", "speaker_03"]) == "speaker_04"
    assert next_label(["guest"]) == "speaker_01"


def test_tracks_merge_on_the_meeting_clock_in_order():
    a = [Seg(start=0.0, end=3.0, text="Hello everyone", confidence=0.9, language="en"), Seg(start=10.0, end=12.0, text="  ", confidence=None, language=None)]
    b = [Seg(start=0.0, end=2.0, text="Hi", confidence=0.8, language="en"), Seg(start=5.0, end=6.0, text="Sure", confidence=0.8, language="en")]
    merged = merge_track_segments([(0.0, a), (4.0, b)])
    assert [(m.track_index, m.start, m.text) for m in merged] == [(0, 0.0, "Hello everyone"), (1, 4.0, "Hi"), (1, 9.0, "Sure")]
    tie = merge_track_segments([(0.0, [Seg(start=1.0, end=2.0, text="x", confidence=None, language=None)]),
                                (0.0, [Seg(start=1.0, end=2.0, text="y", confidence=None, language=None)])])
    assert [m.track_index for m in tie] == [0, 1]


def test_alignment_warnings_point_at_the_odd_track_out():
    assert alignment_warnings({"A": 600, "B": 598}, 600) == []
    assert "B" in alignment_warnings({"A": 600, "B": 200}, 600)[0]
    assert alignment_warnings({"A": 600, "B": 580}, None) == []
    assert "B" in alignment_warnings({"A": 600, "B": 100}, None)[0]
    assert alignment_warnings({"A": 600}, None) == []
