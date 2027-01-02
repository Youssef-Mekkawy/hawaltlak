"""Merging without repeats, the encrypted folder, and linking with a QR code. Made-up data only."""
import hashlib
import json
import random
import re
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np
import pytest

from hawaltlak import sync
from hawaltlak.drive import Drive
from hawaltlak.pictures import Picture
from hawaltlak.reader.result import Payment
from hawaltlak.store import Problem, Store, connect
from hawaltlak.sync import Lock, Sync, accept, accepted, export, invite, merge
from hawaltlak.vault import Vault

BASE = cv2.imencode(".jpg", np.full((40, 30, 3), 200, np.uint8))[1].tobytes()
ME = "nour.shop@instapay"


class Folder:
    def __init__(self):
        self.files = {}

    def list(self): return {n: hashlib.md5(d).hexdigest() for n, d in self.files.items()}
    def get(self, name): return self.files[name]
    def put(self, name, data): self.files[name] = bytes(data)
    def delete(self, name): self.files.pop(name, None)


def pic(n): return Picture(f"{n}.jpg", BASE + str(n).encode())


def pay(ref, amount=100, sender="ahmed.samy", **more):
    return Payment(**{**dict(amount=amount, date=datetime(2026, 12, 5, 10, 30), reference=ref, sender_name=sender.upper(), sender_account=sender + "@instapay",
                             receiver_name="NOUR SHOP", receiver_account=ME, receiver_type="address", status="successful"), **more})


@pytest.fixture
def make(tmp_path):
    made = []

    def new():
        made.append(Store(tmp_path / str(len(made))))
        return made[-1]
    yield new
    for s in made:
        s.close()


def both(*stores):
    for _ in range(2):
        for a in stores:
            for b in stores:
                if a is not b:
                    merge(a, json.loads(json.dumps(export(b))))


def view(s):
    """What the person sees, without the numbers that differ between devices."""
    st = s.state()
    person = lambda i: tuple(st["people"][i]["accounts"]) if i else None
    shas = {r["payment_id"]: [] for r in s.db.execute("SELECT payment_id FROM pictures")}
    for r in s.db.execute("SELECT payment_id, sha FROM pictures ORDER BY sha"):
        shas[r["payment_id"]].append(r["sha"])
    return (sorted(json.dumps([{k: v for k, v in p.items() if k not in ("id", "picture_id", "sender", "receiver")}, person(p["sender"]), person(p["receiver"]), shas[p["id"]]], sort_keys=True) for p in st["payments"]),
            sorted((tuple(p["accounts"]), p["name"]) for p in st["people"].values()), person(st["me"]))


def test_no_repeats(make):
    pc, phone = make(), make()
    for i in range(100):
        pc.add(pic(i), pay(str(900000000000 + i)))
    for i in range(75, 100):  # the same pictures
        phone.add(pic(i), pay(str(900000000000 + i)))
    for i in range(100, 115):
        phone.add(pic(i), pay(str(900000000000 + i)))
    phone.add(pic("another copy of 5"), pay("900000000005"))  # the same transfer, sent again as another picture
    r = merge(pc, export(phone))
    assert (r["added"], len(pc.state()["payments"])) == (15, 115)
    assert merge(pc, export(phone))["added"] == 0
    both(pc, phone)
    assert view(pc) == view(phone) and len(phone.state()["payments"]) == 115
    assert pc.known(pic("another copy of 5").sha)


def test_newest_edit_and_delete_win(make):
    a, b = make(), make()
    for s in (a, b):
        s.add(pic(1), pay("900000000001"))
        s.add(pic(2), pay("900000000002"))
    a.edit(1, {"amount": 150})
    b.edit(1, {"amount": 175})  # later
    b.delete(2)
    both(a, b)
    assert [s.payment(1)["amount"] for s in (a, b)] == [175, 175]
    assert a.payment(2)["deleted"]
    a.delete(2, False)  # brought back later on the other device
    a.edit(1, {"amount": 180})
    both(b, a)
    assert not b.payment(2)["deleted"] and b.payment(1)["amount"] == 180
    a.delete(1)
    b.edit(1, {"amount": 999})  # an edit does not bring it back
    both(a, b)
    assert a.payment(1)["deleted"] and a.payment(1)["amount"] == 999 and view(a) == view(b)


def test_corrected_beats_unclear(make):
    a, b = make(), make()
    for s in (a, b):
        s.add(pic(1), pay(None, problems={"reference": "missing"}))
    b.edit(1, {"reference": "900000000001"})
    merge(a, export(b))
    assert a.payment(1)["reference"] == "900000000001" and not a.payment(1)["problems"]


def test_two_rows_turn_out_to_be_one(make):
    """Here: picture 1 clear, and picture 2 unclear. The other device knows that 2 has the same reference as 1."""
    a, b = make(), make()
    a.add(pic(1), pay("900000000001"))
    a.add(pic(2), pay(None, problems={"reference": "missing"}))
    b.add(pic(2), pay(None, problems={"reference": "missing"}))
    b.edit(1, {"reference": "900000000001"})
    both(a, b)
    assert len(a.state()["payments"]) == 1 and view(a) == view(b)


def test_people(make):
    a, b = make(), make()
    for s in (a, b):
        for i, n in enumerate(("ahmed.samy", "mona.ali", "omar.adel")):
            s.add(pic(i), pay(str(900000000000 + i), sender=n))
    find = lambda s, n: next(i for i, p in s.state()["people"].items() if n in p["accounts"][0] or any(n in x for x in p["accounts"]))
    a.claim(find(a, "nour"))
    a.rename(find(a, "mona"), "منى")
    b.merge([find(b, "ahmed"), find(b, "omar")])
    b.claim(find(b, "nour"))
    b.add_mine("01000000001")
    both(a, b)
    assert view(a) == view(b)
    st = a.state()
    assert st["people"][find(a, "mona")]["name"] == "منى" and len(st["people"][find(a, "ahmed")]["accounts"]) == 2
    assert len(st["people"][st["me"]]["accounts"]) == 2 and all(p["direction"] == "in" for p in st["payments"])
    a.split(find(a, "ahmed"))
    a.remove_mine("01000000001")
    both(b, a)
    assert view(a) == view(b) and len(b.state()["people"][find(b, "ahmed")]["accounts"]) == 1


@pytest.mark.parametrize("seed", range(12))
def test_every_order_gives_the_same(make, seed):
    """Three devices, random changes, random merging: in the end all are equal, and nothing is lost or doubled."""
    r, stores = random.Random(seed), [make() for _ in range(3)]
    names = ["ahmed.samy", "mona.ali", "omar.adel", "hana.sherif", "laila.nabil"]
    refs = set()
    for step in range(120):
        s = r.choice(stores)
        ids = [p["id"] for p in s.state()["payments"]]
        people = list(s.state()["people"])
        do = r.choice(["add"] * 4 + ["edit", "delete", "rename", "join", "split", "claim", "mine", "not mine", "sync", "sync"])
        try:
            if do == "add":
                n = r.randrange(40)
                bad = n % 7 == 0
                ref = str(900000000000 + n % 30)
                refs.add(n % 30 if not bad else f"bad{n}")
                s.add(pic(n), pay(None if bad else ref, amount=10 + n % 30, sender=names[n % 30 % 5], problems={"reference": "missing"} if bad else {}))
            elif do == "edit" and ids:
                s.edit(r.choice(ids), {"amount": r.randint(1, 500), "sender_account": r.choice(names) + "@instapay"})
            elif do == "delete" and ids:
                s.delete(r.choice(ids), r.random() < .6)
            elif do == "rename" and people:
                s.rename(r.choice(people), r.choice(["A", "B", "C", ""]))
            elif do == "join" and len(people) > 1:
                s.merge(r.sample(people, 2))
            elif do == "split" and people:
                s.split(r.choice(people))
            elif do == "claim" and people:
                s.claim(r.choice(people))
            elif do == "mine":
                s.add_mine(r.choice([ME, "01000000001", "01000000002"]))
            elif do == "not mine":
                s.remove_mine(r.choice([ME, "01000000001", "01000000002"]))
            elif do == "sync":
                merge(s, export(r.choice([x for x in stores if x is not s])))
        except Problem as e:
            assert e.code in ("not_found", "same_reference"), e.code
    for _ in range(3):
        for a in r.sample(stores, 3):
            for b in r.sample(stores, 3):
                if a is not b:
                    merge(a, export(b))
    assert view(stores[0]) == view(stores[1]) == view(stores[2])
    seen = [p["reference"] for p in stores[0].state()["payments"] if p["reference"]]
    assert len(seen) == len(set(seen))
    before = view(stores[0])
    assert merge(stores[0], export(stores[1])) | {"pictures": 0} == {"added": 0, "changed": 0, "pictures": 0} and view(stores[0]) == before


def test_wrong_clock(make):
    a, b = make(), make()
    for s in (a, b):
        s.add(pic(1), pay("900000000001"))
    a.edit(1, {"amount": 1})
    with a.db:
        a.db.execute("UPDATE payments SET edited_at='2027-06-01T00:00:00.000000'")  # its clock is months ahead
    merge(b, export(a))
    b.edit(1, {"amount": 2})  # really later
    merge(a, export(b))
    assert a.payment(1)["amount"] == 2


def test_old_database(tmp_path):
    """Data from version 0.1 gets the new columns and keeps everything."""
    s = Store(tmp_path)
    s.add(pic(1), pay("900000000001"))
    s.add(pic(2), pay("900000000002", sender="mona.ali"))
    s.merge([s.payment(1) and 1, 3])
    s.delete(2)
    before = view(s)
    with s.db:
        for t, c in (("payments", "edited_at"), ("payments", "bin_at"), ("people", "uid"), ("people", "named_at"), ("accounts", "moved_at")):
            s.db.execute(f"ALTER TABLE {t} DROP COLUMN {c}")
    s.close()
    s = Store(tmp_path)
    assert view(s) == before and all(a["uid"] for a in export(s)["accounts"]) and all(p["bin_at"] for p in export(s)["payments"] if p["deleted_at"])
    s.close()


@pytest.mark.parametrize("break_it", [
    lambda s: s.update(version=2), lambda s: s["payments"][0].update(amount="1"), lambda s: s["payments"][0].update(amount=-5),
    lambda s: s["payments"][0].update(pictures=[]), lambda s: s["payments"][0]["pictures"][0].__setitem__(0, "../../x"), lambda s: s["payments"][0].update(problems='["x"]'),
    lambda s: s["payments"][0].update(note="x" * 9999), lambda s: s["payments"][0].update(edited_at="zzzz"), lambda s: s["payments"][0].update(reference="1; DROP"),
    lambda s: s["accounts"][0].update(uid=5), lambda s: s["accounts"][0].update(name=None), lambda s: s.pop("accounts"), lambda s: s["payments"].append(7), lambda s: s["payments"][0].update(main="0" * 64)])
def test_bad_list_changes_nothing(make, break_it):
    a, b = make(), make()
    b.add(pic(1), pay("900000000001"))
    state = export(b)
    break_it(state)
    with pytest.raises(ValueError):
        merge(a, state)
    assert not a.has_payments()


# ---------- the folder ----------

def test_through_the_folder(make):
    folder, a, b = Folder(), make(), make()
    a.add(pic(1), pay("900000000001", note="private note"))
    a.add(pic(2), pay("900000000002"))
    b.add(pic(2), pay("900000000002"))
    b.add(pic(3), pay("900000000003"))
    phone, pc = Sync(a, folder), Sync(b, folder)
    phone.start()
    phone.protect("a good long one 77")
    phone.run()
    with pytest.raises(Problem, match="already_syncing"):
        pc.start()
    code, waiting = invite()
    assert accepted(folder, waiting) is None
    accept(folder, phone.lock, code)
    pc.start(accepted(folder, waiting))
    assert pc.lock.key == phone.lock.key and not any(n.startswith("link") for n in folder.files)
    r = pc.run()
    assert r == {"added": 1, "changed": 0, "sent": 1, "damaged": 0}
    assert phone.run()["added"] == 1
    assert view(a) == view(b) and len(view(a)[0]) == 3
    assert b.picture(b.known(pic(1).sha)["id"])[0] == pic(1).data
    # Nothing readable in the folder, not even names
    everything = b"".join(folder.files.values()) + "".join(folder.files).encode()
    for secret in (b"ahmed", b"instapay", b"900000000001", b"private note", b"\xff\xd8\xff\xe0", pic(1).sha.encode(), phone.lock.key, phone.lock.key.hex().encode()):
        assert secret not in everything
    # Nothing new: nothing is sent
    old = dict(folder.files)
    assert pc.run() == phone.run() == {"added": 0, "changed": 0, "sent": 0, "damaged": 0}
    pc.run()
    assert folder.files == old
    # The key of sync is not in a backup
    a.copy_database(a.folder / "x.db")
    db = connect(a.folder / "x.db", a.vault.database)
    assert not db.execute("SELECT 1 FROM settings WHERE key='sync'").fetchone()
    db.close()
    assert "sync" not in a.state()["settings"]


def test_new_phone_with_password(make):
    folder, old, new = Folder(), make(), make()
    old.add(pic(1), pay("900000000001"))
    s = Sync(old, folder)
    s.start()
    s.protect("a good long one 77")
    s.run()
    n = Sync(new, folder)
    with pytest.raises(Problem, match="bad_password"):
        n.start_with_password("wrong password 1")
    n.start_with_password("a good long one 77")
    n.run()
    assert view(old) == view(new) and new.picture(1)[0] == pic(1).data


def test_damaged_and_exchanged_files(make):
    folder, a, b = Folder(), make(), make()
    for i in range(3):
        a.add(pic(i), pay(str(900000000000 + i)))
    s = Sync(a, folder)
    s.start()
    s.run()
    t = Sync(b, folder)
    t.start(s.lock.key)
    pics = sorted(n for n in folder.files if n.startswith("pic"))
    folder.files[pics[0]], folder.files[pics[1]] = folder.files[pics[1]], folder.files[pics[0]]  # exchanged
    good = dict(folder.files)
    name = next(n for n in folder.files if n.startswith("list"))
    folder.files[name] = good[name][:-1] + b"x"
    assert t.run()["damaged"] == 1 and not b.has_payments()
    folder.files[name] = good[name]
    assert t.run()["damaged"] == 2 and len(b.state()["payments"]) == 3


def test_link_needs_the_code(make):
    """Someone with the Google account but without the QR code cannot give the PC a key of their own."""
    folder, lock = Folder(), Lock(b"k" * 32)
    code, waiting = invite()
    other, _ = invite()
    accept(folder, lock, code[:20] + other[20:])  # the right place, but another code
    with pytest.raises(Problem, match="bad_code"):
        accepted(folder, waiting)
    for bad in ("", "HWL1", code[:-1], code.lower(), "https://example.com"):
        with pytest.raises(Problem, match="bad_code"):
            accept(folder, lock, bad)


def test_unlink_everyone(make):
    folder, a, b = Folder(), make(), make()
    a.add(pic(1), pay("900000000001"))
    s, t = Sync(a, folder), Sync(b, folder)
    s.start()
    s.run()
    t.start(s.lock.key)
    t.run()
    s.stop(everywhere=True)
    with pytest.raises(Problem, match="unlinked"):
        t.run()
    assert not t.options and len(folder.files) == 1 and b.has_payments()
    s.start()  # and it can begin again with a new key
    s.run()
    assert s.lock.key != b"" and len([n for n in folder.files if n.startswith("list")]) == 1


# ---------- Google Drive ----------

class Google:
    """Answers like the Drive API."""

    def __init__(self):
        self.files, self.n, self.fail, self.calls, self.good = {}, 0, [], [], "t1"

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url))
        if self.fail:
            f = self.fail.pop(0)
            if f == "net":
                raise OSError("no network")
            return f
        if headers["Authorization"] != "Bearer " + self.good:
            return 401, b"{}"
        u, q = urlparse(url), parse_qs(urlparse(url).query)
        assert u.scheme == "https" and u.netloc == "www.googleapis.com"
        fid = u.path.rsplit("/", 1)[-1]
        self.n += 1
        if method == "GET" and fid == "files":
            assert q["spaces"] == ["appDataFolder"]
            every, at = sorted(self.files), int(q.get("pageToken", ["0"])[0])
            d = {"files": [{"id": i, "name": self.files[i][0], "md5Checksum": hashlib.md5(self.files[i][1]).hexdigest(), "modifiedTime": self.files[i][2]} for i in every[at:at + 2]]}
            return 200, json.dumps({**d, **({"nextPageToken": str(at + 2)} if at + 2 < len(every) else {})}).encode()
        if method == "POST":
            mark = re.search("boundary=(.+)", headers["Content-Type"])[1].encode()
            _, about, data, _ = body.split(b"--" + mark)
            about = json.loads(about.split(b"\r\n\r\n", 1)[1])
            assert about["parents"] == ["appDataFolder"]
            self.files[f"id{self.n}"] = [about["name"], data.split(b"\r\n\r\n", 1)[1][:-2], f"{self.n:09d}"]
            return 200, json.dumps({"id": f"id{self.n}"}).encode()
        if fid not in self.files:
            return 404, b"{}"
        if method == "GET":
            return 200, self.files[fid][1]
        if method == "PATCH":
            self.files[fid][1:] = [body, f"{self.n:09d}"]
            return 200, b"{}"
        del self.files[fid]
        return 204, b""


def test_drive(make):
    google, a, b, waits = Google(), make(), make(), []
    new = lambda: Drive(google, lambda fresh: google.good if fresh else "t1", waits.append)
    for i in range(5):
        a.add(pic(i), pay(str(900000000000 + i)))
    s, t = Sync(a, new()), Sync(b, new())
    s.start()
    s.run()
    t.start(s.lock.key)
    google.good = "t2"  # the permission ran out
    google.fail = ["net", (503, b""), (403, b'{"reason":"userRateLimitExceeded"}')]
    assert t.run()["added"] == 5 and len(waits) == 3
    b.edit(1, {"amount": 5})
    t.run()
    assert s.run()["changed"] == 1 and view(a) == view(b)
    assert len({f[0] for f in google.files.values()}) == len(google.files) == 7
    for fail, code in (([(403, b"storageQuotaExceeded")], "drive_full"), (["net"] * 5, "offline"), ([(401, b"")] * 2, "sign_in_again"), ([(403, b"no")], "drive_refused"), ([(500, b"")] * 5, "drive_busy")):
        google.fail = list(fail)
        with pytest.raises(Problem, match=code):
            s.run()
    s.stop(everywhere=True)
    assert len(google.files) == 1


# ---------- the fixes of December 31, 2026 together with sync ----------

def test_forgetting_old_ids_does_not_save_half_a_change(make):
    """It runs inside a merge. Saving there would keep half of a merge that fails later."""
    a = make()
    a.add(pic(1), pay("100000000001"))
    a.set_setting("not_same", [[1, 9999]])
    with pytest.raises(RuntimeError):
        with a.lock, a.db:
            a.db.execute("UPDATE payments SET note='half'")
            a._forget_old_ids()
            raise RuntimeError
    assert a.state()["payments"][0]["note"] == "" and a.setting("not_same") == [[1, 9999]]


def test_removing_my_last_account_reaches_the_other_device(make):
    a, b = make(), make()
    a.add_mine("01000000001")
    both(a, b)
    assert b.state()["me"]
    a.remove_mine("01000000001")
    for s in (a, b):
        s.add(pic(1), pay("100000000001", sender="stranger"))
    both(a, b)
    for s in (a, b):
        assert s.state()["me"] is None and s.state()["payments"][0]["direction"] == ""
    b.add_mine("01000000001")  # and adding it again later counts
    both(a, b)
    assert a.state()["me"] and b.state()["me"]


def test_removing_one_of_my_accounts_keeps_the_others(make):
    a, b = make(), make()
    for account in ("01000000001", ME):
        a.add_mine(account)
    a.add(pic(1), pay("100000000001"))
    both(a, b)
    b.remove_mine("01000000001")
    both(a, b)
    for s in (a, b):
        state = s.state()
        assert state["people"][state["me"]]["accounts"] == [ME] and state["payments"][0]["direction"] == "in"


def test_not_the_same_person_after_a_join_reaches_the_other_device(make):
    a, b = make(), make()
    for i, who in enumerate(("anna", "bassem", "carol")):
        a.add(pic(i), pay(f"10000000000{i}", sender=who))
    both(a, b)
    ids = {x: i for i, p in a.state()["people"].items() for x in p["accounts"]}
    a.refuse([ids["anna@instapay"], ids["bassem@instapay"]])
    a.merge([ids["carol@instapay"], ids["bassem@instapay"]])
    both(a, b)
    for s in (a, b):
        ids = {x: i for i, p in s.state()["people"].items() for x in p["accounts"]}
        assert s.setting("not_same") == [sorted([ids["anna@instapay"], ids["carol@instapay"]])]


def test_a_clean_name_is_synced(make):
    a, b = make(), make()
    a.add(pic(1), pay("100000000001"))
    a.rename(a.state()["payments"][0]["sender"], " Ah\x07med ")
    both(a, b)
    assert b.state()["people"][b.state()["payments"][0]["sender"]]["name"] == "Ah med"


@pytest.mark.parametrize("reference", ['"><b>', "123", "\u0661" * 12])
def test_a_strange_reference_from_another_device_is_refused(make, reference):
    a, b = make(), make()
    a.add(pic(1), pay("100000000001"))
    state = export(a)
    state["payments"][0]["reference"] = reference
    with pytest.raises(ValueError):
        merge(b, state)
    assert not b.has_payments()
