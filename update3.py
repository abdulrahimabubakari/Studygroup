import pathlib

def w(path, text, mode="w"):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, mode, encoding="utf-8", newline="\n") as f:
        f.write(text.lstrip("\n"))
    print("wrote" if mode == "w" else "appended to", p)

w("tests/test_day2.py", r'''
import threading

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Member
from app.security import hash_token
from app.services import RoomFull, create_room as svc_create, join_room as svc_join


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def create(client, name="Creator", room_name="Calc"):
    r = client.post("/rooms", json={"room_name": room_name, "display_name": name})
    assert r.status_code == 201, r.text
    return r.json()


def join(client, code, name):
    return client.post("/rooms/join", json={"code": code, "display_name": name})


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
    r = join(client, code, "ayo")
    assert r.status_code == 409
    assert "already taken" in r.json()["detail"]


def test_sixth_member_is_rejected(client):
    code = create(client)["room"]["code"]
    for i in range(4):
        assert join(client, code, f"Friend{i}").status_code == 201
    r = join(client, code, "TooMany")
    assert r.status_code == 409
    assert "full" in r.json()["detail"]


def test_blank_nickname_is_rejected(client):
    assert client.post("/rooms", json={"room_name": "X", "display_name": "   "}).status_code == 422
    code = create(client)["room"]["code"]
    assert join(client, code, "   ").status_code == 422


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


def test_tokens_are_not_stored_raw(db):
    _, member, token = svc_create(db, "R", "Ayo")
    assert member.token_hash == hash_token(token) != token


def test_cap_holds_under_concurrent_joins(tmp_path):
    """8 people join at the same instant; only 4 seats remain (creator has 1)."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 30}
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as s:
        room, _, _ = svc_create(s, "Race", "Creator")
        code = room.code

    results = []
    barrier = threading.Barrier(8)

    def worker(i):
        barrier.wait()
        with Session() as s:
            try:
                svc_join(s, code, f"User{i}", max_members=5)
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

print("PART 3 OF 6 COMPLETE")