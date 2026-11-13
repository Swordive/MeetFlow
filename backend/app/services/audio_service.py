"""ffprobe / ffmpeg wrappers. Blocking: call from worker threads or via asyncio.to_thread."""
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path


class AudioError(Exception):
    """The audio is unusable (corrupt, empty, no audio stream, too long). Not retryable."""


@dataclass
class AudioInfo:
    duration: float | None
    sample_rate: int | None
    channels: int | None
    codec: str | None


def parse_probe_output(data: dict) -> AudioInfo:
    """Pure function over ffprobe's JSON so it can be tested without ffmpeg."""
    streams = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise AudioError("The file contains no audio stream.")
    s = streams[0]

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    duration = _num(data.get("format", {}).get("duration")) or _num(s.get("duration"))
    rate = _num(s.get("sample_rate"))
    return AudioInfo(
        duration=duration,
        sample_rate=int(rate) if rate else None,
        channels=int(s["channels"]) if s.get("channels") else None,
        codec=s.get("codec_name"),
    )


def probe(path: Path) -> AudioInfo:
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=120,
        )
    except subprocess.TimeoutExpired:
        raise AudioError("Timed out while inspecting the audio file.") from None
    except FileNotFoundError:
        raise RuntimeError("ffprobe is not installed in this environment.") from None
    if proc.returncode != 0:
        raise AudioError("The file is corrupted or is not valid audio.")
    return parse_probe_output(json.loads(proc.stdout or "{}"))


def to_wav_16k_mono(src: Path, dst: Path, timeout: int = 3600) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise AudioError("Timed out while converting the audio.") from None
    if proc.returncode != 0 or not dst.exists() or dst.stat().st_size < 1000:
        dst.unlink(missing_ok=True)
        raise AudioError("The audio could not be decoded (it may be corrupted or truncated).")


def split_wav(src: Path, out_dir: Path, chunk_seconds: int = 600) -> list[tuple[Path, float]]:
    """Cuts a WAV into fixed-length pieces. Returns (path, offset_seconds) pairs."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = out_dir / "chunk_%04d.wav"
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-f", "segment", "-segment_time", str(chunk_seconds),
         "-c", "copy", str(pattern)],
        capture_output=True, text=True, timeout=1800,
    )
    if proc.returncode != 0:
        raise AudioError("Could not split the audio for transcription.")
    files = sorted(out_dir.glob("chunk_*.wav"))
    return [(f, i * float(chunk_seconds)) for i, f in enumerate(files)]
