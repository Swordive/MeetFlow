import json
import logging
import math
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from app.config import Settings

log = logging.getLogger(__name__)


class TranscriptionError(Exception):
    """Permanent failure (bad audio, no speech, rejected request)."""


class TransientProviderError(Exception):
    """Temporary failure (network, rate limit, 5xx). Safe to retry."""


@dataclass
class RawSegment:
    start: float
    end: float
    text: str
    confidence: float | None
    language: str | None


class Transcriber(Protocol):
    max_file_bytes: int | None  # None = no limit; otherwise the caller chunks the audio

    def transcribe(self, wav_path: Path, language: str | None, initial_prompt: str | None = None) -> list[RawSegment]: ...


def build_speech_prompt(company_vocabulary: list[str] | None = None) -> str:
    """Prompt ASR to preserve Hindi-English code-switching and organisation terminology."""
    base = "Hindi-English mixed speech. Preserve both languages, names, acronyms and technical terms; do not translate."
    terms = [" ".join(str(term).split()) for term in (company_vocabulary or []) if str(term).strip()]
    suffix = " Company terms: " + ", ".join(terms[:35]) if terms else ""
    return (base + suffix)[:900]


def _confidence_from_logprob(avg_logprob: float | None) -> float | None:
    if avg_logprob is None:
        return None
    return max(0.0, min(1.0, math.exp(avg_logprob)))


class MockTranscriber:
    """Canned meeting for development and tests. It ignores the audio entirely."""

    max_file_bytes = None
    SCRIPT = [
        (0.0, 6.0, "Good morning everyone, I'm Anita, let's start with the project status."),
        (6.5, 12.0, "Hi, I'm Rahul. The hardware delivery is still pending from the supplier."),
        (12.5, 18.0, "Okay. Rahul, please contact the supplier and confirm the hardware delivery by Thursday."),
        (18.5, 21.0, "Sure, I will handle that."),
        (21.5, 27.0, "Priya, can you complete the testing plan by Friday?"),
        (27.5, 31.0, "Yes, I'm Priya, and I'll have it ready by Friday."),
        (31.5, 36.0, "Someone should also look into the backup power options."),
        (36.5, 41.0, "I think we should delay testing until the hardware arrives."),
        (41.5, 46.0, "I disagree, we can start the software tests earlier."),
        (46.5, 52.0, "Fine, let's decide: testing begins after hardware delivery."),
    ]

    def transcribe(self, wav_path: Path, language: str | None, initial_prompt: str | None = None) -> list[RawSegment]:
        log.warning("MOCK transcription in use: the output is a canned script, not your audio.")
        return [RawSegment(s, e, t, 0.95, "en") for s, e, t in self.SCRIPT]

    def transcribe_track(self, index: int, count: int) -> list[RawSegment]:
        """Development only: with several tracks, track k gets every count-th line of the canned script so the
        merged transcript looks like several people talking."""
        log.warning("MOCK transcription in use for track %d of %d: the output is part of a canned script.", index + 1, count)
        return [RawSegment(s, e, t, 0.95, "en") for i, (s, e, t) in enumerate(self.SCRIPT) if i % max(count, 1) == index]


class FasterWhisperTranscriber:
    """Local Whisper via faster-whisper. Needs the ML image (INSTALL_ML=true)."""

    max_file_bytes = None
    _model = None

    def __init__(self, settings: Settings):
        self.settings = settings

    def _load(self):
        if FasterWhisperTranscriber._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                raise RuntimeError(
                    "faster-whisper is not installed. Rebuild with INSTALL_ML=true (see README)."
                ) from None
            s = self.settings
            if s.whisper_device == "cuda":
                from app.integrations.cuda_libs import preload_cuda_libs

                preload_cuda_libs()
            try:
                FasterWhisperTranscriber._model = WhisperModel(
                    s.whisper_model, device=s.whisper_device, compute_type=s.whisper_compute_type
                )
            except Exception as exc:
                if s.whisper_device != "cuda":
                    raise
                raise RuntimeError(
                    f"Could not start Whisper on the GPU ({exc}). Check that `docker compose exec worker nvidia-smi` shows the GPU, "
                    "that the worker was started with the GPU override, and try WHISPER_COMPUTE_TYPE=int8_float16 or a smaller "
                    "WHISPER_MODEL; WHISPER_DEVICE=cpu always works."
                ) from exc
        return FasterWhisperTranscriber._model

    def transcribe(self, wav_path: Path, language: str | None, initial_prompt: str | None = None) -> list[RawSegment]:
        model = self._load()
        segments, info = model.transcribe(str(wav_path), language=language or None, vad_filter=True,
                                          initial_prompt=initial_prompt or None)
        out = []
        for seg in segments:  # generator: decoding happens here
            text = seg.text.strip()
            if text:
                out.append(RawSegment(float(seg.start), float(seg.end), text,
                                      _confidence_from_logprob(seg.avg_logprob), info.language))
        return out


class OpenAITranscriber:
    """OpenAI-compatible /audio/transcriptions endpoint (hosted Whisper)."""

    max_file_bytes = 24 * 1024 * 1024  # the API rejects larger uploads; the caller chunks

    def __init__(self, settings: Settings):
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required for WHISPER_PROVIDER=openai.")
        self.settings = settings
        self.url = (settings.openai_base_url.rstrip("/") or "https://api.openai.com/v1") + "/audio/transcriptions"

    def transcribe(self, wav_path: Path, language: str | None, initial_prompt: str | None = None) -> list[RawSegment]:
        data = {"model": self.settings.openai_transcription_model, "response_format": "verbose_json"}
        if language:
            data["language"] = language
        if initial_prompt:
            data["prompt"] = initial_prompt[:900]
        try:
            with open(wav_path, "rb") as fh, httpx.Client(timeout=httpx.Timeout(600.0)) as client:
                resp = client.post(
                    self.url, data=data, files={"file": (wav_path.name, fh, "audio/wav")},
                    headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
                )
        except httpx.HTTPError as exc:
            raise TransientProviderError(f"Transcription request failed: {exc.__class__.__name__}") from None
        if resp.status_code == 429 or resp.status_code >= 500:
            raise TransientProviderError(f"Transcription service returned {resp.status_code}")
        if resp.status_code >= 400:
            raise TranscriptionError(f"Transcription service rejected the request ({resp.status_code}).")
        body = resp.json()
        lang = body.get("language")
        return [
            RawSegment(float(s["start"]), float(s["end"]), s["text"].strip(),
                       _confidence_from_logprob(s.get("avg_logprob")), lang)
            for s in body.get("segments", []) if s.get("text", "").strip()
        ]


class GeminiTranscriber:
    """Transcription with a Google AI Studio key: upload the WAV (Files API), then ask for timed JSON segments.

    Timestamps are estimated by the model and no confidence score is available (confidence is None).
    """

    max_file_bytes = 19_500_000  # a bit over 10 minutes of 16 kHz mono WAV; the caller chunks longer audio
    API = "https://generativelanguage.googleapis.com"
    SCHEMA = {
        "type": "ARRAY",
        "items": {
            "type": "OBJECT",
            "properties": {
                "start": {"type": "STRING", "description": "MM:SS"},
                "end": {"type": "STRING", "description": "MM:SS"},
                "text": {"type": "STRING"},
                "language": {"type": "STRING", "description": "ISO 639-1 code"},
            },
            "required": ["start", "end", "text"],
        },
    }

    def __init__(self, settings: Settings):
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY (your Google AI Studio key) is required for WHISPER_PROVIDER=gemini.")
        self.model = settings.openai_transcription_model
        self.headers = {"x-goog-api-key": settings.openai_api_key}

    def transcribe(self, wav_path: Path, language: str | None, initial_prompt: str | None = None) -> list[RawSegment]:
        try:
            with httpx.Client(timeout=httpx.Timeout(600.0)) as client:
                uploaded = self._upload(client, wav_path)
                try:
                    body = self._generate(client, uploaded, language, initial_prompt)
                finally:
                    self._delete(client, uploaded)
        except httpx.HTTPError as exc:
            raise TransientProviderError(f"Transcription request failed: {exc.__class__.__name__}") from None
        return self._parse(body, _wav_seconds(wav_path))

    @staticmethod
    def _check(resp: httpx.Response) -> httpx.Response:
        if resp.status_code == 429 or resp.status_code >= 500:
            raise TransientProviderError(f"Transcription service returned {resp.status_code}")
        if resp.status_code >= 400:
            log.error("Gemini rejected the request: %s", resp.text[:500])
            raise TranscriptionError(f"Transcription service rejected the request ({resp.status_code}).")
        return resp

    def _upload(self, client: httpx.Client, wav_path: Path) -> dict:
        data = wav_path.read_bytes()
        start = self._check(client.post(
            f"{self.API}/upload/v1beta/files",
            headers={**self.headers, "X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Command": "start",
                     "X-Goog-Upload-Header-Content-Length": str(len(data)),
                     "X-Goog-Upload-Header-Content-Type": "audio/wav"},
            json={"file": {"display_name": "meeting-audio"}},
        ))
        done = self._check(client.post(
            start.headers["x-goog-upload-url"], content=data,
            headers={"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"},
        ))
        info = done.json()["file"]
        for _ in range(60):
            if info.get("state") != "PROCESSING":
                return info
            time.sleep(2)
            info = self._check(client.get(f"{self.API}/v1beta/{info['name']}", headers=self.headers)).json()
        raise TransientProviderError("Transcription service is still processing the audio.")

    def _generate(self, client: httpx.Client, uploaded: dict, language: str | None, initial_prompt: str | None) -> dict:
        prompt = (
            "Transcribe all speech in this recording, word for word. Do not translate or summarise. "
            "Split it into short segments of one sentence or phrase, in order, with start and end times as MM:SS. "
            "If there is no speech, return an empty list."
        )
        if language:
            prompt += f" The spoken language code is {language}."
        if initial_prompt:
            prompt += " Context: " + initial_prompt[:900]
        return self._check(client.post(
            f"{self.API}/v1beta/models/{self.model}:generateContent", headers=self.headers,
            json={
                "contents": [{"parts": [
                    {"text": prompt},
                    {"file_data": {"mime_type": "audio/wav", "file_uri": uploaded["uri"]}},
                ]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                     "responseSchema": self.SCHEMA},
            },
        )).json()

    def _delete(self, client: httpx.Client, uploaded: dict) -> None:
        try:  # best effort: Google removes uploads after 48 hours anyway
            client.delete(f"{self.API}/v1beta/{uploaded['name']}", headers=self.headers)
        except httpx.HTTPError:
            log.warning("Could not delete the uploaded audio from Gemini.")

    @staticmethod
    def _parse(body: dict, duration: float) -> list[RawSegment]:
        try:
            candidate = body["candidates"][0]
            if candidate.get("finishReason") not in (None, "STOP"):
                raise TranscriptionError(f"Transcription was cut off ({candidate['finishReason']}).")
            text = "".join(part.get("text", "") for part in candidate["content"]["parts"])
            out = []
            for item in json.loads(text):
                words = str(item["text"]).strip()
                if not words:
                    continue
                start = min(_clock_seconds(item["start"]), duration)
                end = min(max(_clock_seconds(item["end"]), start), duration)
                out.append(RawSegment(start, end, words, None, item.get("language")))
        except (KeyError, IndexError, TypeError, ValueError):
            raise TransientProviderError("Transcription service returned an unreadable answer.") from None
        return out


def _clock_seconds(value: str) -> float:
    """'MM:SS', 'HH:MM:SS' or plain seconds -> seconds."""
    total = 0.0
    for part in str(value).split(":"):
        total = total * 60 + float(part)
    return max(total, 0.0)


def _wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def get_transcriber(settings: Settings) -> Transcriber:
    provider = settings.whisper_provider
    if provider == "mock":
        if settings.is_production:
            raise RuntimeError("WHISPER_PROVIDER=mock is not allowed in production.")
        return MockTranscriber()
    if provider == "faster_whisper":
        return FasterWhisperTranscriber(settings)
    if provider == "openai":
        return OpenAITranscriber(settings)
    if provider == "gemini":
        return GeminiTranscriber(settings)
    raise RuntimeError(f"Unknown WHISPER_PROVIDER: {provider}")
