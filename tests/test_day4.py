import pytest
from starlette.websockets import WebSocketDisconnect


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def create(client, name="Creator", room_name="Calc"):
    r = client.post("/rooms", json={"room_name": room_name, "display_name": name})
    assert r.status_code == 201, r.text
    return r.json()


def join(client, code, name):
    r = client.post("/rooms/join", json={"code": code, "display_name": name})
    assert r.status_code == 201, r.text
    return r.json()


def login(ws, token):
    ws.send_json({"type": "auth", "token": token})
    return ws.receive_json()


def until(ws, kind, limit=20):
    """Read frames until one of this type shows up. Returns (frame, frames skipped)."""
    skipped = []
    for _ in range(limit):
        frame = ws.receive_json()
        if frame["type"] == kind:
            return frame, skipped
        skipped.append(frame)
    raise AssertionError(f"no {kind!r} frame; saw {skipped}")


def say(ws, text, client_id=None):
    ws.send_json({"type": "message", "text": text, "client_id": client_id})
    frame, _ = until(ws, "message")
    return frame["message"]


def test_auth_then_ready(client):
    data = create(client)
    with client.websocket_connect("/ws") as ws:
        ready = login(ws, data["token"])
    assert ready["type"] == "ready"
    assert ready["you"]["display_name"] == "Creator"
    assert ready["online"] == [data["member"]["id"]]


def test_bad_token_is_rejected(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "token": "nope"})
        with pytest.raises(WebSocketDisconnect) as err:
            ws.receive_json()
    assert err.value.code == 4401


def test_first_frame_must_be_auth(client):
    data = create(client)
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "message", "text": "hi", "token": data["token"]})
        with pytest.raises(WebSocketDisconnect) as err:
            ws.receive_json()
    assert err.value.code == 4401


def test_message_reaches_everyone_and_is_saved(client):
    a = create(client)
    b = join(client, a["room"]["code"], "Bea")
    with client.websocket_connect("/ws") as wa, client.websocket_connect("/ws") as wb:
        login(wa, a["token"])
        ready_b = login(wb, b["token"])
        assert ready_b["online"] == sorted([a["member"]["id"], b["member"]["id"]])
        presence, _ = until(wa, "presence")
        assert len(presence["online"]) == 2

        sent = say(wa, "  hello  ", client_id="c1")
        got, _ = until(wb, "message")
        assert got["message"]["text"] == "hello"
        assert got["message"]["sender_name"] == "Creator"
        assert got["message"]["id"] == sent["id"]
        assert got["client_id"] == "c1"

    history = client.get("/rooms/messages", headers=auth(b["token"])).json()
    assert [m["text"] for m in history["messages"]] == ["hello"]
    assert history["messages"][0]["created_at"].endswith("Z")


def test_history_pages_back_and_catches_up(client):
    a = create(client)
    b = join(client, a["room"]["code"], "Bea")
    with client.websocket_connect("/ws") as ws:
        login(ws, a["token"])
        ids = [say(ws, f"m{i}")["id"] for i in range(5)]

    h = auth(b["token"])

    def texts(url):
        body = client.get(url, headers=h).json()
        return [m["text"] for m in body["messages"]], body["has_more"]

    assert texts("/rooms/messages?limit=2") == (["m3", "m4"], True)
    assert texts(f"/rooms/messages?limit=2&before={ids[3]}") == (["m1", "m2"], True)
    assert texts(f"/rooms/messages?limit=2&before={ids[1]}") == (["m0"], False)
    assert texts(f"/rooms/messages?after={ids[2]}") == (["m3", "m4"], False)
    assert client.get("/rooms/messages?before=5&after=1", headers=h).status_code == 400


def test_history_is_private_to_the_room(client):
    a = create(client, room_name="Room A")
    other = create(client, name="Outsider", room_name="Room B")
    with client.websocket_connect("/ws") as ws:
        login(ws, a["token"])
        say(ws, "secret")
    assert client.get("/rooms/messages", headers=auth(other["token"])).json()["messages"] == []
    assert client.get("/rooms/messages").status_code == 401


def test_bad_input_gets_an_error_but_keeps_the_socket_open(client):
    data = create(client)
    with client.websocket_connect("/ws") as ws:
        login(ws, data["token"])
        for bad in (
            {"type": "message", "text": "   "},
            {"type": "message", "text": "x" * 2001},
            {"type": "nonsense"},
        ):
            ws.send_json(bad)
            assert ws.receive_json()["type"] == "error"
        ws.send_text("this is not json")
        assert ws.receive_json()["type"] == "error"
        assert say(ws, "still here")["text"] == "still here"


def test_flooding_is_slowed_down(client):
    data = create(client)
    with client.websocket_connect("/ws") as ws:
        login(ws, data["token"])
        for i in range(21):
            ws.send_json({"type": "message", "text": f"m{i}"})
        kinds = [ws.receive_json()["type"] for _ in range(21)]
    assert kinds.count("message") == 20
    assert kinds.count("error") == 1


def test_removed_member_is_cut_off(client):
    a = create(client)
    b = join(client, a["room"]["code"], "Bea")
    with client.websocket_connect("/ws") as wa, client.websocket_connect("/ws") as wb:
        login(wa, a["token"])
        login(wb, b["token"])
        until(wa, "presence")

        r = client.delete(f"/rooms/members/{b['member']['id']}", headers=auth(a["token"]))
        assert r.status_code == 204
        say(wa, "after removal")

        _, skipped = until(wb, "removed")
        assert all(frame["type"] != "message" for frame in skipped)
        with pytest.raises(WebSocketDisconnect) as err:
            wb.receive_json()
        assert err.value.code == 4403


def test_removed_member_cannot_send(client):
    a = create(client)
    b = join(client, a["room"]["code"], "Bea")
    with client.websocket_connect("/ws") as wa, client.websocket_connect("/ws") as wb:
        login(wa, a["token"])
        login(wb, b["token"])
        until(wa, "presence")
        client.delete(f"/rooms/members/{b['member']['id']}", headers=auth(a["token"]))

        wb.send_json({"type": "message", "text": "ghost"})
        until(wb, "removed")
        with pytest.raises(WebSocketDisconnect) as err:
            wb.receive_json()
        assert err.value.code == 4403

    assert client.get("/rooms/messages", headers=auth(a["token"])).json()["messages"] == []


def test_old_messages_survive_a_removed_member(client):
    a = create(client)
    b = join(client, a["room"]["code"], "Bea")
    with client.websocket_connect("/ws") as wb:
        login(wb, b["token"])
        say(wb, "I was here")
    client.delete(f"/rooms/members/{b['member']['id']}", headers=auth(a["token"]))

    message = client.get("/rooms/messages", headers=auth(a["token"])).json()["messages"][0]
    assert message["text"] == "I was here"
    assert message["sender_name"] == "Former member"
    assert message["sender_id"] is None
