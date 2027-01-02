"""Phone and PC with the same transfers, without a server of ours.

Every device puts its own list, encrypted, into a folder that both can reach (the hidden
app folder of the person's Google Drive, see drive.py) and reads the lists of the others.
No device ever writes the file of another one, so nothing can be overwritten.

    list-<device>.bin   everything this device knows, without the pictures
    pic-<name>.bin      one picture. The name says nothing about it
    key.json            the sync key, locked with the backup password: for a new phone
    closed-<id>.bin     sync was ended for all devices
    link-<id>.bin       the sync key for one new device, see `invite`

Merging gives the same result in every order and any number of times:
  - a transfer is the same if it has the same picture or the same confirmed reference number;
  - of two versions the newest edit wins. A corrected one always beats one that nobody touched;
  - moving to the bin and bringing back is kept apart from edits, and the newest wins too."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import zlib
from datetime import datetime, timedelta, timezone

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from . import guard
from .pictures import MAX_PICTURE, kind
from .store import Problem, Store, TYPES, UNKNOWN
from .vault import Vault

LIST = re.compile(r"list-([0-9a-f]{16})\.bin")
MAX_LIST = 64 * 1024 ** 2  # unpacked
VALUES = ("amount", "date", "reference", "sender_name", "sender_account", "receiver_name", "receiver_account",
          "receiver_type", "status", "note", "problems", "options", "boxes")
STAMP = re.compile(r"(|0001|\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(\.\d{6})?)")


# ---------- the list of one device ----------

def export(store: Store) -> dict:
    with store.lock:
        store.fill_times()
        pictures: dict = {}
        for r in store.db.execute("SELECT id,sha,name,ext,payment_id,added_at FROM pictures ORDER BY sha"):
            pictures.setdefault(r["payment_id"], []).append(r)
        payments = []
        for r in store.db.execute("SELECT * FROM payments ORDER BY id"):
            mine = pictures.get(r["id"], [])
            payments.append({**{k: r[k] for k in VALUES}, "edited_at": r["edited_at"], "deleted_at": r["deleted_at"], "bin_at": r["bin_at"],
                             "added_at": r["added_at"], "main": next((c["sha"] for c in mine if c["id"] == r["picture_id"]), ""),
                             "pictures": [[c["sha"], c["name"], c["ext"], c["added_at"]] for c in mine]})
        me = store.setting("me")
        accounts = [{"account": r["account"], "moved_at": r["moved_at"], "uid": r["uid"], "name": r["name"], "named_at": r["named_at"], "me": r["id"] == me}
                    for r in store.db.execute("SELECT a.account,a.moved_at,p.id,p.uid,p.name,p.named_at FROM accounts a JOIN people p ON p.id=a.person_id ORDER BY a.account")]
        uid = {r["id"]: r["uid"] for r in store.db.execute("SELECT id,uid FROM people")}
        no = sorted(sorted((uid[a], uid[b])) for a, b in store.setting("not_same", []) if a in uid and b in uid)
    return {"version": 1, "payments": payments, "accounts": accounts, "not_same": no, "removed": store.setting("removed", {})}


def check(state: dict):
    """Only our own devices can write a list, but a damaged one must not harm the data either. Raises ValueError."""
    def need(ok):
        if not ok:
            raise ValueError("list")

    def stamp(*values):
        need(all(isinstance(v, str) and STAMP.fullmatch(v) for v in values))

    try:
        need(state["version"] == 1)
        for p in state["payments"]:
            need(p["amount"] is None or type(p["amount"]) is int and 0 <= p["amount"] < 10 ** 12)
            if p["date"] is not None:
                datetime.fromisoformat(p["date"])
            need(p["receiver_type"] in TYPES | {UNKNOWN} and p["status"] in ("successful", "failed", "unknown"))
            need(p["reference"] is None or guard.REFERENCE.fullmatch(p["reference"]))
            for k in ("sender_name", "receiver_name", "note"):
                need(isinstance(p[k], str))
                guard.text(p[k], 500)
            for k in ("sender_account", "receiver_account"):
                guard.text(p[k], 500)
            for k in ("problems", "options"):
                need(isinstance(guard.simple(json.loads(p[k])), dict))
            guard.boxes(json.loads(p["boxes"]))
            stamp(p["edited_at"], p["bin_at"], p["added_at"], p["deleted_at"] or "")
            need(p["added_at"] and p["pictures"] and p["main"] in [c[0] for c in p["pictures"]])
            for sha, name, ext, added in p["pictures"]:
                need(re.fullmatch(r"[0-9a-f]{64}", sha) and ext in ("jpg", "png", "webp", "bmp") and isinstance(name, str) and added)
                guard.text(name, 1000)
                stamp(added)
        for a in state["accounts"]:
            need(a["account"] and isinstance(a["account"], str) and isinstance(a["name"], str) and re.fullmatch(r"[0-9a-f]{16}", a["uid"]) and type(a["me"]) is bool)
            guard.text(a["account"], 500)
            guard.text(a["name"], 80)
            stamp(a["moved_at"], a["named_at"])
        for account, at in state["removed"].items():
            need(account)
            guard.text(account, 500)
            stamp(at)
        need(all(len(x) == 2 and all(re.fullmatch(r"[0-9a-f]{16}", u) for u in x) for x in state["not_same"]))
    except (KeyError, TypeError, AttributeError, RecursionError, OverflowError, Problem) as e:
        raise ValueError("list") from e


def _better(p: dict) -> tuple:
    """Which version of a transfer wins. The last part only makes every device choose the same one."""
    problems = json.loads(p["problems"])
    return p["edited_at"], not problems, -len(problems), json.dumps([p[k] for k in (*VALUES, "main")], sort_keys=True)


def merge(store: Store, state: dict) -> dict:
    """Bring in the list of another device, all or nothing. Returns {added, changed, pictures}: how many
    transfers are new or different, and the fingerprints of all pictures that should be here."""
    check(state)
    added = changed = 0
    with store.lock:
        mine = export(store)
        with store.db:
            db = store.db
            seen = max((v for p in state["payments"] for v in (p["edited_at"], p["bin_at"])), default="")
            seen = max([seen, *(v for a in state["accounts"] for v in (a["moved_at"], a["named_at"]))])
            if seen > "0002" and "T" in seen and seen > store.setting("clock", ""):
                # Later edits here must count as later, even if the other clock is ahead. But not if it is years ahead.
                if seen < (datetime.now(timezone.utc) + timedelta(days=366)).isoformat():
                    store._put("clock", seen if "." in seen else seen + ".000000")
            for p in state["payments"]:
                shas = [c[0] for c in p["pictures"]]
                ids = {r["payment_id"] for s in shas for r in db.execute("SELECT payment_id FROM pictures WHERE sha=?", (s,))}
                if p["reference"]:
                    ids |= {r["id"] for r in db.execute("SELECT id FROM payments WHERE reference=?", (p["reference"],))}
                ids = sorted(ids)
                versions = [p]
                for i in ids:
                    r = db.execute("SELECT * FROM payments WHERE id=?", (i,)).fetchone()
                    main = db.execute("SELECT sha FROM pictures WHERE id=?", (r["picture_id"],)).fetchone()
                    versions.append({**{k: r[k] for k in r.keys()}, "main": main["sha"] if main else ""})
                win, bin_ = max(versions, key=_better), max(versions, key=lambda v: (v["bin_at"], bool(v["deleted_at"]), v["deleted_at"] or ""))
                values = [win[k] for k in VALUES] + [win["edited_at"], bin_["deleted_at"], bin_["bin_at"], min(v["added_at"] for v in versions)]
                if ids:
                    pid = ids[0]
                    for other in ids[1:]:  # one picture and one reference that turned out to be the same transfer
                        db.execute("UPDATE pictures SET payment_id=? WHERE payment_id=?", (pid, other))
                        db.execute("DELETE FROM payments WHERE id=?", (other,))
                    before = versions[1]
                    changed += len(ids) > 1 or any(before[k] != win[k] for k in VALUES) or before["deleted_at"] != bin_["deleted_at"]
                    db.execute(f"UPDATE payments SET {','.join(k + '=?' for k in (*VALUES, 'edited_at', 'deleted_at', 'bin_at', 'added_at'))} WHERE id=?", (*values, pid))
                else:
                    pid = db.execute(f"INSERT INTO payments({','.join((*VALUES, 'edited_at', 'deleted_at', 'bin_at', 'added_at'))}) VALUES({','.join('?' * len(values))})", values).lastrowid
                    added += 1
                for sha, name, ext, at in p["pictures"]:
                    db.execute("INSERT INTO pictures(sha,name,ext,payment_id,added_at) VALUES(?,?,?,?,?) ON CONFLICT(sha) DO NOTHING", (sha, name, ext, pid, at))
                db.execute("UPDATE payments SET picture_id=(SELECT id FROM pictures WHERE sha=?) WHERE id=?", (win["main"], pid))
            _merge_people(store, mine, state)
            wanted = [r["sha"] for r in db.execute("SELECT sha FROM pictures")]
    return {"added": added, "changed": changed, "pictures": wanted}


def _merge_people(store: Store, mine: dict, state: dict):
    db = store.db
    here = {a["account"]: a for a in mine["accounts"]}
    for r in db.execute("SELECT a.account,a.moved_at,p.uid,p.name,p.named_at FROM accounts a JOIN people p ON p.id=a.person_id"):
        here.setdefault(r["account"], {**{k: r[k] for k in r.keys()}, "me": False})
    there = {a["account"]: a for a in state["accounts"]}
    # Accounts that the owner took away on one device, unless they were added again later.
    removed = dict(store.setting("removed", {}))
    for account, at in state["removed"].items():
        removed[account] = max(at, removed.get(account, ""))
    store._put("removed", removed)
    for side in (here, there):
        for account in [k for k, a in side.items() if a["me"] and a["moved_at"] <= removed.get(k, "")]:
            del side[account]
            if side is here:
                db.execute("DELETE FROM accounts WHERE account=?", (account,))
    result = {}
    for account in here.keys() | there.keys():
        both = [x[account] for x in (here, there) if account in x]
        # The newest choice wins. Nobody chose: the smaller id, so that every device takes the same one.
        newest = max(a["moved_at"] for a in both)
        result[account] = [min(a["uid"] for a in both if a["moved_at"] == newest), newest]
    # Both devices know who the owner is: that is one person, whatever number each of them used.
    owners = {result[a["account"]][0] for a in (*here.values(), *there.values()) if a["me"] and a["uid"] == result[a["account"]][0]}
    owner = min(owners, default=None)
    for v in result.values():
        if v[0] in owners:
            v[0] = owner
    names: dict = {}
    for a in (*here.values(), *there.values()):
        uid = result[a["account"]][0]
        names[uid] = max(names.get(uid, ("", "")), (a["named_at"], a["name"]))
    ids = {r["uid"]: r["id"] for r in db.execute("SELECT id,uid FROM people")}
    for uid in sorted({v[0] for v in result.values()}):
        if uid not in ids:
            ids[uid] = db.execute("INSERT INTO people(uid) VALUES(?)", (uid,)).lastrowid
        db.execute("UPDATE people SET name=?, named_at=? WHERE id=?", (names[uid][1], names[uid][0], ids[uid]))
    for account, (uid, at) in result.items():
        db.execute("INSERT INTO accounts(account,person_id,moved_at) VALUES(?,?,?) ON CONFLICT(account) DO UPDATE SET person_id=excluded.person_id, moved_at=excluded.moved_at", (account, ids[uid], at))
    if owner:
        store._put("me", ids[owner])
    for u in db.execute("SELECT account FROM (SELECT sender_account account, problems FROM payments UNION ALL SELECT receiver_account, problems FROM payments) "
                        "WHERE account IS NOT NULL AND problems='{}'").fetchall():
        store._person(u["account"])  # a corrected transfer may name someone new
    store._forget_empty_people()
    alive = {r["uid"]: r["id"] for r in db.execute("SELECT id,uid FROM people")}
    no = {tuple(x) for x in store.setting("not_same", [])} | {tuple(sorted((alive[a], alive[b]))) for a, b in state["not_same"] if a in alive and b in alive and a != b}
    store._put("not_same", sorted(list(x) for x in no))


# ---------- locking ----------

class Lock:
    """The sync key is random and is not the key of the database, so a stolen one does not open a device."""

    def __init__(self, key: bytes):
        self.key = key

    def _sub(self, use: str) -> bytes:
        return hmac.new(self.key, b"hawaltlak sync " + use.encode(), hashlib.sha256).digest()

    def picture(self, sha: str) -> str:
        return "pic-" + hmac.new(self._sub("names"), sha.encode(), hashlib.sha256).hexdigest()[:40] + ".bin"

    @property
    def closed(self) -> str:
        """This file says: sync with this key was ended."""
        return "closed-" + self._sub("closed").hex()[:40] + ".bin"

    def seal(self, name: str, data: bytes) -> bytes:
        """The name is part of the lock, so files cannot be exchanged with each other."""
        nonce = secrets.token_bytes(12)
        return nonce + AESGCM(self._sub("files")).encrypt(nonce, data, name.encode())

    def open(self, name: str, data: bytes) -> bytes:
        try:
            return AESGCM(self._sub("files")).decrypt(data[:12], data[12:], name.encode())
        except InvalidTag:
            raise ValueError("damaged")


def _unpack(data: bytes) -> dict:
    z = zlib.decompressobj()
    out = z.decompress(data, MAX_LIST)
    if not z.eof:
        raise ValueError("list")
    return json.loads(out)


# ---------- a new device with a QR code, like WhatsApp ----------

def invite() -> tuple[str, dict]:
    """The new device shows the first value as a QR code and keeps the second one in memory.
    A photo of the code is useless without the person's Google account, and the account without the code."""
    private, secret, link = X25519PrivateKey.generate(), secrets.token_bytes(16), secrets.token_hex(8)
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    code = "HWL1" + link.upper() + base64.b32encode(public + secret).decode().rstrip("=")
    return code, {"private": private, "public": public, "secret": secret, "link": link}


def _link_key(shared: bytes, secret: bytes, link: str, one: bytes, two: bytes) -> bytes:
    return hmac.new(secret, b"hawaltlak link " + link.encode() + shared + one + two, hashlib.sha256).digest()


def accept(remote, lock: Lock, code: str):
    """On the device that already syncs, after it read the QR code."""
    m = re.fullmatch(r"HWL1([0-9A-F]{16})([A-Z2-7]{77})", code.strip())
    if not m:
        raise Problem("bad_code")
    link, raw = m[1].lower(), base64.b32decode(m[2] + "=" * (-len(m[2]) % 8))
    public, secret = raw[:32], raw[32:]
    private = X25519PrivateKey.generate()
    mine = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    try:
        key = _link_key(private.exchange(X25519PublicKey.from_public_bytes(public)), secret, link, public, mine)
    except ValueError:
        raise Problem("bad_code")
    nonce = secrets.token_bytes(12)
    remote.put(f"link-{link}.bin", mine + nonce + AESGCM(key).encrypt(nonce, lock.key, link.encode()))


def accepted(remote, waiting: dict) -> bytes | None:
    """On the new device: the sync key, or None if the phone has not read the code yet."""
    name = f"link-{waiting['link']}.bin"
    if name not in remote.list():
        return None
    data = remote.get(name)
    try:
        key = _link_key(waiting["private"].exchange(X25519PublicKey.from_public_bytes(data[:32])), waiting["secret"], waiting["link"], waiting["public"], data[:32])
        out = AESGCM(key).decrypt(data[32:44], data[44:], waiting["link"].encode())
    except (InvalidTag, ValueError):
        raise Problem("bad_code")
    remote.delete(name)
    return out


# ---------- syncing ----------

class Sync:
    """`remote` has list() -> {name: version}, get(name), put(name, data) and delete(name)."""

    def __init__(self, store: Store, remote):
        self.store, self.remote = store, remote

    @property
    def options(self) -> dict:
        return self.store.setting("sync", {})

    def _set(self, **new):
        self.store.set_setting("sync", {**self.options, **new})

    @property
    def lock(self) -> Lock:
        return Lock(bytes.fromhex(self.options["key"]))

    def start(self, key: bytes | None = None):
        """The first device makes the key. The others get it from the QR code or the backup password."""
        if key is None:
            if any(LIST.fullmatch(n) for n in self.remote.list()):
                raise Problem("already_syncing")  # link to the other device instead of starting a second, separate one
            key = secrets.token_bytes(32)
        self._set(on=True, key=key.hex(), device=secrets.token_hex(8), seen={}, sent="")

    def protect(self, password: str):
        """Lets a new phone in with only the Google account and this password."""
        self.remote.put("key.json", json.dumps(Vault(self.lock.key)._locked_with(password)).encode())

    def start_with_password(self, password: str):
        if "key.json" not in self.remote.list():
            raise Problem("not_found")
        try:
            box = json.loads(self.remote.get("key.json"))
            key = Vault.from_box(box, password)._key
        except ValueError:
            raise Problem("bad_password")
        self.start(key)

    def stop(self, everywhere: bool = False):
        """The transfers stay on every device. `everywhere` also empties the folder and tells the other devices to stop."""
        if everywhere:
            lock = self.lock
            for name in self.remote.list():
                if not name.startswith("closed-"):
                    self.remote.delete(name)
            self.remote.put(lock.closed, lock.seal(lock.closed, b"closed"))
        self.store.remove_setting("sync")

    def run(self, progress=lambda done, total: None) -> dict:
        """Get what is new, then send what is new. Safe to stop at any moment and to run again."""
        o, lock, done = self.options, self.lock, {"added": 0, "changed": 0, "sent": 0, "damaged": 0}
        files, mine = self.remote.list(), f"list-{o['device']}.bin"
        if lock.closed in files:
            self.stop()
            raise Problem("unlinked")
        seen = dict(o.get("seen", {}))
        for name in sorted(files):
            if not LIST.fullmatch(name) or name == mine or seen.get(name) == files[name]:
                continue
            try:
                r = merge(self.store, _unpack(lock.open(name, self.remote.get(name))))
            except (ValueError, zlib.error):
                done["damaged"] += 1  # skip it. It is read again when that device writes a new one
                continue
            done["added"] += r["added"]
            done["changed"] += r["changed"]
            seen[name] = files[name]
        with self.store.lock:
            shas = [r["sha"] for r in self.store.db.execute("SELECT sha FROM pictures ORDER BY id")]
        here = {s for s in shas if (self.store.pictures / self.store.vault.name(s)).exists()}
        get = [s for s in shas if s not in here and lock.picture(s) in files]
        send = [s for s in shas if s in here and lock.picture(s) not in files]
        for i, sha in enumerate(get + send):
            progress(i, len(get) + len(send))
            name = lock.picture(sha)
            try:
                if sha in here:
                    self.remote.put(name, lock.seal(name, self.store.read_picture(sha)))
                    done["sent"] += 1
                else:
                    data = lock.open(name, self.remote.get(name))
                    if hashlib.sha256(data).hexdigest() != sha or not kind(data) or len(data) > MAX_PICTURE:
                        raise ValueError("picture")
                    self.store.write_picture(sha, data)
            except ValueError:
                done["damaged"] += 1
        state = json.dumps(export(self.store), sort_keys=True, ensure_ascii=False).encode()
        mark = hashlib.sha256(state).hexdigest()
        if mark != o.get("sent") or mine not in files:  # after the pictures, so a list never names one that is not there yet
            self.remote.put(mine, lock.seal(mine, zlib.compress(state)))
        self._set(seen=seen, sent=mark, last=datetime.now().isoformat("T", "seconds"))
        return done
