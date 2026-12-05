"""Chat helpers: message formatting and the small database jobs the sockets and
upload endpoints need.

Those are async, so each job here opens its own short-lived session and is run
in a worker thread (see app/routers/chat.py and app/routers/photos.py)."""
import uuid
from datetime import datetime, timezone

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import database, images, security
from app import storage as store
from app.models import Member, Message


class BadParent(Exception):
    """An answer must point at a question in the same room."""


class NotFound(Exception):
    pass


class NotAllowed(Exception):
    pass


class MessageOut(BaseModel):
    id: int
    sender_id: int | None
    sender_name: str
    kind: str
    text: str | None
    image_url: str | None
    parent_id: int | None
    resolved: bool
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
        "image_url": security.image_url(message.id) if message.image_path else None,
        "parent_id": message.parent_id,
        "resolved": bool(message.resolved),
        "created_at": iso_utc(message.created_at),
    }


def lookup_member(token: str) -> dict | None:
    db = database.SessionLocal()
    try:
        member = db.scalar(select(Member).where(Member.token_hash == security.hash_token(token)))
        if member is None:
            return None
        return {"id": member.id, "display_name": member.display_name, "room_id": member.room_id}
    finally:
        db.close()


def _require_question(db: Session, room_id: int, parent_id: int) -> None:
    parent = db.get(Message, parent_id)
    if parent is None or parent.room_id != room_id or parent.kind != "question":
        raise BadParent()


def save_message(member_id: int, room_id: int, text: str, parent_id: int | None = None) -> dict | None:
    """Store a text message, or a text answer when parent_id is given.
    Returns None if the member is gone (removed)."""
    db = database.SessionLocal()
    try:
        member = db.get(Member, member_id)
        if member is None or member.room_id != room_id:
            return None
        kind = "chat"
        if parent_id is not None:
            _require_question(db, room_id, parent_id)
            kind = "answer"
        message = Message(room_id=room_id, sender_id=member_id, kind=kind, text=text, parent_id=parent_id)
        db.add(message)
        db.commit()
        return serialize(message, member.display_name)
    finally:
        db.close()


def create_photo(member_id: int, room_id: int, data: bytes, caption: str, parent_id: int | None) -> dict | None:
    """A photo question, or a photo answer when parent_id is given. Raises
    images.BadImage for a bad file. Returns None if the member is gone."""
    jpeg = images.process_image(data)  # the slow part, done before touching the database
    db = database.SessionLocal()
    try:
        member = db.get(Member, member_id)
        if member is None or member.room_id != room_id:
            return None
        kind = "question"
        if parent_id is not None:
            _require_question(db, room_id, parent_id)
            kind = "answer"
        key = f"rooms/{room_id}/{uuid.uuid4().hex}.jpg"
        store.storage.save(key, jpeg)
        try:
            message = Message(
                room_id=room_id, sender_id=member_id, kind=kind, text=caption or None,
                image_path=key, parent_id=parent_id,
            )
            db.add(message)
            db.commit()
        except Exception:
            db.rollback()
            store.storage.delete(key)  # don't leave a file nobody can reach
            raise
        return serialize(message, member.display_name)
    finally:
        db.close()


def set_resolved(member_id: int, room_id: int, is_creator: bool, message_id: int, resolved: bool) -> dict:
    """Only the person who asked, or the room creator, can mark a question resolved."""
    db = database.SessionLocal()
    try:
        message = db.get(Message, message_id)
        if message is None or message.room_id != room_id or message.kind != "question":
            raise NotFound()
        if message.sender_id != member_id and not is_creator:
            raise NotAllowed()
        message.resolved = resolved
        db.commit()
        name = db.scalar(select(Member.display_name).where(Member.id == message.sender_id))
        return serialize(message, name)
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
