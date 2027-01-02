"""Reads one InstaPay screenshot.

The page is read once to find where things are. Then the fields that matter
(amount, reference, date, accounts) are cut out and read again in several ways.
If those readings disagree, the field is reported in `problems` and is never guessed silently.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter
from pathlib import Path
from typing import Callable, Iterator, Optional, Union

import cv2
import numpy as np

from . import ocr, rules
from .result import (ACCOUNT, ADDRESS, CARD, IBAN, PHONE, UNKNOWN, WALLET, Payment)

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MIN_WIDTH = 480
WIDTH = 1800  # every screenshot is scaled to this width first
CONTRAST = np.clip((np.arange(256) - 150) * 255 / 85, 0, 255).astype(np.uint8)
NOTES_AR = ["نفقات المعيشة"]  # add the other InstaPay notes here when seen


# ---------- opening ----------

def read_file(path: Union[str, Path]) -> Payment:
    data = np.frombuffer(Path(path).read_bytes(), np.uint8)  # works with Arabic file names on Windows
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("This file is not a picture")
    return read_image(img)


def _prepare(img: np.ndarray) -> np.ndarray:
    s = WIDTH / img.shape[1]
    img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA)
    if np.median(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)) < 100:  # dark mode
        img = 255 - img
    return img


# ---------- reading a cut-out several ways ----------

def _cut(gray: np.ndarray, x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
    h, w = gray.shape
    c = gray[max(0, int(y0)):min(h, int(y1)), max(0, int(x0)):min(w, int(x1))]
    return cv2.copyMakeBorder(c, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=255)


def _views(c: np.ndarray, height: int) -> Iterator[np.ndarray]:
    """The same cut-out at different sizes and sharpness."""
    for scale, blur in ((1.0, 0), (0.72, 0), (1.35, 0), (1.0, 3), (0.5, 0)):
        k = scale * 60 / max(height, 1)
        v = cv2.resize(c, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        yield cv2.GaussianBlur(v, (blur, blur), 0) if blur else v


# "4" can be drawn open (Arabic screens) or closed (English screens).
LOOPS = {"0": "1", "1": "n", "2": "0", "3": "0", "4": "01", "5": "0", "6": "1", "7": "0", "8": "2", "9": "1"}

TWINS = {"5": "9", "9": "5", "1": "7", "7": "1"}


def _loops(c: np.ndarray, tall: float) -> list[str]:
    """Describe each drawn digit by its shape, without OCR, to catch the digits that OCR mixes up.
    A 9 has one closed loop and a 5 has none. A 1 is narrow ("n") and a 7 is not.
    Returns one pattern per threshold, like '01n020'."""
    k = max(1.0, 90 / max(tall, 1))
    big = cv2.resize(c, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    out = []
    for level in (70, 110, 150):
        ink = (big < level).astype(np.uint8)
        cs, tree = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        digits = []
        for i, ct in enumerate(cs):
            x, _, wide, h = cv2.boundingRect(ct)
            if tree[0][i][3] == -1 and h > tall * k * 0.62:
                holes = sum(1 for j in range(len(cs)) if tree[0][j][3] == i and cv2.contourArea(cs[j]) > (tall * k) ** 2 * 0.004)
                digits.append((x, "n" if not holes and wide < h * 0.5 else str(min(holes, 9))))
        out.append("".join(d for _, d in sorted(digits)))
    return out


def _fits(value: str, patterns: list[str]) -> bool:
    want = [LOOPS[d] for d in re.sub(r"\D", "", value)]
    return sum(len(want) == len(p) and all(c in w for c, w in zip(p, want)) for p in patterns) >= 2


def _vote(jobs: ocr.Jobs, c: np.ndarray, height: int, allow: str, clean: Callable, first=(),
          digits: Optional[Callable] = None) -> Callable[[], tuple[Optional[object], list, bool]]:
    """Asks for the readings now. The returned function decides once they are ready.
    It gives (best value, all values seen, safe). Safe = a clear majority agrees.
    With `digits` (value -> its digits), the drawn shapes must agree too."""
    texts = jobs.add(list(_views(c, height)), 7, allow)
    return lambda: _decide(c, height, texts(), clean, first, digits)


def _decide(c, height, texts, clean, first, digits) -> tuple[Optional[object], list, bool]:
    seen = Counter(v for v in first if v is not None)
    for t in texts:
        got = clean(t)
        if got is not None:
            seen[got] += 1
    if seen and digits:
        patterns = _loops(c, height)
        # OCR mixes up 5 with 9 and 1 with 7, so also offer the other one and let the shape decide.
        options = set(seen)
        for v in seen:
            t = digits(v)
            for i, ch in enumerate(t):
                if ch in TWINS:
                    alt = clean(t[:i] + TWINS[ch] + t[i + 1:])
                    if alt is not None:
                        options.add(alt)
        fit = [v for v in options if _fits(digits(v), patterns)]
        if len(fit) == 1:
            others = [v for v, _ in seen.most_common() if v != fit[0]]
            # Safe only if OCR itself also read this value at least once.
            return fit[0], [fit[0]] + others, seen[fit[0]] >= 1 and sum(seen.values()) >= 3
        best = seen.most_common(1)[0][0]
        return best, [v for v, _ in seen.most_common()], False
    if not seen:
        return None, [], False
    ranked = seen.most_common()
    best, n = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0
    return best, [v for v, _ in ranked], n >= 3 and n >= 3 * second


# ---------- amount ----------

def _orange(img: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (4, 110, 170), (18, 255, 255))


def _egp_box(img: np.ndarray, ws: list) -> Optional[tuple]:
    """The word EGP is always orange, and always right of the amount."""
    H, W = img.shape[:2]
    top = _orange(img)[: int(H * 0.55)]
    n, _, st, _ = cv2.connectedComponentsWithStats(top)
    letters = [tuple(int(v) for v in s) for s in st[1:] if s[3] > W * 0.02 and s[3] < W * 0.12 and s[2] < W * 0.12]
    letters.sort()
    for a, b, c in zip(letters, letters[1:], letters[2:]):
        tall = max(a[3], b[3], c[3])
        same_row = max(a[1], b[1], c[1]) - min(a[1], b[1], c[1]) < tall * 0.35
        close = b[0] - (a[0] + a[2]) < tall and c[0] - (b[0] + b[2]) < tall
        if same_row and close and min(a[3], b[3], c[3]) > tall * 0.7:
            return a[0], min(a[1], b[1], c[1]), c[0] + c[2], max(a[1] + a[3], b[1] + b[3], c[1] + c[3])
    for w in ws:
        if re.fullmatch(r"e[gc]p", w.text, re.I) and w.cy < H * 0.55:
            return w.x, w.y, w.right, w.bottom
    return None


def _read_amount(jobs, img, gray, ws, p: Payment) -> Optional[float]:
    """Returns the y position under the amount, so accounts are searched below it."""
    box = _egp_box(img, ws)
    if not box:
        p.problems["amount"] = "The amount was not found"
        return None
    x0, y0, _, y1 = box
    eh = y1 - y0
    row = gray[max(0, y0 - eh): y1 + eh // 2, : x0 - 4]
    ink = (row < 110).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(ink)
    big = [s for s in st[1:] if s[3] > eh * 0.75 and s[2] > eh * 0.12]
    if not big:
        p.problems["amount"] = "The amount was not found"
        return y1
    big.sort(key=lambda s: -s[0])
    digits = [big[0]]                     # walk left from EGP while the gaps stay small
    for s in big[1:]:
        if digits[-1][0] - (s[0] + s[2]) > eh * 1.1:
            break
        digits.append(s)
    top = min(s[1] for s in digits)
    bottom = max(s[1] + s[3] for s in digits)
    tall = bottom - top
    left, right = digits[-1][0], digits[0][0] + digits[0][2]
    c = _cut(row, left - 12, top - tall * 0.15, right + 12, bottom + tall * 0.32)
    c = np.where(c > 200, 255, c).astype(np.uint8)

    def clean(t):
        v = rules.parse_amount(re.sub(r"\s", "", t))
        # The number of drawn digits must match the number of digits read.
        return v if v is not None and len(re.sub(r"\D", "", t)) == len(digits) else None

    decide = _vote(jobs, c, tall, "0123456789,.", clean, digits=lambda v: f"{v:,.2f}" if v % 1 else f"{v:,.0f}")

    def finish():
        p.amount, seen, safe = decide()
        if not safe:
            p.problems["amount"] = "The amount is not clear"
            p.options["amount"] = seen

    jobs.then(finish)
    return y0 + eh * 1.5


# ---------- reference and date ----------

DATEISH = re.compile(r"20\d\d")


def _read_date(jobs, gray, rows, p: Payment) -> Optional[list]:
    row = None
    for ln in rows:
        text = " ".join(w.text for w in ln)
        if rules.parse_date(text) or (DATEISH.search(text) and re.search(r"\d{1,2}:?\d\d\s*[AP]M", text, re.I)):
            row = ln
    if row is None:
        p.problems["date"] = "The date does not show in the picture"
        return None
    first = rules.parse_date(" ".join(w.text for w in row))
    ws = [w for w in row if not re.match(r"date|:", w.text, re.I)] or row
    i = next((k for k, w in enumerate(ws) if re.search(r"\d", w.text)), 0)
    ws = ws[i:]
    j = next((k for k, w in enumerate(ws) if re.search(r"[AP]M", w.text, re.I)), len(ws) - 1)
    ws = ws[: j + 1]
    h = max(w.h for w in ws)
    c = _cut(gray, ws[0].x - 14, min(w.y for w in ws) - h * .3, ws[-1].right + 14, max(w.bottom for w in ws) + h * .3)
    decide = _vote(jobs, c, h, "", rules.parse_date, [first])

    def finish():
        p.date, seen, safe = decide()
        if not safe:
            p.problems["date"] = "The date is not clear"
            p.options["date"] = [d.isoformat(" ", "minutes") for d in seen]

    jobs.then(finish)
    return row


def _read_reference(jobs, gray, rows, date_row, p: Payment) -> None:
    H = gray.shape[0]
    found = None
    if date_row:
        y = date_row[0].cy
        for ln in rows:
            for w in ln:
                gap = y - w.cy
                if 0 < gap < H * 0.1 and len(re.sub(r"\D", "", w.text)) >= 9:
                    found = w  # keeps the closest one above the date
    if not found:
        p.problems["reference"] = "The reference does not show in the picture"
        return

    def clean(t):
        t = re.sub(r"\s", "", t)
        return t if re.fullmatch(r"\d{12}", t) else None

    c = _cut(gray, found.x - 16, found.y - found.h * .35, found.right + 16, found.bottom + found.h * .35)
    decide = _vote(jobs, c, found.h, "0123456789", clean, [clean(found.text)], digits=str)

    def finish():
        p.reference, seen, safe = decide()
        if not safe:
            p.problems["reference"] = "The reference is not clear"
            p.options["reference"] = seen

    jobs.then(finish)


# ---------- people ----------

def _whole_word(gray, w):
    """OCR may return only part of a long number. Follow the ink left and right
    until there is a real space, so half an IBAN is never taken as an account."""
    H, W = gray.shape
    y0, y1 = max(0, int(w.y - 2)), min(H, int(w.bottom + 2))
    ink = (gray[y0:y1] < 140).any(axis=0)
    gap = max(8, int(w.h * 0.55))
    left, right = w.x, min(W, w.right)
    while left > 0 and ink[max(0, left - gap):left].any():
        left = max(0, left - gap) + int(np.argmax(ink[max(0, left - gap):left]))
    while right < W and ink[right:right + gap].any():
        block = ink[right:right + gap]
        right = right + len(block) - int(np.argmax(block[::-1]))
    return ocr.Word(w.text, w.conf, int(left), w.y, int(right - left), w.h)


def _account_words(gray, rows, top, bottom) -> list[tuple]:
    """Every word between the amount and the reference that looks like an account."""
    out = []
    for ln in rows:
        for i, w in enumerate(ln):
            if not top < w.cy < bottom:
                continue
            kind, value = rules.classify_account(w.text)
            if not kind and re.fullmatch(r"\d{4}|[*xX•]{4}", w.text) and i + 3 < len(ln):  # card in groups of 4
                kind, value = rules.classify_account("".join(x.text for x in ln[i:i + 4]))
            if kind or re.search(r"\d{6,}", w.text) or "@" in w.text:
                full = _whole_word(gray, w)
                if full.w > w.w * 1.04:  # there was more: read all of it again
                    c = _cut(gray, full.x - 14, full.y - full.h * .35, full.right + 14, full.bottom + full.h * .35)
                    text = re.sub(r"\s", "", ocr.run(c, psm=7, allow="" if "@" in w.text else "EG0123456789*"))
                    w = ocr.Word(text, w.conf, full.x, full.y, full.w, full.h)
                    kind, value = rules.classify_account(text)
                    if out and abs(out[-1][0].cy - w.cy) < w.h and out[-1][0].x < w.right and w.x < out[-1][0].right:
                        continue  # the other half of the same number
            if kind or "@" in w.text and len(w.text) > 8 or re.fullmatch(r"E[G6]\w{22,30}", w.text):
                out.append((w, kind, value))
    return out


def _confirm_account(jobs, gray, w, kind, value, who: str, p: Payment):
    def clean(t):
        k, v = rules.classify_account(t)
        if kind in (None, ADDRESS) and k != ADDRESS and not re.match(r"E", w.text):
            return None
        return v

    allow = "0123456789"
    if kind == ADDRESS or (kind is None and "@" in w.text):
        allow = "abcdefghijklmnopqrstuvwxyz0123456789._-@"
    elif kind == IBAN or w.text[:1] == "E":
        allow = "EG0123456789"
    elif kind == CARD:
        allow = "0123456789*xX"
    c = _cut(gray, w.x - 14, w.y - w.h * .35, w.right + 14, w.bottom + w.h * .35)
    decide = _vote(jobs, c, w.h, allow, clean, [value])

    def finish():
        nonlocal kind
        best, seen, safe = decide()
        kind = rules.classify_account(best)[0] if best and kind != CARD else kind
        if kind == IBAN:  # the built-in check beats any vote
            good = [v for v in seen if rules.iban_ok(v)]
            best, safe = (good[0], True) if len(good) == 1 else (best, False)
        if not safe:
            p.problems[who + "_account"] = f"The {who}'s account is not clear"
            p.options[who + "_account"] = seen
        return kind, best

    return finish


def _icon(img, y: float) -> Optional[str]:
    """Phone, wallet or @ icon beside an account: an orange drawing on a pale square."""
    H, W = img.shape[:2]
    y0, y1 = max(0, int(y - W * 0.13)), min(H, int(y + W * 0.05))
    best = None
    for x0, x1 in ((0, int(W * 0.24)), (int(W * 0.76), W)):
        n, _, st, _ = cv2.connectedComponentsWithStats(_orange(img)[y0:y1, x0:x1])
        for s in st[1:]:
            if s[3] > W * 0.03 and (best is None or s[4] > best[4]):
                best = s
    if best is None:
        return None
    ratio = best[2] / best[3]
    return PHONE if ratio < 0.8 else WALLET if ratio > 1.03 else None


def _first_letter(gray, w) -> Optional[np.ndarray]:
    """Cut out only the first letter of a hidden word like W****."""
    c = (gray[w.y:w.bottom, w.x:w.right] < 140).astype(np.uint8)
    _, _, st, _ = cv2.connectedComponentsWithStats(c)
    tall = [q for q in st[1:] if q[3] > w.h * 0.6]
    if not tall:
        return None
    q = min(tall, key=lambda q: q[0])
    return _cut(gray, w.x + q[0] - 3, w.y + q[1] - 6, w.x + q[0] + q[2] + 2, w.y + q[1] + q[3] + 6)


def _clean_name(jobs, ws: list, gray) -> Callable[[], str]:
    """OCR reads W**** as things like Wxx*k. Keep the first letter and count the stars.
    InstaPay hides every word after the first one, so if one is hidden the rest are too."""
    ws = [w for w in ws if re.search(r"\w", w.text)]

    def looks_hidden(w):
        t = w.text.strip("|/\\'`~_[](){}")
        return "*" in t or bool(re.search(r"\d|^.?[A-Z]?[xk%4e]{3,}|[xk]{2,}|K{3,}", t))

    start = next((i for i, w in enumerate(ws) if i and looks_hidden(w)), len(ws))
    out = []
    for i, w in enumerate(ws):
        t = w.text.strip("|/\\'`~_[](){}")
        if i >= start and len(t) > 1:
            c = gray[w.y:w.bottom, w.x:w.right]
            n = max(cv2.connectedComponents((c < v).astype(np.uint8))[0] - 1 for v in (60, 100, 140, 180))
            stars, first = "*" * max(1, n - 1), t[0].upper()
            cut = None if t[0].isupper() and "*" in t else _first_letter(gray, w)
            if cut is None:
                out.append(first + stars)
            else:
                read = jobs.add([cut], 10, LETTERS)
                out.append(lambda read=read, first=first, stars=stars:
                           (re.sub(r"[^A-Z]", "", read()[0])[:1] or first) + stars)
        elif out and len(t) > 1 and i < start < len(ws) and w.x - ws[i - 1].right < w.h * 0.45:
            out[-1] += t  # OCR sometimes splits MOHAMED into MOHAM ED
        else:
            out.append(t)
    if start < len(ws) and out and sum(ch.isupper() for ch in out[0]) > len(out[0]) / 2:
        out[0] = out[0].upper()
    return lambda: " ".join(t() if callable(t) else t for t in out)


def _name_near(jobs, gray, rows, acc, top, bottom) -> Callable[[], str]:
    """The name is on the line just above or below the account."""
    lines = []
    for ln in rows:
        cy = ln[0].cy
        # The row of the account itself is not a name. OCR may have seen that number as several words.
        if not top < cy < bottom or acc in ln or any(abs(w.cy - acc.cy) < acc.h * 0.5 and w.x < acc.right and acc.x < w.right for w in ln):
            continue
        # Keep the words that stand together over or under the account.
        groups = [[ln[0]]]
        for a, b in zip(ln, ln[1:]):
            groups.append([b]) if b.x - a.right > acc.h * 1.5 else groups[-1].append(b)
        ws = max(groups, key=lambda g: min(g[-1].right, acc.right) - max(g[0].x, acc.x))
        if min(ws[-1].right, acc.right) - max(ws[0].x, acc.x) <= 0:
            continue
        text = " ".join(w.text for w in ws)
        if not re.search(r"[A-Za-z]{2}", text) or re.search(r"\b(From|To|Instapay|ACCOUNT|BANK|TRUST|POWERED|EGP)\b", text, re.I):
            continue
        letters = [w for w in ws if w.h > acc.h * 0.45 and w.conf >= 0]
        if letters and abs(cy - acc.cy) < acc.h * 4.5:
            lines.append((abs(cy - acc.cy), letters))
    if not lines:
        return lambda: ""
    ws = min(lines, key=lambda t: t[0])[1]
    if ws[0].conf < 55:  # not a readable Latin name (for example a hidden Arabic one)
        return lambda: ""
    return _clean_name(jobs, ws, gray)


def _read_people(jobs, img, gray, rows, top, bottom, p: Payment, arabic: Callable) -> None:
    found = _account_words(gray, rows, top, bottom)
    for who, item in (("sender", found[0] if found else None), ("receiver", found[-1] if len(found) > 1 else None)):
        if not item:
            p.problems[who + "_account"] = f"The {who}'s account was not found"
            continue
        w = item[0]
        other = found[-1][0] if who == "sender" else found[0][0]
        mid = (w.cy + other.cy) / 2
        account = _confirm_account(jobs, gray, *item, who, p)
        name = _name_near(jobs, gray, rows, w, top if who == "sender" else mid, mid if who == "sender" else bottom)
        label = " ".join(x.text for ln in rows for x in ln if mid < x.cy < w.cy).lower()

        def finish(who=who, w=w, account=account, name=name, label=label):
            kind, value = account()
            setattr(p, who + "_name", name())
            setattr(p, who + "_account", value)
            p.boxes[who + "_account"] = [w.x, w.y, w.w, w.h]
            if who == "sender":
                if kind != ADDRESS:  # InstaPay always shows the sender's address
                    p.problems["sender_account"] = "The sender's account is not clear"
                return
            p.receiver_type = _phone_or_wallet(img, w, label, arabic, p) if kind == PHONE else kind or UNKNOWN

        jobs.then(finish)


def _phone_or_wallet(img, w, label: str, arabic: Callable, p: Payment) -> str:
    """Both are 11 digits, so look at the icon and the word beside "To"."""
    icon = _icon(img, w.cy)
    if icon == WALLET or "wallet" in label:
        return WALLET
    if icon is None and "instapay" not in label:
        text = arabic()
        if "محفظ" in text:
            return WALLET
        if "نستا" not in text:
            p.problems["receiver_type"] = "Phone or wallet? The picture is not clear"
    return PHONE


# ---------- status, note, language ----------

GOOD_EN = re.compile(r"success|approved", re.I)
BAD_EN = re.compile(r"fail|declin|reject|unsuccess|pending|cancel", re.I)
GOOD_AR = re.compile(r"بنجاح|ناجح")
BAD_AR = re.compile(r"فشل|مرفوض|رفض|لم تتم|لم يتم|غير ناجح|معلق|قيد")


def _green_tick(img) -> bool:
    H, W = img.shape[:2]
    hsv = cv2.cvtColor(img[: int(H * 0.3)], cv2.COLOR_BGR2HSV)
    return cv2.countNonZero(cv2.inRange(hsv, (65, 90, 120), (90, 255, 255))) > W * W * 0.001


def _read_status(img, text: str, arabic: Callable, p: Payment) -> None:
    if p.language == "ar":
        text += " " + arabic()
    if BAD_EN.search(text) or BAD_AR.search(text):
        p.status = "failed"
    elif (GOOD_EN.search(text) or GOOD_AR.search(text) or "Transaction Details" in text) and _green_tick(img):
        p.status = "successful"
    if p.status != "successful":
        p.problems["status"] = "Check if this payment was successful"


def _arabic_note(gray, date_row) -> str:
    y = date_row[0].cy
    text = ocr.run(_cut(gray, 0, y + WIDTH * .055, WIDTH * .6, y + WIDTH * .175), "ara", 6)
    text = " ".join(re.findall(r"[\u0621-\u064A]{2,}", text))
    near = difflib.get_close_matches(text, NOTES_AR, 1, 0.6)
    return near[0] if near else text


def _without_drawings(img, ws: list) -> list:
    """Drop "words" that are really coloured icons, ticks, stars or bank logos."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    colour = cv2.inRange(hsv, (0, 90, 90), (180, 255, 255))
    keep = []
    for w in ws:
        box = colour[w.y:w.bottom, w.x:w.right]
        if re.fullmatch(r"e[gc]p", w.text, re.I) or box.size and cv2.countNonZero(box) < box.size * 0.08:
            keep.append(w)
    return keep


def read_image(img: np.ndarray) -> Payment:
    p = Payment()
    scale = img.shape[1] / WIDTH
    if img.shape[1] < MIN_WIDTH:
        p.problems["quality"] = "The picture is very small, so check all the values"
    img = _prepare(img)
    gray = cv2.LUT(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), CONTRAST)
    H, W = gray.shape
    ws = _without_drawings(img, ocr.words(gray))
    rows = ocr.lines(ws)
    text = "\n".join(" ".join(w.text for w in ln) for ln in rows)

    cache = {}

    def arabic() -> str:
        if "t" not in cache:
            small = cv2.resize(gray, None, fx=.6, fy=.6, interpolation=cv2.INTER_AREA)
            title = small[: int(small.shape[0] * 0.09)]
            cache["t"] = ocr.run(title, "ara", 6) + "\n" + ocr.run(small, "ara", 11)
        return cache["t"]

    english = re.search(r"\b(From|Reference|Transfer|Amount|Transaction)\b", text)
    p.language = "en" if english else "ar"

    jobs = ocr.Jobs()
    under_amount = _read_amount(jobs, img, gray, ws, p)
    date_row = _read_date(jobs, gray, rows, p)
    _read_reference(jobs, gray, rows, date_row, p)
    top = under_amount or H * 0.2
    bottom = date_row[0].cy - H * 0.035 if date_row else H * 0.8
    if date_row:  # stop above the reference line
        ref = [w for ln in rows for w in ln if 0 < date_row[0].cy - w.cy < H * 0.1 and len(re.sub(r"\D", "", w.text)) >= 9]
        bottom = min([bottom] + [w.y for w in ref])
    _read_people(jobs, img, gray, rows, top, bottom, p, arabic)
    jobs.run()
    p.boxes = {k: [round(v * scale) for v in b] for k, b in p.boxes.items()}
    if p.receiver_type == UNKNOWN:
        p.problems.setdefault("receiver_type", "The receiver's account type is not clear")
    _read_status(img, text, arabic, p)

    if p.language == "ar":
        p.note = _arabic_note(gray, date_row) if date_row else ""
    elif date_row:
        below = " ".join(w.text for ln in rows for w in ln if date_row[0].cy + 20 < w.cy < date_row[0].cy + H * 0.13)
        p.note = re.sub(r"\s*(POWERED|BY|Home)\b.*", "", re.sub(r"^.*?\bNote\b\s*", "", below)).strip()
    return p
