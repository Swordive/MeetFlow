import asyncio

import pytest

from app.utils.storage import FileTooLarge, LocalStorage, StorageError
from app.utils.validators import safe_filename, validate_audio_upload

WAV = b"RIFF\0\0\0\0WAVEfmt "


def test_valid_wav_accepted():
    assert validate_audio_upload("Meeting.WAV", WAV, {"wav"}) == "wav"


@pytest.mark.parametrize(
    "name,head",
    [("a.exe", WAV), ("a.mp3", WAV), ("a.wav", b"not audio at all"), ("noext", WAV)],
)
def test_bad_uploads_rejected(name, head):
    with pytest.raises(ValueError):
        validate_audio_upload(name, head, {"wav", "mp3"})


def test_m4a_and_webm_recognised():
    assert validate_audio_upload("x.m4a", b"\0\0\0\x20ftypM4A ", {"m4a"}) == "m4a"
    assert validate_audio_upload("x.webm", b"\x1a\x45\xdf\xa3\0", {"webm"}) == "webm"


def test_safe_filename_strips_paths_and_control_chars():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("a\x00b.wav") == "ab.wav"
    assert safe_filename("") == "recording"


async def _gen(*parts):
    for p in parts:
        yield p


def test_storage_blocks_path_traversal(tmp_path):
    st = LocalStorage(tmp_path)
    for key in ["../x", "/abs", "a/../../x", ""]:
        with pytest.raises(StorageError):
            st.path_for(key)


def test_storage_save_hash_and_limit(tmp_path):
    st = LocalStorage(tmp_path)
    saved = asyncio.run(st.save_stream("audio/m1/a.wav", _gen(b"abc", b"def"), 100))
    assert saved.size == 6 and st.sha256_of("audio/m1/a.wav") == saved.sha256
    with pytest.raises(FileTooLarge):
        asyncio.run(st.save_stream("audio/m1/b.wav", _gen(b"x" * 60, b"x" * 60), 100))
    assert not st.exists("audio/m1/b.wav")  # oversized upload leaves nothing behind
    assert not list((tmp_path / "audio" / "m1").glob("*.part"))


def test_storage_append_for_live_chunks(tmp_path):
    st = LocalStorage(tmp_path)
    st.append("live/m/x.webm", b"123")
    st.append("live/m/x.webm", b"456")
    assert st.size("live/m/x.webm") == 6 and st.read_head("live/m/x.webm", 4) == b"1234"
