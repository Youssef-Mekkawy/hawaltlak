"""The security chip (TPM) of a Windows PC, used to check the PIN.

The chip keeps a key that it only uses with the right PIN, and that never leaves it.
It counts wrong PINs itself and stops answering after too many. Changing this
program does not change that."""
from __future__ import annotations

import ctypes
import hashlib
import secrets
import sys

PROVIDER = "Microsoft Platform Crypto Provider"
SILENT, OAEP = 0x40, 0x4
WRONG_PIN = {0x80090010, 0x8028008E, 0x80280922}


class ChipError(Exception):
    """The chip did not answer: missing, turned off, cleared, or locked after too many wrong PINs."""

    def __init__(self, code: int):
        self.code = code & 0xFFFFFFFF
        super().__init__(f"0x{self.code:08X}")


class _Padding(ctypes.Structure):
    _fields_ = [("algorithm", ctypes.c_wchar_p), ("label", ctypes.c_void_p), ("size", ctypes.c_uint32)]


def _load():
    return ctypes.WinDLL("ncrypt") if sys.platform == "win32" else None


class Chip:
    def __init__(self):
        dll = _load()
        if dll is None:
            raise ChipError(0x80090030)
        self.dll, P, D, W = dll, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p
        for name, args in {"OpenStorageProvider": [P, W, D], "CreatePersistedKey": [P, P, W, W, D, D], "SetProperty": [P, W, P, D, D],
                           "FinalizeKey": [P, D], "OpenKey": [P, P, W, D, D], "DeleteKey": [P, D], "FreeObject": [P],
                           "Encrypt": [P, P, D, P, P, D, P, D], "Decrypt": [P, P, D, P, P, D, P, D]}.items():
            f = getattr(dll, "NCrypt" + name)
            f.argtypes, f.restype = args, ctypes.c_int32
        self.provider = ctypes.c_void_p()
        self._do("OpenStorageProvider", ctypes.byref(self.provider), PROVIDER, 0)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.dll.NCryptFreeObject(self.provider)

    def _do(self, name, *args):
        code = getattr(self.dll, "NCrypt" + name)(*args)
        if code:
            raise ChipError(code)

    def _set_pin(self, key, pin: str):
        value = hashlib.sha256(b"hawaltlak pin " + pin.encode()).digest()[:20]  # the chip expects 20 bytes
        self._do("SetProperty", key, "PCP_USAGEAUTH", value, len(value), 0)

    def _open(self, name: str):
        key = ctypes.c_void_p()
        self._do("OpenKey", self.provider, ctypes.byref(key), name, 0, SILENT)
        return key

    def _use(self, what: str, key, data: bytes) -> bytes:
        out, size, padding = ctypes.create_string_buffer(512), ctypes.c_uint32(), _Padding("SHA256", None, 0)
        self._do(what, key, data, len(data), ctypes.byref(padding), out, len(out), ctypes.byref(size), OAEP | SILENT)
        return out.raw[:size.value]

    def lock(self, pin: str, secret: bytes) -> tuple[str, bytes]:
        """A new key in the chip for this PIN. Returns its name and the locked secret."""
        name, key, bits = "Hawaltlak PIN " + secrets.token_hex(8), ctypes.c_void_p(), ctypes.c_uint32(2048)
        self._do("CreatePersistedKey", self.provider, ctypes.byref(key), "RSA", name, 0, 0)
        try:
            self._do("SetProperty", key, "Length", ctypes.byref(bits), 4, 0)
            self._set_pin(key, pin)
            self._do("FinalizeKey", key, SILENT)
            return name, self._use("Encrypt", key, secret)
        finally:
            self.dll.NCryptFreeObject(key)

    def unlock(self, pin: str, name: str, data: bytes) -> bytes:
        """Raises ValueError if the chip says that the PIN is wrong."""
        key = self._open(name)
        try:
            self._set_pin(key, pin)
            return self._use("Decrypt", key, data)
        except ChipError as e:
            if e.code in WRONG_PIN:
                raise ValueError("pin")
            raise
        finally:
            self.dll.NCryptFreeObject(key)

    def forget(self, name: str):
        self._do("DeleteKey", self._open(name), 0)


def forget(name: str):
    """Remove a key that is not needed any more. If it fails, a useless key stays in the chip."""
    try:
        with Chip() as c:
            c.forget(name)
    except ChipError:
        pass


def works() -> bool:
    """Try the whole way with a test key. No wrong PIN is tried."""
    secret, name = secrets.token_bytes(32), ""
    try:
        with Chip() as c:
            name, data = c.lock("740391", secret)
            return c.unlock("740391", name, data) == secret
    except (ChipError, ValueError, AttributeError):
        return False
    finally:
        if name:
            forget(name)
