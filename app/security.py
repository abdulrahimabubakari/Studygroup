"""Tokens and room codes. A token is random and stored only as a SHA-256 hash."""
import hashlib
import secrets

# No 0/O/1/I/L so codes are easy to read aloud and type.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def generate_room_code() -> str:
    return "BISON-" + "".join(secrets.choice(_ALPHABET) for _ in range(8))


def normalize_code(code: str) -> str:
    return code.strip().upper()


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
