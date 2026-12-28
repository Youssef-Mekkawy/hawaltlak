import json

import pytest
from fake_chip import FakeChip
from fastapi.testclient import TestClient

from hawaltlak import chip
from hawaltlak.desktop import Desktop, recovery_app
from hawaltlak.server import create_app
from hawaltlak.store import Store
from hawaltlak.vault import PinBroken, Vault

PASSWORD, PIN = "coffee ladder blue train", "482159"


@pytest.fixture
def tpm(monkeypatch):
    fake = FakeChip()
    monkeypatch.setattr(chip, "_load", lambda: fake)
    return fake


def make(folder, vault=None):
    s = Store(folder, vault=vault)
    c = TestClient(create_app(s), base_url="http://127.0.0.1", headers={"X-Hawaltlak": "1"})
    c.store = s
    return c


def test_the_chip_checks_the_pin(tmp_path, tpm):
    assert chip.works() and tpm.keys == {}
    c = make(tmp_path)
    c.put("/api/backups/password", json={"password": PASSWORD})
    assert c.put("/api/pin", json={"new": "4821"}).json()["error"] == "pin_digits"
    c.put("/api/pin", json={"new": PIN})
    assert len(tpm.keys) == 1 and c.get("/api/backups").json()["chip"]
    c.post("/api/lock")
    assert c.post("/api/unlock", json={"pin": "739201"}).json()["error"] == "bad_pin" and tpm.left == 31
    assert c.post("/api/unlock", json={"pin": PIN}).status_code == 200
    c.put("/api/pin", json={"pin": PIN, "new": "739206"})  # a new PIN, a new key, and the old key is removed
    assert len(tpm.keys) == 1
    c.put("/api/pin", json={"pin": "739206", "new": ""})
    assert tpm.keys == {} and c.store.vault.mode == ""
    c.put("/api/pin", json={"new": PIN})
    c.put("/api/strong", json={"on": True, "password": PASSWORD})
    assert tpm.keys == {} and c.store.vault.mode == "password"
    c.store.close()


def test_a_program_without_our_limit_is_stopped_by_the_chip(tmp_path, tpm):
    s = Store(tmp_path)
    s.vault.set_password(PASSWORD)
    s.vault.set_pin(PIN)
    s.close()
    saved = json.loads((tmp_path / "key.json").read_text())
    wrong = 0
    with pytest.raises(PinBroken):
        for guess in range(100_000, 100_100):
            try:
                Vault.from_pin(saved, str(guess))
            except ValueError:
                wrong += 1
    assert wrong == 32
    with pytest.raises(PinBroken):
        Vault.from_pin(saved, PIN)  # even the right one, until the chip forgets
    # Going around the chip: the right PIN alone does not open the box.
    alone = {"pin": {k: v for k, v in saved["pin"].items() if k not in ("chip", "half")}}
    with pytest.raises(ValueError):
        Vault.from_pin(alone, PIN)
    s = Store(tmp_path, vault=Vault.recover(tmp_path / "key.json", PASSWORD))  # the owner gets in with the password
    assert s.vault.mode == "" and tpm.keys == {}
    s.close()


def test_a_pin_from_before_the_chip_is_upgraded(tmp_path, monkeypatch):
    s = Store(tmp_path)
    s.vault.set_password(PASSWORD)
    s.vault.set_pin("4821")  # an old short one keeps working
    assert not s.vault.by_chip
    s.close()
    fake = FakeChip()
    monkeypatch.setattr(chip, "_load", lambda: fake)
    with pytest.raises(ValueError):
        Vault.recover(tmp_path / "key.json", "4822", "pin")
    assert not fake.keys
    v = Vault.recover(tmp_path / "key.json", "4821", "pin")
    assert v.by_chip and len(fake.keys) == 1
    assert Vault.recover(tmp_path / "key.json", "4821", "pin").by_chip and len(fake.keys) == 1


def test_a_broken_chip_never_locks_the_owner_out(tmp_path, tpm):
    s = Store(tmp_path)
    s.vault.set_password(PASSWORD)
    s.set_setting("language", "en")
    s.vault.set_pin(PIN)
    s.close()
    tpm.keys.clear()  # the chip was cleared, or a new mainboard
    opened, d = [], Desktop()
    page = TestClient(recovery_app(d, tmp_path / "key.json", opened.append, "pin"), base_url="http://127.0.0.1", follow_redirects=False)
    page.get("/?key=" + d.key)
    assert "cannot check the PIN" in page.post("/recover", data={"secret": PIN, "kind": "pin"}).text and not opened
    assert page.post("/recover", data={"secret": PASSWORD, "kind": "password"}).status_code == 303
    s = Store(tmp_path, vault=opened[0])
    assert s.setting("language") == "en"
    s.close()


def test_a_chip_that_does_not_answer_well_is_not_used(tmp_path, tpm, monkeypatch):
    monkeypatch.setattr(tpm, "NCryptDecrypt", tpm._call(lambda *a: 0x80090030))
    s = Store(tmp_path)
    s.vault.set_password(PASSWORD)
    s.vault.set_pin(PIN)
    assert not s.vault.by_chip and Vault.from_pin(s.vault.saved, PIN)
    s.close()
