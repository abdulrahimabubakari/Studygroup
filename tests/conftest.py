import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import database, models, ratelimit  # noqa: F401
from app import storage as store
from app.database import Base, get_db
from app.hub import hub
from app.main import app
from app.routers import photos


def _memory_engine():
    # app.database already turns SQLite foreign keys on for every engine.
    return create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )


@pytest.fixture()
def db():
    engine = _memory_engine()
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


@pytest.fixture()
def client(monkeypatch, tmp_path):
    engine = _memory_engine()
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    # The websocket opens its own short sessions, so point those at the test DB too.
    monkeypatch.setattr(database, "SessionLocal", Session)
    monkeypatch.setattr(store, "storage", store.LocalStorage(tmp_path / "uploads"))
    ratelimit.clear_all()
    hub.reset()
    photos.reset_recent()
    yield TestClient(app)
    app.dependency_overrides.clear()
