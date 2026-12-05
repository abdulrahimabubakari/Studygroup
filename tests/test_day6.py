import io
from urllib.parse import quote

import pytest
from PIL import Image

from app import security
from app.storage import LocalStorage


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


def jpeg(size=(400, 300), color="red", exif=False):
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    if exif:
        data = Image.Exif()
        data[0x010F] = "SecretCam"
        gps = data.get_ifd(0x8825)
        gps[1], gps[2], gps[3], gps[4] = "N", (38.0, 55.0, 0.0), "W", (77.0, 1.0, 0.0)
        img.save(buf, "JPEG", exif=data)
    else:
        img.save(buf, "JPEG")
    return buf.getvalue()


def post_photo(client, token, data, caption="", parent=None, client_id=None, ctype="image/jpeg"):
    headers = {**auth(token), "Content-Type": ctype}
    if caption:
        headers["X-Caption"] = quote(caption)
    if parent:
        headers["X-Parent-Id"] = str(parent)
    if client_id:
        headers["X-Client-Id"] = client_id
    return client.post("/rooms/photos", content=data, headers=headers)


def login(ws, token):
    ws.send_json({"type": "auth", "token": token})
    return ws.receive_json()


def until(ws, kind, limit=20):
    skipped = []
    for _ in range(limit):
        frame = ws.receive_json()
        if frame["type"] == kind:
            return frame, skipped
        skipped.append(frame)
    raise AssertionError(f"no {kind!r} frame; saw {skipped}")


def test_photo_question_is_created_and_viewable(client):
    a = create(client)
    r = post_photo(client, a["token"], jpeg(), caption="Q4: integrate by parts?")
    assert r.status_code == 201, r.text
    q = r.json()
    assert q["kind"] == "question" and q["text"] == "Q4: integrate by parts?"
    assert q["parent_id"] is None and q["resolved"] is False
    assert q["image_url"].startswith("/images/")

    img = client.get(q["image_url"])
    assert img.status_code == 200
    assert img.headers["content-type"] == "image/jpeg"
    assert "max-age" in img.headers["cache-control"]
    assert Image.open(io.BytesIO(img.content)).format == "JPEG"

    history = client.get("/rooms/messages", headers=auth(a["token"])).json()["messages"]
    assert [m["id"] for m in history] == [q["id"]]
    assert history[0]["image_url"].startswith("/images/")


def test_caption_with_non_ascii_survives(client):
    a = create(client)
    q = post_photo(client, a["token"], jpeg(), caption="café ∫ x dx").json()
    assert q["text"] == "café ∫ x dx"


def test_metadata_is_stripped_and_big_photos_shrink(client):
    a = create(client)
    big = Image.linear_gradient("L").resize((3200, 2400)).convert("RGB")
    buf = io.BytesIO()
    big.save(buf, "JPEG", quality=85)
    q = post_photo(client, a["token"], buf.getvalue()).json()
    stored = Image.open(io.BytesIO(client.get(q["image_url"]).content))
    assert max(stored.size) == 1600

    tagged = jpeg(exif=True)
    assert b"SecretCam" in tagged
    q = post_photo(client, a["token"], tagged).json()
    raw = client.get(q["image_url"]).content
    assert b"SecretCam" not in raw
    stored = Image.open(io.BytesIO(raw))
    assert len(stored.getexif()) == 0 and not stored.getexif().get_ifd(0x8825)


def test_bad_uploads_are_rejected(client):
    a = create(client)
    gif = io.BytesIO()
    Image.new("RGB", (10, 10)).save(gif, "GIF")
    for data in (b"not a photo at all", gif.getvalue(), b""):
        assert post_photo(client, a["token"], data).status_code == 400
    too_big = b"\xff\xd8" + b"0" * (5 * 1024 * 1024 + 10)
    assert post_photo(client, a["token"], too_big).status_code == 413
    assert client.get("/rooms/messages", headers=auth(a["token"])).json()["messages"] == []


def test_upload_needs_login(client):
    assert client.post("/rooms/photos", content=jpeg()).status_code == 401
    assert client.post("/rooms/photos", content=jpeg(), headers=auth("nope")).status_code == 401


def test_image_links_cannot_be_forged_or_reused(client):
    a = create(client)
    q = post_photo(client, a["token"], jpeg()).json()
    url = q["image_url"]
    path, query = url.split("?")
    params = dict(p.split("=") for p in query.split("&"))

    assert client.get(f"{path}?exp={params['exp']}&sig={'0' * 64}").status_code == 403
    assert client.get(f"{path}?exp={int(params['exp']) + 86400}&sig={params['sig']}").status_code == 403
    assert client.get(path).status_code == 403  # no signature at all
    other = f"/images/{q['id'] + 1}?exp={params['exp']}&sig={params['sig']}"
    assert client.get(other).status_code == 403  # a signature is for one photo only

    old_exp = 1_000_000
    stale = f"{path}?exp={old_exp}&sig={security._image_mac(q['id'], old_exp)}"
    assert client.get(stale).status_code == 403  # properly signed, but expired

    missing = security.image_url(9999)
    assert client.get(missing).status_code == 404


def test_answers_thread_under_their_question(client):
    a = create(client)
    b = join(client, a["room"]["code"], "Bea")
    q = post_photo(client, a["token"], jpeg(), caption="Help?").json()

    photo_answer = post_photo(client, b["token"], jpeg(color="blue"), caption="like this", parent=q["id"])
    assert photo_answer.status_code == 201
    assert photo_answer.json()["kind"] == "answer" and photo_answer.json()["parent_id"] == q["id"]

    with client.websocket_connect("/ws") as ws:
        login(ws, b["token"])
        ws.send_json({"type": "message", "text": "use parts twice", "parent_id": q["id"]})
        frame, _ = until(ws, "message")
        assert frame["message"]["kind"] == "answer" and frame["message"]["parent_id"] == q["id"]

        ws.send_json({"type": "message", "text": "just chatting"})
        chat, _ = until(ws, "message")
        assert chat["message"]["kind"] == "chat"

        ws.send_json({"type": "message", "text": "bad", "parent_id": chat["message"]["id"]})
        assert until(ws, "error")[0]["detail"]
        ws.send_json({"type": "message", "text": "bad", "parent_id": "7"})
        assert until(ws, "error")[0]["detail"]

    assert post_photo(client, b["token"], jpeg(), parent=chat["message"]["id"]).status_code == 400
    assert post_photo(client, b["token"], jpeg(), parent=99999).status_code == 400

    outsider = create(client, name="Outsider", room_name="Other room")
    assert post_photo(client, outsider["token"], jpeg(), parent=q["id"]).status_code == 400


def test_photos_reach_the_room_live(client):
    a = create(client)
    b = join(client, a["room"]["code"], "Bea")
    with client.websocket_connect("/ws") as wa, client.websocket_connect("/ws") as wb:
        login(wa, a["token"])
        login(wb, b["token"])
        r = post_photo(client, b["token"], jpeg(), caption="live", client_id="c-1")
        assert r.status_code == 201
        for ws in (wa, wb):
            frame, _ = until(ws, "message")
            assert frame["message"]["image_url"].startswith("/images/")
            assert frame["message"]["kind"] == "question"
            assert frame["client_id"] == "c-1"


def test_retrying_an_upload_does_not_post_twice(client):
    a = create(client)
    first = post_photo(client, a["token"], jpeg(), client_id="same")
    second = post_photo(client, a["token"], jpeg(), client_id="same")
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert len(client.get("/rooms/messages", headers=auth(a["token"])).json()["messages"]) == 1


def test_only_the_asker_or_creator_can_resolve(client):
    a = create(client)
    b = join(client, a["room"]["code"], "Bea")
    c = join(client, a["room"]["code"], "Cy")
    q = post_photo(client, b["token"], jpeg()).json()

    def resolve(token, mid, resolved=True):
        return client.post(f"/rooms/messages/{mid}/resolve", json={"resolved": resolved}, headers=auth(token))

    assert resolve(c["token"], q["id"]).status_code == 403
    with client.websocket_connect("/ws") as wc:
        login(wc, c["token"])
        done = resolve(b["token"], q["id"])
        assert done.status_code == 200 and done.json()["resolved"] is True
        update, _ = until(wc, "update")
        assert update["message"]["id"] == q["id"] and update["message"]["resolved"] is True

    assert resolve(a["token"], q["id"], resolved=False).json()["resolved"] is False  # the creator may reopen
    history = client.get("/rooms/messages", headers=auth(c["token"])).json()["messages"]
    assert history[0]["resolved"] is False

    with client.websocket_connect("/ws") as ws:
        login(ws, a["token"])
        ws.send_json({"type": "message", "text": "plain chat"})
        chat, _ = until(ws, "message")
    assert resolve(a["token"], chat["message"]["id"]).status_code == 404  # only questions
    assert resolve(a["token"], 99999).status_code == 404


def test_uploads_are_rate_limited(client):
    a = create(client)
    tiny = jpeg((40, 30))
    for _ in range(10):
        assert post_photo(client, a["token"], tiny).status_code == 201
    assert post_photo(client, a["token"], tiny).status_code == 429


def test_photos_outlive_a_removed_member(client):
    a = create(client)
    b = join(client, a["room"]["code"], "Bea")
    q = post_photo(client, b["token"], jpeg(), caption="mine").json()
    assert client.delete(f"/rooms/members/{b['member']['id']}", headers=auth(a["token"])).status_code == 204

    message = client.get("/rooms/messages", headers=auth(a["token"])).json()["messages"][0]
    assert message["sender_name"] == "Former member" and message["sender_id"] is None
    assert client.get(message["image_url"]).status_code == 200


def test_storage_refuses_path_tricks(tmp_path):
    s = LocalStorage(tmp_path)
    s.save("rooms/1/a.jpg", b"x")
    assert s.read("rooms/1/a.jpg") == b"x"
    for bad in ("../escape", "rooms/../../escape", "/abs/path", ""):
        with pytest.raises(ValueError):
            s.save(bad, b"nope")
        assert s.read(bad) is None
