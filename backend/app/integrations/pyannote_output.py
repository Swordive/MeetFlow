"""Reads what a pyannote pipeline returns, whichever pyannote.audio version produced it (stdlib only).

  pyannote.audio 3.x  ->  an Annotation, or (Annotation, embeddings) when return_embeddings=True
  pyannote.audio 4.x  ->  a DiarizeOutput object: .speaker_diarization (Annotation), .speaker_embeddings (array)
"""
from app.services.speaker_logic import Turn


def unpack_pipeline_output(output):
    """Return (annotation, embeddings or None)."""
    if isinstance(output, tuple):
        annotation, embeddings = output[0], (output[1] if len(output) > 1 else None)
        return annotation, embeddings
    if hasattr(output, "speaker_diarization"):
        return output.speaker_diarization, getattr(output, "speaker_embeddings", None)
    return output, None


def build_turns_and_vectors(annotation, embeddings) -> tuple[list[Turn], dict[str, list[float]]]:
    """Rename SPEAKER_00... to speaker_01... in order of first appearance and map each voice embedding to its new label."""
    raw = [(float(t.start), float(t.end), lbl) for t, _, lbl in annotation.itertracks(yield_label=True)]
    order: dict[str, str] = {}
    for _, _, lbl in sorted(raw):
        order.setdefault(lbl, f"speaker_{len(order) + 1:02d}")
    turns = [Turn(s, e, order[lbl]) for s, e, lbl in sorted(raw)]
    vectors: dict[str, list[float]] = {}
    if embeddings is not None:
        for idx, lbl in enumerate(annotation.labels()):
            if idx < len(embeddings) and lbl in order:
                vectors[order[lbl]] = [float(x) for x in embeddings[idx]]
    return turns, vectors
