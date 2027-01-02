"""Everything that is saved: one encrypted SQLite file (SQLCipher, AES-256) and a
folder with encrypted copies of the pictures."""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import threading
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from sqlcipher3 import dbapi2 as sqlite3

from . import guard
from .pictures import Picture, kind
from .reader import rules
from .reader.result import ACCOUNT, ADDRESS, CARD, IBAN, PHONE, UNKNOWN, WALLET, Payment
from .vault import Vault, write_safely

TYPES = {PHONE, WALLET, ADDRESS, ACCOUNT, IBAN, CARD}
SCHEMA = """
CREATE TABLE IF NOT EXISTS pictures(
  id INTEGER PRIMARY KEY, sha TEXT UNIQUE NOT NULL, name TEXT NOT NULL, ext TEXT NOT NULL,
  payment_id INTEGER REFERENCES payments(id), added_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY, amount INTEGER, date TEXT, reference TEXT UNIQUE,
  sender_name TEXT NOT NULL DEFAULT '', sender_account TEXT,
  receiver_name TEXT NOT NULL DEFAULT '', receiver_account TEXT, receiver_type TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  problems TEXT NOT NULL DEFAULT '{}', options TEXT NOT NULL DEFAULT '{}', boxes TEXT NOT NULL DEFAULT '{}',
  picture_id INTEGER REFERENCES pictures(id), added_at TEXT NOT NULL, deleted_at TEXT,
  edited_at TEXT NOT NULL DEFAULT '', bin_at TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
  uid TEXT NOT NULL DEFAULT '', named_at TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS accounts(account TEXT PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES people(id),
  moved_at TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


# When something was changed, for sync.py. Empty: never changed by a person. Older databases get these columns.
TIMES = {"payments": ("edited_at", "bin_at"), "people": ("uid", "named_at"), "accounts": ("moved_at",)}
OLD = "0001"  # changed before the times were kept
TABLES = ("people", "accounts", "pictures", "payments", "settings")
PLAIN = b"SQLite format 3\0"  # how a database that is not encrypted starts


class Problem(Exception):
    """Something the person can fix. `code` is translated on the page."""

    def __init__(self, code: str, **info):
        super().__init__(code)
        self.code, self.info = code, info


def home() -> Path:
    """Where the data lives. Not in Documents, because OneDrive would upload it."""
    if os.environ.get("HAWALTLAK_HOME"):
        return Path(os.environ["HAWALTLAK_HOME"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Hawaltlak"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Hawaltlak"
    return Path.home() / ".local/share/hawaltlak"


def now() -> str:
    return datetime.now().isoformat(" ", "seconds")


def good_date(d: datetime) -> bool:
    """A real year (typing "26" in the date box gives the year 0026), and a plain local time as in the pictures."""
    return d.tzinfo is None and 2000 <= d.year < 2100


def tidy(name: str) -> str:
    """Without invisible control characters, which Excel files and the database refuse."""
    return re.sub(r"[\x00-\x1f\x7f\ud800-\udfff]+", " ", name).strip()[:80]


def connect(file: Path, key: Optional[str] = None):
    db = sqlite3.connect(file, check_same_thread=False)
    db.row_factory = sqlite3.Row
    if key:
        db.execute(f"PRAGMA key = \"x'{key}'\"")
    db.execute("PRAGMA cipher_log_level = NONE")
    db.execute("PRAGMA trusted_schema = OFF")  # a database from outside cannot run functions
    db.execute("PRAGMA temp_store = MEMORY")  # never write readable temporary files
    return db


def is_plain(file: Path) -> bool:
    with open(file, "rb") as f:
        return f.read(16) == PLAIN


def copy_rows(source, target, skip: tuple = ()):
    """Replace everything in `target` with the rows of `source`, all or nothing.
    Settings named in `skip` are not copied, and those of `target` stay."""
    marks = ",".join("?" * len(skip))
    with target:
        target.execute("BEGIN")
        target.execute("PRAGMA defer_foreign_keys = ON")
        for table in TABLES:
            keep = f" WHERE key NOT IN ({marks})" if table == "settings" else ""
            args = skip if keep else ()
            target.execute(f"DELETE FROM {table}{keep}", args)
            have = {r[1] for r in source.execute(f"PRAGMA table_info({table})")}
            columns = ",".join(r[1] for r in target.execute(f"PRAGMA table_info({table})") if r[1] in have)
            rows = [tuple(r) for r in source.execute(f"SELECT {columns} FROM {table}{keep}", args)]
            target.executemany(f"INSERT INTO {table}({columns}) VALUES({','.join('?' * len(columns.split(',')))})", rows)


class Store:
    def __init__(self, folder: Optional[Path] = None, vault: Optional[Vault] = None):
        self.folder = Path(folder or home())
        self.pictures = self.folder / "pictures"
        self.pictures.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            self.folder.chmod(0o700)  # other users of this computer cannot list or copy the files
        guard.protect_folder(self.folder)
        self.lock = threading.RLock()
        file = self.folder / "hawaltlak.db"
        used = file.exists() and file.stat().st_size > 0
        self.vault = vault or Vault.open(self.folder / "key.json", may_create=not used or is_plain(file))
        if used and is_plain(file):
            self._encrypt_old(file)
        self._remove_plain_pictures()
        self.damaged = ""
        if used and not self._healthy(file):
            # Keep the damaged file, and start empty so that a backup can be restored from the page.
            kept = file.with_name(f"damaged-{datetime.now():%Y-%m-%d-%H%M%S}.db")
            file.replace(kept)
            self.damaged = kept.name
        self.db = connect(file, self.vault.database)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        for table, columns in TIMES.items():
            have = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            for c in columns:
                if c not in have:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {c} TEXT NOT NULL DEFAULT ''")
        self.db.commit()
        self.fill_times()

    def close(self):
        self.db.close()

    def _healthy(self, file: Path) -> bool:
        db = connect(file, self.vault.database)
        try:
            return db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        except sqlite3.OperationalError:
            raise  # for example, another program is using it. That is not damage
        except sqlite3.DatabaseError:
            return False
        finally:
            db.close()

    # ---------- data from before encryption was added ----------

    def _encrypt_old(self, file: Path):
        """The readable files are removed only after the encrypted ones were read back."""
        new = file.with_name("encrypting.db")
        new.unlink(missing_ok=True)
        old, db = connect(file), connect(new, self.vault.database)
        try:
            db.executescript(SCHEMA)
            copy_rows(old, db)
            for r in old.execute("SELECT sha, ext FROM pictures"):
                plain = self.pictures / f"{r['sha']}.{r['ext']}"
                if plain.exists():
                    data = plain.read_bytes()
                    self.write_picture(r["sha"], data)
                    if self.read_picture(r["sha"]) != data:
                        raise OSError("an encrypted picture could not be read back")
            for t in TABLES:
                a, b = (x.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for x in (old, db))
                if a != b:
                    raise OSError("the encrypted copy is not complete")
        finally:
            old.close()
            db.close()
        new.replace(file)

    def _remove_plain_pictures(self):
        (self.folder / "backup.tmp.db").unlink(missing_ok=True)
        for f in list(self.pictures.iterdir()):
            if f.suffix == ".part":  # half a file from a stopped import
                f.unlink()
            elif re.fullmatch(r"[0-9a-f]{64}\.\w+", f.name):
                self.write_picture(f.stem, f.read_bytes())  # also pictures that no transfer uses
                f.unlink()

    # ---------- picture files ----------

    def write_picture(self, sha: str, data: bytes):
        target = self.pictures / self.vault.name(sha)
        if not target.exists():
            write_safely(target, self.vault.seal(data, sha))

    def read_picture(self, sha: str) -> bytes:
        return self.vault.unseal((self.pictures / self.vault.name(sha)).read_bytes(), sha)

    def repair_picture(self, pic: Picture):
        """The same picture was added again: use it if our copy is missing or damaged."""
        try:
            self.read_picture(pic.sha)
        except (OSError, ValueError):
            write_safely(self.pictures / self.vault.name(pic.sha), self.vault.seal(pic.data, pic.sha))

    def _one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    # ---------- times of changes ----------

    def stamp(self) -> str:
        """The time now in UTC, but always later than every time seen before, even if a clock is wrong."""
        t = datetime.now(timezone.utc).replace(tzinfo=None)
        last = self.setting("clock", "")
        if last and t.isoformat(timespec="microseconds") <= last:
            t = datetime.fromisoformat(last) + timedelta(microseconds=1)
        t = t.isoformat(timespec="microseconds")
        self._put("clock", t)
        return t

    def fill_times(self):
        """For rows from before the times were kept, and for new people."""
        with self.lock, self.db:
            for r in self.db.execute("SELECT id FROM people WHERE uid=''").fetchall():
                self.db.execute("UPDATE people SET uid=? WHERE id=?", (secrets.token_hex(8), r["id"]))
            self.db.execute("UPDATE people SET named_at=? WHERE name<>'' AND named_at=''", (OLD,))
            self.db.execute("UPDATE accounts SET moved_at=? WHERE moved_at='' AND (person_id IS ? OR person_id IN "
                            "(SELECT person_id FROM accounts GROUP BY person_id HAVING COUNT(*)>1))", (OLD, self.setting("me")))
            self.db.execute("UPDATE payments SET bin_at=deleted_at WHERE deleted_at IS NOT NULL AND bin_at=''")

    def _moved(self, person: int):
        """The person chose which accounts belong here."""
        self.db.execute("UPDATE accounts SET moved_at=? WHERE person_id=?", (self.stamp(), person))

    def _new_person(self) -> int:
        return self.db.execute("INSERT INTO people(name,uid) VALUES('',?)", (secrets.token_hex(8),)).lastrowid

    # ---------- adding ----------

    def known(self, sha: str) -> Optional[dict]:
        """Was exactly this picture added before?"""
        with self.lock:
            r = self._one("SELECT p.id, p.deleted_at FROM pictures c JOIN payments p ON p.id=c.payment_id WHERE c.sha=?", sha)
            return dict(r) if r else None

    def add(self, pic: Picture, p: Payment) -> dict:
        """Returns {result, payment_id}: added, check, repeated or deleted."""
        with self.lock, self.db:
            old = self.known(pic.sha)
            if old:
                return {"result": "deleted" if old["deleted_at"] else "repeated", "payment_id": old["id"]}
            sure = p.reference and "reference" not in p.problems
            old = self._one("SELECT id, deleted_at FROM payments WHERE reference=?", p.reference) if sure else None
            if old:
                self._save_picture(pic, old["id"])
                return {"result": "deleted" if old["deleted_at"] else "repeated", "payment_id": old["id"]}
            problems, options, reference = dict(p.problems), dict(p.options), p.reference
            if reference and not sure:  # keep it as a suggestion until the person confirms it
                options["reference"] = list(dict.fromkeys([reference, *options.get("reference", [])]))
                reference = None
            for who in ("sender", "receiver"):
                account = getattr(p, who + "_account")
                if account and who + "_account" not in problems:
                    self._person(account)
            cur = self.db.execute(
                "INSERT INTO payments(amount,date,reference,sender_name,sender_account,receiver_name,receiver_account,"
                "receiver_type,status,note,problems,options,boxes,added_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (None if p.amount is None else round(p.amount * 100), p.date.isoformat("T", "minutes") if p.date else None,
                 reference, p.sender_name, p.sender_account, p.receiver_name, p.receiver_account, p.receiver_type,
                 p.status, p.note, json.dumps(problems), json.dumps(options), json.dumps(p.boxes), now()))
            pid = cur.lastrowid
            self.db.execute("UPDATE payments SET picture_id=? WHERE id=?", (self._save_picture(pic, pid), pid))
            return {"result": "check" if problems else "added", "payment_id": pid}

    def _save_picture(self, pic: Picture, payment_id: int) -> int:
        ext = kind(pic.data)
        self.write_picture(pic.sha, pic.data)
        return self.db.execute("INSERT INTO pictures(sha,name,ext,payment_id,added_at) VALUES(?,?,?,?,?)",
                               (pic.sha, pic.name.encode("utf-8", "replace").decode()[:300], ext, payment_id, now())).lastrowid

    def _person(self, account: str) -> int:
        r = self._one("SELECT person_id FROM accounts WHERE account=?", account)
        if r:
            return r["person_id"]
        pid = self._new_person()
        self.db.execute("INSERT INTO accounts(account,person_id) VALUES(?,?)", (account, pid))
        return pid

    # ---------- reading ----------

    def payment(self, pid: int) -> dict:
        with self.lock:
            r = self._one("SELECT * FROM payments WHERE id=?", pid)
        if not r:
            raise Problem("not_found")
        return self._out(r)

    @staticmethod
    def _out(r) -> dict:
        d = {k: r[k] for k in r.keys() if k not in ("boxes", "edited_at", "bin_at")}
        d["amount"] = None if r["amount"] is None else r["amount"] / 100
        for k in ("problems", "options"):
            d[k] = json.loads(r[k])
        d["deleted"] = bool(d.pop("deleted_at"))
        return d

    def picture(self, pid: int) -> tuple[bytes, dict, dict]:
        """(original bytes, boxes, accounts) of one payment."""
        with self.lock:
            r = self._one("SELECT p.boxes,p.sender_account,p.receiver_account,c.sha,c.ext FROM payments p "
                          "JOIN pictures c ON c.id=p.picture_id WHERE p.id=?", pid)
        if not r:
            raise Problem("not_found")
        try:
            data = self.read_picture(r["sha"])
        except (FileNotFoundError, ValueError):
            raise Problem("picture_missing")
        return data, json.loads(r["boxes"]), {k: r[k] for k in ("sender_account", "receiver_account")}

    def state(self) -> dict:
        with self.lock:
            payments = [self._out(r) for r in self.db.execute("SELECT * FROM payments ORDER BY id")]
            owner = {r["account"]: r["person_id"] for r in self.db.execute("SELECT * FROM accounts")}
            given = {r["id"]: r["name"] for r in self.db.execute("SELECT * FROM people")}
            settings = {r["key"]: json.loads(r["value"]) for r in self.db.execute("SELECT * FROM settings WHERE key NOT IN ('pin', 'backup', 'tries', 'sync', 'clock', 'removed')")}
        names, accounts = defaultdict(Counter), defaultdict(list)
        for a, person in owner.items():
            accounts[person].append(a)
        for p in payments:
            for who in ("sender", "receiver"):
                p[who] = owner.get(p[who + "_account"])
                if p[who] and p[who + "_name"]:
                    names[p[who]][p[who + "_name"]] += 1
        people = {i: {"name": given[i] or min(names[i], key=lambda n: (-names[i][n], n), default=""),
                      "own_name": bool(given[i]), "accounts": sorted(accounts[i])} for i in given if accounts[i]}
        me = settings.get("me")
        me = me if me in people else None
        for p in payments:  # what each transfer is for the owner of the app
            out, into = bool(me) and p["sender"] == me, bool(me) and p["receiver"] == me
            p["direction"] = "self" if out and into else "out" if out else "in" if into else ""
        return {"damaged": self.damaged, "payments": payments, "people": people, "settings": settings, "me": me,
                "suggestions": self._suggest(names, accounts, settings.get("not_same", []))}

    @staticmethod
    def _suggest(names, accounts, refused) -> list[list[int]]:
        """People who are probably the same: the same full name, or an IBAN that contains a known account number."""
        def full(i):
            n = [re.sub(r"[^A-Z]", "", x.upper()) for x in names[i] if "*" not in x and len(x.split()) >= 3]
            return min((x for x in n if len(x) >= 16), key=len, default="")

        ids, pairs = sorted(accounts), []
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                x, y = full(a), full(b)
                same_name = x and y and (x.startswith(y[:24]) or y.startswith(x[:24])) and min(len(x), len(y)) >= 16
                ibans = {rules.iban_account(v) for v in accounts[a] + accounts[b] if v.startswith("EG")}
                same_account = any(v in ibans for v in accounts[a] + accounts[b] if v.isdigit() and len(v) >= 8)
                if (same_name or same_account) and [a, b] not in refused:
                    pairs.append((a, b))
        groups: list[set] = []
        for a, b in pairs:
            hit = [g for g in groups if a in g or b in g]
            merged = {a, b}.union(*hit)
            groups = [g for g in groups if g not in hit] + [merged]
        return [sorted(g) for g in groups]

    # ---------- changing ----------

    def edit(self, pid: int, new: dict) -> dict:
        """Save corrected values. The person has looked at the picture, so nothing is left to check."""
        with self.lock, self.db:
            old = self.payment(pid)
            values = {**{k: old[k] for k in ("amount", "date", "reference", "sender_account", "receiver_account",
                                             "receiver_type", "status")}, **new}
            try:
                amount = round(float(values["amount"]) * 100)
            except (TypeError, ValueError, OverflowError):
                raise Problem("bad_amount")
            if not 0 < amount < 10 ** 12:
                raise Problem("bad_amount")
            try:
                date = datetime.fromisoformat(values["date"])
            except (TypeError, ValueError):
                raise Problem("bad_date")
            if not good_date(date):
                raise Problem("bad_date")
            date = date.isoformat("T", "minutes")
            reference = re.sub(r"\s", "", rules.western(values["reference"])) or None
            if reference and not guard.REFERENCE.fullmatch(reference):
                raise Problem("bad_reference")
            if reference:
                same = self._one("SELECT id FROM payments WHERE reference=? AND id<>?", reference, pid)
                if same:
                    raise Problem("same_reference", payment_id=same["id"])
            if values["status"] not in ("successful", "failed"):
                raise Problem("bad_status")
            clean = {}
            for who in ("sender", "receiver"):
                text = (values[who + "_account"] or "").strip()
                k, v = rules.classify_account(text)
                if text and text == old[who + "_account"]:
                    v = text  # unchanged, for example a hidden card
                if not v or (who == "sender" and "@" not in v):
                    raise Problem(f"bad_{who}")
                if k == IBAN and not rules.iban_ok(v):
                    raise Problem("bad_iban")
                clean[who] = v
            k = rules.classify_account(clean["receiver"])[0] or old["receiver_type"]
            rtype = values["receiver_type"] if k == PHONE and values["receiver_type"] in (PHONE, WALLET) else k
            for v in clean.values():
                self._person(v)
            self.db.execute("UPDATE payments SET amount=?,date=?,reference=?,sender_account=?,receiver_account=?,"
                            "receiver_type=?,status=?,problems='{}',options='{}',edited_at=? WHERE id=?",
                            (amount, date, reference, clean["sender"], clean["receiver"], rtype, values["status"], self.stamp(), pid))
            self._forget_empty_people()
        return self.payment(pid)

    def _forget_empty_people(self):
        # My own accounts stay, even before any transfer uses them.
        self.db.execute("DELETE FROM accounts WHERE person_id IS NOT ? AND account NOT IN (SELECT sender_account FROM payments WHERE sender_account IS NOT NULL "
                        "UNION SELECT receiver_account FROM payments WHERE receiver_account IS NOT NULL)", (self.setting("me"),))
        self.db.execute("DELETE FROM people WHERE id NOT IN (SELECT person_id FROM accounts)")
        self._forget_old_ids()

    def _forget_old_ids(self):
        """SQLite gives the number of a removed person to the next new one. Without this, a stranger
        could become the owner, or inherit "not the same person" answers."""
        have = {r["id"] for r in self.db.execute("SELECT id FROM people")}
        if self.setting("me") not in have:
            self.db.execute("DELETE FROM settings WHERE key='me'")
        pairs = self.setting("not_same", [])
        left = [p for p in pairs if set(p) <= have]
        if left != pairs:
            self._put("not_same", left)  # not set_setting: that would save the half-finished change around this

    def delete(self, pid: int, deleted: bool = True):
        """Moves to the bin or brings back. Nothing is ever erased."""
        self.payment(pid)
        with self.lock, self.db:
            self.db.execute("UPDATE payments SET deleted_at=?, bin_at=? WHERE id=?", (now() if deleted else None, self.stamp(), pid))

    def rename(self, person: int, name: str):
        with self.lock, self.db:
            if not self.db.execute("UPDATE people SET name=?, named_at=? WHERE id=?", (tidy(name), self.stamp(), person)).rowcount:
                raise Problem("not_found")

    def merge(self, ids: list[int]) -> int:
        """All accounts of these people now belong to the first one."""
        ids = list(dict.fromkeys(ids))
        with self.lock, self.db:
            found = {r["id"]: r["name"] for i in ids for r in [self._one("SELECT * FROM people WHERE id=?", i)] if r}
            if len(ids) < 2 or len(found) != len(ids):
                raise Problem("not_found")
            keep = ids[0]
            name = next((found[i] for i in ids if found[i]), "")
            for i in ids[1:]:
                self.db.execute("UPDATE accounts SET person_id=? WHERE person_id=?", (keep, i))
                self.db.execute("DELETE FROM people WHERE id=?", (i,))
            self.db.execute("UPDATE people SET name=?, named_at=? WHERE id=?", (name, self.stamp() if name else "", keep))
            self._moved(keep)
            if self.setting("me") in ids:
                self._put("me", keep)
            # What was said about a joined person now counts for the person who stays.
            pairs = {tuple(sorted(keep if i in ids else i for i in p)) for p in self.setting("not_same", [])}
            self._put("not_same", sorted([a, b] for a, b in pairs if a != b))
        return keep

    # ---------- my accounts ----------

    def add_mine(self, text: str):
        """Add an account of the owner: address, phone, wallet, bank account, IBAN or card."""
        k, account = rules.classify_account(text)
        if not account:
            raise Problem("bad_account")
        if k == IBAN and not rules.iban_ok(account):
            raise Problem("bad_iban")
        with self.lock, self.db:
            me = self.state()["me"]
            if not me:
                me = self._new_person()
                self._put("me", me)
            self.db.execute("INSERT INTO accounts(account,person_id) VALUES(?,?) ON CONFLICT(account) DO UPDATE SET person_id=excluded.person_id", (account, me))
            self._moved(me)
            self._forget_empty_people()

    def claim(self, person: int):
        """This person in the pictures is the owner."""
        with self.lock:
            state = self.state()
            if person not in state["people"]:
                raise Problem("not_found")
            if state["me"] and state["me"] != person:
                self.merge([state["me"], person])
            else:
                with self.db:
                    self._put("me", person)
                    self._moved(person)

    def remove_mine(self, account: str):
        with self.lock, self.db:
            me = self.state()["me"]
            r = self._one("SELECT person_id FROM accounts WHERE account=?", account)
            if not me or not r or r["person_id"] != me:
                raise Problem("not_found")
            new = self._new_person()
            self.db.execute("UPDATE accounts SET person_id=? WHERE account=?", (new, account))
            self._moved(new)
            # Kept for sync: an account that no transfer uses is forgotten now, and another device would bring it back.
            self._put("removed", {**self.setting("removed", {}), account: self.stamp()})
            self._forget_empty_people()
        self.refuse([me, new])

    def split(self, person: int):
        """Every account becomes its own person again."""
        with self.lock, self.db:
            accounts = [r["account"] for r in self.db.execute("SELECT account FROM accounts WHERE person_id=? ORDER BY account", (person,))]
            ids = [person]
            for a in accounts[1:]:
                new = self._new_person()
                self.db.execute("UPDATE accounts SET person_id=? WHERE account=?", (new, a))
                ids.append(new)
            for i in ids:
                self._moved(i)
        self.refuse(ids)  # do not suggest joining them again

    def refuse(self, ids: list[int]):
        with self.lock:
            ids = sorted(i for i in set(ids) if self._one("SELECT 1 FROM people WHERE id=?", i))
            no = self.setting("not_same", [])
            no += [[a, b] for i, a in enumerate(ids) for b in ids[i + 1:] if [a, b] not in no]
            self.set_setting("not_same", no)

    def setting(self, key, default=None):
        with self.lock:
            r = self._one("SELECT value FROM settings WHERE key=?", key)
        return json.loads(r["value"]) if r else default

    def set_setting(self, key: str, value):
        with self.lock, self.db:
            self._put(key, value)

    def _put(self, key: str, value):
        self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

    def remove_setting(self, key: str):
        with self.lock, self.db:
            self.db.execute("DELETE FROM settings WHERE key=?", (key,))

    def has_payments(self) -> bool:
        with self.lock:
            return self._one("SELECT 1 FROM payments") is not None

    # ---------- copies ----------

    def copy_database(self, target: Path):
        """A complete encrypted copy, safe while the app is in use. The PIN is never copied."""
        Path(target).unlink(missing_ok=True)
        out = connect(target, self.vault.database)
        try:
            out.executescript(SCHEMA)
            with self.lock:
                copy_rows(self.db, out, ("pin", "tries", "sync"))  # nor the keys of sync
        finally:
            out.close()

    def load_rows(self, source, keep: tuple):
        with self.lock:
            copy_rows(source, self.db, keep)
            self.fill_times()
        self.damaged = ""

    @staticmethod
    def check_rows(source, keep: tuple):
        """Try a backup in memory first. Raises an error if anything in it is not what this app writes,
        so a harmful or damaged backup never touches the real data."""
        trial = Store.__new__(Store)
        trial.lock, trial.damaged, trial.db = threading.RLock(), "", connect(":memory:")
        try:
            trial.db.executescript(SCHEMA)
            copy_rows(source, trial.db, keep)
            for r in trial.db.execute("SELECT * FROM payments"):
                if not (r["amount"] is None or isinstance(r["amount"], int) and 0 <= r["amount"] < 10 ** 12):
                    raise ValueError("amount")
                if r["date"] is not None:
                    datetime.fromisoformat(r["date"])
                if r["reference"] is not None and not guard.REFERENCE.fullmatch(r["reference"]):
                    raise ValueError("reference")
                if r["receiver_type"] not in TYPES | {UNKNOWN} or r["status"] not in ("successful", "failed", "unknown"):
                    raise ValueError("type")
                for k in ("reference", "sender_name", "sender_account", "receiver_name", "receiver_account", "note", "added_at", "deleted_at", "edited_at", "bin_at"):
                    guard.text(r[k], 500)
                if not all(isinstance(guard.simple(json.loads(r[k])), dict) for k in ("problems", "options")):
                    raise ValueError("problems")
                guard.boxes(json.loads(r["boxes"]))
            for r in trial.db.execute("SELECT sha, ext, name FROM pictures"):
                if not re.fullmatch(r"[0-9a-f]{64}", r["sha"]) or r["ext"] not in ("jpg", "png", "webp", "bmp"):
                    raise ValueError("picture")
                guard.text(r["name"], 1000)
            for t, k in (("people", "name"), ("people", "uid"), ("people", "named_at"), ("accounts", "account"), ("accounts", "moved_at")):
                for r in trial.db.execute(f"SELECT {k} FROM {t}"):
                    guard.text(r[0], 500)
            settings = {r["key"]: json.loads(r["value"]) for r in trial.db.execute("SELECT * FROM settings")}
            if not isinstance(settings.get("me", 1), int) or settings.get("language", "ar") not in ("ar", "en"):
                raise ValueError("settings")
            if not all(isinstance(p, list) and len(p) == 2 and all(isinstance(i, int) for i in p) for p in settings.get("not_same", [])):
                raise ValueError("settings")
            json.dumps(trial.state(), allow_nan=False)
        finally:
            trial.db.close()

    def backup(self, target: Path):
        """One zip that opens on any PC with the backup password. Everything in it is already encrypted."""
        if not self.vault.box:
            raise Problem("set_password")
        copy = Path(target).with_name("copy.db")
        self.copy_database(copy)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as z:
            z.writestr("key.json", json.dumps(self.vault.box))
            z.write(copy, "hawaltlak.db")
            for f in sorted(self.pictures.iterdir()):
                if f.suffix == ".bin":
                    z.write(f, f"pictures/{f.name}")
        copy.unlink()
