from types import SimpleNamespace

from app.integrations.pyannote_output import build_turns_and_vectors, unpack_pipeline_output


class FakeSegment:
    def __init__(self, start, end):
        self.start, self.end = start, end


class FakeAnnotation:
    """Just enough of pyannote's Annotation: itertracks() and labels()."""

    def __init__(self, tracks):
        self.tracks = tracks  # (start, end, label)

    def itertracks(self, yield_label=False):
        for s, e, lbl in self.tracks:
            yield FakeSegment(s, e), "track", lbl

    def labels(self):
        return sorted({lbl for _, _, lbl in self.tracks})


ANNOTATION = FakeAnnotation([(5.0, 9.0, "SPEAKER_01"), (0.0, 4.0, "SPEAKER_00"), (9.5, 12.0, "SPEAKER_00")])
EMBEDDINGS = [[0.1, 0.2], [0.3, 0.4]]  # one row per label, in labels() order


def test_pyannote_3_tuple():
    annotation, embeddings = unpack_pipeline_output((ANNOTATION, EMBEDDINGS))
    assert annotation is ANNOTATION and embeddings == EMBEDDINGS


def test_pyannote_4_object_with_embeddings():
    out = SimpleNamespace(speaker_diarization=ANNOTATION, speaker_embeddings=EMBEDDINGS)
    annotation, embeddings = unpack_pipeline_output(out)
    assert annotation is ANNOTATION and embeddings == EMBEDDINGS


def test_pyannote_4_object_without_embeddings_and_bare_annotation():
    assert unpack_pipeline_output(SimpleNamespace(speaker_diarization=ANNOTATION)) == (ANNOTATION, None)
    assert unpack_pipeline_output(ANNOTATION) == (ANNOTATION, None)


def test_speakers_are_renamed_in_order_of_first_appearance_and_vectors_follow():
    turns, vectors = build_turns_and_vectors(ANNOTATION, EMBEDDINGS)
    assert [(t.start, t.label) for t in turns] == [(0.0, "speaker_01"), (5.0, "speaker_02"), (9.5, "speaker_01")]
    # SPEAKER_00 is labels()[0], SPEAKER_01 is labels()[1]
    assert vectors == {"speaker_01": [0.1, 0.2], "speaker_02": [0.3, 0.4]}


def test_missing_or_short_embeddings_never_break_the_turns():
    turns, vectors = build_turns_and_vectors(ANNOTATION, None)
    assert len(turns) == 3 and vectors == {}
    _, short = build_turns_and_vectors(ANNOTATION, [[1.0]])
    assert list(short) == ["speaker_01"]
