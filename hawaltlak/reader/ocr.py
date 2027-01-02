"""A thin layer over the Tesseract program."""
from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


@dataclass
class Word:
    text: str
    conf: float
    x: int
    y: int
    w: int
    h: int

    @property
    def cy(self):
        return self.y + self.h / 2

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h


@lru_cache
def tesseract_path() -> str:
    inside = Path(__file__).resolve().parents[2] / "tesseract"  # the installed app brings its own
    names = [os.environ.get("HAWALTLAK_TESSERACT"), inside / "tesseract.exe", inside / "tesseract", shutil.which("tesseract"),
             r"C:\Program Files\Tesseract-OCR\tesseract.exe"]
    for n in names:
        if n and Path(n).is_file():
            return str(Path(n).resolve())
    raise RuntimeError("Tesseract is not installed. See the README.")


@lru_cache
def data_dir() -> str:
    d = Path(os.environ.get("HAWALTLAK_TESSDATA", Path(__file__).resolve().parents[2] / "tessdata"))
    if not (d / "eng.traineddata").exists():
        raise RuntimeError(f"OCR language files not found in {d}. Run: python tools/get_languages.py")
    return str(d.resolve())


def _tesseract(data: bytes, lang: str, psm: int, allow: str = "", tsv: bool = False) -> str:
    # On Windows, Tesseract cannot open a folder with an Arabic name. So it starts inside the folder and only gets ".".
    cmd = [tesseract_path(), "stdin", "stdout", "--tessdata-dir", ".",
           "-l", lang, "--psm", str(psm), "--dpi", "300"]
    if allow:
        cmd += ["-c", "tessedit_char_whitelist=" + allow]
    if tsv:
        cmd += ["-c", "tessedit_create_tsv=1"]
    flags = 0x08000000 if sys.platform == "win32" else 0  # no console window
    p = subprocess.run(cmd, input=data, capture_output=True, timeout=120, cwd=data_dir(),
                       env={**os.environ, "OMP_THREAD_LIMIT": "1"}, creationflags=flags)
    if p.returncode:
        raise RuntimeError(p.stderr.decode("utf-8", "replace")[:300])
    return p.stdout.decode("utf-8", "replace")


def run(img: np.ndarray, lang: str = "eng", psm: int = 7, allow: str = "", tsv: bool = False) -> str:
    _, buf = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    return _tesseract(buf.tobytes(), lang, psm, allow, tsv)


def run_many(imgs: list[np.ndarray], psm: int = 7, allow: str = "") -> list[str]:
    """Read many small pictures with one start of Tesseract, as the pages of one TIFF."""
    if len(imgs) == 1:
        return [run(imgs[0], psm=psm, allow=allow)]
    _, buf = cv2.imencodemulti(".tiff", imgs)
    pages = _tesseract(buf.tobytes(), "eng", psm, allow).split("\f")[:len(imgs)]
    if len(pages) != len(imgs):  # never match a text with the wrong picture
        return [run(i, psm=psm, allow=allow) for i in imgs]
    return pages


class Jobs:
    """Collects small readings, runs them together, then finishes each field.

    Starting Tesseract is the slow part, above all on Windows, so all readings
    with the same settings share one start."""

    def __init__(self):
        self._groups: dict = {}
        self._finish: list = []

    def add(self, imgs: list, psm: int = 7, allow: str = ""):
        """Returns a function that gives the texts after `run`."""
        group = self._groups.setdefault((psm, allow), [])
        start = len(group)
        group.extend(imgs)
        return lambda: self._texts[psm, allow][start:start + len(imgs)]

    def then(self, finish) -> None:
        self._finish.append(finish)

    def run(self) -> None:
        self._texts = {k: run_many(v, *k) for k, v in self._groups.items() if v}
        for f in self._finish:
            f()


def words(img: np.ndarray, lang: str = "eng", psm: int = 11) -> list[Word]:
    out = []
    rows = csv.DictReader(io.StringIO(run(img, lang, psm, tsv=True)), delimiter="\t", quoting=csv.QUOTE_NONE)
    for r in rows:
        text = (r.get("text") or "").strip()
        if text and float(r["conf"]) >= 0:
            out.append(Word(text, float(r["conf"]), *(int(r[k]) for k in ("left", "top", "width", "height"))))
    return out


def lines(ws: list[Word]) -> list[list[Word]]:
    """Group words that sit on the same row, top to bottom, left to right."""
    out: list[list[Word]] = []
    for w in sorted(ws, key=lambda w: w.cy):
        for ln in reversed(out[-3:]):
            ref = ln[0]
            if abs(ref.cy - w.cy) < 0.5 * min(max(ref.h, 12), max(w.h, 12)) + 4:
                ln.append(w)
                break
        else:
            out.append([w])
    for ln in out:
        ln.sort(key=lambda w: w.x)
    return out
