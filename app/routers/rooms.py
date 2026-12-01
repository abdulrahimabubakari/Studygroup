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
