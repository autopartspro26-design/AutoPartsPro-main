import hashlib
import hmac
import secrets
import uuid


def generate_refresh_token() -> tuple[str, str]:
    """Generate a 256-bit opaque refresh token and its SHA-256 hex digest."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_opaque_token(raw_token)


def hash_opaque_token(raw_token: str) -> str:
    """Compute the SHA-256 hex digest of an opaque token (never for passwords)."""
    if not isinstance(raw_token, str) or not raw_token:
        raise ValueError("Token must be a non-empty string.")
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_opaque_token(raw_token: str, expected_hash: str) -> bool:
    """Constant-time comparison between a raw opaque token and a stored SHA-256 hex digest."""
    if not isinstance(raw_token, str) or not raw_token:
        return False
    if not isinstance(expected_hash, str) or len(expected_hash) != 64:
        return False
    computed = hash_opaque_token(raw_token)
    return hmac.compare_digest(computed, expected_hash.lower())


def generate_family_id() -> str:
    """Generate a 36-character UUID4 family identifier for refresh-token rotation chains."""
    return str(uuid.uuid4())
