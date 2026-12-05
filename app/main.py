import mimetypes
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.routers import chat, photos, rooms

# Windows can map .js to text/plain via the registry, which makes browsers
# refuse to register the service worker. Pin the types we rely on.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("application/json", ".json")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="Study Group")
app.include_router(rooms.router)
app.include_router(chat.router)
app.include_router(photos.router)


@app.get("/health")
def health():
    return {"status": "ok"}


# Must stay LAST: it matches every path the routes above did not handle.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
