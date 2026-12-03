"""Make a few distinct audio files named after people, for testing per-person track upload without real recordings.

    docker compose exec api python scripts/make_test_tracks.py /tmp/tracks
    docker compose cp api:/tmp/tracks ./tracks

Each file is a short quiet tone (a different pitch each), so the files differ and are accepted as separate tracks.
With WHISPER_PROVIDER=mock the transcript is canned whatever the audio; with real Whisper, use real recordings instead.
"""
import math
import struct
import sys
import wave
from pathlib import Path

PEOPLE = [("Anita Rao", 330), ("Rahul Verma", 440), ("Priya Nair", 550), ("Vikram Shah", 660)]
SECONDS, RATE = 8, 16000


def make(path: Path, hz: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(1500 * math.sin(2 * math.pi * hz * i / RATE))) for i in range(SECONDS * RATE)))


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "tracks")
    out.mkdir(parents=True, exist_ok=True)
    for name, hz in PEOPLE:
        make(out / f"audio{name}12345678901.wav", hz)  # named the way Zoom names per-participant files
        print("wrote", out / f"audio{name}12345678901.wav")
