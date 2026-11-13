import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from app.config import Settings
from app.services.speaker_logic import Turn

log = logging.getLogger(__name__)


@dataclass
class DiarizationResult:
    turns: list[Turn]
    embeddings: dict[str, list[float]] = field(default_factory=dict)  # label -> voice embedding (if available)


class Diarizer(Protocol):
    def diarize(self, wav_path: Path, duration: float, num_speakers: int | None) -> DiarizationResult: ...


class NoneDiarizer:
    """No speaker separation: the whole recording is one speaker."""

    def diarize(self, wav_path: Path, duration: float, num_speakers: int | None) -> DiarizationResult:
        return DiarizationResult([Turn(0.0, max(duration, 0.001), "speaker_01")])


class MockDiarizer:
    """Matches MockTranscriber's script: three speakers taking turns."""

    TURNS = {
        "speaker_01": [(0.0, 6.0), (12.5, 18.0), (21.5, 27.0), (31.5, 36.0), (46.5, 52.0)],
        "speaker_02": [(6.5, 12.0), (18.5, 21.0), (36.5, 41.0)],
        "speaker_03": [(27.5, 31.0), (41.5, 46.0)],
    }

    def diarize(self, wav_path: Path, duration: float, num_speakers: int | None) -> DiarizationResult:
        log.warning("MOCK diarization in use: speaker turns are canned, not detected from audio.")
        turns = [Turn(s, e, label) for label, spans in self.TURNS.items() for s, e in spans]
        return DiarizationResult(sorted(turns, key=lambda t: t.start))


class PyannoteDiarizer:
    """pyannote.audio speaker diarization. Needs the ML image and a Hugging Face token that has
    accepted the model's terms (https://huggingface.co/pyannote/speaker-diarization-3.1)."""

    _pipeline = None

    def __init__(self, settings: Settings):
        self.settings = settings

    def _load(self):
        if PyannoteDiarizer._pipeline is None:
            if not self.settings.pyannote_auth_token:
                raise RuntimeError("PYANNOTE_AUTH_TOKEN is required for DIARIZATION_PROVIDER=pyannote.")
            try:
                import torch
                from pyannote.audio import Pipeline
            except ImportError:
                raise RuntimeError("pyannote.audio is not installed. Rebuild with INSTALL_ML=true (see README).") from None
            try:
                pipeline = Pipeline.from_pretrained(self.settings.pyannote_model, use_auth_token=self.settings.pyannote_auth_token)
            except TypeError:  # newer pyannote renamed the argument
                pipeline = Pipeline.from_pretrained(self.settings.pyannote_model, token=self.settings.pyannote_auth_token)
            if pipeline is None:
                raise RuntimeError("Could not load the pyannote model: check the token and that you accepted the model terms.")
            if torch.cuda.is_available():
                pipeline.to(torch.device("cuda"))
            PyannoteDiarizer._pipeline = pipeline
        return PyannoteDiarizer._pipeline

    def diarize(self, wav_path: Path, duration: float, num_speakers: int | None) -> DiarizationResult:
        pipeline = self._load()
        kwargs = {"num_speakers": num_speakers} if num_speakers else {}
        output = pipeline(str(wav_path), return_embeddings=True, **kwargs)
        diarization, embeddings = output if isinstance(output, tuple) else (output, None)

        # Rename SPEAKER_00... to speaker_01... in order of first appearance.
        raw_turns = [(t.start, t.end, lbl) for t, _, lbl in diarization.itertracks(yield_label=True)]
        order: dict[str, str] = {}
        for _, _, lbl in sorted(raw_turns):
            order.setdefault(lbl, f"speaker_{len(order) + 1:02d}")
        turns = [Turn(float(s), float(e), order[lbl]) for s, e, lbl in sorted(raw_turns)]

        vectors: dict[str, list[float]] = {}
        if embeddings is not None:
            for idx, lbl in enumerate(diarization.labels()):
                if idx < len(embeddings) and lbl in order:
                    vectors[order[lbl]] = [float(x) for x in embeddings[idx]]
        return DiarizationResult(turns, vectors)


def get_diarizer(settings: Settings) -> Diarizer:
    provider = settings.diarization_provider
    if provider == "none":
        return NoneDiarizer()
    if provider == "mock":
        if settings.is_production:
            raise RuntimeError("DIARIZATION_PROVIDER=mock is not allowed in production.")
        return MockDiarizer()
    if provider == "pyannote":
        return PyannoteDiarizer(settings)
    raise RuntimeError(f"Unknown DIARIZATION_PROVIDER: {provider}")
