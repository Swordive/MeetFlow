"""Encryption for stored OAuth tokens (Fernet). Plaintext tokens never reach the database."""
from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings


def _fernet(settings: Settings) -> Fernet:
    if not settings.token_encryption_key:
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY is not set. Generate one with: "
            'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
        )
    try:
        return Fernet(settings.token_encryption_key.encode())
    except ValueError:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key.") from None


def encrypt_text(settings: Settings, text: str) -> str:
    return _fernet(settings).encrypt(text.encode()).decode()


def decrypt_text(settings: Settings, token: str) -> str:
    try:
        return _fernet(settings).decrypt(token.encode()).decode()
    except InvalidToken:
        raise ValueError("Stored token cannot be decrypted (was TOKEN_ENCRYPTION_KEY changed?).") from None
