import pathlib

def w(path, text):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.lstrip("\n"), encoding="utf-8")
    print("wrote", p)

w("app/security.py", r'''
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
''')

w("app/ratelimit.py", r'''
"""Tiny in-memory sliding-window limiter. Fine for one server process;
use Redis if you ever run several."""
import threading
import time
from collections import defaultdict, deque


class SlidingWindow:
    def __init__(self, max_events: int, window_seconds: float):
        self.max_events = max_events
        self.window = window_seconds
        self._events = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key, now):
        q = self._events[key]
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def blocked(self, key) -> bool:
        with self._lock:
            return len(self._prune(key, time.monotonic())) >= self.max_events

    def record(self, key) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune(key, now).append(now)

    def reset(self, key) -> None:
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


create_limiter = SlidingWindow(10, 600)       # room creations per IP
join_limiter = SlidingWindow(10, 60)          # join attempts per IP
reclaim_fail_limiter = SlidingWindow(5, 900)  # failed reclaims per code+name


def clear_all() -> None:
    for limiter in (create_limiter, join_limiter, reclaim_fail_limiter):
        limiter.clear()
''')

w("app/schemas.py", r'''
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
RoomName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
Pin = Annotated[str, StringConstraints(pattern=r"^\d{4,8}$")]


class CreateRoomIn(BaseModel):
    room_name: RoomName
    display_name: Name
    pin: Pin


class JoinIn(BaseModel):
    code: Code
    display_name: Name
    pin: Pin


class ReclaimIn(JoinIn):
    pass


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    display_name: str
    is_creator: bool


class RoomOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    code: str


class SessionOut(BaseModel):
    token: str
    room: RoomOut
    member: MemberOut


class MeOut(BaseModel):
    room: RoomOut
    member: MemberOut
    members: list[MemberOut]
    max_members: int
''')

print("PART A COMPLETE")