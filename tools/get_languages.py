"""Download the two free OCR language files into ./tessdata (needed once).

They come from one fixed version, and a file with another SHA-256 sum is refused."""
import hashlib
import urllib.request
from pathlib import Path

URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/65727574dfcd264acbb0c3e07860e4e9e9b22185/{}.traineddata"
SHA256 = {"eng": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
          "ara": "e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729"}
FOLDER = Path(__file__).resolve().parents[1] / "tessdata"


def get(folder: Path = FOLDER, load=lambda url: urllib.request.urlopen(url, timeout=60).read()):
    folder.mkdir(exist_ok=True)
    for lang, right in SHA256.items():
        target = folder / f"{lang}.traineddata"
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == right:
            continue
        print("Downloading", target.name)
        data = load(URL.format(lang))
        if hashlib.sha256(data).hexdigest() != right:
            raise SystemExit(f"{target.name} is not the expected file, so it was not saved. Try again later, and report it if it stays.")
        target.write_bytes(data)
    print("Ready:", folder)


if __name__ == "__main__":
    get()
