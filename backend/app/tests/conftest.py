"""Test configuration shared by the unit tests and the database-backed integration tests.

Integration tests run only when TEST_DATABASE_URL is set (see docs/TESTING.md). The environment is prepared
here, before any `app` module is imported, because the settings and the database engine are created at import time.
Unit tests without TEST_DATABASE_URL behave exactly as before.
"""
import os
import tempfile

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "").strip()

# The global rate limiter is off for the whole suite (unit tests have no Redis; integration tests make many calls from
# one address). test_rate_limit.py switches it on for itself.
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")

if TEST_DATABASE_URL:
    # Safety: the integration tests wipe every table between tests. Never let them near a real database.
    _db_name = TEST_DATABASE_URL.rsplit("/", 1)[-1].split("?")[0]
    if not _db_name.endswith("_test"):
        raise SystemExit(
            f"Refusing to run: TEST_DATABASE_URL points at database '{_db_name}'. "
            "The integration tests delete all data, so the database name must end with '_test'."
        )
    _redis_url = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15").strip()
    _redis_db = _redis_url.rsplit("/", 1)[-1]
    if _redis_db in ("", "0") or not _redis_db.isdigit():
        raise SystemExit("Refusing to run: TEST_REDIS_URL must name a dedicated, non-zero Redis database (for example redis://localhost:6379/15).")

    os.environ.update({
        "DATABASE_URL": TEST_DATABASE_URL,
        "REDIS_URL": _redis_url,
        "APP_ENV": "test",
        "JWT_SECRET_KEY": "integration-test-secret-key-0123456789-abcdefghij",
        "AUTH_RATE_LIMIT_PER_MINUTE": "100000",
        "RATE_LIMIT_ENABLED": "false",
        "MAIL_BACKEND": "log",
        "LLM_PROVIDER": "mock",
        "WHISPER_PROVIDER": "mock",
        "DIARIZATION_PROVIDER": "mock",
        "LOGIN_EMAIL_APPROVAL": "false",
        "ROOMS_ENABLED": "false",
        "REGISTRATION_REQUIRES_DIRECTORY_MATCH": "true",
        "STORAGE_PATH": tempfile.mkdtemp(prefix="meetflow-test-storage-"),
        "AUDIO_ENCRYPTION_KEY": "test-only-audio-encryption-key-not-for-production",
        "LOG_LEVEL": "WARNING",
    })
