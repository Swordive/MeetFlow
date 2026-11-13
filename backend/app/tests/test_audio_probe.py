import pytest

from app.services.audio_service import AudioError, parse_probe_output


def test_parses_audio_stream():
    info = parse_probe_output({
        "streams": [{"codec_type": "video"}, {"codec_type": "audio", "codec_name": "aac", "sample_rate": "44100", "channels": 2}],
        "format": {"duration": "125.5"},
    })
    assert info.duration == 125.5 and info.sample_rate == 44100 and info.channels == 2 and info.codec == "aac"


def test_missing_duration_is_allowed_for_streamed_webm():
    info = parse_probe_output({"streams": [{"codec_type": "audio", "codec_name": "opus"}], "format": {"duration": "N/A"}})
    assert info.duration is None


def test_no_audio_stream_is_rejected():
    with pytest.raises(AudioError):
        parse_probe_output({"streams": [{"codec_type": "video"}], "format": {}})
    with pytest.raises(AudioError):
        parse_probe_output({})
