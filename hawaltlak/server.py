"""The local site. It answers only this PC and never contacts the internet."""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask
from starlette.formparsers import MultiPartParser

from . import __version__, exporter, guard
from .backups import Backups
from .desktop import COOKIE as WINDOW, Desktop
from .importer import add_files
from .lock import Lock
from .pictures import cover_private, kind
from .store import Problem, Store
from .vault import write_safely

WEB = Path(__file__).parent / "web"
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
          "img-src 'self' blob: data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
MAX_UPLOAD = {"/api/import": 700 * 1024 ** 2, "/api/backups/upload": 4 * 1024 ** 3}  # bytes; anything else: 10 MB
MultiPartParser.spool_max_size = 1024 ** 3  # added files stay in memory, never as readable temporary files
SETTINGS = {"filters", "language", "look"}
COOKIE = "hawaltlak"
BEFORE_PIN = {"/api/ping", "/api/show", "/api/lock", "/api/unlock", "/api/forgot"}  # the only calls that work while locked


class Edit(BaseModel):
    amount: Optional[float] = None
    date: Optional[str] = None
    reference: Optional[str] = None
    sender_account: Optional[str] = None
    receiver_account: Optional[str] = None
    receiver_type: Optional[str] = None
    status: Optional[str] = None


class Ids(BaseModel):
    ids: list[int]


class Mine(BaseModel):
    account: Optional[str] = None
    person: Optional[int] = None


class Pin(BaseModel):
    pin: str = ""
    new: str = ""


class Password(BaseModel):
    password: str
    old: str = ""


class Strong(BaseModel):
    on: bool
    password: str = ""


class Restore(BaseModel):
    name: str
    password: str = ""


class BackupOptions(BaseModel):
    on: bool
    keep: int
    folder: str = ""


class Picked(BaseModel):
    ticket: str
    start: int = 0


class Name(BaseModel):
    name: str


class Export(BaseModel):
    ids: list[int]
    kind: Literal["pdf", "xlsx"]
    lang: Literal["ar", "en"] = "ar"
    words: str = ""
    cover: bool = True
    pictures: bool = True
    hide: bool = True


class Lines(StreamingResponse):
    """Ends `source` also when the page was closed or loaded again in the middle.
    Otherwise it keeps its place, and nothing can be added until the app is started again."""

    def __init__(self, content, source, **options):
        super().__init__(content, **options)
        self.source = source

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            threading.Thread(target=self._end, daemon=True).start()

    def _end(self):
        while True:
            try:
                return self.source.close()
            except ValueError:  # it is still busy with a picture
                time.sleep(0.05)


def create_app(store: Store, desktop: Optional[Desktop] = None, opened: bool = False) -> FastAPI:
    """`opened`: the person has just entered the password of the strong lock, so the first page does not ask again."""
    lock, backups = Lock(store), Backups(store)
    app = FastAPI(title="Hawaltlak", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.backups = backups
    first = [lock.new_session()] if opened else []

    @app.middleware("http")
    async def only_this_page(request: Request, call_next):
        # Other websites open in the same browser must not be able to use this server.
        host = request.headers.get("host", "").rsplit(":", 1)[0]
        ours = host in ("127.0.0.1", "localhost")
        if request.method not in ("GET", "HEAD"):
            ours = ours and request.headers.get("x-hawaltlak") == "1"
        if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            ours = ours and request.url.path == "/" and request.method == "GET"
        if not ours:
            return JSONResponse({"error": "refused"}, 403)
        path = request.url.path
        if desktop and path not in ("/api/ping", "/api/show"):  # only our own window
            key = request.query_params.get("key")
            if path == "/" and key and desktop.allowed(key):
                r = RedirectResponse("/#" + str(store.setting("look", "")), 303)
                r.set_cookie(WINDOW, desktop.key, httponly=True, samesite="strict")
                if first:
                    r.set_cookie(COOKIE, first.pop(), httponly=True, samesite="strict")
                return r
            if not desktop.allowed(request.cookies.get(WINDOW)):
                return JSONResponse({"error": "refused"}, 403)
        if path.startswith("/api/") and path not in BEFORE_PIN and not lock.open(request.cookies.get(COOKIE)):
            return JSONResponse({"error": "locked"}, 401, headers={"Cache-Control": "no-store"})
        if request.method in ("POST", "PUT", "PATCH"):
            most = MAX_UPLOAD.get(path, 4 * 1024 ** 3 if path.startswith("/api/desktop/save/") else 10 * 1024 ** 2)
            size = request.headers.get("content-length", "0" if "transfer-encoding" not in request.headers else "x")
            if not size.isdigit() or int(size) > most:
                return JSONResponse({"error": "too_big"}, 413)
        r = await call_next(request)
        r.headers["Content-Security-Policy"] = POLICY
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else "no-cache"
        return r

    @app.exception_handler(Problem)
    async def problem(_, e: Problem):
        return JSONResponse({"error": e.code, **e.info}, 404 if e.code == "not_found" else 422)

    @app.get("/api/ping")
    def ping():
        return {"app": "hawaltlak", "version": __version__, "window": bool(desktop)}

    @app.post("/api/show")
    def show():
        """The app was started again: bring the open window to the front."""
        if desktop:
            desktop.show()
        return {}

    # ---------- PIN ----------

    @app.get("/api/lock")
    def lock_state(request: Request):
        return {"pin": lock.on, "locked": not lock.open(request.cookies.get(COOKIE)), "desktop": bool(desktop),
                "password": bool(store.vault.box), "strong": lock.strong, "wait": lock.wait()}

    @app.post("/api/forgot")
    def forgot(body: Password):
        if lock.strong:
            raise Problem("strong_on")
        lock.forgot(body.password)
        return {}

    @app.post("/api/unlock")
    def unlock(body: Pin):
        r = JSONResponse({})
        r.set_cookie(COOKIE, lock.unlock(body.pin), httponly=True, samesite="strict")
        return r

    @app.post("/api/lock")
    def lock_now():
        lock.close()
        return {}

    @app.put("/api/pin")
    def change_pin(body: Pin):
        lock.change(body.pin, body.new)
        r = JSONResponse({"pin": lock.on})
        if lock.on:  # the person who set it stays in
            r.set_cookie(COOKIE, lock.unlock(body.new), httponly=True, samesite="strict")
        return r

    @app.put("/api/strong")
    def strong(body: Strong):
        lock.make_strong(body.on, body.password)
        r = JSONResponse({"strong": lock.strong})
        r.set_cookie(COOKIE, lock.new_session(), httponly=True, samesite="strict")
        return r

    # ---------- backups ----------

    @app.get("/api/backups")
    def backup_info():
        return backups.info()

    @app.put("/api/backups")
    def backup_options(body: BackupOptions):
        backups.configure(body.on, body.keep, body.folder)
        backups.daily()
        return backups.info()

    @app.post("/api/backups")
    def backup_now():
        backups.make()
        return backups.info()

    @app.put("/api/backups/password")
    def backup_password(body: Password):
        if lock.strong:  # this password opens the data, so first show that you know it
            lock.check_password(body.old)
        backups.set_password(body.password)
        return backups.info()

    @app.post("/api/backups/restore")
    def backup_restore(body: Restore):
        backups.restore(body.name, body.password)
        return {}

    @app.post("/api/backups/delete")
    def backup_delete(body: Name):
        backups.delete(body.name)
        return backups.info()

    @app.post("/api/backups/upload")
    def backup_upload(file: UploadFile = File(...), password: str = Form("")):
        backups.restore_zip(file.file, password)
        return {}

    @app.get("/api/state")
    def state():
        return store.state()

    def read_all(request: Request, loaded: list[tuple[str, bytes]]):
        items = add_files(store, loaded)

        def lines():
            for item in items:
                lock.open(request.cookies.get(COOKIE))  # reading a big PDF counts as use
                yield json.dumps(item) + "\n"

        return Lines(lines(), items, media_type="application/x-ndjson")

    @app.post("/api/import")
    def add(request: Request, files: list[UploadFile] = File(...)):
        return read_all(request, [(f.filename or "?", f.file.read()) for f in files])

    # ---------- only in the desktop window: the file windows of the system ----------

    if desktop:
        @app.post("/api/desktop/pick/{what}")
        def pick(what: Literal["pictures", "folder", "pdf"]):
            ticket, count = desktop.pick(what)
            return {"ticket": ticket, "count": count}

        @app.post("/api/desktop/import")
        def add_picked(body: Picked, request: Request):
            loaded = []
            for f in desktop.picked.get(body.ticket, [])[body.start:body.start + 24]:
                try:
                    loaded.append((f.name, f.read_bytes()))
                except OSError:
                    loaded.append((f.name, b""))  # reported as unreadable
            return read_all(request, loaded)

        @app.post("/api/desktop/folder")
        def folder():
            return {"folder": desktop.pick_folder()}

        @app.post("/api/desktop/save")
        def ask_save(body: Name):
            return {"ticket": desktop.ask_save(body.name)}

        @app.put("/api/desktop/save/{ticket}")
        async def save(ticket: str, request: Request):
            target = desktop.saves.pop(ticket, None)
            if not target:
                raise Problem("not_found")
            try:
                write_safely(target, await request.body())
            except OSError:
                raise Problem("save_failed")
            return {}

    @app.get("/api/pictures/{pid}")
    def picture(pid: int, show: bool = False):
        data, boxes, accounts = store.picture(pid)
        if not show:
            img = guard.pixels(data)
            if img is None:
                raise Problem("picture_missing")
            data = cover_private(img, boxes, accounts)
        return Response(data, media_type={"jpg": "image/jpeg"}.get(kind(data), "image/" + kind(data)))

    @app.patch("/api/payments/{pid}")
    def edit(pid: int, body: Edit) -> dict[str, Any]:
        return store.edit(pid, body.model_dump(exclude_unset=True))

    @app.delete("/api/payments/{pid}")
    def delete(pid: int):
        store.delete(pid)
        return {}

    @app.post("/api/payments/{pid}/restore")
    def restore(pid: int):
        store.delete(pid, False)
        return {}

    @app.patch("/api/people/{person}")
    def rename(person: int, body: Name):
        store.rename(person, body.name)
        return {}

    @app.post("/api/people/merge")
    def merge(body: Ids):
        return {"id": store.merge(body.ids)}

    @app.post("/api/people/different")
    def different(body: Ids):
        store.refuse(body.ids)
        return {}

    @app.post("/api/people/{person}/split")
    def split(person: int):
        store.split(person)
        return {}

    @app.post("/api/me")
    def add_mine(body: Mine):
        store.claim(body.person) if body.person else store.add_mine(body.account or "")
        return {}

    @app.post("/api/me/remove")
    def remove_mine(body: Mine):
        store.remove_mine(body.account or "")
        return {}

    @app.put("/api/settings/{key}")
    async def setting(key: str, request: Request):
        if key not in SETTINGS:
            raise Problem("not_found")
        try:
            value = guard.simple(await request.json())
        except (ValueError, RecursionError):
            raise Problem("other")
        store.set_setting(key, value)
        return {}

    @app.post("/api/export")
    def export(body: Export):
        if body.kind == "pdf":
            data = exporter.pdf(store, body.ids, body.lang, body.words, body.cover, body.pictures, body.hide)
            return Response(data, media_type="application/pdf")
        return Response(exporter.excel(store, body.ids, body.lang, body.hide),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.post("/api/backup")
    def backup():
        target = Path(tempfile.mkdtemp()) / "backup.zip"
        try:
            store.backup(target)
        except BaseException:
            shutil.rmtree(target.parent, ignore_errors=True)
            raise
        name = f"hawaltlak backup {datetime.now():%Y-%m-%d}.zip"

        def clean():
            target.unlink(missing_ok=True)
            target.parent.rmdir()

        return FileResponse(target, filename=name, background=BackgroundTask(clean))

    app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
