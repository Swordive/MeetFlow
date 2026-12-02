"""One-time e-mail codes (pure helpers: no database, no Redis)."""
import hashlib
import hmac
import secrets

CODE_LENGTH = 6


def generate_code() -> str:
    return f"{secrets.randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}"


def normalise_code(raw: str) -> str:
    """People type '123 456' or '123-456'; keep only the digits."""
    return "".join(ch for ch in raw if ch.isdigit())


def hash_code(secret: str, purpose: str, user_id: str, code: str) -> str:
    """The code is never stored; only this keyed hash, which is tied to the purpose and the user."""
    return hmac.new(secret.encode(), f"{purpose}:{user_id}:{code}".encode(), hashlib.sha256).hexdigest()


def codes_match(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b)
