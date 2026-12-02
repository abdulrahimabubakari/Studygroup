"""Chat helpers: message formatting and the small database jobs the socket needs.

The socket handler is async, so each job here opens its own short-lived session
and is run in a worker thread (see app/routers/chat.py)."""
from datetime import datetime, timezone

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import database
from app.models import Member, Message
from app.security import hash_token


class MessageOut(BaseModel):
    id: int
    sender_id: int | None
    sender_name: str
    kind: str
    text: str | None
    created_at: str


class MessagesOut(BaseModel):
    messages: list[MessageOut]
    has_more: bool


def iso_utc(dt: datetime) -> str:
    """SQLite hands back naive datetimes; ours are always UTC. Always end in Z so
    browsers don't mistake them for local time."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def serialize(message: Message, sender_name: str | None) -> dict:
    return {
        "id": message.id,
        "sender_id": message.sender_id,
        "sender_name": sender_name or "Former member",
        "kind": message.kind,
        "text": message.text,
        "created_at": iso_utc(message.created_at),
    }


def lookup_member(token: str) -> dict | None:
    db = database.SessionLocal()
    try:
        member = db.scalar(select(Member).where(Member.token_hash == hash_token(token)))
        if member is None:
            return None
        return {"id": member.id, "display_name": member.display_name, "room_id": member.room_id}
    finally:
        db.close()


def save_message(member_id: int, room_id: int, text: str) -> dict | None:
    """Store a chat message. Returns None if the member is gone (removed)."""
    db = database.SessionLocal()
    try:
        member = db.get(Member, member_id)
        if member is None or member.room_id != room_id:
            return None
        message = Message(room_id=room_id, sender_id=member_id, kind="chat", text=text)
        db.add(message)
        db.commit()
        return serialize(message, member.display_name)
    finally:
        db.close()


def fetch_messages(db: Session, room_id: int, before: int | None, after: int | None, limit: int):
    """Messages oldest-first. `after` pages forward (catching up after a dropped
    connection); otherwise newest page first, or the page before `before`.
    has_more means there are more in the direction you are paging."""
    query = (
        select(Message, Member.display_name)
        .outerjoin(Member, Message.sender_id == Member.id)
        .where(Message.room_id == room_id)
    )
    if after is not None:
        rows = db.execute(query.where(Message.id > after).order_by(Message.id.asc()).limit(limit + 1)).all()
        has_more = len(rows) > limit
        rows = rows[:limit]
    else:
        if before is not None:
            query = query.where(Message.id < before)
        rows = db.execute(query.order_by(Message.id.desc()).limit(limit + 1)).all()
        has_more = len(rows) > limit
        rows = list(reversed(rows[:limit]))
    return [serialize(message, name) for message, name in rows], has_more
