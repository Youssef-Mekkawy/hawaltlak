"""The separate process that opens pictures and PDFs.

A damaged or harmful file can only affect this process. It gets one file at a
time and never the key, the database or the page. Before the first file it gives
up what it can: memory over a limit, and on Windows the right to change the
person's files or to read the data folder.

Messages in both directions: 4 bytes length, JSON, 8 bytes length, raw bytes.
Never pickle, because the other side must not trust what comes from here."""
from __future__ import annotations

import json
import os
import struct
import sys

MEMORY = 2 * 1024 ** 3


def send(out, head: dict, data=b""):
    text = json.dumps(head, default=float).encode()
    out.write(struct.pack(">I", len(text)) + text + struct.pack(">Q", len(data)))
    out.write(data)
    out.flush()


def _exactly(source, n: int) -> bytes:
    data = source.read(n)
    if len(data) != n:
        raise EOFError
    return data


def receive(source, most: int) -> tuple[dict, bytes]:
    n = struct.unpack(">I", _exactly(source, 4))[0]
    if n > 1_000_000:
        raise ValueError("message too long")
    head = json.loads(_exactly(source, n))
    n = struct.unpack(">Q", _exactly(source, 8))[0]
    if n > most:
        raise ValueError("message too long")
    return head, _exactly(source, n)


def _limit_windows() -> bool:
    import ctypes
    from ctypes import wintypes as w

    k, a = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32", use_last_error=True)

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", w.DWORD), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t),
                    ("processes", w.DWORD), ("e", ctypes.c_size_t), ("f", w.DWORD), ("g", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process", ctypes.c_size_t), ("job", ctypes.c_size_t),
                    ("h", ctypes.c_size_t), ("i", ctypes.c_size_t)]

    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = w.HANDLE, [ctypes.c_void_p, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.GetCurrentProcess.restype = w.HANDLE
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job, info = k.CreateJobObjectW(None, None), Extended()
    info.basic.flags = 0x8 | 0x200 | 0x2000  # number of processes, total memory, end Tesseract together with us
    info.basic.processes, info.job = 8, MEMORY
    good = bool(k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                and k.AssignProcessToJobObject(job, k.GetCurrentProcess()))

    class Label(ctypes.Structure):
        _fields_ = [("sid", ctypes.c_void_p), ("attributes", w.DWORD)]

    token, sid = w.HANDLE(), ctypes.c_void_p()
    a.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    a.ConvertStringSidToSidW.argtypes = [w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    a.GetLengthSid.argtypes, a.GetLengthSid.restype = [ctypes.c_void_p], w.DWORD
    a.SetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    if not a.OpenProcessToken(k.GetCurrentProcess(), 0x80 | 0x8, ctypes.byref(token)):
        return False
    if not a.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(sid)):  # "low integrity", like a browser tab
        return False
    label = Label(sid, 0x20)
    return bool(a.SetTokenInformation(token, 25, ctypes.byref(label), ctypes.sizeof(label) + a.GetLengthSid(sid))) and good


def _limit_unix() -> bool:
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))  # cannot write to any file
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (4 * MEMORY, 4 * MEMORY))
        import ctypes
        return ctypes.CDLL(None).prctl(38, 1, 0, 0, 0) == 0  # can never get more rights
    return True


def _limit() -> bool:
    try:
        return _limit_windows() if sys.platform == "win32" else _limit_unix()
    except Exception:
        return False


def main() -> int:
    source, out = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    if sys.platform == "win32":
        import msvcrt
        msvcrt.setmode(source.fileno(), os.O_BINARY)
        msvcrt.setmode(out.fileno(), os.O_BINARY)
    os.dup2(os.open(os.devnull, os.O_RDWR), 0)
    os.dup2(2, 1)  # anything a library prints must not end up between the messages

    import cv2

    from . import pictures
    from .reader import ocr, read_image

    cv2.setNumThreads(1)
    try:
        ocr.tesseract_path(), ocr.data_dir()
    except RuntimeError:
        pass
    send(out, {"limited": _limit()})
    while True:
        try:
            ask, data = receive(source, pictures.MAX_PDF)
        except EOFError:
            return 0
        try:
            if ask["do"] == "open":
                for p in pictures.expand(ask["name"], data):
                    send(out, {"more": True, "name": p.name, "error": p.error}, p.data)
                send(out, {})
                continue
            img = pictures.decode(data)
            if img is None:
                send(out, {"error": "unreadable"})
            elif ask["do"] == "pixels":
                send(out, {"height": img.shape[0], "width": img.shape[1]}, img.tobytes())
            else:
                send(out, {"payment": read_image(img).to_dict()})
        except Exception as e:  # MemoryError too
            send(out, {"error": "unreadable", "why": type(e).__name__})


if __name__ == "__main__":
    sys.exit(main())
