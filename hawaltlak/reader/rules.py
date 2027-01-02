"""Pure text rules. No images here, so they are easy to test."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from .result import ACCOUNT, ADDRESS, CARD, IBAN, PHONE

MONTHS = {m: i + 1 for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split())}
DATE = re.compile(
    r"(\d{1,2})\s*([A-Za-z]{3})[a-z]*\.?\s*(20\d\d)\s*,?\s*(\d{1,2})\s*[:.]?\s*(\d\d)\s*([AP])\s*\.?M", re.I)
ADDRESS_RE = re.compile(r"[a-z0-9][a-z0-9._\-]*@instapay", re.I)
AMOUNT = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d{1,3})(?:\.\d{1,2})?")


def parse_date(text: str) -> Optional[datetime]:
    m = DATE.search(text)
    if not m:
        return None
    day, mon, year, hour, minute, half = m.groups()
    month, hour = MONTHS.get(mon.lower()), int(hour)
    if not month or not 1 <= hour <= 12:
        return None
    hour = hour % 12 + (12 if half.upper() == "P" else 0)
    try:
        return datetime(int(year), month, int(day), hour, int(minute))
    except ValueError:
        return None


def parse_amount(text: str) -> Optional[float]:
    """Accepts 500, 2,700 and 1,250.50. Rejects anything oddly grouped, like 2,70."""
    text = text.strip()
    if not AMOUNT.fullmatch(text):
        return None
    value = float(text.replace(",", ""))
    return value if value > 0 else None


def iban_ok(iban: str) -> bool:
    """Standard mod 97 check. Egyptian IBANs are EG + 27 digits."""
    iban = re.sub(r"\s", "", iban).upper()
    if not re.fullmatch(r"EG\d{27}", iban):
        return False
    moved = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def luhn_ok(card: str) -> bool:
    digits = [int(c) for c in reversed(card)]
    return sum(d if i % 2 == 0 else sum(divmod(d * 2, 10))
               for i, d in enumerate(digits)) % 10 == 0


def card_masked(text: str) -> Optional[str]:
    """A card as '4111 **** **** 1111'. The middle digits are never kept:
    to see them, the person opens the original picture."""
    t = re.sub(r"[\s\-]", "", text)
    # Payment cards start with 2 to 6. One in ten bank account numbers passes the Luhn check by chance.
    if re.fullmatch(r"[2-6]\d{15}", t) and luhn_ok(t):
        return f"{t[:4]} **** **** {t[-4:]}"
    if re.fullmatch(r"[\d*xX•.]{8,19}", t) and re.search(r"[*xX•]{4,}", t) and re.search(r"\d{4}$", t):
        first = re.match(r"\d{4}", t)
        return f"{first.group() if first else '****'} **** **** {t[-4:]}"
    return None


def mask(value: str) -> str:
    """How a private number is shown until the person presses Show: first 4 and last 4."""
    name, at, bank = value.partition("@")
    if at:
        return name[:min(4, -(-len(name) // 2))] + "****@" + bank
    if len(value) < 9:
        return "****" + value[-4:]
    return value if "*" in value else f"{value[:4]} **** {value[-4:]}"


_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.", "٬")


def western(text: str) -> str:
    """Arabic digits typed by the person become 0-9."""
    return (text or "").translate(_DIGITS)


def classify_account(text: str) -> tuple[Optional[str], Optional[str]]:
    """Returns (type, cleaned value). Phone and wallet look the same here;
    the reader separates them by label and icon."""
    t = re.sub(r"\s", "", western(text))
    m = ADDRESS_RE.search(t)
    if m:
        return ADDRESS, m.group().lower()
    if re.fullmatch(r"EG\d{27}", t, re.I):
        return IBAN, t.upper()
    if card_masked(t):
        return CARD, card_masked(t)
    if re.fullmatch(r"01[0125]\d{8}", t):
        return PHONE, t
    if re.fullmatch(r"\d{6,20}", t):
        return ACCOUNT, t
    return None, None


def iban_account(iban: str) -> str:
    """The account part of an Egyptian IBAN, without leading zeros."""
    return iban[12:].lstrip("0")
