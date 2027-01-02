"""One test for each bug that was found in the check of December 31, 2026."""
import io
import json
import zipfile
from datetime import datetime

import cv2
import httpx
import pytest
from fake import draw
from openpyxl import load_workbook

from hawaltlak import cli, exporter, guard
from hawaltlak.backups import Backups
from hawaltlak.importer import add_files
from hawaltlak.pictures import Picture, cover_private, decode
from hawaltlak.reader import rules
from hawaltlak.reader.result import Payment
from hawaltlak.store import Problem, Store

PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "data")
    yield s
    s.close()


def pay(store, sender="karim.adel@instapay", receiver="01200000044", reference="100200300459", names=("KARIM ADEL", "SARA MAGDY")):
    p = Payment(500.0, datetime(2026, 10, 24, 16, 48), reference, names[0], sender, names[1], receiver, "phone", "successful")
    return store.add(Picture("x.png", PNG + reference.encode() * 5), p)["payment_id"]


def test_a_stranger_never_becomes_the_owner(store):
    store.add_mine("01000000001")
    store.remove_mine("01000000001")
    pay(store, sender="stranger@instapay")
    state = store.state()
    assert state["me"] is None and state["payments"][0]["direction"] == ""


def test_not_the_same_person_follows_a_join_and_ends_with_the_person(store):
    pay(store, "a@instapay", "01200000044")
    pay(store, "b@instapay", "01200000055", "100200300777")
    people = store.state()["people"]
    who = {p["accounts"][0]: i for i, p in people.items()}
    a, b, x = who["a@instapay"], who["b@instapay"], who["01200000044"]
    store.refuse([a, x])
    store.merge([b, x])
    assert store.setting("not_same") == [sorted([a, b])]
    store.refuse([a, 9999])
    assert store.setting("not_same") == [sorted([a, b])]


def test_adding_the_same_picture_repairs_a_damaged_copy(store):
    pay(store)
    pic = Picture("x.png", PNG + b"100200300459" * 5)
    file = store.pictures / store.vault.name(pic.sha)
    for harm in (lambda: file.write_bytes(b"broken"), file.unlink):
        harm()
        assert list(add_files(store, [("x.png", pic.data)]))[1]["result"] == "repeated"
        assert store.read_picture(pic.sha) == pic.data


@pytest.mark.parametrize("date", ["0026-10-24T16:48", "2026-10-24T16:48+02:00", "9999-01-01T00:00"])
def test_impossible_dates_are_refused(store, date):
    with pytest.raises(Problem, match="bad_date"):
        store.edit(pay(store), {"date": date})


def test_strange_characters_in_a_name_do_not_break_the_excel_file(store):
    pid = pay(store)
    store.rename(store.state()["payments"][0]["sender"], " Ka\x07rim\ud800 ")
    assert load_workbook(io.BytesIO(exporter.excel(store, [pid], "en"))).active["C2"].value == "Ka rim"


def test_a_locked_or_damaged_zip_is_explained(store):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("hawaltlak.db", "x" * 5000)
    good = out.getvalue()
    central = good.index(b"PK\x01\x02")
    password, broken, unknown = bytearray(good), bytearray(good), bytearray(good)
    password[6] |= 1
    password[central + 8] |= 1
    broken[45:52] = b"\xff" * 7
    unknown[8] = unknown[central + 10] = 99
    for data in (password, broken, unknown):
        with pytest.raises(Problem, match="bad_backup"):
            Backups(store).restore_zip(io.BytesIO(bytes(data)))


def test_a_reference_is_only_digits():
    p = json.loads(json.dumps(Payment(reference="100200300459").to_dict()))
    assert guard._payment(p).reference == "100200300459"
    for bad in ('"><b>x</b>', "1002003004590", "١٠٠٢٠٠٣٠٠٤٥٩"):
        with pytest.raises(ValueError):
            guard._payment({**p, "reference": bad})
    with pytest.raises(ValueError):
        guard._payment({**p, "amount": "5"})


def test_a_folder_named_like_a_picture(tmp_path):
    (tmp_path / "old.png").mkdir()
    (tmp_path / "old.png" / "a.jpg").write_bytes(b"x")
    assert [f.name for f in cli.find([str(tmp_path)])] == ["a.jpg"]


def test_a_bank_account_number_is_not_a_card():
    assert rules.classify_account("1000000000000008") == ("account", "1000000000000008")
    assert rules.classify_account("4111111111111111") == ("card", "4111 **** **** 1111")


def test_unknown_place_of_an_account_blurs_the_picture():
    img, box = draw(), [200, 690, 500, 40]
    accounts = {"sender_account": "karim.adel@instapay", "receiver_account": "01000000001"}
    sharp = lambda data: cv2.Laplacian(cv2.cvtColor(decode(data), cv2.COLOR_BGR2GRAY)[990:1030, 200:600], cv2.CV_64F).var()
    both = {"sender_account": box, "receiver_account": [230, 995, 230, 30]}
    assert sharp(cover_private(img.copy(), both, accounts)) > 50
    for boxes in ({}, {"sender_account": box}):
        assert sharp(cover_private(img.copy(), boxes, accounts)) < 5


def test_the_page_escapes_the_reference():
    from hawaltlak.server import WEB
    page = (WEB / "shared.js").read_text(encoding="utf-8")
    assert "${p.r}" not in page
    assert "p.amount?.toFixed(2)" in page  # searching for 1,250.50 finds 1250.5


def test_adding_works_again_after_the_page_was_closed_in_the_middle(store):
    import socket
    import threading
    import time

    import uvicorn

    from hawaltlak.server import create_app
    server = uvicorn.Server(uvicorn.Config(create_app(store), log_config=None))
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    threading.Thread(target=server.run, kwargs={"sockets": [s]}, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    pictures = [("files", (f"{i}.jpg", cv2.imencode(".jpg", draw(reference=f"10020030{i:04d}"))[1].tobytes())) for i in range(6)]
    with httpx.Client(base_url=f"http://127.0.0.1:{s.getsockname()[1]}", headers={"X-Hawaltlak": "1"}, timeout=40, trust_env=False) as page:
        with page.stream("POST", "/api/import", files=pictures) as r:
            next(r.iter_lines())  # and then the page is gone
        r = page.post("/api/import", files=pictures[:1])  # waited forever before
    server.should_exit = True
    assert r.status_code == 200 and json.loads(r.text.splitlines()[-1])["result"] in ("added", "repeated")


def test_part_of_an_iban_is_never_the_name():
    from fake import iban
    from hawaltlak.reader import read_image
    p = read_image(draw(receiver=iban(), label="", icon=None))
    assert p.receiver_name == "SARA MAGDY"


def test_the_table_keeps_the_highest_amount_of_the_chats_page():
    from hawaltlak.server import WEB
    assert 'max: c("max").value' in (WEB / "chats.js").read_text(encoding="utf-8")
    assert 'id="max"' in (WEB / "index.html").read_text(encoding="utf-8") and "p.a <= +f.max" in (WEB / "home.js").read_text(encoding="utf-8")
