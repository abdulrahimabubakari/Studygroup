"""Photo questions and answers: upload, signed viewing, resolving."""
from collections import OrderedDict
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app import images, messages, ratelimit, security
from app import storage as store
from app.database import get_db
from app.deps import get_current_member
from app.hub import hub
from app.models import Member, Message

router = APIRouter(tags=["photos"])

MAX_CAPTION = 500
_RECENT_MAX = 200
# (member id, client id) -> the message already created. If a phone loses the
# reply and retries, it gets the same message back instead of posting twice.
_recent: OrderedDict = OrderedDict()


def reset_recent() -> None:
    _recent.clear()


def _remember(key, saved: dict) -> None:
    _recent[key] = saved
    while len(_recent) > _RECENT_MAX:
        _recent.popitem(last=False)


@router.post("/rooms/photos", status_code=201)
async def upload_photo(request: Request, response: Response, member: Member = Depends(get_current_member)):
    """Body is the raw photo. Details travel in headers so the file needs no
    multipart parsing: X-Caption (percent-encoded), X-Parent-Id (to answer a
    question), X-Client-Id (so retries are safe)."""
    member_id, room_id = member.id, member.room_id
    if ratelimit.photo_limiter.blocked(member_id):
        raise HTTPException(status_code=429, detail="Slow down a little. Try again in a minute.")

    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > images.MAX_BYTES + 64 * 1024:
        raise HTTPException(status_code=413, detail=images.TOO_LARGE)

    caption = unquote(request.headers.get("x-caption", "")).strip()[:MAX_CAPTION]
    client_id = request.headers.get("x-client-id", "")[:64] or None
    parent_id = None
    parent_raw = request.headers.get("x-parent-id", "")
    if parent_raw:
        if not parent_raw.isdigit():
            raise HTTPException(status_code=400, detail="That question isn't here any more.")
        parent_id = int(parent_raw)

    if client_id and (member_id, client_id) in _recent:
        response.status_code = 200
        return _recent[(member_id, client_id)]

    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > images.MAX_BYTES:
            raise HTTPException(status_code=413, detail=images.TOO_LARGE)
    ratelimit.photo_limiter.record(member_id)

    try:
        saved = await run_in_threadpool(messages.create_photo, member_id, room_id, bytes(data), caption, parent_id)
    except images.BadImage as e:
        raise HTTPException(status_code=400, detail=str(e))
    except messages.BadParent:
        raise HTTPException(status_code=400, detail="That question isn't here any more.")
    if saved is None:
        raise HTTPException(status_code=403, detail="You're not in this room any more.")

    if client_id:
        _remember((member_id, client_id), saved)
    await hub.broadcast(room_id, {"type": "message", "message": saved, "client_id": client_id})
    return saved


@router.get("/images/{message_id}")
def view_image(message_id: int, exp: int = 0, sig: str = "", db: Session = Depends(get_db)):
    if not security.verify_image(message_id, exp, sig):
        raise HTTPException(status_code=403, detail="This link has expired.")
    message = db.get(Message, message_id)
    data = store.storage.read(message.image_path) if message is not None and message.image_path else None
    if data is None:
        raise HTTPException(status_code=404, detail="Not found.")
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )


class ResolveIn(BaseModel):
    resolved: bool = True


@router.post("/rooms/messages/{message_id}/resolve")
async def resolve(message_id: int, body: ResolveIn, member: Member = Depends(get_current_member)):
    member_id, room_id, is_creator = member.id, member.room_id, member.is_creator
    try:
        saved = await run_in_threadpool(messages.set_resolved, member_id, room_id, is_creator, message_id, body.resolved)
    except messages.NotFound:
        raise HTTPException(status_code=404, detail="Question not found.")
    except messages.NotAllowed:
        raise HTTPException(status_code=403, detail="Only the person who asked, or the room creator, can do that.")
    await hub.broadcast(room_id, {"type": "update", "message": saved})
    return saved
