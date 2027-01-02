"""Automatic daily copies of the database, and restoring them.

A daily copy holds the database only. The pictures never change after they are
added, so they are not copied again every day. If the person chooses a second
folder, for example on another drive, new pictures are copied there too.

Every copy is encrypted with the key of the app. key.json next to it holds that
key locked with the backup password, which is what makes it open on a new PC."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import threading
import zipfile
import zlib
from datetime import datetime, timedelta
from pathlib import Path

from sqlcipher3 import dbapi2 as sqlite3

from . import weak
from .pictures import MAX_PICTURE, Picture, kind
from .store import TABLES, Problem, Store, connect, is_plain
from .vault import Vault, write_safely

NAME = re.compile(r"(auto|manual|before-restore)-(\d{4}-\d\d-\d\d(?:-\d{6})?)\.db")
PICTURE = re.compile(r"[0-9a-f]{40}\.bin")
DEFAULT = {"on": True, "keep": 7, "folder": ""}
KEEP_NOW = ("pin", "tries", "backup", "filters", "look", "sync", "clock")  # a restore does not change these


class Backups:
    def __init__(self, store: Store):
        self.store = store
        self.error = ""
        self._stop = threading.Event()

    def options(self) -> dict:
        return {**DEFAULT, **self.store.setting("backup", {})}

    @property
    def folder(self) -> Path:
        chosen = self.options()["folder"]
        return Path(chosen) if chosen else self.store.folder / "backups"

    def configure(self, on: bool, keep: int, folder: str):
        folder = folder.strip().strip('"')
        if keep not in (7, 14, 30):
            raise Problem("other")
        if folder:
            p = Path(folder)
            if not p.is_absolute():
                raise Problem("bad_folder")
            if p.name != "Hawaltlak backups":  # never mix with the person's own files
                p = p / "Hawaltlak backups"
            try:
                p.mkdir(parents=True, exist_ok=True)
                (p / ".test").write_text("")
                (p / ".test").unlink()
            except OSError:
                raise Problem("bad_folder")
            if not self.store.vault.box:
                raise Problem("set_password")  # without it, these copies would be useless on a new PC
            folder = str(p)
        self.store.set_setting("backup", {"on": on, "keep": keep, "folder": folder})

    def make(self, kind: str = "manual") -> str:
        now = datetime.now()
        name = f"{kind}-{now:%Y-%m-%d}.db" if kind == "auto" else f"{kind}-{now:%Y-%m-%d-%H%M%S}.db"
        while kind != "auto" and (self.folder / name).exists():  # never replace an earlier copy
            now += timedelta(seconds=1)
            name = f"{kind}-{now:%Y-%m-%d-%H%M%S}.db"
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            part = self.folder / (name + ".part")
            self.store.copy_database(part)
            part.replace(self.folder / name)
            self._put_key()
            if self.options()["folder"]:
                self._copy_pictures(self.store.pictures, self.folder / "pictures")
        except (OSError, sqlite3.Error) as e:
            self.error = str(e)
            raise Problem("backup_failed")
        self.error = ""
        self._remove_old(kind)
        return name

    def _put_key(self):
        """Never replace the key of another PC: its copies need it."""
        f, box = self.folder / "key.json", self.store.vault.box
        if box and self.folder.is_dir():
            old = self._read_key(f)
            if old and old.get("id") != box["id"]:
                f.replace(self.folder / f"key-{old.get('id')}.json")
            write_safely(f, json.dumps(box).encode())

    @staticmethod
    def _read_key(f: Path) -> dict | None:
        try:
            box = json.loads(f.read_text())
            return box if isinstance(box, dict) and re.fullmatch(r"[0-9a-f]{16}", str(box.get("id"))) else None
        except (OSError, ValueError):
            return None

    def set_password(self, password: str):
        bad = weak.password(password)
        if bad:
            raise Problem(bad)
        self.store.vault.set_password(password)
        self._put_key()

    def _remove_old(self, kind: str):
        for old in self._files(kind)[self.options()["keep"]:]:
            old.unlink(missing_ok=True)

    def _files(self, kind: str = "") -> list[Path]:
        """Newest first."""
        if not self.folder.is_dir():
            return []
        found = [(m[2], f) for f in self.folder.iterdir() if (m := NAME.fullmatch(f.name)) and (not kind or m[1] == kind)]
        return [f for _, f in sorted(found, key=lambda x: x[0], reverse=True)]

    @staticmethod
    def _copy_pictures(source: Path, target: Path):
        target.mkdir(parents=True, exist_ok=True)
        have = {f.name for f in target.iterdir()}
        for f in source.iterdir():
            if PICTURE.fullmatch(f.name) and f.name not in have:
                part = target / (f.name + ".part")
                shutil.copyfile(f, part)
                part.replace(target / f.name)

    def daily(self):
        """Make today's copy if it is missing. An empty database never replaces good copies."""
        today = self.folder / f"auto-{datetime.now():%Y-%m-%d}.db"
        if self.options()["on"] and not today.exists() and self.store.has_payments():
            try:
                self.make("auto")
            except Problem:
                pass  # the reason is shown in the settings

    def start(self):
        """Check now and then every 30 minutes while the app is open."""
        def loop():
            while not self._stop.wait(0 if not started.is_set() else 1800):
                started.set()
                self.daily()
        started = threading.Event()
        threading.Thread(target=loop, daemon=True).start()

    def stop(self):
        self._stop.set()

    def info(self) -> dict:
        return {**self.options(), "path": str(self.folder), "error": self.error,
                "password": bool(self.store.vault.box), "windows": self.store.vault.by_windows, "mode": self.store.vault.mode, "chip": self.store.vault.by_chip, "strong": self.store.vault.mode == "password",
                "files": [{"name": f.name, "kind": NAME.fullmatch(f.name)[1], "size": f.stat().st_size,
                           "date": datetime.fromtimestamp(f.stat().st_mtime).isoformat("T", "minutes")} for f in self._files()]}

    def _find(self, name: str) -> Path:
        f = self.folder / name
        if not NAME.fullmatch(name) or not f.is_file():
            raise Problem("not_found")
        return f

    def delete(self, name: str):
        self._find(name).unlink()

    # ---------- restoring ----------

    def restore(self, name: str, password: str = ""):
        f = self._find(name)
        boxes = [b for k in sorted(self.folder.glob("key*.json")) if (b := self._read_key(k))]

        def picture(vault: Vault, sha: str, ext: str):
            return (self.folder / "pictures" / vault.name(sha)).read_bytes()

        self._load(f, boxes, password, picture)

    def restore_zip(self, data, password: str = ""):
        """Restore the one-file backup, also one from before encryption was added."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "hawaltlak.db"
            try:
                with zipfile.ZipFile(data) as z:
                    for i in z.infolist():  # a small zip must not become a huge file
                        if i.file_size > (1024 ** 3 if i.filename == "hawaltlak.db" else MAX_PICTURE + 100):
                            raise Problem("bad_backup")
                    with z.open("hawaltlak.db") as src, open(db, "wb") as out:
                        shutil.copyfileobj(src, out)
                    boxes = [json.loads(z.read("key.json"))] if "key.json" in z.namelist() else []
                    if not all(isinstance(b, dict) for b in boxes):
                        raise Problem("bad_backup")

                    def picture(vault: Vault | None, sha: str, ext: str):
                        return z.read(f"pictures/{vault.name(sha) if vault else f'{sha}.{ext}'}")

                    self._load(db, boxes, password, picture)
            except (zipfile.BadZipFile, zlib.error, KeyError, ValueError, EOFError, RuntimeError):  # RuntimeError: also a zip with a password,
                # an unknown compression, or JSON that is too deep
                raise Problem("bad_backup")

    @staticmethod
    def _open(f: Path, key: str | None):
        """The database if the key fits and the file is complete, otherwise None."""
        db = connect(f, key)
        try:
            things = db.execute("SELECT type, name FROM sqlite_master").fetchall()
            good = (db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
                    and set(TABLES) <= {n for k, n in things if k == "table"}
                    and not any(k in ("trigger", "view") for k, _ in things))
        except sqlite3.Error:
            good = False
        if good:
            return db
        db.close()
        return None

    def _load(self, f: Path, boxes: list, password: str, picture):
        mine = self.store.vault
        with tempfile.TemporaryDirectory() as tmp:
            # Work from a copy: making the "before" copy may clean up old files, even this one.
            chosen = Path(shutil.copyfile(f, Path(tmp) / "chosen.db"))
            vault = None if is_plain(chosen) else mine
            db = self._open(chosen, vault and vault.database)
            if not db and vault and any(b.get("id") != mine.id for b in boxes):  # from another PC
                if not password:
                    raise Problem("need_password")
                for box in boxes:
                    try:
                        vault = Vault.from_box(box, password)
                    except ValueError:
                        continue
                    db = self._open(chosen, vault.database)
                    if db:
                        break
                else:
                    raise Problem("bad_password")
            if not db:
                raise Problem("bad_backup")
            try:
                try:
                    self.store.check_rows(db, KEEP_NOW)
                except (sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
                    raise Problem("bad_backup")
                if self.store.has_payments():
                    self.make("before-restore")  # so a restore can also be undone
                for r in db.execute("SELECT sha, ext FROM pictures").fetchall():
                    try:
                        self.store.read_picture(r["sha"])
                        continue  # ours is fine
                    except (OSError, ValueError):
                        pass  # missing or damaged, so take the one from the backup
                    try:
                        data = picture(vault, r["sha"], r["ext"])
                        data = vault.unseal(data, r["sha"]) if vault else data
                    except (OSError, KeyError, ValueError):
                        continue  # the page says when a picture is missing
                    if hashlib.sha256(data).hexdigest() == r["sha"] and kind(data):
                        self.store.repair_picture(Picture("", data))
                self.store.load_rows(db, KEEP_NOW)
            finally:
                db.close()
