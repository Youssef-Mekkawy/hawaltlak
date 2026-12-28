"""Things an attacker would try. Each one worked, or could have, before it was fixed."""
import hashlib
import io
import json
import shutil
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import pytest
from fake import draw
from fastapi.testclient import TestClient

from hawaltlak import guard
from hawaltlak.server import create_app
from hawaltlak.store import SCHEMA, Store, connect, copy_rows

PASSWORD = "coffee ladder blue train"
jpg = lambda **k: cv2.imencode(".jpg", draw(**k))[1].tobytes()


@pytest.fixture
def new(tmp_path):
    made = []

    def make(name):
        store = Store(tmp_path / name)
        made.append(store)
        c = TestClient(create_app(store), base_url="http://127.0.0.1", headers={"X-Hawaltlak": "1"}, raise_server_exceptions=False)
        c.store = store
        return c
    yield make
    for s in made:
        s.close()


def add(c, data):
    assert '"added"' in c.post("/api/import", files=[("files", ("a.jpg", data))]).text


def test_many_pins_at_the_same_moment(new):
    c = new("a")
    c.put("/api/backups/password", json={"password": PASSWORD})
    c.put("/api/pin", json={"new": "482159"})
    c.post("/api/lock")
    with ThreadPoolExecutor(30) as pool:
        r = list(pool.map(lambda i: c.post("/api/unlock", json={"pin": f"{i:04d}"}).json()["error"], range(40)))
    assert r.count("bad_pin") == 5 and r.count("pin_wait") == 35


def test_every_call_is_closed_while_locked(new):
    c = new("a")
    c.put("/api/backups/password", json={"password": PASSWORD})
    c.put("/api/pin", json={"new": "482159"})
    c.post("/api/lock")
    before_pin = {"/api/ping", "/api/show", "/api/lock", "/api/unlock", "/api/forgot"}
    calls = [(m, r.path) for r in c.app.routes for m in getattr(r, "methods", None) or [] if r.path.startswith("/api") and r.path not in before_pin]
    assert len(calls) > 20
    for method, path in calls:
        assert c.request(method, path.replace("{pid}", "1").replace("{person}", "1").replace("{key}", "language")).status_code == 401, path


@pytest.mark.parametrize("sql", [
    "UPDATE payments SET problems='x'", "UPDATE payments SET problems='[]'", "UPDATE payments SET options='{\"a\":NaN}'", "UPDATE payments SET amount='abc'",
    "UPDATE payments SET amount=-5", "UPDATE payments SET date='soon'", "UPDATE payments SET receiver_type='<b>'", "UPDATE payments SET boxes='{\"x\":[1]}'",
    "UPDATE pictures SET sha='../../x'", "INSERT INTO settings VALUES('me','x')", "INSERT INTO settings VALUES('not_same','[1]')",
    "CREATE TRIGGER t AFTER INSERT ON payments BEGIN DELETE FROM payments; END", "[1]", '{"id":5}'])
def test_a_harmful_backup_changes_nothing(new, sql, tmp_path):
    source, target = new("source"), new("target")
    add(source, jpg())
    add(target, jpg(reference="100200300777"))
    source.put("/api/backups/password", json={"password": PASSWORD})
    z = source.post("/api/backup").content
    d = tmp_path / "zip"
    zipfile.ZipFile(io.BytesIO(z)).extractall(d)
    if sql[0] in "[{":
        (d / "key.json").write_text(sql)
    else:
        db = connect(d / "hawaltlak.db", source.store.vault.database)
        db.execute(sql)
        db.commit()
        db.close()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as made:
        for f in d.rglob("*"):
            if f.is_file():
                made.write(f, f.relative_to(d).as_posix())
    before = target.get("/api/state").json()
    r = target.post("/api/backups/upload", files={"file": ("b.zip", out.getvalue())}, data={"password": PASSWORD})
    assert r.status_code == 422, r.text
    assert target.get("/api/state").json() == before


def test_old_unused_files_are_encrypted_or_removed_too(new, tmp_path):
    c, old = new("a"), tmp_path / "old"
    used, unused = jpg(), jpg(reference="100200300999")
    add(c, used)
    (old / "pictures").mkdir(parents=True)
    db = connect(old / "hawaltlak.db")
    db.executescript(SCHEMA)
    copy_rows(c.store.db, db)
    db.close()
    shutil.copy(old / "hawaltlak.db", old / "backup.tmp.db")
    for data in (used, unused):
        (old / "pictures" / (hashlib.sha256(data).hexdigest() + ".jpg")).write_bytes(data)
    (old / "pictures" / (hashlib.sha256(unused).hexdigest() + ".part")).write_bytes(unused)
    s = Store(old)
    assert s.read_picture(hashlib.sha256(unused).hexdigest()) == unused
    s.close()
    for f in old.rglob("*"):
        assert not f.is_file() or not f.read_bytes().startswith((b"SQLite format", b"\xff\xd8\xff")), f.name


@pytest.mark.parametrize("change", [{"options": {"a": float("nan")}}, {"problems": {"a": float("inf")}}, {"boxes": {"x": [float("inf"), 1, 1, 1]}}, {"boxes": {"x": [1e300, 1, 1, 1]}}])
def test_impossible_numbers_from_a_file(change):
    with pytest.raises(ValueError):
        guard._payment({**guard.read(jpg()).to_dict(), **change})


def test_damaged_data_can_be_restored_from_the_page(new, tmp_path):
    c = new("a")
    add(c, jpg())
    name = c.post("/api/backups").json()["files"][0]["name"]
    c.store.close()
    f = tmp_path / "a" / "hawaltlak.db"
    data = bytearray(f.read_bytes())
    for i in range(5000, len(data), 4096):
        data[i] ^= 1
    f.write_bytes(data)
    c = new("a")
    state = c.get("/api/state").json()
    assert state["damaged"] and state["payments"] == [] and (tmp_path / "a" / state["damaged"]).read_bytes() == data
    assert c.post("/api/backups/restore", json={"name": name}).status_code == 200
    state = c.get("/api/state").json()
    assert len(state["payments"]) == 1 and not state["damaged"]


def test_strange_settings_and_amounts(new):
    c = new("a")
    add(c, jpg())
    for body in ("NaN", "[" * 100_000, "nonsense", '"' + "x" * 9000 + '"'):
        assert c.put("/api/settings/filters", content=body).status_code == 422
    assert c.patch("/api/payments/1", content='{"amount": Infinity}', headers={"Content-Type": "application/json"}).status_code == 422
    assert c.get("/api/state").status_code == 200


def test_arabic_digits(new):
    c = new("a")
    add(c, jpg())
    for easy in ("١٢٣٤", "٠٠٠٠", "١٩٩٩"):
        assert c.put("/api/pin", json={"new": easy}).status_code == 422
    c.put("/api/backups/password", json={"password": PASSWORD})
    c.put("/api/pin", json={"new": "٤٨٢١٥٩"})
    c.post("/api/lock")
    assert c.post("/api/unlock", json={"pin": "482159"}).status_code == 200
    c.post("/api/me", json={"account": "٠١٠٠٠٠٠٠٠٤٤"})
    assert any("01000000044" in p["accounts"] for p in c.get("/api/state").json()["people"].values())
    r = c.patch("/api/payments/1", json={"reference": "١٠٠٢٠٠٣٠٠٤٦٠"})
    assert r.json()["reference"] == "100200300460"
