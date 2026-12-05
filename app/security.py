"""Tokens and room codes. A token is random and stored only as a SHA-256 hash."""
import hashlib
import hmac
import secrets
import time

from app.config import settings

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


def _image_mac(message_id: int, exp: int) -> str:
    key = settings.secret_key.encode()
    return hmac.new(key, f"img:{message_id}:{exp}".encode(), hashlib.sha256).hexdigest()


def image_url(message_id: int, now: float | None = None) -> str:
    """A signed link to one photo. <img> tags can't send a login token, so the link
    itself is the proof. It only ever goes to people already inside the room.
    The expiry is rounded to the day, so the URL stays the same all day and the
    browser can cache the photo; it works for 24 to 48 hours."""
    now = time.time() if now is None else now
    exp = (int(now) // 86400 + 2) * 86400
    return f"/images/{message_id}?exp={exp}&sig={_image_mac(message_id, exp)}"


def verify_image(message_id: int, exp: int, sig: str, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    return exp > now and hmac.compare_digest(_image_mac(message_id, exp), sig)
