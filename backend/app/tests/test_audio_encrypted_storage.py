import asyncio
import hashlib

import pytest

from app.utils.storage import EncryptedLocalStorage, FileTooLarge, StorageError

KEY = "test-audio-key-that-is-not-for-production"


async def _chunks(*parts):
    for part in parts:
        yield part


def test_audio_upload_is_encrypted_at_rest_and_round_trips(tmp_path):
    storage = EncryptedLocalStorage(tmp_path, KEY)
    original = b"private meeting audio payload" * 1000
    saved = asyncio.run(storage.save_stream("audio/meeting/recording.wav", _chunks(original[:37], original[37:]), 1_000_000))

    encrypted_path = tmp_path / "audio/meeting/recording.wav.enc"
    assert encrypted_path.is_file()
    assert not (tmp_path / "audio/meeting/recording.wav").exists()
    assert original not in encrypted_path.read_bytes()
    assert saved.size == len(original)
    assert saved.sha256 == hashlib.sha256(original).hexdigest()
    assert storage.size(saved.key) == len(original)
    assert storage.sha256_of(saved.key) == saved.sha256
    assert storage.read_head(saved.key, 50) == original[:50]

    materialized = tmp_path / "scratch" / "recording.wav"
    storage.materialize_to(saved.key, materialized)
    assert materialized.read_bytes() == original


def test_live_append_can_resume_then_finalize_and_verify(tmp_path):
    storage = EncryptedLocalStorage(tmp_path, KEY)
    key = "live/meeting/live.webm"
    storage.append(key, b"first-chunk-")
    storage.append(key, b"second-chunk")
    assert storage.size(key) == len(b"first-chunk-second-chunk")
    assert storage.read_head(key, 12) == b"first-chunk-"
    storage.finalize(key)
    assert storage.sha256_of(key) == hashlib.sha256(b"first-chunk-second-chunk").hexdigest()
    with storage.materialize(key) as plaintext:
        assert plaintext.read_bytes() == b"first-chunk-second-chunk"
    with pytest.raises(StorageError, match="not been finalised"):
        # Create a separate unfinalised stream and require a completed artifact.
        storage.materialize_to(_append_partial(storage, "live/meeting/partial.webm"), tmp_path / "scratch" / "partial.webm")


def _append_partial(storage, key):
    storage.append(key, b"partial")
    return key


def test_append_reopens_a_previously_finalised_live_session(tmp_path):
    storage = EncryptedLocalStorage(tmp_path, KEY)
    key = "live/meeting/resumable.webm"
    storage.append(key, b"before-disconnect")
    storage.finalize(key)
    storage.append(key, b"-after-resume")
    assert storage.size(key) == len(b"before-disconnect-after-resume")
    storage.finalize(key)
    with storage.materialize(key) as plaintext:
        assert plaintext.read_bytes() == b"before-disconnect-after-resume"


def test_encrypted_file_tampering_is_detected(tmp_path):
    storage = EncryptedLocalStorage(tmp_path, KEY)
    key = "tracks/meeting/person.wav"
    asyncio.run(storage.save_stream(key, _chunks(b"sensitive audio data" * 500), 100_000))
    path = tmp_path / f"{key}.enc"
    data = bytearray(path.read_bytes())
    data[30] ^= 0x01
    path.write_bytes(data)
    with pytest.raises(StorageError):
        storage.materialize_to(key, tmp_path / "scratch" / "tampered.wav")


def test_oversized_encrypted_upload_leaves_no_partial_file(tmp_path):
    storage = EncryptedLocalStorage(tmp_path, KEY)
    with pytest.raises(FileTooLarge):
        asyncio.run(storage.save_stream("audio/meeting/too-big.wav", _chunks(b"a" * 80, b"b" * 80), 100))
    assert not (tmp_path / "audio/meeting/too-big.wav.enc").exists()
    assert not list((tmp_path / "audio/meeting").glob("*.part"))


def test_legacy_plaintext_audio_remains_readable_and_can_be_migrated(tmp_path):
    storage = EncryptedLocalStorage(tmp_path, KEY)
    key = "audio/old-meeting/old.wav"
    original = b"legacy recording bytes"
    legacy_path = tmp_path / key
    legacy_path.parent.mkdir(parents=True)
    legacy_path.write_bytes(original)

    assert storage.read_head(key) == original
    assert storage.migrate_existing_media()["audio"] == 1
    assert not legacy_path.exists()
    assert (tmp_path / f"{key}.enc").exists()
    with storage.materialize(key) as plaintext:
        assert plaintext.read_bytes() == original


def test_audio_writes_fail_closed_without_a_strong_key(tmp_path):
    storage = EncryptedLocalStorage(tmp_path, "")
    with pytest.raises(StorageError, match="AUDIO_ENCRYPTION_KEY"):
        asyncio.run(storage.save_stream("audio/meeting/no-key.wav", _chunks(b"audio"), 100))
    # Non-audio artefacts keep working even when the audio key has not been configured.
    storage.write_bytes("documents/meeting/readme.txt", b"ok")
    assert (tmp_path / "documents/meeting/readme.txt").read_bytes() == b"ok"


def test_non_audio_storage_keeps_existing_plaintext_behaviour(tmp_path):
    storage = EncryptedLocalStorage(tmp_path, KEY)
    storage.write_bytes("documents/meeting/minutes.txt", b"ordinary document")
    assert (tmp_path / "documents/meeting/minutes.txt").read_bytes() == b"ordinary document"
    assert not (tmp_path / "documents/meeting/minutes.txt.enc").exists()
