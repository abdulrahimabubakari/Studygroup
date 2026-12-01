import pathlib

def w(path, text):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.lstrip("\n"), encoding="utf-8")
    print("wrote", p)

w("app/services.py", r'''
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
''')

w("app/deps.py", r'''
from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Member
from app.security import hash_token


def get_current_member(
    authorization: str | None = Header(default=None), db: Session = Depends(get_db)
) -> Member:
    unauthorized = HTTPException(
        status_code=401, detail="Missing or invalid token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized
    token = authorization[7:].strip()
    member = db.scalar(select(Member).where(Member.token_hash == hash_token(token)))
    if member is None:
        raise unauthorized
    return member


def require_creator(member: Member = Depends(get_current_member)) -> Member:
    if not member.is_creator:
        raise HTTPException(status_code=403, detail="Only the room creator can do that")
    return member
''')

w("app/routers/__init__.py", "")

w("app/routers/rooms.py", r'''
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app import ratelimit, services
from app.config import settings
from app.database import get_db
from app.deps import get_current_member, require_creator
from app.models import Member
from app.schemas import (
    CreateRoomIn, JoinIn, MemberOut, MeOut, ReclaimIn, RoomOut, SessionOut,
)

router = APIRouter(prefix="/rooms", tags=["rooms"])


def _ip(request: Request) -> str:
    # Behind a proxy (Day 12) this must read X-Forwarded-For, or every user
    # will share one IP and one rate limit.
    return request.client.host if request.client else "unknown"


def _throttle(limiter, key: str) -> None:
    if limiter.blocked(key):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in a bit.")
    limiter.record(key)


def _session(room, member, token) -> SessionOut:
    return SessionOut(
        token=token,
        room=RoomOut.model_validate(room),
        member=MemberOut.model_validate(member),
    )


@router.post("", response_model=SessionOut, status_code=201)
def create_room(body: CreateRoomIn, request: Request, db: Session = Depends(get_db)):
    _throttle(ratelimit.create_limiter, _ip(request))
    room, member, token = services.create_room(db, body.room_name, body.display_name, body.pin)
    return _session(room, member, token)


@router.post("/join", response_model=SessionOut, status_code=201)
def join_room(body: JoinIn, request: Request, db: Session = Depends(get_db)):
    _throttle(ratelimit.join_limiter, _ip(request))
    try:
        room, member, token = services.join_room(
            db, body.code, body.display_name, body.pin, settings.max_room_members
        )
    except services.RoomNotFound:
        raise HTTPException(status_code=404, detail="Room not found")
    except services.RoomFull:
        raise HTTPException(status_code=409, detail="This room is full")
    except services.NameTaken:
        raise HTTPException(status_code=409, detail="That name is already taken in this room")
    return _session(room, member, token)


@router.post("/reclaim", response_model=SessionOut)
def reclaim(body: ReclaimIn, db: Session = Depends(get_db)):
    key = f"{body.code.strip().upper()}:{body.display_name.lower()}"
    if ratelimit.reclaim_fail_limiter.blocked(key):
        raise HTTPException(status_code=429, detail="Too many failed attempts. Try again later.")
    try:
        room, member, token = services.reclaim_seat(db, body.code, body.display_name, body.pin)
    except services.BadCredentials:
        ratelimit.reclaim_fail_limiter.record(key)
        raise HTTPException(status_code=401, detail="Wrong code, name, or PIN")
    ratelimit.reclaim_fail_limiter.reset(key)
    return _session(room, member, token)


@router.get("/me", response_model=MeOut)
def me(member: Member = Depends(get_current_member)):
    room = member.room
    return MeOut(
        room=RoomOut.model_validate(room),
        member=MemberOut.model_validate(member),
        members=[MemberOut.model_validate(m) for m in room.members],
        max_members=settings.max_room_members,
    )


@router.post("/rotate-code", response_model=RoomOut)
def rotate_code(creator: Member = Depends(require_creator), db: Session = Depends(get_db)):
    return services.rotate_code(db, creator.room)


@router.delete("/members/{member_id}", status_code=204)
def remove_member(
    member_id: int, creator: Member = Depends(require_creator), db: Session = Depends(get_db)
):
    if member_id == creator.id:
        raise HTTPException(status_code=400, detail="You can't remove yourself")
    target = db.get(Member, member_id)
    if target is None or target.room_id != creator.room_id:
        raise HTTPException(status_code=404, detail="Member not found")
    db.delete(target)
    db.commit()
    return Response(status_code=204)
''')

w("app/main.py", r'''
from fastapi import FastAPI

from app.routers import rooms

app = FastAPI(title="Study Group")
app.include_router(rooms.router)


@app.get("/health")
def health():
    return {"status": "ok"}
''')

print("PART B COMPLETE")