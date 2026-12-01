import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.main import app
from app.models import Course, Member, Message, Room, StudySession


def test_health():
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def make_room(db, code="BISON-TEST0001"):
    room = Room(name="Calc study", code=code)
    db.add(room)
    db.commit()
    return room


def make_member(db, room, name, token):
    m = Member(room_id=room.id, display_name=name, token_hash=token, pin_hash="x")
    db.add(m)
    db.commit()
    return m


def test_room_codes_are_unique(db):
    make_room(db, "AAA")
    with pytest.raises(IntegrityError):
        make_room(db, "AAA")


def test_display_name_unique_per_room_but_not_across_rooms(db):
    r1, r2 = make_room(db, "R1"), make_room(db, "R2")
    make_member(db, r1, "Jordan", "t1")
    make_member(db, r2, "Jordan", "t2")  # different room: fine
    with pytest.raises(IntegrityError):
        make_member(db, r1, "Jordan", "t3")


def test_question_answer_threading(db):
    room = make_room(db)
    a = make_member(db, room, "Ayo", "t1")
    b = make_member(db, room, "Bea", "t2")
    q = Message(room_id=room.id, sender_id=a.id, kind="question", image_path="q.jpg")
    db.add(q)
    db.commit()
    ans = Message(room_id=room.id, sender_id=b.id, kind="answer", parent_id=q.id, text="Use IBP")
    db.add(ans)
    db.commit()
    assert ans.parent_id == q.id


def test_deleting_room_cascades(db):
    room = make_room(db)
    m = make_member(db, room, "Ayo", "t1")
    db.add_all([Course(member_id=m.id, name="MATH 156", semester="Spring 2027"),
                StudySession(member_id=m.id, room_id=room.id)])
    db.commit()
    db.delete(room)
    db.commit()
    assert db.query(Member).count() == 0
    assert db.query(Course).count() == 0
    assert db.query(StudySession).count() == 0
