import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app import messages, ratelimit
from app.database import get_db
from app.deps import get_current_member
from app.hub import hub
from app.models import Member

router = APIRouter(tags=["chat"])

AUTH_TIMEOUT = 10        # seconds to send the auth frame after connecting
MAX_TEXT = 2000
CLOSE_UNAUTHORIZED = 4401
CLOSE_REMOVED = 4403


@router.get("/rooms/messages", response_model=messages.MessagesOut)
def history(
    before: int | None = Query(default=None, ge=1),
    after: int | None = Query(default=None, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    member: Member = Depends(get_current_member),
    db: Session = Depends(get_db),
):
    if before is not None and after is not None:
        raise HTTPException(status_code=400, detail="Use either before or after, not both")
    found, has_more = messages.fetch_messages(db, member.room_id, before, after, limit)
    return {"messages": found, "has_more": has_more}


async def _receive(ws: WebSocket, timeout: float | None = None):
    """Next frame as ("json", data), ("bad", None) or ("closed", None)."""
    message = await asyncio.wait_for(ws.receive(), timeout)
    if message["type"] == "websocket.disconnect":
        return "closed", None
    text = message.get("text")
    if text is None:
        return "bad", None
    try:
        return "json", json.loads(text)
    except ValueError:
        return "bad", None


async def _authenticate(ws: WebSocket):
    """The token travels in the first frame, never in the URL (URLs end up in logs)."""
    try:
        kind, data = await _receive(ws, AUTH_TIMEOUT)
    except asyncio.TimeoutError:
        await ws.close(code=CLOSE_UNAUTHORIZED)
        return None
    if kind == "closed":
        return None
    if (kind != "json" or not isinstance(data, dict) or data.get("type") != "auth"
            or not isinstance(data.get("token"), str)):
        await ws.close(code=CLOSE_UNAUTHORIZED)
        return None
    member = await run_in_threadpool(messages.lookup_member, data["token"])
    if member is None:
        await ws.close(code=CLOSE_UNAUTHORIZED)
    return member


def _presence(room_id: int) -> dict:
    return {"type": "presence", "online": hub.online_ids(room_id)}


async def _error(ws: WebSocket, detail: str) -> None:
    await ws.send_json({"type": "error", "detail": detail})


async def _kick(ws: WebSocket, room_id: int) -> None:
    hub.remove(room_id, ws)
    try:
        await ws.send_json({"type": "removed"})
        await ws.close(code=CLOSE_REMOVED)
    except Exception:
        pass


async def _chat_loop(ws: WebSocket, member: dict) -> None:
    room_id = member["room_id"]
    while True:
        kind, data = await _receive(ws)
        if kind == "closed":
            return
        if hub.is_doomed(ws):
            await _kick(ws, room_id)
            return
        if kind != "json" or not isinstance(data, dict):
            await _error(ws, "Messages must be JSON.")
            continue

        frame_type = data.get("type")
        if frame_type == "ping":
            await ws.send_json({"type": "pong"})
            continue
        if frame_type != "message":
            await _error(ws, "Unknown message type.")
            continue

        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            await _error(ws, "Write something first.")
            continue
        text = text.strip()
        if len(text) > MAX_TEXT:
            await _error(ws, f"Messages can be up to {MAX_TEXT} characters.")
            continue
        if ratelimit.chat_limiter.blocked(member["id"]):
            await _error(ws, "Slow down a little.")
            continue
        ratelimit.chat_limiter.record(member["id"])

        parent_id = data.get("parent_id")
        if parent_id is not None and (not isinstance(parent_id, int) or isinstance(parent_id, bool)):
            await _error(ws, "That answer isn't attached to a question.")
            continue
        try:
            saved = await run_in_threadpool(messages.save_message, member["id"], room_id, text, parent_id)
        except messages.BadParent:
            await _error(ws, "That question isn't here any more.")
            continue
        if saved is None:  # removed since they connected
            await _kick(ws, room_id)
            return

        client_id = data.get("client_id")
        if not isinstance(client_id, str) or len(client_id) > 64:
            client_id = None
        await hub.broadcast(room_id, {"type": "message", "message": saved, "client_id": client_id})


@router.websocket("/ws")
async def chat_socket(ws: WebSocket):
    await ws.accept()
    member = await _authenticate(ws)
    if member is None:
        return
    room_id = member["room_id"]
    hub.add(room_id, ws, member["id"])
    try:
        await ws.send_json({
            "type": "ready",
            "you": {"id": member["id"], "display_name": member["display_name"]},
            "online": hub.online_ids(room_id),
        })
        await hub.broadcast(room_id, _presence(room_id), exclude=ws)
        await _chat_loop(ws, member)
    finally:
        hub.remove(room_id, ws)
        await hub.broadcast(room_id, _presence(room_id))
