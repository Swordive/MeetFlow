"""Pure rules for voice-sample enrolment. No database, no ML, no third-party imports."""
from app.services.speaker_logic import Turn

MIN_SPEECH_SECONDS = 8.0      # less speech than this gives an unreliable voice vector
MAX_SAMPLE_SECONDS = 300.0    # a sample is a short clip, not a meeting
MAX_SAMPLE_BYTES = 50 * 1024 * 1024
STATUS_TTL_SECONDS = 3600


def status_key(employee_id: str) -> str:
    return f"voice_enroll:{employee_id}"


def dominant_speaker(turns: list[Turn]) -> tuple[str | None, float]:
    """The label with the most speech, and how many seconds of it there are. (None, 0.0) when there are no turns."""
    totals: dict[str, float] = {}
    for t in turns:
        totals[t.label] = totals.get(t.label, 0.0) + max(t.end - t.start, 0.0)
    if not totals:
        return None, 0.0
    label, seconds = max(totals.items(), key=lambda kv: kv[1])
    return label, seconds
