"""Mixes the separately captured microphones of a room into the single recording of the meeting (stdlib only)."""
import subprocess
from pathlib import Path

from app.services.room_logic import build_mix_command


class MixError(Exception):
    pass


def mix_recordings(inputs: list[tuple[Path, float]], output: Path, timeout: int = 3600) -> None:
    """Writes `output` (16 kHz mono WAV). Retries without the loudness option for an ffmpeg that does not know it."""
    output.parent.mkdir(parents=True, exist_ok=True)
    stderr = ""
    for normalize_off in (True, False):
        try:
            proc = subprocess.run(build_mix_command([(str(p), o) for p, o in inputs], str(output), normalize_off=normalize_off),
                                  capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            output.unlink(missing_ok=True)
            raise MixError("Timed out while combining the recordings.") from None
        stderr = proc.stderr or ""
        if proc.returncode == 0 and output.exists() and output.stat().st_size > 1000:
            return
        if not (normalize_off and "normalize" in stderr.lower()):
            break
    output.unlink(missing_ok=True)
    raise MixError(f"The recordings could not be combined: {stderr.strip()[:300]}")
