import asyncio
import hashlib
import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path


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


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None:
        from app.config import get_settings

        settings = get_settings()
        if settings.storage_type != "local":
            raise NotImplementedError("Only STORAGE_TYPE=local is implemented; add a backend with the same methods.")
        _storage = LocalStorage(settings.storage_path)
    return _storage
