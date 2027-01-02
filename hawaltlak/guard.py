"""Opens files through the separate process (worker.py) and checks what comes back."""
from __future__ import annotations

import atexit
import math
import os
import re
import subprocess
import sys
import threading
from contextlib import contextmanager
from dataclasses import fields
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional

import numpy as np

from .pictures import MAX_PICTURE, MAX_PIXELS, Picture, kind
from .reader.result import ACCOUNT, ADDRESS, CARD, IBAN, PHONE, UNKNOWN, WALLET, Payment
from .worker import receive, send

READ, OPEN = 90, 300  # seconds
REFERENCE = re.compile(r"[0-9]{12}")
KEEP = {"PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
        "PYTHONPATH", "PATHEXT", "COMSPEC", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "HAWALTLAK_TESSERACT", "HAWALTLAK_TESSDATA"}


class Broken(Exception):
    """The process stopped, took too long, or sent something that makes no sense."""


class Worker:
    def __init__(self):
        root = str(Path(__file__).resolve().parents[1])
        env = {k: v for k, v in os.environ.items() if k.upper() in KEEP}
        env.update(PYTHONDONTWRITEBYTECODE="1", OPENCV_IO_MAX_IMAGE_PIXELS=str(MAX_PIXELS), OMP_THREAD_LIMIT="1")
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--worker"]
        else:
            cmd = [sys.executable, "-m", "hawaltlak.worker"]
            env["PYTHONPATH"] = os.pathsep.join(x for x in (root, env.get("PYTHONPATH")) if x)
        self.process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=root,
                                        creationflags=0x08000000 if sys.platform == "win32" else 0)
        with self.time(60):
            self.limited = self.answer(0)[0].get("limited") is True

    def stop(self):
        self.process.kill()
        self.process.wait()
        for f in (self.process.stdin, self.process.stdout):
            try:
                f.close()
            except OSError:
                pass

    @contextmanager
    def time(self, seconds: int):
        """End the process if it takes too long. Any problem with it becomes Broken."""
        timer = threading.Timer(seconds, self.process.kill)
        timer.daemon = True
        timer.start()
        try:
            yield
        except (EOFError, OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as e:
            raise Broken(type(e).__name__)
        finally:
            timer.cancel()

    def answer(self, most: int):
        return receive(self.process.stdout, most)

    def ask(self, head: dict, data: bytes):
        send(self.process.stdin, head, data)


_free: list[Worker] = []
_lock = threading.Lock()


@contextmanager
def _worker():
    with _lock:
        w = _free.pop() if _free else None
    if w and w.process.poll() is not None:
        w.stop()
        w = None
    w = w or Worker()
    good = False
    try:
        yield w
        good = True
    finally:
        if good:
            with _lock:
                _free.append(w)
        else:
            w.stop()


def rest(keep: int = 1):
    """After a big import, keep only one process waiting."""
    with _lock:
        extra = _free[keep:]
        del _free[keep:]
    for w in extra:
        w.stop()


atexit.register(rest, 0)


def limited() -> bool:
    """Did the process manage to give up its rights on this PC?"""
    try:
        with _worker() as w:
            return w.limited
    except Broken:
        return False


def open_file(name: str, data: bytes) -> Iterator[Picture]:
    """The pictures in one file. A bad file gives one Picture with an error."""
    if not name.lower().endswith(".pdf"):
        error = "" if kind(data) else "This file is not a picture"
        if len(data) > MAX_PICTURE:
            error = "too big"
        yield Picture(name, b"" if error else data, error)
        return
    found = []
    try:
        with _worker() as w, w.time(OPEN):
            w.ask({"do": "open", "name": name}, data)
            while True:
                head, picture = w.answer(MAX_PICTURE)
                if not head.get("more"):
                    if head.get("error"):
                        found.append(Picture(name, b"", "This PDF cannot be opened"))
                    break
                error = str(head["error"])[:100]
                if not error and not kind(picture):
                    error = "This page cannot be read"
                found.append(Picture(str(head["name"])[:300], b"" if error else picture, error))
    except Broken:
        found.append(Picture(name, b"", "This PDF cannot be opened"))
    yield from found


def text(x, most=200):
    if x is not None and (not isinstance(x, str) or len(x) > most):
        raise ValueError("text")
    return x


def simple(x, depth=0):
    """Short texts, normal numbers, and small lists of them. Anything else is refused."""
    if isinstance(x, dict) and depth < 3 and len(x) < 100:
        return {text(k): simple(v, depth + 1) for k, v in x.items()}
    if isinstance(x, list) and depth < 3 and len(x) < 100:
        return [simple(v, depth + 1) for v in x]
    if x is None or isinstance(x, bool):
        return x
    if isinstance(x, (int, float)):
        if not math.isfinite(x) or abs(x) > 1e12:  # NaN would also break the page
            raise ValueError("number")
        return x
    return text(x, 500)


def boxes(d: dict) -> dict:
    d = simple(d)
    if not isinstance(d, dict) or not all(isinstance(b, list) and len(b) == 4 and all(isinstance(n, (int, float)) and abs(n) < 1e6 for n in b) for b in d.values()):
        raise ValueError("box")
    return d


def _payment(d: dict) -> Payment:
    """Only simple values of the expected kind and size."""
    d = {f.name: d[f.name] for f in fields(Payment)}
    if d["amount"] is not None and not (type(d["amount"]) in (int, float) and 0 <= d["amount"] < 1e10):
        raise ValueError("amount")
    d["date"] = datetime.fromisoformat(d["date"]) if d["date"] else None
    if d["receiver_type"] not in (PHONE, WALLET, ADDRESS, ACCOUNT, IBAN, CARD, UNKNOWN) or d["status"] not in ("successful", "failed", "unknown"):
        raise ValueError("type")
    for k in ("reference", "sender_name", "sender_account", "receiver_name", "receiver_account", "note", "language"):
        d[k] = text(d[k])
    if d["reference"] is not None and not REFERENCE.fullmatch(d["reference"]):
        raise ValueError("reference")
    for k in ("problems", "options"):
        if not isinstance(d[k], dict):
            raise ValueError(k)
        d[k] = simple(d[k])
    d["boxes"] = boxes(d["boxes"])
    return Payment(**d)


def read(data: bytes) -> Optional[Payment]:
    """The payment in a picture, or None if it cannot be read."""
    try:
        with _worker() as w, w.time(READ):
            w.ask({"do": "read"}, data)
            head, _ = w.answer(0)
            return _payment(head["payment"]) if "payment" in head else None
    except Broken:
        return None


def pixels(data: bytes) -> Optional[np.ndarray]:
    """The picture as plain colours, which cannot carry anything harmful."""
    try:
        with _worker() as w, w.time(READ):
            w.ask({"do": "pixels"}, data)
            head, raw = w.answer(MAX_PIXELS * 3)
            if "error" in head:
                return None
            return np.frombuffer(raw, np.uint8).reshape(int(head["height"]), int(head["width"]), 3).copy()
    except Broken:
        return None


def protect_folder(folder: Path) -> bool:
    """Windows: the limited process may not read this folder, only the app itself."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes as w

        a = ctypes.WinDLL("advapi32", use_last_error=True)
        descriptor, sacl = ctypes.c_void_p(), ctypes.c_void_p()
        present, default = w.BOOL(), w.BOOL()
        a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR, w.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
        a.GetSecurityDescriptorSacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(w.BOOL), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(w.BOOL)]
        a.SetNamedSecurityInfoW.argtypes = [w.LPCWSTR, ctypes.c_int, w.DWORD] + [ctypes.c_void_p] * 4
        a.SetNamedSecurityInfoW.restype = w.DWORD
        return bool(a.ConvertStringSecurityDescriptorToSecurityDescriptorW("S:(ML;OICI;NRNWNX;;;ME)", 1, ctypes.byref(descriptor), None)
                    and a.GetSecurityDescriptorSacl(descriptor, ctypes.byref(present), ctypes.byref(sacl), ctypes.byref(default))
                    and a.SetNamedSecurityInfoW(str(folder), 1, 0x10, None, None, None, sacl) == 0)
    except (OSError, AttributeError):
        return False
