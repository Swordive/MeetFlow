"""One-time migration: encrypt legacy plaintext media files in STORAGE_PATH.

Stop the API, worker and scheduler before running this script. It only changes files under
storage/audio, tracks, live, processed and voice_samples; database rows and logical storage keys
remain unchanged.
"""
from app.config import get_settings
from app.utils.storage import get_storage


def main() -> int:
    settings = get_settings()
    if len(settings.audio_encryption_key.strip()) < 32:
        raise SystemExit("AUDIO_ENCRYPTION_KEY must be at least 32 characters. Set a generated key in .env before migrating audio.")
    if settings.storage_type != "local":
        raise SystemExit("This migration currently supports STORAGE_TYPE=local only.")

    print(f"Encrypting legacy media under: {settings.storage_path}")
    counts = get_storage().migrate_existing_media()
    total = sum(counts.values())
    for category, count in counts.items():
        print(f"  {category}: {count} file(s) encrypted")
    print(f"Done. {total} legacy media file(s) encrypted. No database rows were changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
