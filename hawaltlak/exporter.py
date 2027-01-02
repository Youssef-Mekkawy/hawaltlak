"""PDF and Excel files from the payments that the person chose."""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

import cv2
from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Font

from . import guard
from .pictures import cover_private, kind
from .reader.rules import mask
from .store import Problem, Store, tidy

FONTS = Path(__file__).parent / "fonts"
WORDS = {
    "ar": {"title": "كشف تحويلات", "total": "الإجمالي", "count": "عدد التحويلات", "egp": "ج.م", "filter": "الاختيار",
           "period": "الفترة", "made": "تاريخ الملف", "to": "إلى", "failed": "منها فاشلة وغير محسوبة",
           "note": "البيانات مقروءة من صور التحويلات. الملف مش إثبات من البنك.",
           "cols": ["التاريخ", "المبلغ", "من", "حساب المرسل", "إلى", "حساب المستلم", "النوع", "رقم المرجع", "الحالة", "ملاحظة"],
           "way": "الاتجاه", "in": "استلمت", "out": "دفعت", "self": "بين حساباتي", "": "",
           "phone": "رقم موبايل", "wallet": "محفظة", "address": "عنوان InstaPay", "account": "رقم حساب", "iban": "IBAN",
           "card": "بطاقة", "unknown": "", "successful": "تم بنجاح", "failed_one": "فشل"},
    "en": {"title": "Transfers statement", "total": "Total", "count": "Transfers", "egp": "EGP", "filter": "Selection",
           "period": "Period", "made": "File date", "to": "to", "failed": "of which failed, not counted",
           "note": "Read from transfer screenshots. This file is not a bank confirmation.",
           "cols": ["Date", "Amount", "From", "Sender account", "To", "Receiver account", "Type", "Reference", "Status", "Note"],
           "way": "Direction", "in": "Received", "out": "Paid", "self": "Between my accounts", "": "",
           "phone": "Phone", "wallet": "Wallet", "address": "InstaPay address", "account": "Account number", "iban": "IBAN",
           "card": "Card", "unknown": "", "successful": "Successful", "failed_one": "Failed"},
}


def choose(store: Store, ids: list[int]) -> tuple[list[dict], dict]:
    """The payments to export, oldest first. Unconfirmed and deleted ones never go in."""
    state = store.state()
    wanted = set(ids)
    rows = [p for p in state["payments"] if p["id"] in wanted and not p["problems"] and not p["deleted"]]
    if not rows:
        raise Problem("nothing_to_export")
    rows.sort(key=lambda p: (p["date"], p["id"]))
    return rows, state["people"]


def money(value: float) -> str:
    return f"{value:,.2f}" if value % 1 else f"{value:,.0f}"


def _day(text: str) -> str:
    return datetime.fromisoformat(text).strftime("%d/%m/%Y")


def pdf(store: Store, ids: list[int], lang: str = "ar", words: str = "", cover: bool = True,
        pictures: bool = True, hide: bool = True) -> bytes:
    rows, _ = choose(store, ids)
    if not cover and not pictures:
        raise Problem("nothing_to_export")
    doc = FPDF(unit="pt")
    doc.set_auto_page_break(False)
    doc.set_title("Hawaltlak")
    if cover:
        _cover(doc, rows, WORDS[lang], lang == "ar", words)
    if pictures:
        for p in rows:
            data, boxes, accounts = store.picture(p["id"])
            img = guard.pixels(data)
            if img is None:
                raise Problem("picture_missing")
            if hide:
                data = cover_private(img, boxes, accounts)
            elif kind(data) != "jpg":
                data = cv2.imencode(".png", img)[1].tobytes()
            h, w = img.shape[:2]
            doc.add_page(format=(w, h))
            # JPEGs are placed as they are, so they lose no quality.
            doc.image(io.BytesIO(data), 0, 0, w, h)
    return bytes(doc.output())


def _cover(doc: FPDF, rows, t, rtl: bool, words: str):
    doc.add_font("Plex", "", FONTS / "IBMPlexSansArabic-Regular.ttf")
    doc.add_font("Plex", "B", FONTS / "IBMPlexSansArabic-SemiBold.ttf")
    doc.set_text_shaping(True)
    doc.add_page(format="A4")
    side, width = 56, doc.w - 112
    align = "R" if rtl else "L"

    def line(text, size, gap, style="", colour=(28, 31, 36)):
        doc.set_font("Plex", style, size)
        doc.set_text_color(*colour)
        doc.set_x(side)
        doc.multi_cell(width, size * 1.5, text, align=align, new_x="LMARGIN", new_y="NEXT")
        doc.set_y(doc.get_y() + gap)

    doc.set_y(90)
    *lines, note = cover_lines(rows, t, words)
    for text, size, gap, bold, colour in lines:
        line(text, size, gap, "B" if bold else "", colour)
    doc.set_y(doc.h - 90)
    line(note[0], note[1], note[2], colour=note[4])


def cover_lines(rows, t, words: str) -> list[tuple]:
    """(text, size, gap after it, bold, colour) for the first page. The last one goes at the bottom. The phone draws the same lines."""
    good = [p for p in rows if p["status"] == "successful"]
    grey, ink = (86, 92, 102), (28, 31, 36)
    out = [(t["title"], 26, 26, True, ink), (t["total"], 13, 0, False, grey),
           (f"{money(sum(p['amount'] for p in good))} {t['egp']}", 40, 22, True, (27, 98, 181))]
    failed = len(rows) - len(good)
    way = lambda d: sum(p["amount"] for p in good if p["direction"] == d)
    flows = [(t[d], f"{money(way(d))} {t['egp']}") for d in ("in", "out") if way(d)]
    facts = [*(flows if len(flows) == 2 else []), (t["count"], f"{len(rows)}" + (f" ({t['failed']}: {failed})" if failed else "")),
             (t["filter"], words),
             (t["period"], f"{_day(rows[0]['date'])} {t['to']} {_day(rows[-1]['date'])}"),
             (t["made"], datetime.now().strftime("%d/%m/%Y"))]
    for name, value in facts:
        if value:
            out += [(name, 12, -2, False, grey), (value, 16, 12, False, ink)]
    return [*out, (t["note"], 11, 0, False, grey)]


def excel(store: Store, ids: list[int], lang: str = "ar", hide: bool = True) -> bytes:
    rows, people = choose(store, ids)
    t = WORDS[lang]
    book = Workbook()
    sheet = book.active
    sheet.title = "Hawaltlak"
    sheet.sheet_view.rightToLeft = lang == "ar"
    mine = any(p["direction"] for p in rows)
    sheet.append(t["cols"] + ([t["way"]] if mine else []))
    show = mask if hide else (lambda v: v)
    for p in rows:
        name = {w: tidy(people[p[w]]["name"] if p[w] in people else p[w + "_name"]) for w in ("sender", "receiver")}
        sheet.append([datetime.fromisoformat(p["date"]).replace(tzinfo=None), p["amount"], name["sender"], show(p["sender_account"]),
                      name["receiver"], show(p["receiver_account"]), t[p["receiver_type"]], p["reference"],
                      t["successful"] if p["status"] == "successful" else t["failed_one"], tidy(p["note"]), *([t[p["direction"]]] if mine else [])])
    last = sheet.max_row
    for row in sheet.iter_rows(min_row=2):
        for c in row:
            if isinstance(c.value, str):
                c.data_type, c.number_format = "s", "@"  # text: no lost digits and no formulas
        row[0].number_format, row[1].number_format = "yyyy-mm-dd hh:mm", "#,##0.00"
    # The total counts successful payments only.
    sheet.append([t["total"], f'=SUMIF(I2:I{last},"{t["successful"]}",B2:B{last})'])
    sheet.cell(last + 1, 2).number_format = "#,##0.00"
    for c in [*sheet[1], *sheet[last + 1]]:
        c.font = Font(bold=True)
    for col, w in zip("ABCDEFGHIJK", (18, 14, 34, 32, 34, 34, 18, 17, 13, 20, 18)):
        sheet.column_dimensions[col].width = w
    sheet.freeze_panes = "A2"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
