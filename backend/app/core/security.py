"""Password hashing (Argon2id) and random session/CSRF tokens.

We never write our own crypto: argon2-cffi for passwords, `secrets` for tokens, hashlib for token hashes.
"""

import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# Argon2id with the library's recommended defaults (64 MiB memory, 3 passes). Each hash has its own random salt.
_hasher = PasswordHasher()

# Used when the email doesn't exist, so "unknown email" takes as long as "wrong password".
# Otherwise an attacker could tell which emails have accounts just by timing the response.
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def burn_verify_time(password: str) -> None:
    """Do a real Argon2 verify against a dummy hash and throw away the result."""
    verify_password(_DUMMY_HASH, password)


def password_needs_rehash(password_hash: str) -> bool:
    """True if the hash used weaker settings than today's. We re-hash on the next successful login."""
    return _hasher.check_needs_rehash(password_hash)


def new_token() -> str:
    """256 bits of randomness, URL-safe. Used for session and CSRF tokens."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Sessions are stored as SHA-256 of the cookie value. A stolen DB dump can't be replayed as cookies.

    A plain fast hash is fine here (unlike passwords) because the token is already 256 random bits.
    """
    return hashlib.sha256(token.encode()).hexdigest()
