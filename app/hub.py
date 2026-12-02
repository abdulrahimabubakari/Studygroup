"""Who is connected to which room, and how to reach them.

One process, in memory. If you ever run several server processes you will need
something shared (Redis pub/sub) instead of this."""
from fastapi import WebSocket


class RoomHub:
    def __init__(self) -> None:
        self._rooms: dict[int, dict[WebSocket, int]] = {}  # room id -> {socket: member id}
        self._doomed: set[WebSocket] = set()  # sockets whose member was just removed

    def reset(self) -> None:
        self._rooms.clear()
        self._doomed.clear()

    def add(self, room_id: int, ws: WebSocket, member_id: int) -> None:
        self._rooms.setdefault(room_id, {})[ws] = member_id

    def remove(self, room_id: int, ws: WebSocket) -> None:
        sockets = self._rooms.get(room_id)
        if sockets is not None:
            sockets.pop(ws, None)
            if not sockets:
                del self._rooms[room_id]
        self._doomed.discard(ws)

    def online_ids(self, room_id: int) -> list[int]:
        return sorted(set(self._rooms.get(room_id, {}).values()))

    def is_doomed(self, ws: WebSocket) -> bool:
        return ws in self._doomed

    def mark_removed(self, room_id: int, member_id: int) -> None:
        """Called when the creator removes someone. Their open sockets are cut off
        the next time anything is broadcast (or the moment they try to send)."""
        for ws, mid in list(self._rooms.get(room_id, {}).items()):
            if mid == member_id:
                self._doomed.add(ws)

    async def broadcast(self, room_id: int, payload: dict, exclude: WebSocket | None = None) -> None:
        for ws in list(self._rooms.get(room_id, {})):
            if ws is exclude:
                continue
            if ws in self._doomed:
                await self._drop(room_id, ws)
                continue
            try:
                await ws.send_json(payload)
            except Exception:
                self.remove(room_id, ws)  # dead connection

    async def _drop(self, room_id: int, ws: WebSocket) -> None:
        self.remove(room_id, ws)
        try:
            await ws.send_json({"type": "removed"})
            await ws.close(code=4403)
        except Exception:
            pass


hub = RoomHub()
