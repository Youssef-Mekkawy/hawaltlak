"""Bad files must end as a normal answer, never as a crash or a frozen app."""
import struct
import sys
import zlib

import cv2
import numpy as np
import pytest
from fake import draw

from hawaltlak import guard, weak
from hawaltlak.importer import add_files
from hawaltlak.store import Store

good = cv2.imencode(".jpg", draw())[1].tobytes()


def huge_png(w, h):
    """A few bytes that say: I am a picture with billions of pixels."""
    part = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(b"\0" * 1000)) + part(b"IEND", b"")


def test_bad_files_do_not_stop_the_good_one(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "MAX_PICTURE", 5_000_000)
    files = [("virus.jpg", b"MZ\x90\x00" + b"\0" * 500), ("page.png", b"<html><script>alert(1)</script>"), ("tiff.jpg", cv2.imencode(".tiff", draw())[1].tobytes()),
             ("bomb.png", huge_png(60000, 60000)), ("line.png", cv2.imencode(".png", np.zeros((9000, 60, 3), np.uint8))[1].tobytes()),
             ("half.jpg", good[:300]), ("empty.jpg", b""), ("bad.pdf", b"%PDF-1.7 nonsense"), ("empty.pdf", b""),
             ("big.jpg", good + b"\0" * 5_000_000), ("good.jpg", good)]
    store = Store(tmp_path)
    results = {r["name"]: r["result"] for r in list(add_files(store, files))[1:]}
    store.close()
    assert results.pop("good.jpg") == "added"
    assert results.pop("big.jpg") == "too_big"
    assert results.pop("bad.pdf") == results.pop("empty.pdf") == "pdf"
    assert len(results) == 7 and set(results.values()) == {"unreadable"}


def test_a_crash_or_a_freeze_is_only_one_bad_file(monkeypatch):
    with guard._worker() as w:
        w.process.kill()
        w.process.wait()
    assert guard.read(good).amount  # a new process is started
    monkeypatch.setattr(guard, "READ", 0.01)
    assert guard.read(good) is None
    monkeypatch.setattr(guard, "READ", 90)
    assert guard.read(good).amount


def test_the_process_has_no_secrets_and_fewer_rights(monkeypatch):
    monkeypatch.setenv("HAWALTLAK_HOME", "/secret/place")
    guard.rest(0)
    assert guard.limited()
    if sys.platform == "linux":  # the only system that shows the environment of another process
        env = open(f"/proc/{guard._free[-1].process.pid}/environ").read()
        assert "secret" not in env


@pytest.mark.parametrize("change", [{"amount": "=1+1"}, {"amount": -5}, {"reference": "x" * 5000}, {"receiver_type": "<b>"}, {"problems": "x"},
                                    {"boxes": {"sender_account": ["a", 1, 2, 3]}}, {"sender_name": {"a": 1}}, {"date": "soon"}])
def test_strange_answers_are_refused(change):
    d = guard.read(good).to_dict()
    assert guard._payment(d).amount
    with pytest.raises((ValueError, TypeError)):
        guard._payment({**d, **change})


def test_easy_pins():
    for p in ("1234", "0000", "4321", "1212", "1122", "123123", "2580", "1999", "2026", "150599", "15051999", "19990515", "112233", "123456", "9876", "7777", "0123", "1235"):
        assert weak.pin(p), p
    for p in ("4821", "7305", "908473", "60918274"):
        assert not weak.pin(p), p


def test_easy_passwords():
    for p in ("short", "1234567890", "aaaaaaaaaaaa", "password123", "Hawaltlak2026", "qwertyuiop12", "01012345678", "abcabcabcabc", "باسورد1234"):
        assert weak.password(p), p
    for p in ("long enough 1", "a different one", "coffee ladder blue train", "قهوة سلم أزرق قطر", "kT9#vmQ2xw"):
        assert not weak.password(p), p
