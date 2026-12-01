from fastapi import FastAPI

from app.routers import rooms

app = FastAPI(title="Study Group")
app.include_router(rooms.router)


@app.get("/health")
def health():
    return {"status": "ok"}
