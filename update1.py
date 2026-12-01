import pathlib

def w(path, text, mode="w"):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, mode, encoding="utf-8", newline="\n") as f:
        f.write(text.lstrip("\n"))
    print("wrote" if mode == "w" else "appended to", p)

def patch(path, old, new):
    p = pathlib.Path(path)
    t = p.read_text(encoding="utf-8")
    if old not in t:
        raise SystemExit("Could not patch " + str(path) + ": expected text not found")
    p.write_text(t.replace(old, new), encoding="utf-8", newline="\n")
    print("patched", p)

patch("app/models.py", r'''    pin_hash: Mapped[str] = mapped_column(String(128))  # for reclaiming a seat
''', r'''''')

patch("tests/test_day1.py", r''', pin_hash="x"''', r'''''')

patch("static/sw.js", r'''"sg-shell-v1"''', r'''"sg-shell-v2"''')

w("app/security.py", r'''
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

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


create_limiter = SlidingWindow(10, 600)  # room creations per IP
join_limiter = SlidingWindow(10, 60)     # join attempts per IP (the code is the only secret)


def clear_all() -> None:
    for limiter in (create_limiter, join_limiter):
        limiter.clear()
''')

w("app/schemas.py", r'''
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
RoomName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]


class CreateRoomIn(BaseModel):
    room_name: RoomName
    display_name: Name


class JoinIn(BaseModel):
    code: Code
    display_name: Name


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

w("app/services.py", r'''
"""Room logic, kept free of FastAPI so it can be tested directly."""
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Member, Room
from app.security import generate_room_code, generate_token, hash_token, normalize_code


class RoomNotFound(Exception):
    pass


class RoomFull(Exception):
    pass


class NameTaken(Exception):
    pass


def unique_code(db: Session) -> str:
    for _ in range(10):
        code = generate_room_code()
        if db.scalar(select(Room.id).where(Room.code == code)) is None:
            return code
    raise RuntimeError("Could not generate a unique room code")


def _find_room(db: Session, code: str) -> Room:
    room = db.scalar(select(Room).where(Room.code == normalize_code(code)))
    if room is None:
        raise RoomNotFound()
    return room


def _name_taken(db: Session, room_id: int, name: str) -> bool:
    found = db.scalar(
        select(Member.id).where(
            Member.room_id == room_id, func.lower(Member.display_name) == name.lower()
        )
    )
    return found is not None


def create_room(db: Session, room_name: str, display_name: str):
    token = generate_token()
    room = Room(name=room_name, code=unique_code(db))
    db.add(room)
    db.flush()
    member = Member(
        room_id=room.id, display_name=display_name, token_hash=hash_token(token), is_creator=True
    )
    db.add(member)
    db.commit()
    return room, member, token


def join_room(db: Session, code: str, display_name: str, max_members: int):
    room = _find_room(db, code)
    token = generate_token()

    # Take a write lock on this room's row. Concurrent joins now queue up here,
    # so the count below can't be stale. (Postgres: row lock until commit.
    # SQLite: whole-database write lock.) The update itself changes nothing.
    db.execute(
        update(Room).where(Room.id == room.id).values(name=Room.name)
        .execution_options(synchronize_session=False)
    )
    count = db.scalar(select(func.count()).select_from(Member).where(Member.room_id == room.id))
    if count >= max_members:
        db.rollback()
        raise RoomFull()
    if _name_taken(db, room.id, display_name):
        db.rollback()
        raise NameTaken()

    member = Member(room_id=room.id, display_name=display_name, token_hash=hash_token(token))
    db.add(member)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise NameTaken()
    return room, member, token


def rotate_code(db: Session, room: Room) -> Room:
    room.code = unique_code(db)
    db.commit()
    return room
''')

print("PART 1 OF 6 COMPLETE")