"""Download the two free OCR language files into ./tessdata (needed once)."""
import urllib.request
from pathlib import Path

URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/{}.traineddata"
folder = Path(__file__).resolve().parents[1] / "tessdata"
folder.mkdir(exist_ok=True)
for lang in ("eng", "ara"):
    target = folder / f"{lang}.traineddata"
    if not target.exists():
        print("Downloading", target.name)
        urllib.request.urlretrieve(URL.format(lang), target)
print("Ready:", folder)
