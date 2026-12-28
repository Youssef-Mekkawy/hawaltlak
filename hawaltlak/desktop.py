"""The desktop app: the same page in its own window, on Windows, Linux and Mac.

The page still talks to the local server, but only this window has the secret
key for it. Browsers, other programs and other users of the PC are refused."""
from __future__ import annotations

import hmac
import html
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Literal

from .pictures import FILES, PICTURES

COOKIE = "hawaltlak_window"
WEBVIEW2 = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
TYPES = {"pictures": "Pictures (" + ";".join("*" + x for x in sorted(PICTURES)) + ")", "pdf": "PDF (*.pdf)"}


class Desktop:
    """What the server needs from the window."""

    def __init__(self):
        self.key = secrets.token_urlsafe(32)
        self.window = None
        self.look = ""  # theme and language, given to the page when it opens
        self.saves: dict[str, Path] = {}
        self.picked: dict[str, list[Path]] = {}

    def allowed(self, cookie: str | None) -> bool:
        return hmac.compare_digest((cookie or "").encode(), self.key.encode())

    def _dialog(self, kind: str, **options) -> list[Path]:
        import webview

        found = self.window.create_file_dialog(getattr(webview.FileDialog, kind), **options)
        return [Path(p) for p in ([found] if isinstance(found, str) else found or [])]

    def ask_save(self, name: str) -> str:
        """Where to save? Returns a ticket for one file, or "" if the person cancelled."""
        found = self._dialog("SAVE", save_filename=Path(name).name or "Hawaltlak")
        if not found:
            return ""
        target, ending = found[0], Path(name).suffix
        if target.suffix.lower() != ending.lower():  # some systems do not add it
            name, n = target.name, 1
            target = target.with_name(name + ending)
            while target.exists():  # the person was not asked about replacing this one
                n += 1
                target = target.with_name(f"{name} ({n}){ending}")
        ticket = secrets.token_urlsafe(16)
        self.saves = {ticket: target}
        return ticket

    def pick(self, kind: str) -> tuple[str, int]:
        if kind == "folder":
            files = sorted(f for d in self._dialog("FOLDER") for f in d.rglob("*") if f.is_file())
        else:
            files = self._dialog("OPEN", allow_multiple=True, file_types=(TYPES[kind],))
        files = [f for f in files if f.suffix.lower() in FILES]
        ticket = secrets.token_urlsafe(16)
        self.picked = {ticket: files}
        return ticket, len(files)

    def pick_folder(self) -> str:
        found = self._dialog("FOLDER")
        return str(found[0]) if found else ""

    def show(self):
        if self.window:
            self.window.restore()
            self.window.show()


def say(text: str):
    """A message when there is no window and maybe no console."""
    print(text)
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "Hawaltlak", 0x40)


def _has_webview2() -> bool:
    import winreg

    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + key),
                       (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + key), (winreg.HKEY_CURRENT_USER, "Software\\" + key)):
        try:
            with winreg.OpenKey(root, path) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def _blocked_by_windows() -> bool:
    """Windows marks files from a downloaded zip, and .NET, which shows the window, then refuses to use them."""
    if not getattr(sys, "frozen", False):
        return False
    try:
        with open(Path(sys._MEIPASS) / "pythonnet" / "runtime" / "Python.Runtime.dll:Zone.Identifier"):
            return True
    except OSError:
        return False


BLOCKED = """Windows blocked the files because they came from a downloaded zip.

1. Delete this folder.
2. Right-click the zip, choose Properties, tick Unblock, and press OK.
3. Extract it again.

Or use the setup file instead. It does not have this problem.

Windows قفل الملفات عشان جاية من ملف zip متحمّل.
امسح الفولدر ده، واضغط كليك يمين على ملف الـ zip، واختار Properties، وعلّم على Unblock، وفكّه تاني.
أو استخدم ملف التسطيب، مفيهوش المشكلة دي."""


class Current:
    """The app being served. It changes once, after the data was unlocked."""

    app = None

    async def __call__(self, scope, receive, send):
        await self.app(scope, receive, send)


def recovery_app(desktop: Desktop, file: Path, opened, mode: str = ""):
    """The page before the data is open. It asks for the PIN or for the password of the strong lock.
    Without a lock it is only shown when Windows cannot open the key any more."""
    from fastapi import FastAPI, Form, Request
    from fastapi.responses import HTMLResponse, RedirectResponse
    from fastapi.staticfiles import StaticFiles

    from .limit import Limit
    from .reader.rules import western
    from .server import WEB
    from .store import Problem
    from .vault import KeyLost, PinBroken, Vault

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    limit, one = Limit.beside(file), threading.Lock()
    ask = {"pin": ("اكتب الرقم السري", "Enter your PIN"), "password": ("اكتب كلمة السر عشان نفتح بياناتك", "Enter your password")}.get(
        mode, ("مقدرناش نفتح المفتاح. اكتب كلمة سر النسخ", "We could not open the key. Enter your backup password"))
    kind = "pin" if mode == "pin" else "password"
    forgot = """<details class="mt-4"><summary class="min-h-[44px] cursor-pointer py-2 text-brand">نسيت الرقم؟ · Forgot your PIN?</summary>
<form method="post" action="/recover"><label for="w" class="mb-2 block">كلمة سر النسخ هتشيل الرقم السري<br><span dir="ltr">Your backup password removes the PIN</span></label>
<input type="hidden" name="kind" value="password"><input id="w" name="secret" type="password" dir="ltr" autocomplete="off" class="fld">
<button class="btn mt-2 w-full">افتح بكلمة السر · Open with the password</button></form></details>""" if mode == "pin" else ""

    def page(error: str = ""):
        return HTMLResponse(f"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><title>Hawaltlak</title>
<link rel="stylesheet" href="/app.css"><body class="grid place-items-center bg-bg p-4" style="min-height:100vh;box-sizing:border-box">
<div class="w-full max-w-[360px] text-center"><form method="post" action="/recover">
<img src="/icon.svg" alt="" class="mx-auto" style="width:64px;height:64px"><p class="mb-4 mt-3 font-head text-2xl font-semibold">حوّلتلك</p>
<label for="p" class="mb-3 block text-lg">{ask[0]}<br><span dir="ltr">{ask[1]}</span></label>
<input type="hidden" name="kind" value="{kind}"><input id="p" name="secret" type="password" dir="ltr" autofocus autocomplete="off" class="fld">
<p class="min-h-[28px] text-bad" role="alert">{html.escape(error).replace(chr(10), "<br>")}</p><button class="big w-full">افتح · Open</button></form>{forgot}</div>""",
                            headers={"Content-Security-Policy": "default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
                                     "img-src 'self'; form-action 'self'; frame-ancestors 'none'", "Cache-Control": "no-store"})

    def waiting(seconds: int) -> str:
        minutes = -(-seconds // 60)
        return f"استنى {minutes} دقيقة · Wait {minutes} min"

    @app.middleware("http")
    async def only_the_window(request: Request, call_next):
        key = request.query_params.get("key")
        if request.url.path == "/" and key and desktop.allowed(key):
            r = page()
            r.set_cookie(COOKIE, desktop.key, httponly=True, samesite="strict")
            return r
        if request.url.path != "/api/ping" and not desktop.allowed(request.cookies.get(COOKIE)):
            return HTMLResponse("", 403)
        return await call_next(request)

    @app.get("/api/ping")
    def ping():
        return {"app": "hawaltlak", "window": True}

    @app.post("/recover")
    def recover(secret: str = Form(""), kind: Literal["pin", "password"] = Form("password")):
        with one:  # one guess at a time
            try:
                limit.start(kind)
                opened(Vault.recover(file, western(secret) if kind == "pin" else secret, kind))
                limit.right(kind)
            except Problem as e:
                return page(waiting(e.info["seconds"]))
            except PinBroken:
                return page("الجهاز مش قادر يتأكد من الرقم دلوقتي. افتح بكلمة سر النسخ\nThis PC cannot check the PIN now. Use your backup password")
            except (ValueError, KeyLost):
                e = limit.wrong(kind, "")
                more = waiting(e.info["seconds"]) if e.info["seconds"] else f"Tries left: {e.info['tries']}"
                return page(("الرقم غلط · Wrong PIN\n" if kind == "pin" else "كلمة السر غلط · Wrong password\n") + more)
        return RedirectResponse(f"/?key={desktop.key}", 303)

    app.mount("/", StaticFiles(directory=WEB))
    return app


def _socket(port: int) -> socket.socket:
    s = socket.socket()
    # Windows: no other program may take over the port. Others: use it again right after closing.
    s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
    try:
        s.bind(("127.0.0.1", port))
    except OSError:  # another program uses this port
        s.close()
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
    return s


def run(port: int) -> int:
    """Open the window and stay until the person closes it."""
    if sys.platform == "linux":
        os.environ.setdefault("QT_API", "pyside6")
    if sys.platform == "win32" and not _has_webview2():
        say("Hawaltlak needs Microsoft WebView2 to show its window.\n\nInstall it from Microsoft, then open Hawaltlak again:\n" + WEBVIEW2)
        return 1

    if sys.platform == "win32" and _blocked_by_windows():
        say(BLOCKED)
        return 1

    import uvicorn
    import webview

    from .server import create_app
    from .store import Store, home
    from .vault import KeyLost

    desktop, current, used = Desktop(), Current(), {}

    def open_data(vault=None):
        store = used["store"] = Store(vault=vault)
        app = create_app(store, desktop, opened=bool(vault))
        used["backups"] = app.state.backups
        app.state.backups.start()
        current.app = app

    try:
        open_data()
    except KeyLost as e:
        file = home() / "key.json"
        if not file.exists() or '"password"' not in file.read_text():
            say(f"Your data is locked. {e}\nThere is no backup password for it, so it cannot be opened. Nothing was deleted.")
            return 1
        current.app = recovery_app(desktop, file, open_data, e.mode)

    sock = _socket(port)
    server = uvicorn.Server(uvicorn.Config(current, log_config=None, lifespan="off", timeout_graceful_shutdown=3))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    while not server.started and thread.is_alive():
        time.sleep(0.02)
    try:
        desktop.window = webview.create_window(
            "حوّلتلك", f"http://127.0.0.1:{sock.getsockname()[1]}/?key={desktop.key}", width=1280, height=860,
            min_size=(380, 560), text_select=True, zoomable=True)
        # Private mode: the window itself saves nothing on the disk.
        webview.start(gui={"win32": "edgechromium", "linux": "qt"}.get(sys.platform), private_mode=True)
    finally:
        server.should_exit = True
        thread.join(6)
        if used:
            used["backups"].stop()
            used["store"].close()
    return 0
