"""Can the security chip (TPM) of this PC protect a PIN?  Windows only. Run it as a normal user:

    .venv\\Scripts\\python tools\\tpm_test.py

It makes one test key in the chip, tries it with a right and a wrong PIN, and deletes it.
It never opens Hawaltlak or its data. It uses only two wrong tries, and the chip forgets them by itself."""
from __future__ import annotations

import ctypes
import hashlib
import os
import sys
import time

NAME, PROVIDER = "Hawaltlak TPM test", "Microsoft Platform Crypto Provider"
SILENT, OVERWRITE, OAEP = 0x40, 0x80, 0x4
KNOWN = {0x80090016: "the key was not found", 0x80090029: "not supported", 0x80090030: "the device is not ready",
         0x80090022: "Windows wanted to show a window", 0x80090010: "wrong PIN", 0x8009000B: "the key may not be used like this",
         0x80280921: "the chip is locked after too many wrong tries", 0x8028008E: "wrong PIN", 0x80280922: "wrong PIN",
         0x80090027: "a wrong parameter", 0x80090035: "the device that is needed is not there"}


class Failed(Exception):
    def __init__(self, step: str, code: int):
        self.code = code & 0xFFFFFFFF
        super().__init__(f"{step}: 0x{self.code:08X} {KNOWN.get(self.code, '')}".strip())


class Padding(ctypes.Structure):
    _fields_ = [("algorithm", ctypes.c_wchar_p), ("label", ctypes.c_void_p), ("size", ctypes.c_uint32)]


class Chip:
    def __init__(self, dll):
        self.dll, P, D, W = dll, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p
        for name, args in {"OpenStorageProvider": [P, W, D], "CreatePersistedKey": [P, P, W, W, D, D], "SetProperty": [P, W, P, D, D],
                           "GetProperty": [P, W, P, D, P, D], "FinalizeKey": [P, D], "OpenKey": [P, P, W, D, D], "DeleteKey": [P, D],
                           "FreeObject": [P], "Encrypt": [P, P, D, P, P, D, P, D], "Decrypt": [P, P, D, P, P, D, P, D],
                           "ExportKey": [P, P, W, P, P, D, P, D]}.items():
            f = getattr(dll, "NCrypt" + name)
            f.argtypes, f.restype = args, ctypes.c_int32
        self.provider = ctypes.c_void_p()
        self.do("OpenStorageProvider", ctypes.byref(self.provider), PROVIDER, 0)

    def do(self, name, *args):
        code = getattr(self.dll, "NCrypt" + name)(*args)
        if code:
            raise Failed(name, code)

    def about(self) -> str:
        text, size = ctypes.create_unicode_buffer(512), ctypes.c_uint32()
        self.do("GetProperty", self.provider, "PCP_PLATFORM_TYPE", text, ctypes.sizeof(text), ctypes.byref(size), 0)
        return text.value

    def pin(self, key, pin: str):
        value = hashlib.sha1(pin.encode()).digest()  # the chip expects 20 bytes here
        self.do("SetProperty", key, "PCP_USAGEAUTH", value, len(value), 0)

    def create(self, pin: str):
        key, bits = ctypes.c_void_p(), ctypes.c_uint32(2048)
        self.do("CreatePersistedKey", self.provider, ctypes.byref(key), "RSA", NAME, 0, OVERWRITE)
        self.do("SetProperty", key, "Length", ctypes.byref(bits), 4, 0)
        self.pin(key, pin)
        self.do("FinalizeKey", key, SILENT)
        return key

    def open(self):
        key = ctypes.c_void_p()
        self.do("OpenKey", self.provider, ctypes.byref(key), NAME, 0, SILENT)
        return key

    def _use(self, name, key, data: bytes) -> bytes:
        out, size, padding = ctypes.create_string_buffer(512), ctypes.c_uint32(), Padding("SHA256", None, 0)
        self.do(name, key, data, len(data), ctypes.byref(padding), out, len(out), ctypes.byref(size), OAEP | SILENT)
        return out.raw[:size.value]

    def encrypt(self, key, data):
        return self._use("Encrypt", key, data)

    def decrypt(self, data, pin=None):
        key = self.open()
        try:
            if pin is not None:
                self.pin(key, pin)
            return self._use("Decrypt", key, data)
        finally:
            self.dll.NCryptFreeObject(key)

    def export(self):
        key, size = self.open(), ctypes.c_uint32()
        try:
            self.do("ExportKey", key, None, "RSAFULLPRIVATEBLOB", None, None, 0, ctypes.byref(size), SILENT)
        finally:
            self.dll.NCryptFreeObject(key)

    def delete(self):
        self.do("DeleteKey", self.open(), 0)


def main(dll=None) -> int:
    if dll is None:
        if sys.platform != "win32":
            print("This test is only for Windows.")
            return 1
        dll = ctypes.WinDLL("ncrypt")
        print("Windows", sys.getwindowsversion().build, "| Python", sys.version.split()[0])
    results = []

    def line(name, good, more=""):
        results.append(good)
        print(("OK      " if good else "FAILED  ") + name + (f"  ({more})" if more else ""))

    def refused(name, f):
        try:
            f()
            line(name, False, "it was allowed")
        except Failed as e:
            line(name, True, str(e))

    made = False
    try:
        chip = Chip(dll)
        print("Chip:", chip.about())
        secret, started = os.urandom(32), time.time()
        key = chip.create("48215930")
        made = True
        line("The chip makes a key with a PIN", True, f"{time.time() - started:.1f} s")
        locked = chip.encrypt(key, secret)
        dll.NCryptFreeObject(key)
        started = time.time()
        line("The right PIN opens it", chip.decrypt(locked, "48215930") == secret, f"{time.time() - started:.2f} s")
        refused("A wrong PIN is refused by the chip", lambda: chip.decrypt(locked, "11112222"))
        refused("No PIN is refused by the chip", lambda: chip.decrypt(locked))
        refused("The key cannot be copied out", chip.export)
        line("The right PIN still opens it", chip.decrypt(locked, "48215930") == secret)
    except Failed as e:
        line("Stopped", False, str(e))
    finally:
        if made:
            try:
                chip.delete()
                print("The test key was deleted.")
            except Failed as e:
                print("The test key could not be deleted:", e)
    good = len(results) == 6 and all(results)
    print("\nRESULT:", "this PC can protect the PIN with its chip" if good else "not possible like this. Send me all the lines above")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
