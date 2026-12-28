"""How often a PIN or password may be tried. Saved, so closing the app does not reset it.

This slows down people who try at the keyboard. Someone who changes the program
can remove any limit. That is why the PIN and the password also open the key itself:
without the limit, every guess still takes a lot of work, and a long password cannot be guessed."""
from __future__ import annotations

import json
import time
from pathlib import Path

from .store import Problem
from .vault import write_safely

FREE = 5
WAITS = (5 * 60, 10 * 60, 30 * 60, 60 * 60)  # after the 5th wrong try, the 6th, the 7th, and every later one


class Limit:
    """`kind` is "pin" or "password". They are counted apart, so that a child who plays
    with the PIN cannot stop the owner from using the password."""

    def __init__(self, load, save):
        self.load, self.save = load, save
        self.until: dict[str, float] = {}  # also by a clock that nobody can change

    @classmethod
    def beside(cls, key: Path) -> "Limit":
        """In a file next to key.json, because it is also needed before the database is open."""
        file = key.with_name("tries.json")

        def load():
            try:
                return json.loads(file.read_text())
            except (OSError, ValueError):
                return {}
        return cls(load, lambda v: write_safely(file, json.dumps(v).encode()))

    def _read(self, kind: str) -> tuple[int, float]:
        try:
            saved = self.load()[kind]
            return max(0, int(saved["wrong"])), float(saved["until"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return 0, 0.0

    def _write(self, kind: str, wrong: int, until: float):
        saved = self.load()
        self.save({**(saved if isinstance(saved, dict) else {}), kind: {"wrong": wrong, "until": until}})

    @staticmethod
    def _wait(wrong: int) -> int:
        return WAITS[min(wrong - FREE, len(WAITS) - 1)] if wrong >= FREE else 0

    def left(self, kind: str) -> int:
        """Seconds to wait now."""
        wrong, until = self._read(kind)
        seconds, longest = until - time.time(), self._wait(wrong)
        if seconds > longest:  # the clock of the PC was moved back
            self._write(kind, wrong, time.time() + longest)
            seconds = longest
        return max(0, int(max(seconds, self.until.get(kind, 0) - time.monotonic()) + 0.999))

    def start(self, kind: str):
        """Call before checking a guess. It is counted first, so ending the app in the middle does not help."""
        seconds = self.left(kind)
        if seconds:
            raise Problem("pin_wait", seconds=seconds)
        wrong = self._read(kind)[0] + 1
        self._write(kind, wrong, time.time() + self._wait(wrong))
        self.until[kind] = time.monotonic() + self._wait(wrong)

    def right(self, kind: str):
        self._write(kind, 0, 0)
        self.until.pop(kind, None)

    def wrong(self, kind: str, problem: str) -> Problem:
        return Problem(problem, tries=max(0, FREE - self._read(kind)[0]), seconds=self.left(kind))
