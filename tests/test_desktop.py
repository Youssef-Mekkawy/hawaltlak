import json

import cv2
import pytest
from fake import draw
from fastapi.testclient import TestClient

from hawaltlak.desktop import Desktop, recovery_app
from hawaltlak.server import create_app
from hawaltlak.store import Store
from hawaltlak.vault import KeyLost


class Fake(Desktop):
    """A window where the person always chooses `answer`."""
    answer: list = []

    def _dialog(self, kind, **options):
        return self.answer


@pytest.fixture
def app(tmp_path):
    store, desktop = Store(tmp_path / "data"), Fake()
    client = TestClient(create_app(store, desktop), base_url="http://127.0.0.1", headers={"X-Hawaltlak": "1"})
    client.desktop, client.store = desktop, store
    yield client
    store.close()


def test_only_the_window_gets_in(app):
    for path in ("/", "/api/state", "/api/lock", "/?key=wrong"):
        assert app.get(path).status_code == 403
    assert app.get("/api/ping").json()["window"]
    app.store.set_setting("look", "mode=dark&lang=en")
    r = app.get("/?key=" + app.desktop.key, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/#mode=dark&lang=en"
    assert app.get("/").status_code == 200 and app.get("/api/state").status_code == 200


def test_pick_and_save_with_the_system_windows(app, tmp_path):
    app.get("/?key=" + app.desktop.key)
    folder = tmp_path / "صور"
    folder.mkdir()
    (folder / "a.jpg").write_bytes(cv2.imencode(".jpg", draw())[1].tobytes())
    (folder / "notes.txt").write_text("no")
    app.desktop.answer = [folder]
    picked = app.post("/api/desktop/pick/folder").json()
    assert picked["count"] == 1
    assert '"added"' in app.post("/api/desktop/import", json={"ticket": picked["ticket"]}).text
    app.desktop.answer = [tmp_path / "my list"]
    ticket = app.post("/api/desktop/save", json={"name": "Hawaltlak.pdf"}).json()["ticket"]
    assert app.put("/api/desktop/save/" + ticket, content=b"%PDF").status_code == 200
    assert (tmp_path / "my list.pdf").read_bytes() == b"%PDF"
    assert app.put("/api/desktop/save/" + ticket, content=b"again").status_code == 404  # a ticket works once
    app.desktop.answer = []
    assert app.post("/api/desktop/save", json={"name": "x.pdf"}).json() == {"ticket": ""}


def test_forgot_the_pin(app):
    app.get("/?key=" + app.desktop.key)
    app.store.vault.set_password("long enough 1")
    app.put("/api/pin", json={"new": "482159"})
    app.post("/api/lock")
    assert app.post("/api/desktop/folder").status_code == 401
    assert app.post("/api/forgot", json={"password": "wrong"}).json()["error"] == "bad_password"
    assert app.post("/api/forgot", json={"password": "long enough 1"}).status_code == 200
    assert not app.get("/api/lock").json()["pin"]


def test_recovery_page(tmp_path):
    s = Store(tmp_path)
    s.vault.set_password("long enough 1")
    s.close()
    file, desktop, opened = tmp_path / "key.json", Desktop(), []
    saved = json.loads(file.read_text())
    saved.pop("file", None)
    file.write_text(json.dumps({**saved, "windows": "AAAA"}))  # a key this account cannot open
    with pytest.raises((KeyLost, AttributeError)):
        Store(tmp_path)
    page = TestClient(recovery_app(desktop, file, opened.append), base_url="http://127.0.0.1", follow_redirects=False)
    assert page.get("/").status_code == 403
    assert "password" in page.get("/?key=" + desktop.key).text
    assert "Wrong" in page.post("/recover", data={"secret": "no"}).text and not opened
    assert page.post("/recover", data={"secret": "long enough 1"}).status_code == 303 and opened
    Store(tmp_path).close()


def test_opening_again_right_after_closing():
    import socket
    from hawaltlak.desktop import _socket
    first = _socket(0)
    port = first.getsockname()[1]
    first.listen()
    client = socket.create_connection(("127.0.0.1", port))
    server, _ = first.accept()
    server.close(), client.close(), first.close()
    again = _socket(port)
    assert again.getsockname()[1] == port  # not another port
    again.listen()
    third = _socket(port)
    assert third.getsockname()[1] != port  # in use: take a free one
    again.close(), third.close()
