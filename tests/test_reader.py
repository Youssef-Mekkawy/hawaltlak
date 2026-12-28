from datetime import datetime

import cv2
import pytest
from fake import draw, iban

from hawaltlak.reader import read_file, read_image


def test_reads_every_field():
    p = read_image(draw())
    assert (p.amount, p.reference, p.date) == (2700, "100200300459", datetime(2026, 10, 24, 16, 48))
    assert (p.sender_account, p.receiver_account, p.receiver_type) == ("karim.adel@instapay", "01000000001", "phone")
    assert p.status == "successful" and p.note == "Living Expenses"
    assert not p.needs_check, p.problems


@pytest.mark.parametrize("amount,reference", [
    ("5,000", "591749175917"), ("9,000", "991749175917"), ("500", "555999555999"), ("1,777", "171717717171")])
def test_never_wrong_without_a_warning(amount, reference):
    p = read_image(draw(amount=amount, reference=reference))
    assert p.amount == float(amount.replace(",", "")) or "amount" in p.problems
    assert p.reference == reference or "reference" in p.problems


@pytest.mark.parametrize("receiver,label,icon,kind", [
    ("01200000044", "Wallet", "wallet", "wallet"), ("100000000123", "", None, "account"),
    ("mona.fouad@instapay", "Instapay", None, "address"), (iban(), "", None, "iban")])
def test_receiver_types(receiver, label, icon, kind):
    p = read_image(draw(receiver=receiver, label=label, icon=icon))
    assert (p.receiver_type, p.receiver_account) == (kind, receiver)


def test_missing_date_and_reference_need_checking():
    p = read_image(draw(date="", reference=""))
    assert p.date is None and p.reference is None
    assert {"date", "reference"} <= set(p.problems)


def test_failed_payment_is_not_successful():
    p = read_image(draw(title="Transaction Failed"))
    assert p.status == "failed" and p.needs_check


def test_small_picture_needs_checking():
    assert "quality" in read_image(draw(width=400)).problems


def test_arabic_file_name(tmp_path):
    path = tmp_path / "إيصال ١.png"
    path.write_bytes(cv2.imencode(".png", draw())[1].tobytes())
    assert read_file(path).amount == 2700


def test_card_middle_digits_are_never_kept():
    p = read_image(draw(receiver="4111111111111111", label="", icon=None))
    assert (p.receiver_type, p.receiver_account) == ("card", "4111 **** **** 1111")
    assert "4111111111111111" not in str(p.to_dict())
