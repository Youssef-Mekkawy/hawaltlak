"""Opening files: pictures, and PDFs with one screenshot per page."""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

import cv2
import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from .reader.rules import mask

MAX_PICTURE = 30 * 1024 ** 2      # bytes in one picture
MAX_PDF = 300 * 1024 ** 2         # bytes in one PDF
MAX_PAGES = 1000
MAX_PIXELS = 50_000_000
PICTURES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
FILES = PICTURES | {".pdf"}


@dataclass
class Picture:
    name: str
    data: bytes
    error: str = ""

    @property
    def sha(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


def decode(data: bytes) -> Optional[np.ndarray]:
    """None if this is not one of our picture types, is damaged, or has a strange size."""
    if not kind(data) or len(data) > MAX_PICTURE:
        return None
    try:
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error:
        return None
    if img is None:
        return None
    h, w = img.shape[:2]
    return img if h * w <= MAX_PIXELS and min(h, w) >= 50 and max(h, w) <= 12 * min(h, w) else None


def kind(data: bytes) -> str:
    """The real type of a picture, from its first bytes. "" if it is something else, whatever its name says."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return "bmp" if data[:2] == b"BM" else ""


def expand(name: str, data: bytes) -> Iterator[Picture]:
    """One picture for a picture, or one per page for a PDF."""
    if Path(name).suffix.lower() != ".pdf":
        yield Picture(name, data)
        return
    try:
        doc = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        yield Picture(name, b"", "This PDF cannot be opened. It may be damaged or have a password")
        return
    try:
        if len(doc) > MAX_PAGES:
            yield Picture(name, b"", "This PDF has too many pages")
            return
        for i in range(len(doc)):
            title = f"{name} · {i + 1}"
            try:
                page = doc[i]
                data = _page_picture(page)
                page.close()
            except (pdfium.PdfiumError, cv2.error, ValueError, ZeroDivisionError):
                yield Picture(title, b"", "This page cannot be read")
                continue
            yield Picture(title, data)
    finally:
        doc.close()


def _page_picture(page) -> bytes:
    """The original picture when the page is only one JPEG, without losing quality.
    Any other page is drawn as an image."""
    objects = list(page.get_objects(max_depth=2))
    images = [o for o in objects if o.type == pdfium_c.FPDF_PAGEOBJ_IMAGE]
    if len(images) == 1 and len(objects) == 1 and page.get_rotation() == 0:
        try:
            out = io.BytesIO()
            images[0].extract(out)
            data = out.getvalue()
            if kind(data) == "jpg" and decode(data) is not None:
                return data
        except (pdfium.PdfiumError, ValueError, NotImplementedError):
            pass
    w, h = page.get_size()
    scale = max(1.0, min(8.0, 1100 / w))
    if w * h * scale ** 2 > MAX_PIXELS:
        raise ValueError("page too big")
    img = page.render(scale=scale).to_numpy()
    return cv2.imencode(".png", img[:, :, :3])[1].tobytes()


def cover_private(img: np.ndarray, boxes: dict, accounts: dict) -> bytes:
    """Cover the middle of each account in the picture, like the app shows it:
    first 4 and last 4 stay. Returns a JPEG.
    If the reader did not find where an account is, nobody knows what to cover, so all of the picture is blurred."""
    if not {"sender_account", "receiver_account"} <= set(boxes):
        h, w = img.shape[:2]
        small = cv2.resize(img, (18, max(1, round(18 * h / w))), interpolation=cv2.INTER_AREA)
        img = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    for field, box in boxes.items():
        value = accounts.get(field)
        x, y, w, h = box
        if not value:
            a, b = 0.0, 1.0
        else:
            shown = mask(value)
            left = len(shown.split("*")[0].rstrip())
            right = len(shown.rsplit("*", 1)[-1].lstrip()) if "*" in shown else 0
            n = max(len(value.replace(" ", "")), 1)
            a, b = left / n, 1 - right / n
        if b <= a:
            continue
        pad = max(2, round(h * 0.25))
        x0, x1 = round(x + w * a), round(x + w * b)
        cv2.rectangle(img, (max(0, x0), max(0, y - pad)), (min(img.shape[1], x1), min(img.shape[0], y + h + pad)), (205, 205, 205), -1)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()
