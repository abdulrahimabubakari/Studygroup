"""Tokens, PINs and room codes. Tokens are random and stored only as a SHA-256
hash. PINs are stored with scrypt (slow, salted) because they are short."""
import hashlib
import hmac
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


def _scrypt(pin: str, salt: bytes) -> bytes:
    return hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)


def hash_pin(pin: str) -> str:
    salt = secrets.token_bytes(16)
    return salt.hex() + "$" + _scrypt(pin, salt).hex()


def verify_pin(pin: str, stored: str) -> bool:
    try:
        salt_hex, hash_hex = stored.split("$")
        expected = _scrypt(pin, bytes.fromhex(salt_hex)).hex()
    except ValueError:
        return False
    return hmac.compare_digest(expected, hash_hex)
