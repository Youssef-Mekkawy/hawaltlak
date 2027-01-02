"""hawaltlak                                Opens the app in its own window.
hawaltlak --browser                      Opens it in your browser instead.
hawaltlak "folder or file" [--workers 8]  Only reads pictures and PDFs and writes an Excel file."""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import cv2
from openpyxl import Workbook
from openpyxl.styles import Font

from . import chip, guard
from .pictures import FILES
from .reader import ocr

PORT = 8321
COLUMNS = ["file", "result", "amount", "date", "reference", "sender_name", "sender_account",
           "receiver_name", "receiver_account", "receiver_type", "status", "note", "check"]


def find(paths: list[str]) -> list[Path]:
    out = []
    for p in map(Path, paths):
        out += sorted(f for f in p.rglob("*") if f.suffix.lower() in FILES and f.is_file()) if p.is_dir() else [p]
    return out


def _read(pic):
    if pic.error:
        return pic.name, None, pic.error
    p = guard.read(pic.data)
    return pic.name, p, None if p else "This file is not a picture"


def _running(port: int) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1) as r:
            found = json.load(r)
            return found if found.get("app") == "hawaltlak" else None
    except (OSError, ValueError):
        return None


def _show(port: int):
    """Hawaltlak is already open: bring it to the front."""
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/show", b"", {"X-Hawaltlak": "1"})
    try:
        urllib.request.urlopen(request, timeout=3).close()
    except OSError:
        pass


def window() -> int:
    from . import desktop

    port = int(os.environ.get("HAWALTLAK_PORT", PORT))
    found = _running(port)
    if found:
        _show(port) if found.get("window") else webbrowser.open(f"http://127.0.0.1:{port}")
        return 0
    return desktop.run(port)


def self_test() -> int:
    """Used after building the app: can this copy read a picture and open its data?"""
    import tempfile

    import numpy as np

    from .store import Store

    img = np.full((120, 520, 3), 255, np.uint8)
    cv2.putText(img, "123456", (30, 85), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (0, 0, 0), 6, cv2.LINE_AA)
    try:
        good = "123456" in ocr.run(img).replace(" ", "")
        ocr.run(img, "ara")  # fails if the Arabic data is missing
    except (OSError, RuntimeError) as e:
        print("The OCR does not work:", ascii(str(e)))
        return 1
    with tempfile.TemporaryDirectory() as d:
        store = Store(Path(d))
        store.set_setting("language", "ar")
        good = good and store.setting("language") == "ar" and not store.has_payments()
        print("Key protected by Windows:", store.vault.by_windows)
        good = good and (sys.platform != "win32" or store.vault.by_windows)
        store.close()
    import webview  # noqa: F401  the window library must be inside too
    print("PIN can be protected by the security chip:", chip.works())
    print("Files are opened by a process with fewer rights:", guard.limited())
    print("OK" if good else "FAILED")
    return 0 if good else 1


def _store():
    """Open the data. With a lock, or if Windows cannot open the key any more, ask for the PIN or password."""
    from getpass import getpass

    from .desktop import say
    from .limit import Limit
    from .reader.rules import western
    from .store import Problem, Store, home
    from .vault import KeyLost, PinBroken, Vault

    try:
        return Store()
    except KeyLost as e:
        locked = e
        print(f"Your data is locked. {e}")
    file = home() / "key.json"
    if not file.exists() or not json.loads(file.read_text() or "{}").get("password"):
        say("There is no backup password for your data, so it cannot be opened. Nothing was deleted.")
        return None
    if sys.stdin is None or not sys.stdin.isatty():
        say("Your data is locked. Open Hawaltlak in the normal way and enter it there.")
        return None
    limit, pin = Limit.beside(file), locked.mode == "pin"
    while True:
        secret = getpass(("Your PIN, or your backup password if you forgot it" if pin else "Your password") + " (it does not show while you type): ")
        kind = "pin" if pin and re.fullmatch(r"\d{4,8}", secret) else "password"
        try:
            limit.start(kind)
            vault = Vault.recover(file, western(secret) if kind == "pin" else secret, kind)
            limit.right(kind)
            return Store(vault=vault)
        except ValueError:
            print("Wrong PIN." if kind == "pin" else "Wrong password.")
        except PinBroken:
            print("This PC cannot check the PIN now. Use your backup password.")
        except Problem as e:
            print(f"Too many wrong tries. Wait {-(-e.info['seconds'] // 60)} minutes.")
            return None


def site() -> int:
    """Start the local site and open it. If it is already running, only open it."""
    import uvicorn

    from .server import create_app

    port = int(os.environ.get("HAWALTLAK_PORT", PORT))
    url = f"http://127.0.0.1:{port}"
    show = not os.environ.get("HAWALTLAK_NO_BROWSER")
    found = _running(port)
    if found:
        print("Hawaltlak is already open:", url)
        if found.get("window"):
            _show(port)
        elif show:
            webbrowser.open(url)
        return 0
    store = _store()
    if not store:
        return 1
    print(f"Hawaltlak: {url}\nYour data: {store.folder}\nKeep this window open. To stop, press Ctrl+C.")
    if show:
        threading.Timer(1.2, webbrowser.open, [url]).start()
    app = create_app(store)
    app.state.backups.start()
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    finally:
        app.state.backups.stop()
        store.close()
    return 0


def main(args: list[str] | None = None) -> int:
    args = sys.argv[1:] if args is None else args
    if args == ["--worker"]:  # started by guard.py in the installed app
        from .worker import main as work
        return work()
    if sys.stdout is None or sys.stderr is None:  # the installed Windows app has no console
        sys.stdout = sys.stderr = open(os.devnull, "w")
    sys.stdout.reconfigure(errors="replace")  # old Windows consoles cannot print Arabic
    browser = "--browser" in args or bool(os.environ.get("HAWALTLAK_NO_BROWSER"))
    args = [a for a in args if a != "--browser"]
    workers = os.cpu_count() or 2
    if "--workers" in args:
        i = args.index("--workers")
        try:
            workers = max(1, int(args[i + 1]))
        except (IndexError, ValueError):
            print("Write a number after --workers, for example: --workers 4")
            return 1
        args = args[:i] + args[i + 2:]
    missing = [a for a in args if a != "--check" and not Path(a).exists()]
    if missing:
        print("Not found:", *missing, sep="\n  ")
        return 1
    try:
        ocr.tesseract_path(), ocr.data_dir()
    except RuntimeError as e:
        from .desktop import say
        say(str(e))
        return 1
    if args == ["--check"]:
        return self_test()
    if not args:
        return site() if browser else window()
    files = [p for f in find(args) for p in guard.open_file(f.name, f.read_bytes())]
    if not files:
        print("No pictures or PDFs found.\n\n" + __doc__)
        return 1
    seen, rows, count = {}, [], {"added": 0, "repeated": 0, "needs checking": 0, "could not be read": 0}
    # One picture per worker process, so this uses all processor cores.
    started = time.time()
    with ThreadPoolExecutor(workers) as pool:
        for i, (name, p, error) in enumerate(pool.map(_read, files), 1):
            print(f"\rReading {i} of {len(files)}", end="", flush=True)
            if error:
                result, check = "could not be read", error
            elif p.reference and "reference" not in p.problems and p.reference in seen:
                result, check = "repeated", f"Same payment as {seen[p.reference]}"
            else:
                result = "needs checking" if p.needs_check else "added"
                check = "; ".join(p.problems.values())
                if p.reference and "reference" not in p.problems:
                    seen[p.reference] = name
            count[result] += 1
            d = {k: v for k, v in vars(p).items()} if p else {}
            rows.append([name, result, *(d.get(k) for k in COLUMNS[2:-1]), check])
    rows.sort(key=lambda r: (r[3] is None, r[3] or datetime.max))

    book = Workbook()
    sheet = book.active
    sheet.title = "Payments"
    sheet.append(COLUMNS)
    for r in rows:
        sheet.append(r)
    for c in sheet[1]:
        c.font = Font(bold=True)
    for row in sheet.iter_rows(min_row=2):
        for c in row:
            if isinstance(c.value, str):
                c.data_type, c.number_format = "s", "@"  # text: no lost digits and no formulas
            elif isinstance(c.value, datetime):
                c.number_format = "yyyy-mm-dd hh:mm"
    for col, width in zip("ABCDEFGHIJKLM", (44, 17, 11, 17, 16, 34, 34, 34, 32, 13, 12, 18, 60)):
        sheet.column_dimensions[col].width = width
    sheet.freeze_panes = "A2"
    out = Path("data")
    out.mkdir(exist_ok=True)
    target = out / f"payments {datetime.now():%Y-%m-%d %H%M%S}.xlsx"
    book.save(target)
    took = time.time() - started
    print(f"\nTime: {took:.0f} seconds with {workers} workers ({took / len(files):.2f} per picture)")
    print(f"{len(files)} pictures: " + ", ".join(f"{v} {k}" for k, v in count.items()))
    print("Saved:", target.resolve())
    return 0
