from fastapi import FastAPI

app = FastAPI(title="Study Group")


@app.get("/health")
def health():
    return {"status": "ok"}
