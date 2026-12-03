import math
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

import pytest

from app.services.room_logic import build_mix_command
from app.services.room_mix import MixError, mix_recordings


def test_single_recording_is_just_converted():
    cmd = build_mix_command([("/r/a.ogg", 0.0)], "/out.wav")
    assert "-filter_complex" not in cmd and cmd[-1] == "/out.wav" and "16000" in cmd


def test_several_recordings_are_delayed_onto_one_timeline_and_summed():
    cmd = build_mix_command([("/r/a.ogg", 0.0), ("/r/b.ogg", 12.5), ("/r/c.ogg", 30.0)], "/out.wav")
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "[1:a]aformat=channel_layouts=mono,aresample=16000,adelay=12500[a1]" in graph
    assert "[0:a]aformat=channel_layouts=mono,aresample=16000[a0]" in graph  # the first starts at once: no delay
    assert "[a0][a1][a2]amix=inputs=3:duration=longest:normalize=0,alimiter=limit=0.95[out]" in graph
    assert "normalize" not in build_mix_command([("/a", 0), ("/b", 1)], "/o", normalize_off=False)[cmd.index("-filter_complex") + 1]


def _tone(path: Path, hz: int, seconds: float) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * hz * i / 16000))) for i in range(int(seconds * 16000))))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_real_ffmpeg_mixes_two_voices_into_one_recording_of_the_right_length():
    folder = Path(tempfile.mkdtemp())
    _tone(folder / "a.wav", 300, 4)
    _tone(folder / "b.wav", 500, 3)
    out = folder / "meeting.wav"
    mix_recordings([(folder / "a.wav", 0.0), (folder / "b.wav", 5.0)], out)
    with wave.open(str(out), "rb") as w:
        assert w.getnchannels() == 1 and w.getframerate() == 16000
        seconds = w.getnframes() / w.getframerate()
    assert 7.8 < seconds < 8.3  # b starts at 5 s and lasts 3 s


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_broken_input_is_a_clear_error_and_leaves_no_file():
    folder = Path(tempfile.mkdtemp())
    (folder / "bad.ogg").write_bytes(b"not audio at all" * 100)
    _tone(folder / "ok.wav", 300, 2)
    with pytest.raises(MixError):
        mix_recordings([(folder / "bad.ogg", 0.0), (folder / "ok.wav", 0.0)], folder / "out.wav")
    assert not (folder / "out.wav").exists()
