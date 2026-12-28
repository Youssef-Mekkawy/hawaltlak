"""Finds PINs and passwords that are easy to guess. Nothing is sent anywhere."""
from __future__ import annotations

import re

from .reader.rules import western

LINES = ("01234567890", "abcdefghijklmnopqrstuvwxyz", "qwertyuiop", "asdfghjkl", "zxcvbnm", "1qaz2wsx3edc4rfv5tgb")
KEYPAD = {"2580", "0852", "1470", "3690", "1590", "3570", "147258", "258369", "147258369", "14789632", "159753", "159357", "2468", "1357", "13579", "24680"}
WORDS = ("password", "passw0rd", "hawaltlak", "instapay", "welcome", "letmein", "iloveyou", "admin", "egypt", "cairo", "mohamed", "ahmed",
         "كلمةالسر", "حولتلك", "باسورد", "مصر")


def _runs(text: str) -> int:
    """How many characters only continue the one before: 1234, 4321, 1111, qwer."""
    lines = [x for s in LINES for x in (s, s[::-1])]
    return sum(a == b or any(a + b in s for s in lines) for a, b in zip(text, text[1:]))


def _repeats(text: str) -> bool:
    """1212, 123123, abcabcabc."""
    return any(text == (text[:n] * len(text))[:len(text)] for n in range(1, len(text) // 2 + 1))


def _date(pin: str) -> bool:
    day = lambda d, m: 1 <= int(d) <= 31 and 1 <= int(m) <= 12
    year = lambda y: 1930 <= int(y) <= 2039
    if len(pin) == 4:
        return year(pin)
    if len(pin) == 6:  # 150599, 990515, 051999, 199905
        return (day(pin[:2], pin[2:4]) or day(pin[2:4], pin[:2]) or day(pin[4:], pin[2:4])
                or year(pin[2:]) and 1 <= int(pin[:2]) <= 12 or year(pin[:4]) and 1 <= int(pin[4:]) <= 12)
    if len(pin) == 8:  # 15051999, 19990515
        return (year(pin[4:]) and (day(pin[:2], pin[2:4]) or day(pin[2:4], pin[:2]))
                or year(pin[:4]) and day(pin[6:], pin[4:6]))
    return False


def pin(text: str) -> str:
    """The reason this PIN is easy to guess, or "" if it is fine."""
    if len(set(text)) == 1 or _repeats(text) or _runs(text) >= len(text) - 2 or len(set(text)) < 3:
        return "pin_pattern"
    if text in KEYPAD or text[::-1] in KEYPAD:
        return "pin_pattern"
    return "pin_date" if _date(text) else ""


def password(text: str) -> str:
    if len(text) < 10:
        return "short_password"
    plain = re.sub(r"\s", "", western(text).lower())
    rest = plain
    for w in WORDS:
        rest = rest.replace(w, "")
    if len(set(plain)) < 6 or _repeats(plain) or _runs(plain) > len(plain) / 2 or len(rest) < 6 or re.fullmatch(r"[+\d\-/.]+", plain):
        return "weak_password"
    return ""
