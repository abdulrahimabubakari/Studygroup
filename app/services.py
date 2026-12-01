"""Room logic, kept free of FastAPI so it can be tested directly."""
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Member, Room
from app.security import (
    generate_room_code, generate_token, hash_pin, hash_token, normalize_code, verify_pin,
)


class RoomNotFound(Exception):
    pass


class RoomFull(Exception):
    pass


class NameTaken(Exception):
    pass


class BadCredentials(Exception):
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


def create_room(db: Session, room_name: str, display_name: str, pin: str):
    token = generate_token()
    room = Room(name=room_name, code=unique_code(db))
    db.add(room)
    db.flush()
    member = Member(
        room_id=room.id, display_name=display_name, token_hash=hash_token(token),
        pin_hash=hash_pin(pin), is_creator=True,
    )
    db.add(member)
    db.commit()
    return room, member, token


def join_room(db: Session, code: str, display_name: str, pin: str, max_members: int):
    room = _find_room(db, code)
    token = generate_token()
    pin_hash = hash_pin(pin)  # slow work happens BEFORE we take the lock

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

    member = Member(
        room_id=room.id, display_name=display_name, token_hash=hash_token(token),
        pin_hash=pin_hash,
    )
    db.add(member)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise NameTaken()
    return room, member, token


def reclaim_seat(db: Session, code: str, display_name: str, pin: str):
    """Issue a fresh token for an existing member. The old device is logged out."""
    try:
        room = _find_room(db, code)
    except RoomNotFound:
        raise BadCredentials()
    member = db.scalar(
        select(Member).where(
            Member.room_id == room.id, func.lower(Member.display_name) == display_name.lower()
        )
    )
    if member is None or not verify_pin(pin, member.pin_hash):
        raise BadCredentials()
    token = generate_token()
    member.token_hash = hash_token(token)
    db.commit()
    return room, member, token


def rotate_code(db: Session, room: Room) -> Room:
    room.code = unique_code(db)
    db.commit()
    return room
