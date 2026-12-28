"""Who may use the page: everybody, people who know the PIN, or, with the strong lock,
people who know the password. Both also close the key itself, see vault.py."""
from __future__ import annotations

import functools
import hashlib
import hmac
import re
import secrets
import threading
import time

from . import weak
from .limit import Limit
from .reader.rules import western
from .store import Problem, Store
from .vault import PinBroken, Vault

IDLE = 15 * 60  # lock again after 15 minutes without use


def _hash(pin: str, salt: str) -> str:
    return hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def _one_at_a_time(f):
    @functools.wraps(f)
    def wait(self, *args):
        with self.one:
            return f(self, *args)
    return wait


class Lock:
    def __init__(self, store: Store):
        self.store = store
        self.sessions: dict[str, float] = {}
        self.limit = Limit.beside(store.vault.file)
        # One guess at a time. Otherwise many guesses sent together all pass the waiting check.
        self.one = threading.RLock()

    @property
    def mode(self) -> str:
        # "pin" in the settings is a PIN from before it opened the key. It is changed at the next right entry.
        return self.store.vault.mode or ("pin" if self.store.setting("pin") else "")

    @property
    def on(self) -> bool:
        return bool(self.mode)

    @property
    def strong(self) -> bool:
        return self.mode == "password"

    def wait(self) -> int:
        return self.limit.left(self.mode or "pin")

    def open(self, session: str | None) -> bool:
        """Is this browser allowed in now? Also counts as use."""
        if not self.on:
            return True
        last = self.sessions.get(session or "")
        if last is None or time.monotonic() - last > IDLE:
            self.sessions.pop(session or "", None)
            return False
        self.sessions[session] = time.monotonic()
        return True

    def _check(self, given: str):
        if self.strong:
            return self.check_password(given)
        given, vault, old = western(given), self.store.vault, self.store.setting("pin")
        self.limit.start("pin")
        if vault.mode:
            try:
                Vault.from_pin(vault.saved, given)
                good = True
            except ValueError:
                good = False
            except PinBroken:
                raise Problem("pin_broken")
        else:
            good = hmac.compare_digest(_hash(given, old["salt"]), old["hash"])
        if not good:
            raise self.limit.wrong("pin", "bad_pin")
        self.limit.right("pin")
        if not vault.mode and vault.box:
            vault.set_pin(given)
            self.store.remove_setting("pin")
        vault.improve_pin(given)

    @_one_at_a_time
    def check_password(self, password: str):
        """The backup password, which is also the password of the strong lock."""
        self.limit.start("password")
        try:
            Vault.from_box(self.store.vault.box or {}, password)
        except ValueError:
            raise self.limit.wrong("password", "bad_password")
        self.limit.right("password")

    @_one_at_a_time
    def forgot(self, password: str):
        """The backup password also removes the PIN."""
        self.check_password(password)
        self.limit.right("pin")
        self._none()
        self.close()

    def _none(self):
        self.store.vault.open_by_itself()
        self.store.remove_setting("pin")

    @_one_at_a_time
    def unlock(self, pin: str) -> str:
        if self.on:
            self._check(pin)
        return self.new_session()

    def new_session(self) -> str:
        session = secrets.token_urlsafe(32)
        self.sessions[session] = time.monotonic()
        return session

    def close(self):
        self.sessions.clear()

    @_one_at_a_time
    def change(self, old: str, new: str):
        """Set, change or (with an empty new PIN) remove the PIN."""
        new = western(new)
        if self.strong:
            raise Problem("strong_on")
        if self.on:
            self._check(old)
        if new and not re.fullmatch(r"\d{6,8}", new):
            raise Problem("pin_digits")
        if new and weak.pin(new):
            raise Problem(weak.pin(new))
        if new and not self.store.vault.box:
            raise Problem("set_password")  # the only way back in after forgetting the PIN
        if new:
            self.store.vault.set_pin(new)
            self.store.remove_setting("pin")
        else:
            self._none()
        self.close()

    @_one_at_a_time
    def make_strong(self, on: bool, password: str):
        """Turn the strong lock on or off. The password is asked both times, so nobody turns it on
        with a password they do not remember."""
        if not self.store.vault.box:
            raise Problem("set_password")
        self.check_password(password)
        if on:
            self.store.vault.set_strong()
            self.store.remove_setting("pin")
        else:
            self._none()
        self.close()
