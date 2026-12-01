from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_index_is_served_and_links_manifest():
    r = client.get("/")
    assert r.status_code == 200
    assert "Study Group" in r.text
    assert "manifest.json" in r.text


def test_manifest_is_installable():
    r = client.get("/manifest.json")
    assert r.status_code == 200
    m = r.json()
    assert m["display"] == "standalone"
    assert m["start_url"] == "/"
    assert {"192x192", "512x512"} <= {i["sizes"] for i in m["icons"]}
    for icon in m["icons"]:
        assert client.get(icon["src"]).status_code == 200


def test_service_worker_is_served_as_javascript():
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]


def test_static_mount_does_not_shadow_the_api():
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/rooms/me").status_code == 401
    assert client.get("/docs").status_code == 200
