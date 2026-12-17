from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


class PasswordPolicyError(ValueError):
    """Raised when a password violates the configured password policy."""


def _build_hasher(
    time_cost: int = 3,
    memory_cost: int = 65536,
    parallelism: int = 4,
) -> PasswordHasher:
    return PasswordHasher(
        time_cost=time_cost,
        memory_cost=memory_cost,
        parallelism=parallelism,
        hash_len=32,
        salt_len=16,
        type=Type.ID,
    )


def validate_password_policy(password: str, min_length: int = 10) -> None:
    """Validate password strength without logging or exposing the password."""
    if not isinstance(password, str) or not password or password.strip() == "":
        raise PasswordPolicyError("Password is required.")
    if len(password) < min_length:
        raise PasswordPolicyError(f"Password must be at least {min_length} characters long.")
    if len(password) > 128:
        raise PasswordPolicyError("Password must not exceed 128 characters.")
    has_letter = any(ch.isalpha() for ch in password)
    has_digit_or_symbol = any(ch.isdigit() or not ch.isalnum() for ch in password)
    if not (has_letter and has_digit_or_symbol):
        raise PasswordPolicyError("Password must include at least one letter and one number or symbol.")


def hash_password(
    password: str,
    *,
    min_length: int = 10,
    time_cost: int = 3,
    memory_cost: int = 65536,
    parallelism: int = 4,
) -> str:
    """Validate policy and hash a password using Argon2id with a secure random salt."""
    validate_password_policy(password, min_length=min_length)
    hasher = _build_hasher(time_cost=time_cost, memory_cost=memory_cost, parallelism=parallelism)
    return hasher.hash(password)


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Safely verify a password against a stored Argon2id hash."""
    if not isinstance(password, str) or not password:
        return False
    if not isinstance(stored_hash, str) or not stored_hash.startswith("$argon2id$"):
        return False
    hasher = _build_hasher()
    try:
        return bool(hasher.verify(stored_hash, password))
    except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError, TypeError):
        return False


def needs_rehash(
    stored_hash: str | None,
    *,
    time_cost: int = 3,
    memory_cost: int = 65536,
    parallelism: int = 4,
) -> bool:
    """Return True if a valid Argon2id hash should be rehashed under current parameters."""
    if not isinstance(stored_hash, str) or not stored_hash.startswith("$argon2id$"):
        return False
    hasher = _build_hasher(time_cost=time_cost, memory_cost=memory_cost, parallelism=parallelism)
    try:
        return bool(hasher.check_needs_rehash(stored_hash))
    except (InvalidHashError, VerificationError, ValueError, TypeError):
        return False
