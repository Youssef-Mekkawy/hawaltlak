import json
import re

import pytest
from fastapi.testclient import TestClient

from hawaltlak.desktop import Desktop, recovery_app
from hawaltlak import limit as limits
from hawaltlak.server import create_app
from hawaltlak.store import Store, connect
from hawaltlak.vault import KeyLost, Vault

PASSWORD = "coffee ladder blue train"


class Clock:
    def __init__(self):
        self.wall, self.steady = 1_800_000_000.0, 1000.0

    def time(self):
        return self.wall

    def monotonic(self):
        return self.steady

    def pass_(self, seconds):
        self.wall += seconds
        self.steady += seconds


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(limits, "time", c)
    return c


def site(folder, vault=None, **more):
    try:
        s = Store(folder, vault=vault)
    except KeyLost as e:  # the start page would ask for the PIN
        assert e.mode == "pin"
        s = Store(folder, vault=Vault.recover(folder / "key.json", "482159", "pin"))
    c = TestClient(create_app(s, **more), base_url="http://127.0.0.1", headers={"X-Hawaltlak": "1"})
    c.store = s
    return c


def test_waits_5_10_30_60_minutes_and_a_restart_does_not_help(tmp_path, clock):
    c = site(tmp_path)
    c.put("/api/backups/password", json={"password": PASSWORD})
    c.put("/api/pin", json={"new": "482159"})
    c.post("/api/lock")
    guess = lambda pin="999999": c.post("/api/unlock", json={"pin": pin}).json()
    assert [guess()["tries"] for _ in range(5)] == [4, 3, 2, 1, 0]
    for minutes in (5, 10, 30, 60, 60):
        assert guess("482159")["error"] == "pin_wait"  # even the right one
        clock.pass_(minutes * 60 - 5)
        c.store.close()
        clock.steady = 0  # the app, or the PC, was started again
        c = site(tmp_path)
        assert guess("482159") == {"error": "pin_wait", "seconds": 5}
        assert c.get("/api/lock").json()["wait"] == 5
        clock.pass_(6)
        assert guess()["error"] == "bad_pin"
    clock.pass_(3601)
    assert guess("482159") == {}
    c.post("/api/lock")
    assert guess()["tries"] == 4  # a right PIN starts the count again
    c.store.close()


def test_moving_the_clock(tmp_path, clock):
    c = site(tmp_path)
    c.put("/api/backups/password", json={"password": PASSWORD})
    c.put("/api/pin", json={"new": "482159"})
    c.post("/api/lock")
    for _ in range(5):
        c.post("/api/unlock", json={"pin": "999999"})
    clock.wall += 9999  # forward while the app is open: does not help
    assert c.post("/api/unlock", json={"pin": "482159"}).json()["error"] == "pin_wait"
    clock.wall -= 10 ** 7  # back: never a longer wait than normal
    assert c.post("/api/unlock", json={"pin": "482159"}).json()["seconds"] <= 300
    clock.pass_(301)
    assert c.post("/api/unlock", json={"pin": "482159"}).status_code == 200
    c.store.close()


def test_wrong_pins_do_not_block_the_password(tmp_path, clock):
    c = site(tmp_path)
    c.put("/api/backups/password", json={"password": PASSWORD})
    c.put("/api/pin", json={"new": "482159"})
    c.post("/api/lock")
    for _ in range(6):
        c.post("/api/unlock", json={"pin": "999999"})
    assert c.post("/api/forgot", json={"password": PASSWORD}).status_code == 200
    c.store.close()


def test_strong_lock_leaves_no_way_without_the_password(tmp_path):
    c = site(tmp_path / "a")
    assert c.put("/api/strong", json={"on": True}).json()["error"] == "set_password"
    c.put("/api/backups/password", json={"password": PASSWORD})
    c.put("/api/pin", json={"new": "482159"})
    assert c.put("/api/strong", json={"on": True, "password": "wrong"}).json()["error"] == "bad_password"
    assert c.put("/api/strong", json={"on": True, "password": PASSWORD}).json() == {"strong": True}
    assert c.get("/api/state").status_code == 200  # the person who turned it on stays in
    assert c.put("/api/pin", json={"new": "482159"}).json()["error"] == "strong_on"
    c.store.set_setting("language", "en")
    key = c.store.vault._key
    c.post("/api/lock")
    assert c.get("/api/state").status_code == 401
    assert c.post("/api/unlock", json={"pin": "482159"}).json()["error"] == "bad_password"
    assert c.post("/api/unlock", json={"pin": PASSWORD}).status_code == 200
    assert c.put("/api/backups/password", json={"password": "another good one"}).json()["error"] == "bad_password"  # needs the old one
    c.store.close()

    # What an attacker with a changed program has: every file, and no password.
    file = tmp_path / "a" / "key.json"
    saved = json.loads(file.read_text())
    assert set(saved) == {"strong", "password"}
    for f in (tmp_path / "a").rglob("*"):
        if f.is_file():
            assert key not in f.read_bytes() and key.hex().encode() not in f.read_bytes()
    with pytest.raises(KeyLost):
        Store(tmp_path / "a")
    for changed in ({**saved, "strong": False}, {k: v for k, v in saved.items() if k != "strong"}):
        file.write_text(json.dumps(changed))
        with pytest.raises(KeyLost):
            Store(tmp_path / "a")
    file.write_text(json.dumps(saved))
    with pytest.raises(Exception):
        connect(tmp_path / "a" / "hawaltlak.db", "00" * 32).execute("SELECT * FROM settings").fetchall()

    c = site(tmp_path / "a", Vault.recover(file, PASSWORD))
    assert c.store.setting("language") == "en" and set(json.loads(file.read_text())) == {"strong", "password"}
    c.post("/api/unlock", json={"pin": PASSWORD})
    assert c.put("/api/strong", json={"on": False, "password": PASSWORD}).json() == {"strong": False}
    c.store.close()
    Store(tmp_path / "a").close()  # opens by itself again


def test_the_start_page_has_the_same_limit(tmp_path, clock):
    s = Store(tmp_path)
    s.vault.set_password(PASSWORD)
    s.vault.set_strong()
    s.close()
    opened = []
    new = lambda: TestClient(recovery_app(d, tmp_path / "key.json", opened.append, "password"), base_url="http://127.0.0.1", follow_redirects=False)
    d = Desktop()
    page = new()
    page.get("/?key=" + d.key)
    for i in range(5):
        assert "Wrong" in page.post("/recover", data={"secret": "no"}).text
    page = new()  # started again
    page.get("/?key=" + d.key)
    assert re.search("Wait 5 min", page.post("/recover", data={"secret": PASSWORD}).text) and not opened
    clock.pass_(301)
    assert page.post("/recover", data={"secret": PASSWORD}).status_code == 303
    window = TestClient(create_app(Store(tmp_path, vault=opened[0]), d, opened=True), base_url="http://127.0.0.1", headers={"X-Hawaltlak": "1"})
    window.get("/?key=" + d.key)
    assert window.get("/api/state").status_code == 200  # does not ask twice
    window.post("/api/lock")
    window.get("/?key=" + d.key)
    assert window.get("/api/state").status_code == 401  # only the first time


def test_the_pin_opens_the_key_and_nothing_else_skips_it(tmp_path):
    c = site(tmp_path)
    assert c.put("/api/pin", json={"new": "482159"}).json()["error"] == "set_password"  # first a way back in
    c.put("/api/backups/password", json={"password": PASSWORD})
    c.put("/api/pin", json={"new": "482159"})
    c.store.set_setting("language", "en")
    key = c.store.vault._key
    c.store.close()
    file = tmp_path / "key.json"
    saved = json.loads(file.read_text())
    assert set(saved) == {"pin", "password"}
    assert all(key not in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())
    for changed in ({"password": saved["password"]}, {**saved, "strong": True}):  # take the lock out of the file
        file.write_text(json.dumps(changed))
        with pytest.raises(KeyLost):
            Store(tmp_path)
    file.write_text(json.dumps(saved))
    with pytest.raises(ValueError):
        Vault.recover(file, "482158", "pin")
    s = Store(tmp_path, vault=Vault.recover(file, "482159", "pin"))
    assert s.setting("language") == "en" and s.vault.mode == "pin"
    s.close()
    s = Store(tmp_path, vault=Vault.recover(file, PASSWORD))  # forgotten: the password removes the PIN
    assert s.vault.mode == ""
    s.close()


def test_no_command_removes_the_pin(tmp_path, capsys):
    from pathlib import Path
    from hawaltlak.cli import main
    assert main(["--remove-pin"]) == 1
    root = Path(__file__).parents[1] / "hawaltlak"
    for f in root.rglob("*"):
        if f.suffix in (".py", ".js", ".html"):
            assert "remove-pin" not in f.read_text("utf-8"), f.name
    c = site(tmp_path)
    assert "command" not in c.get("/api/lock").json()
    c.store.close()


def test_a_pin_from_the_older_version_is_upgraded(tmp_path):
    from hawaltlak.lock import _hash
    c = site(tmp_path)
    c.put("/api/backups/password", json={"password": PASSWORD})
    c.store.set_setting("pin", {"salt": "00" * 16, "hash": _hash("482159", "00" * 16)})
    assert c.get("/api/state").status_code == 401
    assert c.post("/api/unlock", json={"pin": "1111"}).json()["error"] == "bad_pin" and c.store.vault.mode == ""
    assert c.post("/api/unlock", json={"pin": "482159"}).status_code == 200
    assert c.store.vault.mode == "pin" and c.store.setting("pin") is None
    c.store.close()


def test_the_start_page_with_a_pin(tmp_path, clock):
    s = Store(tmp_path)
    s.vault.set_password(PASSWORD)
    s.vault.set_pin("482159")
    s.close()
    opened, d = [], Desktop()
    page = TestClient(recovery_app(d, tmp_path / "key.json", opened.append, "pin"), base_url="http://127.0.0.1", follow_redirects=False)
    assert "Forgot" in page.get("/?key=" + d.key).text
    for _ in range(5):
        assert "Wrong PIN" in page.post("/recover", data={"secret": "999999", "kind": "pin"}).text
    assert "Wait 5 min" in page.post("/recover", data={"secret": "482159", "kind": "pin"}).text and not opened
    assert "Wrong password" in page.post("/recover", data={"secret": "482159", "kind": "password"}).text
    assert page.post("/recover", data={"secret": PASSWORD, "kind": "password"}).status_code == 303
    assert opened[0].mode == ""
