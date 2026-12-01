import pathlib

def w(path, text):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.lstrip("\n"), encoding="utf-8")
    print("wrote", p)

w("tests/conftest.py", r'''
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models, ratelimit  # noqa: F401
from app.database import Base, get_db
from app.main import app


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
def client():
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
    ratelimit.clear_all()
    yield TestClient(app)
    app.dependency_overrides.clear()
''')

w("tests/test_day2.py", r'''
import threading

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Member
from app.security import hash_token, verify_pin
from app.services import RoomFull, create_room as svc_create, join_room as svc_join


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def create(client, name="Creator", pin="1234", room_name="Calc"):
    r = client.post("/rooms", json={"room_name": room_name, "display_name": name, "pin": pin})
    assert r.status_code == 201, r.text
    return r.json()


def join(client, code, name, pin="1234"):
    return client.post("/rooms/join", json={"code": code, "display_name": name, "pin": pin})


def test_create_room_returns_code_and_token(client):
    data = create(client)
    assert data["room"]["code"].startswith("BISON-") and len(data["room"]["code"]) == 14
    assert data["member"]["is_creator"] is True
    me = client.get("/rooms/me", headers=auth(data["token"])).json()
    assert me["room"]["name"] == "Calc"
    assert me["max_members"] == 5


def test_me_requires_valid_token(client):
    assert client.get("/rooms/me").status_code == 401
    assert client.get("/rooms/me", headers=auth("nonsense")).status_code == 401


def test_join_works_and_code_is_case_insensitive(client):
    code = create(client)["room"]["code"]
    r = join(client, code.lower(), "Bea")
    assert r.status_code == 201
    assert r.json()["member"]["is_creator"] is False
    assert join(client, "BISON-NOPE0000", "Cy").status_code == 404


def test_name_taken_is_case_insensitive(client):
    code = create(client, name="Ayo")["room"]["code"]
    assert join(client, code, "ayo").status_code == 409


def test_sixth_member_is_rejected(client):
    code = create(client)["room"]["code"]
    for i in range(4):
        assert join(client, code, f"Friend{i}").status_code == 201
    r = join(client, code, "TooMany")
    assert r.status_code == 409
    assert "full" in r.json()["detail"]


def test_pin_must_be_4_to_8_digits(client):
    body = {"room_name": "X", "display_name": "A"}
    assert client.post("/rooms", json={**body, "pin": "12"}).status_code == 422
    assert client.post("/rooms", json={**body, "pin": "abcd"}).status_code == 422


def test_reclaim_seat_replaces_token(client):
    code = create(client)["room"]["code"]
    old = join(client, code, "Bea", pin="4321").json()["token"]
    bad = client.post("/rooms/reclaim", json={"code": code, "display_name": "Bea", "pin": "0000"})
    assert bad.status_code == 401
    ok = client.post("/rooms/reclaim", json={"code": code, "display_name": "bea", "pin": "4321"})
    assert ok.status_code == 200
    new = ok.json()["token"]
    assert client.get("/rooms/me", headers=auth(old)).status_code == 401
    assert client.get("/rooms/me", headers=auth(new)).status_code == 200


def test_reclaim_locks_out_after_five_failures(client):
    code = create(client)["room"]["code"]
    join(client, code, "Bea", pin="4321")
    wrong = {"code": code, "display_name": "Bea", "pin": "0000"}
    for _ in range(5):
        assert client.post("/rooms/reclaim", json=wrong).status_code == 401
    right = {"code": code, "display_name": "Bea", "pin": "4321"}
    assert client.post("/rooms/reclaim", json=right).status_code == 429


def test_join_attempts_are_rate_limited(client):
    for _ in range(10):
        assert join(client, "BISON-NOPE0000", "Cy").status_code == 404
    assert join(client, "BISON-NOPE0000", "Cy").status_code == 429


def test_rotate_code_creator_only(client):
    data = create(client)
    old_code = data["room"]["code"]
    bea = join(client, old_code, "Bea").json()
    assert client.post("/rooms/rotate-code", headers=auth(bea["token"])).status_code == 403
    r = client.post("/rooms/rotate-code", headers=auth(data["token"]))
    assert r.status_code == 200
    new_code = r.json()["code"]
    assert new_code != old_code
    assert join(client, old_code, "Cy").status_code == 404
    assert join(client, new_code, "Cy").status_code == 201


def test_remove_member_frees_a_seat(client):
    data = create(client)
    code = data["room"]["code"]
    members = [join(client, code, f"F{i}").json() for i in range(4)]
    assert join(client, code, "Late").status_code == 409

    victim = members[0]
    assert client.delete(
        f"/rooms/members/{victim['member']['id']}", headers=auth(members[1]["token"])
    ).status_code == 403
    assert client.delete(
        f"/rooms/members/{data['member']['id']}", headers=auth(data["token"])
    ).status_code == 400
    assert client.delete(
        f"/rooms/members/{victim['member']['id']}", headers=auth(data["token"])
    ).status_code == 204
    assert client.get("/rooms/me", headers=auth(victim["token"])).status_code == 401
    assert join(client, code, "Late").status_code == 201


def test_cannot_remove_members_of_another_room(client):
    a = create(client, name="A", room_name="Room A")
    b = create(client, name="B", room_name="Room B")
    r = client.delete(f"/rooms/members/{b['member']['id']}", headers=auth(a["token"]))
    assert r.status_code == 404


def test_tokens_and_pins_are_not_stored_raw(db):
    _, member, token = svc_create(db, "R", "Ayo", "1234")
    assert member.token_hash == hash_token(token) != token
    assert "1234" not in member.pin_hash
    assert verify_pin("1234", member.pin_hash)
    assert not verify_pin("9999", member.pin_hash)


def test_cap_holds_under_concurrent_joins(tmp_path):
    """8 people join at the same instant; only 4 seats remain (creator has 1)."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 30}
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as s:
        room, _, _ = svc_create(s, "Race", "Creator", "1234")
        code = room.code

    results = []
    barrier = threading.Barrier(8)

    def worker(i):
        barrier.wait()
        with Session() as s:
            try:
                svc_join(s, code, f"User{i}", "1234", max_members=5)
                results.append("ok")
            except RoomFull:
                results.append("full")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 8
    assert results.count("ok") == 4
    assert results.count("full") == 4
    with Session() as s:
        assert s.scalar(select(func.count()).select_from(Member)) == 5
''')

print("PART C COMPLETE")