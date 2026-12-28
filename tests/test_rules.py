from datetime import datetime

import pytest
from fake import iban

from hawaltlak.reader import rules


@pytest.mark.parametrize("text,value", [
    ("500", 500), ("2,700", 2700), ("26,400", 26400), ("1,250.50", 1250.5), ("1,000,000", 1000000),
    ("2,/00", None), ("2,70", None), ("0", None), ("", None), ("27,00", None)])
def test_amount(text, value):
    assert rules.parse_amount(text) == value


@pytest.mark.parametrize("text,value", [
    ("24 Dec 2026 03:30 PM", datetime(2026, 12, 24, 15, 30)),
    ("Date: 31 Aug 2026 12:00 PM", datetime(2026, 8, 31, 12, 0)),
    ("06 Jul 2026 12:09 AM", datetime(2026, 7, 6, 0, 9)),
    ("31 Feb 2026 01:00 PM", None), ("10 Foo 2026 01:00 PM", None), ("nothing", None)])
def test_date(text, value):
    assert rules.parse_date(text) == value


def test_iban_catches_any_single_wrong_digit():
    good = iban()
    assert rules.iban_ok(good)
    for i in range(4, 29):
        for d in "0123456789":
            if d != good[i]:
                assert not rules.iban_ok(good[:i] + d + good[i + 1:])


@pytest.mark.parametrize("text,kind,value", [
    ("Sara.M@InstaPay", "address", "sara.m@instapay"), ("01000000001", "phone", "01000000001"),
    ("100000000123", "account", "100000000123"), ("4111 1111 1111 1111", "card", "4111 **** **** 1111"),
    ("************1234", "card", "**** **** **** 1234"), ("4111********1234", "card", "4111 **** **** 1234"), ("hello", None, None)])
def test_account(text, kind, value):
    assert rules.classify_account(text) == (kind, value)


@pytest.mark.parametrize("value,shown", [
    ("100000000123", "1000 **** 0123"), ("01000000001", "0100 **** 0001"),
    ("karim.adel@instapay", "kari****@instapay"), ("abc@instapay", "ab****@instapay"),
    ("4111 **** **** 1111", "4111 **** **** 1111")])
def test_mask(value, shown):
    assert rules.mask(value) == shown
