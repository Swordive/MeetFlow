import asyncio
import hashlib
import os
import secrets
import shutil
import struct
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class StorageError(Exception):
    pass


class FileTooLarge(StorageError):
    pass


@dataclass(frozen=True)
class SavedFile:
    key: str
    size: int
    sha256: str


class LocalStorage:
    """Files live under one root; callers only ever see opaque keys, never paths from users."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def new_key(prefix: str, ext: str) -> str:
        return f"{prefix.strip('/')}/{uuid.uuid4().hex}.{ext.lstrip('.')}"

    def path_for(self, key: str) -> Path:
        if not key or key.startswith(("/", "\\")) or ".." in Path(key).parts or "\x00" in key:
            raise StorageError("Invalid storage key.")
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise StorageError("Invalid storage key.")
        return path

    def local_path(self, key: str) -> Path:
        """Path usable by ffmpeg etc. Remote backends would download to a temp file here."""
        return self.path_for(key)

    def exists(self, key: str) -> bool:
        return self.path_for(key).is_file()

    def size(self, key: str) -> int:
        return self.path_for(key).stat().st_size

    def delete(self, key: str) -> None:
        try:
            self.path_for(key).unlink()
        except FileNotFoundError:
            pass

    def append(self, key: str, data: bytes) -> None:
        path = self.path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab") as fh:
            fh.write(data)

    def write_bytes(self, key: str, data: bytes) -> None:
        path = self.path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(data)
        os.replace(part, path)

    def read_head(self, key: str, n: int = 4096) -> bytes:
        with open(self.path_for(key), "rb") as fh:
            return fh.read(n)

    def sha256_of(self, key: str) -> str:
        h = hashlib.sha256()
        with open(self.path_for(key), "rb") as fh:
            for block in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(block)
        return h.hexdigest()

    async def save_stream(self, key: str, chunks: AsyncIterator[bytes], max_bytes: int) -> SavedFile:
        """Streams to disk, hashing as it goes. Writes to a .part file and renames on success."""
        final = self.path_for(key)
        final.parent.mkdir(parents=True, exist_ok=True)
        part = final.with_name(final.name + ".part")
        h = hashlib.sha256()
        size = 0
        try:
            with open(part, "wb") as fh:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > max_bytes:
                        raise FileTooLarge(f"File exceeds the {max_bytes // (1024 * 1024)} MB limit.")
                    h.update(chunk)
                    await asyncio.to_thread(fh.write, chunk)
            os.replace(part, final)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return SavedFile(key=key, size=size, sha256=h.hexdigest())


# Encrypted audio file format:
#   8-byte magic, then records of [uint32 plaintext length][12-byte nonce][AES-GCM ciphertext].
#   A final zero-length record contains an authenticated size/frame-count/SHA-256 footer.
# Every data frame is independently authenticated; the footer authenticates the complete ordered
# plaintext stream and detects truncation, reordering and frame removal after finalisation.
_AUDIO_MAGIC = b"MF-AUD01"
_AUDIO_FOOTER_AAD = _AUDIO_MAGIC + b"FOOTER"
_AUDIO_FOOTER_END = b"MFEND001"
_FRAME_SIZE = 1024 * 1024
_FRAME_HEADER = struct.Struct(">I")
_FOOTER_META = struct.Struct(">QQ32s")  # total plaintext bytes, data frame count, SHA-256 digest
_MEDIA_PREFIXES = ("audio/", "tracks/", "live/", "processed/", "voice_samples/")


class EncryptedLocalStorage(LocalStorage):
    """Local storage with transparent authenticated encryption for application-managed media keys.

    Non-media files (MoMs, documents, exports, chunks, etc.) retain LocalStorage behaviour.
    Encrypted media are stored as <key>.enc; old plaintext media remain readable until migrated.
    """

    def __init__(self, root: str | Path, encryption_key: str):
        super().__init__(root)
        self._cipher: AESGCM | None = None
        if len(encryption_key.strip()) >= 32:
            # Domain-separate audio storage from any Fernet keys used by existing OAuth integrations.
            key_material = hashlib.sha256(b"MeetFlow audio-storage v1\0" + encryption_key.encode("utf-8")).digest()
            self._cipher = AESGCM(key_material)

    @staticmethod
    def is_media_key(key: str) -> bool:
        normal = key.replace("\\", "/").lstrip("/")
        return any(normal.startswith(prefix) for prefix in _MEDIA_PREFIXES)

    def _require_cipher(self) -> AESGCM:
        if self._cipher is None:
            raise StorageError(
                "AUDIO_ENCRYPTION_KEY is missing or shorter than 32 characters. "
                "Set a strong, persistent key before uploading or processing audio."
            )
        return self._cipher

    def _raw_path(self, key: str) -> Path:
        return super().path_for(key)

    def _encrypted_path(self, key: str) -> Path:
        return super().path_for(f"{key}.enc")

    def _selected(self, key: str) -> bool:
        return self.is_media_key(key)

    def path_for(self, key: str) -> Path:
        if self._selected(key):
            raise StorageError("Encrypted audio has no persistent plaintext path. Use materialize_to() or store_file().")
        return super().path_for(key)

    def local_path(self, key: str) -> Path:
        if self._selected(key):
            raise StorageError("Encrypted audio must be opened with materialize_to() before external processing.")
        return super().local_path(key)

    def exists(self, key: str) -> bool:
        if not self._selected(key):
            return super().exists(key)
        return self._encrypted_path(key).is_file() or self._raw_path(key).is_file()

    def delete(self, key: str) -> None:
        if not self._selected(key):
            return super().delete(key)
        self._encrypted_path(key).unlink(missing_ok=True)
        self._raw_path(key).unlink(missing_ok=True)
        self._encrypted_path(key).with_name(self._encrypted_path(key).name + ".part").unlink(missing_ok=True)

    def _iter_decrypted(self, key: str, *, require_footer: bool = True) -> Iterator[bytes]:
        encrypted = self._encrypted_path(key)
        if not encrypted.is_file():
            legacy = self._raw_path(key)
            if legacy.is_file():
                with open(legacy, "rb") as fh:
                    while block := fh.read(_FRAME_SIZE):
                        yield block
                return
            raise FileNotFoundError(str(key))

        cipher = self._require_cipher()
        digest = hashlib.sha256()
        total = frames = 0
        footer_seen = False
        try:
            with open(encrypted, "rb") as fh:
                if fh.read(len(_AUDIO_MAGIC)) != _AUDIO_MAGIC:
                    raise StorageError(f"Encrypted audio file has an invalid header: {key}")
                while True:
                    raw_len = fh.read(_FRAME_HEADER.size)
                    if not raw_len:
                        break
                    if len(raw_len) != _FRAME_HEADER.size:
                        raise StorageError(f"Encrypted audio file is truncated: {key}")
                    (plain_len,) = _FRAME_HEADER.unpack(raw_len)
                    nonce = fh.read(12)
                    if len(nonce) != 12:
                        raise StorageError(f"Encrypted audio file is truncated: {key}")
                    if plain_len == 0:
                        encrypted_meta = fh.read(_FOOTER_META.size + 16)
                        if len(encrypted_meta) != _FOOTER_META.size + 16:
                            raise StorageError(f"Encrypted audio footer is truncated: {key}")
                        try:
                            meta = cipher.decrypt(nonce, encrypted_meta, _AUDIO_FOOTER_AAD)
                        except Exception as exc:
                            raise StorageError(f"Encrypted audio footer failed authentication: {key}") from exc
                        if len(meta) != _FOOTER_META.size:
                            raise StorageError(f"Encrypted audio footer is malformed: {key}")
                        expected_total, expected_frames, expected_digest = _FOOTER_META.unpack(meta)
                        if (expected_total, expected_frames, expected_digest) != (total, frames, digest.digest()):
                            raise StorageError(f"Encrypted audio integrity check failed: {key}")
                        if fh.read(len(_AUDIO_FOOTER_END)) != _AUDIO_FOOTER_END or fh.read(1):
                            raise StorageError(f"Encrypted audio footer is misplaced or trailing data exists: {key}")
                        footer_seen = True
                        break
                    if plain_len > _FRAME_SIZE:
                        raise StorageError(f"Encrypted audio frame is oversized: {key}")
                    encrypted_data = fh.read(plain_len + 16)
                    if len(encrypted_data) != plain_len + 16:
                        raise StorageError(f"Encrypted audio frame is truncated: {key}")
                    try:
                        plain = cipher.decrypt(nonce, encrypted_data, _AUDIO_MAGIC + raw_len)
                    except Exception as exc:
                        raise StorageError(f"Encrypted audio frame failed authentication: {key}") from exc
                    digest.update(plain)
                    total += len(plain)
                    frames += 1
                    yield plain
        except OSError:
            raise
        if require_footer and not footer_seen:
            raise StorageError(f"Encrypted audio file has not been finalised: {key}")

    def _write_frame(self, fh, plain: bytes) -> None:
        if not plain:
            return
        cipher = self._require_cipher()
        raw_len = _FRAME_HEADER.pack(len(plain))
        nonce = secrets.token_bytes(12)
        encrypted = cipher.encrypt(nonce, plain, _AUDIO_MAGIC + raw_len)
        fh.write(raw_len)
        fh.write(nonce)
        fh.write(encrypted)

    def _write_footer(self, fh, total: int, frames: int, digest: bytes) -> None:
        cipher = self._require_cipher()
        nonce = secrets.token_bytes(12)
        encrypted = cipher.encrypt(nonce, _FOOTER_META.pack(total, frames, digest), _AUDIO_FOOTER_AAD)
        fh.write(_FRAME_HEADER.pack(0))
        fh.write(nonce)
        fh.write(encrypted)
        fh.write(_AUDIO_FOOTER_END)

    async def save_stream(self, key: str, chunks: AsyncIterator[bytes], max_bytes: int) -> SavedFile:
        if not self._selected(key):
            return await super().save_stream(key, chunks, max_bytes)
        self._require_cipher()
        final = self._encrypted_path(key)
        final.parent.mkdir(parents=True, exist_ok=True)
        part = final.with_name(final.name + ".part")
        digest = hashlib.sha256()
        size = frames = 0
        try:
            with open(part, "wb") as fh:
                fh.write(_AUDIO_MAGIC)
                async for chunk in chunks:
                    view = memoryview(chunk)
                    for offset in range(0, len(view), _FRAME_SIZE):
                        block = bytes(view[offset:offset + _FRAME_SIZE])
                        size += len(block)
                        if size > max_bytes:
                            raise FileTooLarge(f"File exceeds the {max_bytes // (1024 * 1024)} MB limit.")
                        digest.update(block)
                        await asyncio.to_thread(self._write_frame, fh, block)
                        frames += 1
                self._write_footer(fh, size, frames, digest.digest())
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(part, final)
            self._raw_path(key).unlink(missing_ok=True)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return SavedFile(key=key, size=size, sha256=digest.hexdigest())

    def append(self, key: str, data: bytes) -> None:
        if not self._selected(key):
            return super().append(key, data)
        self._require_cipher()
        encrypted = self._encrypted_path(key)
        encrypted.parent.mkdir(parents=True, exist_ok=True)
        if not encrypted.exists() and self._raw_path(key).exists():
            self.encrypt_existing(key)
        if encrypted.exists():
            with open(encrypted, "rb") as existing:
                existing.seek(0, os.SEEK_END)
                has_footer = existing.tell() >= len(_AUDIO_FOOTER_END)
                if has_footer:
                    existing.seek(-len(_AUDIO_FOOTER_END), os.SEEK_END)
                    has_footer = existing.read() == _AUDIO_FOOTER_END
            if has_footer:
                # The migration job may have finalised a stale/active live file. Verify it,
                # then rewrite it as an appendable stream before accepting another chunk.
                with self.materialize(key, require_footer=True) as plaintext:
                    self.store_file(key, plaintext, finalize=False)
        is_new = not encrypted.exists()
        with open(encrypted, "ab") as fh:
            if is_new:
                fh.write(_AUDIO_MAGIC)
            for offset in range(0, len(data), _FRAME_SIZE):
                self._write_frame(fh, data[offset:offset + _FRAME_SIZE])
            fh.flush()

    def finalize(self, key: str) -> None:
        """Authenticate and close an append-only live recording after its final chunk arrives."""
        if not self._selected(key):
            return
        encrypted = self._encrypted_path(key)
        if not encrypted.is_file():
            if self._raw_path(key).is_file():
                self.encrypt_existing(key)
                return
            raise StorageError(f"Audio recording does not exist: {key}")
        # An already finalised stream is idempotent.
        with open(encrypted, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            if fh.tell() >= len(_AUDIO_FOOTER_END):
                fh.seek(-len(_AUDIO_FOOTER_END), os.SEEK_END)
                if fh.read() == _AUDIO_FOOTER_END:
                    # Full iteration also verifies the existing footer.
                    for _ in self._iter_decrypted(key, require_footer=True):
                        pass
                    return
        h = hashlib.sha256()
        total = frames = 0
        for block in self._iter_decrypted(key, require_footer=False):
            h.update(block)
            total += len(block)
            frames += 1
        with open(encrypted, "ab") as fh:
            self._write_footer(fh, total, frames, h.digest())
            fh.flush()
            os.fsync(fh.fileno())

    def size(self, key: str) -> int:
        if not self._selected(key):
            return super().size(key)
        return sum(len(block) for block in self._iter_decrypted(key, require_footer=False))

    def read_head(self, key: str, n: int = 4096) -> bytes:
        if not self._selected(key):
            return super().read_head(key, n)
        if n <= 0:
            return b""
        out = bytearray()
        for block in self._iter_decrypted(key, require_footer=False):
            out.extend(block[:n - len(out)])
            if len(out) >= n:
                break
        return bytes(out)

    def sha256_of(self, key: str) -> str:
        if not self._selected(key):
            return super().sha256_of(key)
        h = hashlib.sha256()
        for block in self._iter_decrypted(key, require_footer=False):
            h.update(block)
        return h.hexdigest()

    def write_bytes(self, key: str, data: bytes) -> None:
        if not self._selected(key):
            return super().write_bytes(key, data)

        # Synchronous caller API; same authenticated format as streamed uploads.
        final = self._encrypted_path(key)
        final.parent.mkdir(parents=True, exist_ok=True)
        part = final.with_name(final.name + ".part")
        digest = hashlib.sha256(data).digest()
        frames = (len(data) + _FRAME_SIZE - 1) // _FRAME_SIZE
        try:
            with open(part, "wb") as fh:
                fh.write(_AUDIO_MAGIC)
                for offset in range(0, len(data), _FRAME_SIZE):
                    self._write_frame(fh, data[offset:offset + _FRAME_SIZE])
                self._write_footer(fh, len(data), frames, digest)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(part, final)
            self._raw_path(key).unlink(missing_ok=True)
        except BaseException:
            part.unlink(missing_ok=True)
            raise

    def store_file(self, key: str, source: str | Path, *, finalize: bool = True) -> SavedFile:
        """Encrypt a plaintext file into storage without loading the whole recording into memory."""
        if not self._selected(key):
            source_path = Path(source)
            final = self._raw_path(key)
            final.parent.mkdir(parents=True, exist_ok=True)
            part = final.with_name(final.name + ".part")
            shutil.copyfile(source_path, part)
            os.replace(part, final)
            return SavedFile(key, final.stat().st_size, self.sha256_of(key))
        self._require_cipher()
        source_path = Path(source)
        final = self._encrypted_path(key)
        final.parent.mkdir(parents=True, exist_ok=True)
        part = final.with_name(final.name + ".part")
        h = hashlib.sha256()
        size = frames = 0
        try:
            with open(source_path, "rb") as src, open(part, "wb") as dst:
                dst.write(_AUDIO_MAGIC)
                while block := src.read(_FRAME_SIZE):
                    h.update(block)
                    size += len(block)
                    frames += 1
                    self._write_frame(dst, block)
                if finalize:
                    self._write_footer(dst, size, frames, h.digest())
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(part, final)
            self._raw_path(key).unlink(missing_ok=True)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return SavedFile(key, size, h.hexdigest())

    def materialize_to(self, key: str, destination: str | Path, *, require_footer: bool = True) -> Path:
        """Write a short-lived plaintext working copy for ffmpeg/ASR, outside persistent media paths."""
        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        encrypted = self._encrypted_path(key) if self._selected(key) else None
        if encrypted is not None and encrypted.is_file():
            part = dest.with_name(dest.name + ".part")
            try:
                with open(part, "wb") as fh:
                    for block in self._iter_decrypted(key, require_footer=require_footer):
                        fh.write(block)
                    fh.flush()
                os.replace(part, dest)
            except BaseException:
                part.unlink(missing_ok=True)
                raise
        else:
            shutil.copyfile(self._raw_path(key) if self._selected(key) else self.path_for(key), dest)
        return dest

    @contextmanager
    def materialize(self, key: str, *, require_footer: bool = True):
        """Yield a temporary plaintext path and remove it immediately after the caller is done."""
        import tempfile

        suffix = Path(key).suffix or ".audio"
        with tempfile.TemporaryDirectory(prefix="meetflow-audio-") as directory:
            path = Path(directory) / f"recording{suffix}"
            self.materialize_to(key, path, require_footer=require_footer)
            yield path

    @asynccontextmanager
    async def amaterialize(self, key: str, *, require_footer: bool = True):
        """Async variant: decryption runs in a worker thread, not on the API/worker event loop."""
        import tempfile

        suffix = Path(key).suffix or ".audio"
        with tempfile.TemporaryDirectory(prefix="meetflow-audio-") as directory:
            path = Path(directory) / f"recording{suffix}"
            await asyncio.to_thread(self.materialize_to, key, path, require_footer=require_footer)
            yield path

    def encrypt_existing(self, key: str) -> bool:
        """Encrypt one legacy plaintext media file. Returns False when already encrypted/missing."""
        if not self._selected(key):
            return False
        raw = self._raw_path(key)
        encrypted = self._encrypted_path(key)
        if encrypted.is_file():
            # Recover cleanly if a previous migration/write completed the encrypted rename but
            # crashed before deleting the legacy plaintext source.
            for _ in self._iter_decrypted(key, require_footer=False):
                pass
            if raw.is_file():
                raw.unlink(missing_ok=True)
            return False
        if not raw.is_file():
            return False
        self.store_file(key, raw)
        raw.unlink(missing_ok=True)
        return True

    def migrate_existing_media(self) -> dict[str, int]:
        """Encrypt all legacy media files under supported prefixes. Run with API/workers stopped."""
        self._require_cipher()
        counts = {prefix.rstrip("/"): 0 for prefix in _MEDIA_PREFIXES}
        for prefix in _MEDIA_PREFIXES:
            folder = super().path_for(prefix.rstrip("/"))
            if not folder.exists():
                continue
            for path in folder.rglob("*"):
                if not path.is_file() or path.name.endswith((".enc", ".part")):
                    continue
                key = path.relative_to(self.root).as_posix()
                if self.encrypt_existing(key):
                    counts[prefix.rstrip("/")] += 1
        return counts

    def move_key(self, source_key: str, destination_key: str) -> SavedFile:
        """Move a stored media file without leaving plaintext or changing its logical storage key."""
        with self.materialize(source_key, require_footer=False) as source:
            saved = self.store_file(destination_key, source)
        self.delete(source_key)
        return saved


_storage: EncryptedLocalStorage | None = None


def get_storage() -> EncryptedLocalStorage:
    global _storage
    if _storage is None:
        from app.config import get_settings

        settings = get_settings()
        if settings.storage_type != "local":
            raise NotImplementedError("Only STORAGE_TYPE=local is implemented; add a backend with the same methods.")
        _storage = EncryptedLocalStorage(settings.storage_path, settings.audio_encryption_key)
    return _storage
