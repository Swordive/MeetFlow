"""Upload validation. Stdlib only, so it can be tested without the rest of the app."""
import os
import re

# container family detected from the first bytes of the file
_EXT_TO_CONTAINERS = {
    "mp3": {"mpeg"}, "aac": {"mpeg", "mp4"}, "wav": {"wav"}, "m4a": {"mp4"}, "mp4": {"mp4"},
    "ogg": {"ogg"}, "flac": {"flac"}, "webm": {"matroska"},
}


def get_extension(filename: str) -> str:
    return os.path.splitext(filename)[1].lstrip(".").lower()


def safe_filename(name: str) -> str:
    base = os.path.basename(name.replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()
    return (base or "recording")[:200]


def sniff_container(head: bytes) -> str | None:
    """Identify the audio container from magic bytes (never trust the extension or Content-Type)."""
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "mpeg"
    if head[4:8] == b"ftyp":
        return "mp4"
    if head[:4] == b"OggS":
        return "ogg"
    if head[:4] == b"fLaC":
        return "flac"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "matroska"
    return None


def validate_audio_upload(filename: str, head: bytes, allowed_extensions: set[str]) -> str:
    """Returns the normalised extension, or raises ValueError with a user-facing message."""
    ext = get_extension(filename)
    if ext not in allowed_extensions:
        raise ValueError(f"File type .{ext or '?'} is not allowed. Allowed: {', '.join(sorted(allowed_extensions))}.")
    container = sniff_container(head)
    if container is None:
        raise ValueError("File content is not a recognised audio format.")
    if container not in _EXT_TO_CONTAINERS.get(ext, set()):
        raise ValueError(f"File content ({container}) does not match its .{ext} extension.")
    return ext


def extension_for_mime(mime: str) -> str | None:
    return {
        "audio/webm": "webm", "audio/ogg": "ogg", "audio/wav": "wav", "audio/x-wav": "wav",
        "audio/wave": "wav", "audio/mp4": "m4a", "audio/mpeg": "mp3",
    }.get(mime.split(";")[0].strip().lower())
