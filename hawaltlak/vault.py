"""The encryption key, and AES-256-GCM for the pictures.

One random 256-bit key protects everything on this PC. Different keys are made
from it for the database (SQLCipher), the pictures and their file names.
The key itself is never saved as it is:
  - on Windows it is locked by Windows for this user account (DPAPI);
  - if the person sets a backup password, a second copy locked with that
    password goes with the backups, so they open on another PC too.
On other systems the key is in a file that only this user can read.

With a PIN or the strong lock, that copy is removed. Then the PIN or the password is
needed to open the key, so changing the program or its settings does not skip it.
If the PC has a security chip, the chip checks the PIN and limits the guesses (chip.py)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .chip import Chip, ChipError, forget

ABOUT = b"hawaltlak key 1"


class PinBroken(Exception):
    """The PIN cannot be checked on this PC now. The backup password still works."""


class KeyLost(Exception):
    """The data is here but its key cannot be opened."""

    def __init__(self, text: str, mode: str = ""):
        super().__init__(text)
        self.mode = mode  # "pin" or "password": what the person has to enter


def _b(x: bytes) -> str:
    return base64.b64encode(x).decode()


def _dpapi(data: bytes, lock: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    f = crypt.CryptProtectData if lock else crypt.CryptUnprotectData
    f.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                  wintypes.DWORD, ctypes.POINTER(Blob)]
    f.restype = wintypes.BOOL
    kernel.LocalFree.argtypes, kernel.LocalFree.restype = [ctypes.c_void_p], ctypes.c_void_p
    buffer = ctypes.create_string_buffer(data, len(data))
    given, out = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), Blob()
    if not f(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(out)):  # 1: never show a window
        raise OSError("Windows could not open or lock the key")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def write_safely(target: Path, data: bytes):
    """All or nothing: a power cut never leaves half a file."""
    part = target.with_name(target.name + ".part")
    with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    part.replace(target)


class Vault:
    def __init__(self, key: bytes):
        self._key = key
        self.file: Path | None = None
        self.saved: dict = {}

    def _sub(self, use: str) -> bytes:
        return hmac.new(self._key, b"hawaltlak " + use.encode(), hashlib.sha256).digest()

    @property
    def database(self) -> str:
        return self._sub("database").hex()

    @property
    def id(self) -> str:
        return self._sub("id").hex()[:16]

    # ---------- pictures ----------

    def name(self, sha: str) -> str:
        """The file name says nothing about the picture, not even its fingerprint."""
        return hmac.new(self._sub("names"), sha.encode(), hashlib.sha256).hexdigest()[:40] + ".bin"

    def seal(self, data: bytes, sha: str) -> bytes:
        nonce = secrets.token_bytes(12)
        return nonce + AESGCM(self._sub("pictures")).encrypt(nonce, data, sha.encode())

    def unseal(self, data: bytes, sha: str) -> bytes:
        """Raises ValueError if the file was changed or damaged."""
        try:
            return AESGCM(self._sub("pictures")).decrypt(data[:12], data[12:], sha.encode())
        except InvalidTag:
            raise ValueError("damaged")

    # ---------- backup password ----------

    @staticmethod
    def _stretch(password: str, salt: bytes) -> bytes:
        return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 17, r=8, p=1, maxmem=2 ** 28, dklen=32)

    def _locked_with(self, secret: str) -> dict:
        salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
        box = AESGCM(self._stretch(secret, salt)).encrypt(nonce, self._key, ABOUT)
        return {"id": self.id, "salt": _b(salt), "nonce": _b(nonce), "key": _b(box)}

    def set_password(self, password: str):
        self.saved["password"] = self._locked_with(password)
        self._save()

    @property
    def box(self) -> dict | None:
        """The key locked with the backup password. Safe to put next to a backup."""
        return self.saved.get("password")

    @classmethod
    def from_box(cls, box: dict, password: str) -> "Vault":
        """Raises ValueError if the password is wrong."""
        try:
            salt, nonce, key = (base64.b64decode(box[k]) for k in ("salt", "nonce", "key"))
            return cls(AESGCM(cls._stretch(password, salt)).decrypt(nonce, key, ABOUT))
        except (InvalidTag, KeyError, TypeError, ValueError):
            raise ValueError("password")

    # ---------- on this PC ----------

    @property
    def by_windows(self) -> bool:
        return "windows" in self.saved

    def _save(self):
        write_safely(self.file, json.dumps(self.saved, indent=1).encode())

    @staticmethod
    def _mode(saved: dict) -> str:
        return "password" if saved.get("strong") is True else "pin" if "pin" in saved else ""

    @property
    def mode(self) -> str:
        """What opens the key: "pin", "password" (the strong lock) or "" (this PC by itself)."""
        return self._mode(self.saved)

    @property
    def _chip_key(self) -> str:
        return (self.saved.get("pin") or {}).get("chip", "")

    @property
    def by_chip(self) -> bool:
        return bool(self._chip_key)

    def _only(self, name: str, value):
        old = self._chip_key
        for k in ("windows", "file", "pin", "strong"):
            self.saved.pop(k, None)
        self.saved[name] = value
        self._save()
        if old and old != self._chip_key:
            forget(old)

    def set_strong(self):
        if not self.box:
            raise ValueError("password")
        self._only("strong", True)

    def set_pin(self, pin: str):
        """Lock the key with the PIN and, if possible, with a secret that only the chip can open with the same
        PIN. On Windows all of it is locked for this user too, so a copy of the files is not enough to guess."""
        if not self.box:
            raise ValueError("password")  # otherwise a forgotten PIN would lose everything
        value, half = {}, secrets.token_bytes(32)
        try:
            with Chip() as chip:
                name, data = chip.lock(pin, half)
                if chip.unlock(pin, name, data) == half:  # be sure before anything depends on it
                    value = {"chip": name, "half": _b(data)}
        except (ChipError, ValueError, AttributeError):
            pass
        inside = json.dumps(self._locked_with(pin + half.hex() if value else pin)).encode()
        value["plain"] = _b(inside)
        if sys.platform == "win32":
            try:
                locked = _dpapi(inside, True)
                if _dpapi(locked, False) == inside:
                    value["windows"] = _b(locked)
                    del value["plain"]
            except OSError:
                pass
        self._only("pin", value)

    def improve_pin(self, pin: str):
        """A PIN from before the chip was used, or from a time when it did not work."""
        if self.mode == "pin" and not self.by_chip:
            try:
                Chip().__exit__()
            except (ChipError, AttributeError):
                return
            self.set_pin(pin)

    @classmethod
    def from_pin(cls, saved: dict, pin: str) -> "Vault":
        """Raises ValueError if the PIN is wrong, and PinBroken if it cannot be checked."""
        try:
            value = saved["pin"]
            inside = json.loads(_dpapi(base64.b64decode(value["windows"]), False) if "windows" in value else base64.b64decode(value["plain"]))
            half = ""
            if "chip" in value:
                with Chip() as chip:
                    half = chip.unlock(pin, value["chip"], base64.b64decode(value["half"])).hex()
        except (ChipError, OSError, KeyError, TypeError, AttributeError) as e:
            raise PinBroken(str(e))
        return cls.from_box(inside, pin + half)

    def open_by_itself(self):
        """No PIN and no strong lock."""
        self._lock_here()

    def _lock_here(self):
        old = self._chip_key
        for k in ("windows", "file", "pin", "strong"):
            self.saved.pop(k, None)
        if sys.platform == "win32":
            try:
                locked = _dpapi(self._key, True)
                if _dpapi(locked, False) == self._key:  # be sure before anything depends on it
                    self.saved["windows"] = _b(locked)
            except OSError:
                pass
        if "windows" not in self.saved:
            self.saved["file"] = _b(self._key)
        self._save()
        if old:
            forget(old)

    @classmethod
    def open(cls, file: Path, may_create: bool) -> "Vault":
        if not file.exists():
            if not may_create:
                raise KeyLost("The key file (key.json) is missing.")
            vault = cls(secrets.token_bytes(32))
            vault.file = file
            vault._lock_here()
            return vault
        try:
            saved = json.loads(file.read_text())
            if cls._mode(saved):
                raise KeyLost("Enter your PIN or password to open it.", cls._mode(saved))
            key = _dpapi(base64.b64decode(saved["windows"]), False) if "windows" in saved else base64.b64decode(saved["file"])
        except (OSError, ValueError, KeyError, AttributeError):
            raise KeyLost("This Windows account cannot open the key.")
        vault = cls(key)
        vault.file, vault.saved = file, saved
        return vault

    @classmethod
    def recover(cls, file: Path, secret: str, kind: str = "password") -> "Vault":
        """Open the key with the PIN or the backup password. Raises ValueError if it is wrong.
        The password also removes a PIN that was forgotten, but never the strong lock."""
        saved = json.loads(file.read_text())
        vault = cls.from_pin(saved, secret) if kind == "pin" else cls.from_box(saved.get("password") or {}, secret)
        vault.file, vault.saved = file, saved
        if kind == "password" and vault.mode != "password":
            vault._lock_here()
        if kind == "pin":
            vault.improve_pin(secret)
        return vault
