"""Cuts a live audio stream into sentence-sized pieces for the captions agent (stdlib only)."""
import math
from array import array


class CaptionBuffer:
    """Feed 16-bit mono PCM; get back a chunk when a phrase has ended (a short silence after speech) or has run too long.
    Silence before speech is dropped, so a quiet microphone never reaches the speech recogniser."""

    def __init__(self, rate: int = 16000, *, min_seconds: float = 1.0, max_seconds: float = 8.0, silence_seconds: float = 0.6, threshold: float = 450.0):
        self.rate, self.min_samples, self.max_samples = rate, int(min_seconds * rate), int(max_seconds * rate)
        self.silence_samples, self.threshold = int(silence_seconds * rate), threshold
        self.block = max(rate // 50, 1)  # 20 ms
        self._chunk = array("h")
        self._pending = array("h")
        self._speaking = False
        self._silent_run = 0

    def _rms(self, samples: array) -> float:
        return math.sqrt(sum(s * s for s in samples) / len(samples)) if len(samples) else 0.0

    def add(self, pcm: bytes) -> bytes | None:
        incoming = array("h")
        incoming.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
        self._pending.extend(incoming)
        out: bytes | None = None
        while len(self._pending) >= self.block:
            block, self._pending = self._pending[: self.block], self._pending[self.block:]
            loud = self._rms(block) >= self.threshold
            if loud:
                self._speaking, self._silent_run = True, 0
            elif self._speaking:
                self._silent_run += len(block)
            if self._speaking:
                self._chunk.extend(block)
                ended = self._silent_run >= self.silence_samples and len(self._chunk) >= self.min_samples
                if ended or len(self._chunk) >= self.max_samples:
                    out = (out or b"") + self._take()
        return out

    def _take(self) -> bytes:
        data = self._chunk.tobytes()
        self._chunk, self._speaking, self._silent_run = array("h"), False, 0
        return data

    def flush(self) -> bytes | None:
        return self._take() if self._speaking and len(self._chunk) >= self.min_samples // 2 else None
