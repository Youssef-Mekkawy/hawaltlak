import hashlib
import io
import json
import re
import zipfile

import cv2
import pypdfium2 as pdfium
import pytest
from fake import draw, iban
from fastapi.testclient import TestClient
from fpdf import FPDF
from openpyxl import load_workbook

from hawaltlak.store import SCHEMA, Store, connect
from hawaltlak.vault import KeyLost, Vault
from hawaltlak.pictures import cover_private, decode, expand
from hawaltlak.server import create_app

JPEG = [cv2.IMWRITE_JPEG_QUALITY, 92]
jpg = lambda **k: cv2.imencode(".jpg", draw(**k), JPEG)[1].tobytes()


@pytest.fixture
def site(tmp_path):
    store = Store(tmp_path / "data")
    client = TestClient(create_app(store), base_url="http://127.0.0.1:8321", headers={"X-Hawaltlak": "1"})
    yield client
    store.close()


def add(site, *files):
    r = site.post("/api/import", files=[("files", f) for f in files])
    assert r.status_code == 200, r.text
    first, *rest = [json.loads(x) for x in r.text.splitlines()]
    assert first["total"] == len(rest)
    return rest


def pdf_of(*pictures):
    doc = FPDF(unit="pt")
    for p in pictures:
        doc.add_page(format=(930, 1600))
        doc.image(io.BytesIO(p), 0, 0, 930, 1600)
    return bytes(doc.output())


def test_pdf_pages_keep_their_original_picture():
    a, b = jpg(), jpg(amount="500", reference="100200300777")
    pages = list(expand("statement.pdf", pdf_of(a, b)))
    assert [p.name for p in pages] == ["statement.pdf · 1", "statement.pdf · 2"]
    assert pages[0].data == a and pages[1].data == b  # exactly the same bytes


def test_import_repeats_and_reports(site):
    a = jpg()
    again = jpg(sender="karim.adel@instapay", amount="2,700")  # same reference
    other = cv2.imencode(".png", draw())[1].tobytes()  # same payment, another file
    undated = jpg(date="", reference="", amount="500")
    r = add(site, ("a.jpg", a), ("b.png", other), ("c.jpg", undated), ("d.jpg", b"broken"), ("e.pdf", b"broken"),
            ("f.pdf", pdf_of(a, jpg(amount="9,000", reference="100200300888"))))
    assert [x["result"] for x in r] == ["added", "repeated", "check", "unreadable", "pdf", "repeated", "added"]
    assert add(site, ("a.jpg", a), ("again.jpg", again))[0]["result"] == "repeated"
    assert len(site.get("/api/state").json()["payments"]) == 3


def test_a_picture_that_is_not_a_payment(site):
    blank = cv2.imencode(".jpg", draw()[1400:, :])[1].tobytes()
    assert add(site, ("cat.jpg", blank))[0]["result"] == "not_payment"


def test_confirm_edit_delete_and_restore(site):
    add(site, ("a.jpg", jpg()), ("b.jpg", jpg(date="", reference="", amount="500")))
    first, second = site.get("/api/state").json()["payments"]
    url = f"/api/payments/{second['id']}"
    assert set(second["problems"]) == {"date", "reference"}
    assert site.patch(url, json={"date": ""}).json()["error"] == "bad_date"
    assert site.patch(url, json={"date": "2026-05-01T10:00", "reference": "12"}).json()["error"] == "bad_reference"
    r = site.patch(url, json={"date": "2026-05-01T10:00", "reference": first["reference"]})
    assert r.json() == {"error": "same_reference", "payment_id": first["id"]}
    good = site.patch(url, json={"date": "2026-05-01T10:00", "amount": 1250.5}).json()
    assert good["problems"] == {} and good["amount"] == 1250.5 and good["date"] == "2026-05-01T10:00"
    assert site.patch(url, json={"receiver_account": iban()[:-1] + "0"}).json()["error"] == "bad_iban"
    site.delete(url)
    assert [p["deleted"] for p in site.get("/api/state").json()["payments"]] == [False, True]
    assert add(site, ("b.jpg", jpg(date="", reference="", amount="500")))[0]["result"] == "deleted"
    site.post(url + "/restore")
    assert not any(p["deleted"] for p in site.get("/api/state").json()["payments"])


def test_people_can_be_joined_and_separated(site):
    add(site, ("a.jpg", jpg()), ("b.jpg", jpg(sender="karim90@instapay", reference="100200300777")))
    s = site.get("/api/state").json()
    a, b = [p["sender"] for p in s["payments"]]
    assert a != b
    keep = site.post("/api/people/merge", json={"ids": [a, b]}).json()["id"]
    s = site.get("/api/state").json()
    assert s["people"][str(keep)]["accounts"] == ["karim.adel@instapay", "karim90@instapay"]
    assert {p["sender"] for p in s["payments"]} == {keep}
    site.patch(f"/api/people/{keep}", json={"name": "كريم"})
    assert site.get("/api/state").json()["people"][str(keep)]["name"] == "كريم"
    site.post(f"/api/people/{keep}/split")
    s = site.get("/api/state").json()
    assert len({p["sender"] for p in s["payments"]}) == 2 and s["suggestions"] == []


def test_suggests_the_same_person():
    names = {1: {"MAHER SAMI FOUAD KAMAL": 1}, 2: {"Maher Sami Fouad Kamal Adel": 1}, 3: {"SARA M*****": 3}, 4: {"SARA M*****": 1}, 5: {}, 6: {}}
    accounts = {1: ["a@instapay"], 2: ["b@instapay"], 3: ["01000000001"], 4: ["01000000002"], 5: [iban()], 6: ["100000000123"]}
    assert Store._suggest(names, accounts, []) == [[1, 2], [5, 6]]
    assert Store._suggest(names, accounts, [[1, 2]]) == [[5, 6]]


def test_pdf_export_is_sorted_and_keeps_quality(site):
    late, early = jpg(), jpg(date="01 Feb 2026 09:00 AM", reference="100200300777", amount="1,000")
    add(site, ("late.jpg", late), ("early.jpg", early), ("check.jpg", jpg(date="", reference="", amount="500")))
    ids = [p["id"] for p in site.get("/api/state").json()["payments"]]
    body = {"ids": ids, "kind": "pdf", "lang": "ar", "words": "من كريم", "hide": False}
    data = site.post("/api/export", json=body).content
    assert len(pdfium.PdfDocument(data)) == 3  # cover + 2, without the unconfirmed one
    pages = list(expand("x.pdf", site.post("/api/export", json={**body, "cover": False}).content))
    assert [p.data for p in pages] == [early, late]
    assert site.post("/api/export", json={**body, "ids": ids[2:]}).json()["error"] == "nothing_to_export"


def test_private_numbers_are_really_covered(site):
    from hawaltlak.reader import read_image
    add(site, ("a.jpg", jpg(receiver="100000000123", label="", icon=None)))
    pid = site.get("/api/state").json()["payments"][0]["id"]
    hidden = decode(site.get(f"/api/pictures/{pid}").content)
    p = read_image(hidden)
    assert p.receiver_account != "100000000123" and p.sender_account != "karim.adel@instapay"
    assert p.reference == "100200300459"  # the rest stays readable
    assert site.get(f"/api/pictures/{pid}?show=true").content == jpg(receiver="100000000123", label="", icon=None)
    # A box without a value is covered completely.
    assert (decode(cover_private(decode(jpg()), {"x": [100, 100, 50, 20]}, {}))[110, 120] < 215).all()


def test_excel_export(site):
    add(site, ("a.jpg", jpg()), ("f.jpg", jpg(title="Transaction Failed", reference="100200300777", amount="9,000")))
    first, failed = site.get("/api/state").json()["payments"]
    site.patch(f"/api/payments/{failed['id']}", json={"status": "failed"})
    data = site.post("/api/export", json={"ids": [first["id"], failed["id"]], "kind": "xlsx", "lang": "en"}).content
    sheet = load_workbook(io.BytesIO(data)).active
    assert sheet["D2"].value == "kari****@instapay" and sheet["H2"].value == "100200300459"
    assert sheet["B4"].value == '=SUMIF(I2:I3,"Successful",B2:B3)'


def test_other_websites_are_refused(site):
    assert site.post("/api/payments/1/restore", headers={"X-Hawaltlak": ""}).status_code == 403
    assert site.get("/api/state", headers={"Host": "evil.example"}).status_code == 403
    assert site.get("/api/state", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    r = site.get("/")
    assert r.status_code == 200 and "default-src 'none'" in r.headers["content-security-policy"]


def test_backup_has_everything(site):
    add(site, ("a.jpg", jpg()))
    site.put("/api/backups/password", json={"password": "long enough 1"})
    z = zipfile.ZipFile(io.BytesIO(site.post("/api/backup").content))
    assert "hawaltlak.db" in z.namelist() and len(z.namelist()) == 3


def test_the_page_never_loads_from_the_internet():
    from hawaltlak.server import WEB
    for f in WEB.glob("*.*"):
        text = f.read_text("utf-8")
        text = re.sub(r'xmlns(:\w+)?="[^"]*"', "", text)  # names, not addresses
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)  # comments load nothing
        assert "http://" not in text and "https://" not in text, f.name


def test_my_accounts_decide_the_direction(site):
    add(site, ("out.jpg", jpg()), ("in.jpg", jpg(sender="mona.fouad@instapay", reference="100200300777", receiver="01200000044", label="Wallet", icon="wallet")),
        ("other.jpg", jpg(sender="omar@instapay", reference="100200300888")))
    ways = lambda: [p["direction"] for p in site.get("/api/state").json()["payments"]]
    assert ways() == ["", "", ""] and site.get("/api/state").json()["me"] is None
    karim = site.get("/api/state").json()["payments"][0]["sender"]
    site.post("/api/me", json={"person": karim})
    assert ways() == ["out", "", ""]
    assert site.post("/api/me", json={"account": "hello"}).json()["error"] == "bad_account"
    assert site.post("/api/me", json={"account": "0120 000 0044"}).status_code == 200  # my wallet
    assert ways() == ["out", "in", ""]
    site.post("/api/me", json={"account": "4111 1111 1111 1111"})  # not used in any transfer yet
    s = site.get("/api/state").json()
    assert s["people"][str(s["me"])]["accounts"] == ["01200000044", "4111 **** **** 1111", "karim.adel@instapay"]
    site.post("/api/me", json={"account": "01000000001"})
    assert ways() == ["self", "in", "in"]
    site.post("/api/me/remove", json={"account": "01000000001"})
    site.post("/api/me/remove", json={"account": "4111 **** **** 1111"})
    assert ways() == ["out", "in", ""]
    other = next(p["sender"] for p in site.get("/api/state").json()["payments"] if p["sender_account"] == "omar@instapay")
    site.post("/api/people/merge", json={"ids": [other, site.get("/api/state").json()["me"]]})  # joining keeps "me"
    assert ways() == ["out", "in", "out"]
    ids = [p["id"] for p in site.get("/api/state").json()["payments"]]
    sheet = load_workbook(io.BytesIO(site.post("/api/export", json={"ids": ids, "kind": "xlsx", "lang": "en"}).content)).active
    assert [c.value for c in sheet["K"]][:4] == ["Direction", "Paid", "Received", "Paid"]


def test_pin(site):
    site.put("/api/backups/password", json={"password": "long enough 1"})
    lock = site.get("/api/lock").json()
    assert not lock["pin"] and not lock["locked"] and not lock["desktop"]
    assert site.put("/api/pin", json={"new": "12"}).json()["error"] == "pin_digits"
    assert site.put("/api/pin", json={"new": "482159"}).json() == {"pin": True}
    assert site.get("/api/state").status_code == 200  # the person who set it stays in
    assert "pin" not in site.get("/api/state").json()["settings"]
    site.post("/api/lock")
    for path in ("/api/state", "/api/pictures/1", "/api/backups"):
        assert site.get(path).status_code == 401
    assert site.post("/api/export", json={"ids": [1], "kind": "pdf"}).status_code == 401
    assert site.put("/api/pin", json={"pin": "482159", "new": ""}).status_code == 401
    assert site.post("/api/unlock", json={"pin": "0000"}).json()["error"] == "bad_pin"
    assert site.post("/api/unlock", json={"pin": "482159"}).status_code == 200
    assert site.get("/api/state").status_code == 200
    assert site.put("/api/pin", json={"pin": "1111", "new": ""}).json()["error"] == "bad_pin"
    assert site.put("/api/pin", json={"pin": "482159", "new": ""}).json() == {"pin": False}


def test_guessing_the_pin_is_slow(site):
    site.put("/api/backups/password", json={"password": "long enough 1"})
    site.put("/api/pin", json={"new": "482159"})
    site.post("/api/lock")
    for i in range(5):
        site.post("/api/unlock", json={"pin": f"000{i}"})
    r = site.post("/api/unlock", json={"pin": "482159"}).json()  # even the right one must wait now
    assert r["error"] == "pin_wait" and 290 < r["seconds"] <= 300


def test_daily_backup_keeps_only_the_newest(site, tmp_path):
    site.put("/api/backups/password", json={"password": "long enough 1"})
    b = site.app.state.backups
    b.daily()
    assert b.info()["files"] == []  # nothing to save yet
    add(site, ("a.jpg", jpg()))
    site.put("/api/pin", json={"new": "482159"})
    for d in range(1, 12):
        (b.folder / f"auto-2026-01-{d:02d}.db").parent.mkdir(exist_ok=True)
        (b.folder / f"auto-2026-01-{d:02d}.db").write_bytes(b"old")
    (b.folder / "my notes.txt").write_text("keep me")
    b.daily()
    b.daily()  # the second one does nothing
    names = [f["name"] for f in site.get("/api/backups").json()["files"]]
    assert len(names) == 7 and names[1] == "auto-2026-01-11.db" and names[-1] == "auto-2026-01-06.db"
    assert (b.folder / "my notes.txt").exists()
    assert b"1234" not in (b.folder / names[0]).read_bytes()[:16]
    copy = connect(b.folder / names[0], b.store.vault.database)
    assert copy.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == 1
    assert copy.execute("SELECT COUNT(*) FROM settings WHERE key='pin'").fetchone()[0] == 0
    copy.close()


def test_restore_and_undo_the_restore(site):
    add(site, ("a.jpg", jpg()))
    name = site.post("/api/backups").json()["files"][0]["name"]
    assert site.post("/api/backup").json()["error"] == "set_password"
    site.put("/api/backups/password", json={"password": "long enough 1"})
    zipped = site.post("/api/backup").content
    add(site, ("b.jpg", jpg(reference="100200300777")))
    site.put("/api/pin", json={"new": "482159"})
    count = lambda: len(site.get("/api/state").json()["payments"])
    site.post("/api/backups/restore", json={"name": name})
    assert count() == 1 and site.get("/api/lock").json()["pin"]  # the PIN stays
    undo = next(f["name"] for f in site.get("/api/backups").json()["files"] if f["kind"] == "before-restore")
    site.post("/api/backups/restore", json={"name": undo})
    assert count() == 2
    assert site.post("/api/backups/upload", files={"file": ("b.zip", zipped)}).status_code == 200
    assert count() == 1
    assert site.post("/api/backups/upload", files={"file": ("b.zip", b"nonsense")}).json()["error"] == "bad_backup"
    assert count() == 1
    assert site.post("/api/backups/restore", json={"name": "../hawaltlak.db"}).status_code == 404


def test_second_backup_folder_gets_the_pictures_too(site, tmp_path):
    add(site, ("a.jpg", jpg()))
    assert site.put("/api/backups", json={"on": True, "keep": 7, "folder": "relative"}).json()["error"] == "bad_folder"
    options = {"on": True, "keep": 14, "folder": str(tmp_path / "usb")}
    assert site.put("/api/backups", json=options).json()["error"] == "set_password"
    assert site.put("/api/backups/password", json={"password": "short"}).json()["error"] == "short_password"
    site.put("/api/backups/password", json={"password": "long enough 1"})
    info = site.put("/api/backups", json={"on": True, "keep": 14, "folder": str(tmp_path / "usb")}).json()
    assert info["path"].endswith("Hawaltlak backups") and len(info["files"]) == 1
    from pathlib import Path
    assert len(list((Path(info["path"]) / "pictures").iterdir())) == 1


def everything(folder):
    return {f: f.read_bytes() for f in folder.rglob("*") if f.is_file()}


def test_nothing_readable_on_the_disk(site):
    picture = jpg()
    add(site, ("a.jpg", picture))
    site.post("/api/backups")
    store = site.app.state.backups.store
    p = site.get("/api/state").json()["payments"][0]
    secrets = [p["sender_account"].encode(), p["receiver_account"].encode(), p["reference"].encode(), picture[:64],
               b"SQLite format 3", hashlib.sha256(picture).hexdigest().encode()]
    for f, data in everything(store.folder).items():
        assert not any(s in data or s.decode("latin1") in f.name for s in secrets), f.name


def test_changed_picture_is_refused(site):
    add(site, ("a.jpg", jpg()))
    f = next(site.app.state.backups.store.pictures.iterdir())
    data = bytearray(f.read_bytes())
    data[500] ^= 1
    f.write_bytes(data)
    assert site.get("/api/pictures/1").json()["error"] == "picture_missing"


def new_site(folder):
    return TestClient(create_app(Store(folder)), base_url="http://127.0.0.1", headers={"X-Hawaltlak": "1"})


def test_backups_open_on_another_pc_only_with_the_password(site, tmp_path):
    import shutil
    picture = jpg()
    add(site, ("a.jpg", picture))
    site.put("/api/backups/password", json={"password": "long enough 1"})
    zipped = site.post("/api/backup").content
    info = site.put("/api/backups", json={"on": True, "keep": 7, "folder": str(tmp_path / "usb")}).json()

    other = new_site(tmp_path / "other")
    up = lambda p: other.post("/api/backups/upload", files={"file": ("b.zip", zipped)}, data={"password": p})
    assert up("").json()["error"] == "need_password"
    assert up("wrong password").json()["error"] == "bad_password"
    assert other.get("/api/state").json()["payments"] == []
    assert up("long enough 1").status_code == 200
    assert len(other.get("/api/state").json()["payments"]) == 1
    assert other.get("/api/pictures/1?show=true").content == picture

    third = new_site(tmp_path / "third")  # plug the same USB into a new PC
    third.put("/api/backups/password", json={"password": "a different one"})
    third.put("/api/backups", json={"on": True, "keep": 7, "folder": str(tmp_path / "usb")})
    third.post("/api/backups")  # its own key must not replace the first one
    name = info["files"][0]["name"]
    assert third.post("/api/backups/restore", json={"name": name}).json()["error"] == "need_password"
    assert third.post("/api/backups/restore", json={"name": name, "password": "long enough 1"}).status_code == 200
    assert third.get("/api/pictures/1?show=true").content == picture


def test_old_readable_data_is_encrypted(site, tmp_path):
    """What version 0.1 saved: a plain database and plain pictures."""
    picture = jpg()
    add(site, ("a.jpg", picture))
    store, folder = site.app.state.backups.store, tmp_path / "old"
    before = site.get("/api/state").json()
    (folder / "pictures").mkdir(parents=True)
    plain = connect(folder / "hawaltlak.db")
    plain.executescript(SCHEMA)
    from hawaltlak.store import copy_rows
    copy_rows(store.db, plain)
    plain.close()
    sha = hashlib.sha256(picture).hexdigest()
    (folder / "pictures" / f"{sha}.jpg").write_bytes(picture)
    old_zip = io.BytesIO()
    with zipfile.ZipFile(old_zip, "w") as z:
        z.write(folder / "hawaltlak.db", "hawaltlak.db")
        z.write(folder / "pictures" / f"{sha}.jpg", f"pictures/{sha}.jpg")

    new = new_site(folder)
    assert new.get("/api/state").json() == before
    assert new.get("/api/pictures/1?show=true").content == picture
    for f, data in everything(folder).items():
        assert b"SQLite format 3" not in data and picture[:64] not in data
    again = new_site(tmp_path / "again")  # a zip saved by the old version still works
    assert again.post("/api/backups/upload", files={"file": ("b.zip", old_zip.getvalue())}).status_code == 200
    assert again.get("/api/pictures/1?show=true").content == picture


def test_key_lost_and_recovered(tmp_path):
    import json
    s = Store(tmp_path)
    s.vault.set_password("long enough 1")
    s.set_setting("language", "en")
    s.close()
    key = tmp_path / "key.json"
    saved = json.loads(key.read_text())
    saved.pop("file", None)
    saved["windows"] = "AAAA"
    key.write_text(json.dumps(saved))
    with pytest.raises(KeyLost):
        Store(tmp_path)
    with pytest.raises(ValueError):
        Vault.recover(key, "wrong")
    Vault.recover(key, "long enough 1")
    s = Store(tmp_path)
    assert s.setting("language") == "en"
    s.close()
    key.unlink()
    with pytest.raises(KeyLost):  # never make a new key over old data
        Store(tmp_path)
