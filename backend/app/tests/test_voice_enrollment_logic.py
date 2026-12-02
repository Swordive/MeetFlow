from app.services.speaker_logic import Turn
from app.services.voice_enrollment_logic import dominant_speaker, status_key


def test_dominant_speaker_picks_most_speech():
    turns = [Turn(0, 5, "speaker_01"), Turn(5, 6, "speaker_02"), Turn(6, 14, "speaker_01")]
    label, seconds = dominant_speaker(turns)
    assert label == "speaker_01"
    assert seconds == 13.0


def test_dominant_speaker_without_turns():
    assert dominant_speaker([]) == (None, 0.0)


def test_status_key_is_per_employee():
    assert status_key("abc") == "voice_enroll:abc"
